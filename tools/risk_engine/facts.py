"""Per-year facts of a plan, computed from entered inputs and law literals.

A fact is anything about a year that does not depend on that year's withdrawal, tax, balances
or returns. The v1.7.0 engine read its facts from the calculated cells of a saved workbook.
This module computes the same cells from the entered inputs, each in its formula's own order
of operations (``saved_rows``, ``input_rows``, ``law_cells``), and then builds the facts from
them with the arithmetic the v1.7.0 engine applied to the saved ones (``plan_facts``).

With ``as_saved`` each cell passes through ``saved_precision`` at the point where v1.7.0
read it, so the facts equal the saved workbook's bit for bit. Nothing else rounds: v1.7.0
read a year's cells only at the entered inflation rate, so a year on another inflation path
is not rounded. The market paths do not use such facts yet: they reprice the entered-rate
facts with ``native_annual.price_path``, as v1.7.0 did.

One saved cell the v1.7.0 engine read is not a fact. With the simple healthcare budget,
``Healthcare!P`` includes the year's Medicare surcharge (``Healthcare!L``), which follows
from income two years earlier. ``saved_rows`` gives the budget before any surcharge and has
no ``Healthcare!L``; ``saved_budget_by_tier`` gives what the engine read for each tier.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Context, localcontext
from fractions import Fraction
from functools import lru_cache
from math import isfinite
from types import MappingProxyType

from filing_profile import PROFILE_ROW
from irmaa_history import HISTORY, older_return_status, projected_return_status
from roth_contributions import annual_limits

from .paths import AccountReturns
from .plan_inputs import Conventions, PlanInputs, RiskSettings
from .saved_precision import saved_precision
from .scenario import CACHED_INPUT_ROWS, HSA_RETURN_ROWS, Cell, Scenario, ScenarioError

Cells = dict[tuple[str, str], Cell]
Rounding = Callable[[float], float]

BASE_YEAR = 2026
RETURN_ROWS = ((17, 18), (19, 20), (21, 22), (134, 135))  # taxable, traditional, Roth, HSA
PORTFOLIO_ROWS = (23, 24)
QUALIFIED_ROWS, INTEREST_ROWS = (63, 64), (65, 66)
PLAN_ROWS = 70
BALANCE_ROWS = (25, 26, 27, 31)
# Each federal and California bracket table: first row and length. Column D holds the rate steps.
BRACKET_TABLES = ((6, 7), (17, 3), (30, 9), (144, 7), (154, 3), (160, 9))
SURCHARGE_ROWS = range(89, 95)
COVERAGE = ('None', 'Marketplace', 'Other', 'COBRA', 'Marketplace')
_CELL_CONTEXT = Context(prec=40)


@dataclass(frozen=True, slots=True)
class Assumptions:
    """Plan-wide investment assumptions: account returns and brokerage yields by phase.

    Returns are in taxable, traditional, Roth and health savings account order. Yields are
    the qualified dividend yield and the interest yield of the brokerage account. ``years``
    counts the plan years after the opening year.
    """

    returns_working: AccountReturns
    returns_retired: AccountReturns
    yields_working: tuple[float, float]
    yields_retired: tuple[float, float]
    years: int


@dataclass(frozen=True, slots=True)
class OpeningFacts:
    """Balances and carried amounts at the start of the first plan year."""

    year: int
    taxable: float
    basis: float
    traditional: float
    hsa: float
    roth: tuple[float, float, float, float]
    regular: tuple[float, float]
    conversions: tuple[float, float]
    seasoned: tuple[float, float]
    first_ira_year: tuple[int, int]
    federal_loss: float
    state_loss: float
    irmaa_lookback: tuple[float, float]
    tax_payable: float


@dataclass(frozen=True, slots=True)
class YearFacts:
    """One plan year's facts: every field of ``annual.Period`` that is not a tax quote.

    ``Period.sheet``, ``year_tax``, ``payroll`` and ``sdi`` are absent: the policy step binds
    them in ``AnnualModel.from_facts``. ``household`` is ``Single``, ``Joint`` or ``Survivor``.
    ``fixed_spending`` is ``core_spending - flexible_base``, the part a guardrail cannot cut.
    ``dating_rate`` is the inflation rate that dates the published tax amounts: an amount
    published for 2027 is priced at ``tax_index / (1 + dating_rate)``. It is the entered rate,
    or the first rate of the price path when the plan opens in 2026, as in v1.7.0.
    """

    year: int
    step: int
    household: str
    age: int
    spouse_age: int
    owner_age: int
    working: bool
    filing_status: str
    survivor: bool
    has_spouse: bool
    cpi: float
    tax_index: float
    medical_index: float
    baseline: AccountReturns
    wages: float
    primary_wages: float
    spouse_wages: float
    deferral: float
    hsa_contribution: float
    match: float
    social_security: float
    other_income: float
    exempt: float
    cash_income: float
    core_spending: float
    fixed_spending: float
    flexible_base: float
    one_off: float
    medical: float
    qualified_medical: float
    long_term_care: float
    medicare_count: int
    surcharge_qualifies: bool
    legacy_irmaa_count: int
    irmaa_single: bool
    aca: tuple[float, float, float]
    roth_target: float
    savings_capacity: tuple[float, float]
    roth_phaseout: tuple[float, float] | None
    savings_share: float
    rmd_divisor: float
    sepp_window: bool
    dating_rate: float


@dataclass(frozen=True, slots=True)
class PlanFacts:
    """The facts of a whole plan: assumptions, the opening position and each year in order."""

    assumptions: Assumptions
    opening: OpeningFacts
    years: tuple[YearFacts, ...]


def scenario_inputs(scenario: Scenario) -> PlanInputs:
    """Return the entered inputs and law literals a loaded scenario holds; no calculated cell passes.

    The calculated ``Inputs`` rows, the tax table's formula cells and the saved annual rows
    are left behind: facts are computed again from what was entered. A scenario holds no
    market run settings, so the pairs, seed and inflation variation read zero here; a market
    run loads its inputs with ``load_plan_inputs``.

    Two older layouts are refused, because their v1.7.0 figures do not follow from entered
    inputs by the release's rules: one without the Social Security price index when the entered
    inflation rate is negative, and one without a health savings account return when that
    account's mix differs from the Roth mix.

    A layout without the dated Medicare return history is not refused. Its saved status of
    each lookback return followed from entered inputs, and ``_year_facts`` computes it with
    ``irmaa_history.older_return_status``.
    """
    calculated = {*CACHED_INPUT_ROWS, *HSA_RETURN_ROWS}
    values = {row: value for row, value in scenario.inputs.items() if row not in calculated}
    if not scenario.benefit_floor and _real(values.get(14), 'Inputs row 14') < 0:
        raise ScenarioError('Projection!CG4: rebuild this workbook to plan with falling prices.')
    mix = scenario.allocation
    if HSA_RETURN_ROWS[0] not in scenario.inputs and (mix.working[3], mix.retirement[3]) != (mix.working[2], mix.retirement[2]):
        raise ScenarioError('Inputs!B134: rebuild this workbook to give the health savings account its own return.')
    formulas = {f'D{row}' for start, length in BRACKET_TABLES for row in range(start, start + length)}
    formulas |= {f'E{row}' for row in SURCHARGE_ROWS}
    law = {place: value for place, value in scenario.tax.items() if place not in formulas}
    sequence = scenario.sequence
    risk = RiskSettings(
        int(sequence.get(5, 0)), (sequence.get(6, 0.0), sequence.get(7, 0.0), sequence.get(8, 0.0)),
        scenario.return_basis, scenario.stress_returns, 0, 0, 1.0, False, 0.0, 0.0, 0.0, 0.0)
    conventions = Conventions(scenario.real_wage_growth, scenario.benefit_floor, scenario.retained_investment_basis)
    return PlanInputs(MappingProxyType(values), MappingProxyType(dict(scenario.one_offs)), mix, MappingProxyType(law),
                      risk, scenario.state_policy, conventions, scenario.digest)


def _unrounded(value: float) -> float:
    """Leave a value as computed."""
    return value


def _saved_cell(value: float) -> float:
    """Round a value as its saved cell held it, whatever decimal precision the caller has set.

    ``saved_precision`` works in the ambient decimal context, and a caller that prices owned
    accounts may have lowered that context's precision below the 15 digits a cell keeps.
    """
    with localcontext(_CELL_CONTEXT):
        return saved_precision(value)


def _rounding(as_saved: bool) -> Rounding:
    """Return the one saved-cell rounding, or no rounding."""
    return _saved_cell if as_saved else _unrounded


def _year_rounding(inputs: PlanInputs, inflation: Sequence[float] | None, as_saved: bool) -> Rounding:
    """Return the rounding of a year's cells: the saved-cell one only on the entered inflation rate.

    v1.7.0 read a year's cells from a workbook saved at the entered rate and at no other, so
    on any other inflation path there was no saved cell and nothing is rounded.
    """
    entered = inflation is None or all(rate == _number(inputs, 14) for rate in inflation)
    return _rounding(as_saved and entered)


def _real(value: Cell, place: str) -> float:
    """Return a number; refuse text, a blank or a truth value."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f'{place} needs a number.')
    return value


def _number(inputs: PlanInputs, row: int) -> float:
    """Return an entered number of the selected scenario."""
    return _real(inputs.values.get(row), f'Inputs row {row}')


def _law(inputs: PlanInputs, address: str) -> float:
    """Return a numeric law literal."""
    return _real(inputs.law.get(address), f'Tax_Tables!{address}')


@lru_cache(maxsize=8192)
def power(base: float, exponent: int) -> float:
    """Return ``base ** exponent`` correctly rounded, the same on every machine.

    The host's ``pow`` may differ in the last bit between machines, and an index that feeds a
    saved-cell rounding must not. The exact rational power is rounded once, to nearest.
    """
    return float(Fraction(base) ** exponent)


def _sum_product(weights: Sequence[float], amounts: Sequence[float]) -> float:
    """Add the products in sheet order, as ``SUMPRODUCT`` does."""
    total = 0.0
    for weight, amount in zip(weights, amounts, strict=True):
        total += weight * amount
    return total


def input_rows(inputs: PlanInputs, *, as_saved: bool = True) -> dict[int, float]:
    """Compute the ``Inputs`` rows v1.7.0 read from calculated cells, by row.

    They are the account returns after the fee, the return on the opening balances, the
    brokerage yields and the number of plan rows.
    """
    saved, mix = _rounding(as_saved), inputs.allocation
    fee = _number(inputs, 131) if 131 in inputs.values else 0
    balances = [_number(inputs, row) for row in BALANCE_ROWS]
    total = sum(balances)
    rows: dict[int, float] = {}
    for phase, weights in enumerate((mix.working, mix.retirement)):
        returns = [(1 + _sum_product(account, mix.means)) * (1 - fee) - 1 for account in weights]
        for pair, rate in zip(RETURN_ROWS, returns, strict=True):
            rows[pair[phase]] = saved(rate)
        rows[QUALIFIED_ROWS[phase]] = saved(_sum_product(weights[0], mix.qualified_yields))
        rows[INTEREST_ROWS[phase]] = saved(_sum_product(weights[0], mix.ordinary_yields))
        weighted = sum(balance * rate for balance, rate in zip(balances, returns))
        rows[PORTFOLIO_ROWS[phase]] = saved(weighted / total if total else returns[0])
    rows[PLAN_ROWS] = int(_number(inputs, 53)) - int(_number(inputs, 8)) + 1
    return rows


def assumptions(inputs: PlanInputs, *, as_saved: bool = True) -> Assumptions:
    """Compute the account returns, yields and plan length from the allocation and inputs.

    ``as_saved`` passes each value v1.7.0 read from a saved cell through ``saved_precision``.
    """
    rows = input_rows(inputs, as_saved=as_saved)
    (taxable, traditional, roth, hsa), (later_taxable, later_traditional, later_roth, later_hsa) = (
        tuple(rows[pair[phase]] for pair in RETURN_ROWS) for phase in (0, 1))
    return Assumptions(
        (taxable, traditional, roth, hsa), (later_taxable, later_traditional, later_roth, later_hsa),
        (rows[QUALIFIED_ROWS[0]], rows[INTEREST_ROWS[0]]), (rows[QUALIFIED_ROWS[1]], rows[INTEREST_ROWS[1]]),
        int(rows[PLAN_ROWS]) - 1)


def law_cells(inputs: PlanInputs, *, as_saved: bool = True) -> dict[str, Cell]:
    """Return the tax table the engine prices from: the law literals and its 44 formula cells.

    The formula cells are each bracket table's rate steps (column D) and the six annual
    Medicare surcharges (column E); they are computed here from the literals beside them.
    """
    saved = _rounding(as_saved)
    cells: dict[str, Cell] = dict(inputs.law)
    for start, length in BRACKET_TABLES:
        prior: float | None = None
        for row in range(start, start + length):
            rate = _law(inputs, f'B{row}')
            cells[f'D{row}'] = rate if prior is None else saved(rate - prior)
            prior = rate
    for row in SURCHARGE_ROWS:
        cells[f'E{row}'] = saved((_law(inputs, f'C{row}') + _law(inputs, f'D{row}')) * 12)
    return cells


@dataclass(frozen=True, slots=True)
class _Row:
    """One plan row's calendar and indexes, unrounded, as the workbook holds them in memory."""

    step: int
    year: int
    age: int
    spouse_age: int
    household: str
    phase: str
    cpi: float
    tax_index: float
    prior_tax_index: float
    medical_index: float
    benefit_index: float
    wage_index: float
    dating_rate: float

    @property
    def working(self) -> bool:
        """Say whether this is a working year."""
        return self.phase == 'Working'

    @property
    def filing(self) -> str:
        """Return the filing status: joint only while both are alive."""
        return 'MFJ' if self.household == 'Joint' else 'Single'


def _phase(age: int, retirement_age: float) -> str:
    """Name the plan phase of a year after the opening row."""
    if age < retirement_age:
        return 'Working'
    return 'Bridge' if age < 60 else 'Pre-Medicare' if age < 65 else 'Medicare'


def _calendar(inputs: PlanInputs, inflation: Sequence[float] | None, end_age: int | None) -> list[_Row]:
    """Build every plan row's calendar and price indexes, the opening row first.

    With no inflation path, or one that repeats a single rate, an index is a power of that
    rate; otherwise it compounds year by year. Healthcare prices move with the path as they
    do with the entered rate. Pay follows the entered rate on every path.
    """
    opening_age = int(_number(inputs, 8))
    years = int(_number(inputs, 53) if end_age is None else end_age) - opening_age
    opening_year = int(_number(inputs, 130)) if 130 in inputs.values else BASE_YEAR
    base = _number(inputs, 14)
    medical = _number(inputs, 132) if 132 in inputs.values else base
    single = inputs.values.get(PROFILE_ROW) == 'Single'
    rates = tuple(inflation) if inflation is not None else (base,) * max(0, years)
    if len(rates) != years:
        raise ValueError('The inflation path must give one rate for each plan year.')
    if any(not isfinite(rate) or rate <= -1 for rate in rates):
        raise ValueError('Each inflation rate must be finite and greater than -100%.')
    constant = len(set(rates)) <= 1
    opening_index = power(1 + base, opening_year - BASE_YEAR)
    first_claim = max(0, int(_number(inputs, 45)) - opening_age)
    rows = [_Row(0, opening_year, opening_age, 0 if single else int(_number(inputs, 9)),
                 'Single' if single else 'Joint', 'Start', 1.0, opening_index, opening_index, 1.0, 1.0, 1.0, base)]
    dating_rate = rates[0] if rates and opening_year == BASE_YEAR else base
    indexes = [1.0]
    cpi = medical_index = 1.0
    for step, rate in enumerate(rates, 1):
        age, year = opening_age + step, opening_year + step
        medical_rate = medical if rate == base else (1 + medical) * (1 + rate) / (1 + base) - 1
        if constant:
            cpi, medical_index = power(1 + rate, step), power(1 + medical_rate, step)
        else:
            cpi, medical_index = cpi * (1 + rate), medical_index * (1 + medical_rate)
        tax_index = power(1 + base, year - BASE_YEAR) if constant and rate == base else cpi * opening_index
        indexes.append(cpi)
        household = 'Single' if single else 'Survivor' if age > _number(inputs, 54) else 'Joint'
        rows.append(_Row(
            step, year, age, 0 if single else int(_number(inputs, 9)) + step, household,
            _phase(age, _number(inputs, 10)), cpi, tax_index, rows[-1].tax_index, medical_index,
            max(indexes[min(step, first_claim):]),
            power(1 + base, step) if inputs.conventions.real_wage_growth else 1.0, dating_rate))
    return rows


def _opening_cells(inputs: PlanInputs, first: _Row) -> Cells:
    """Compute the opening row: balances, carried losses and each person's Roth amounts."""
    single = first.household == 'Single'
    share = 1 if single else _number(inputs, 90)
    balance, basis, kind = _number(inputs, 27), _number(inputs, 30), _number(inputs, 28)
    # The workbook places the balance only for type 1 (Roth IRA) or 2 (workplace Roth); any other type gives zero.
    ira, plan, regular = (balance if kind == 1 else 0), (balance if kind == 2 else 0), (basis if kind == 1 else 0)
    cells: Cells = {
        ('Projection', 'B'): first.year, ('Projection', 'AG'): 0, ('Projection', 'AK'): 0,
        ('Projection', 'BC'): _number(inputs, 25), ('Projection', 'BD'): _number(inputs, 51),
        ('Projection', 'BE'): _number(inputs, 26), ('Projection', 'BG'): _number(inputs, 31),
        ('Projection', 'BW'): _number(inputs, 127), ('Projection', 'BY'): _number(inputs, 128),
        ('Roth_Access', 'N'): _number(inputs, 29), ('Roth_Access', 'O'): 0 if single else _number(inputs, 92),
        ('Roth_Access', 'AC'): regular * share, ('Roth_Access', 'AD'): regular * (1 - share),
        ('Roth_Access', 'AI'): ira * share, ('Roth_Access', 'AJ'): ira * (1 - share),
        ('Roth_Access', 'AK'): plan * share, ('Roth_Access', 'AL'): plan * (1 - share),
    }
    return cells | {('Roth_Access', column): 0 for column in ('AE', 'AF', 'AG', 'AH')}


def _budget(inputs: PlanInputs, household: str, age: int, spouse_age: int, medical_index: float) -> float:
    """Return the simple healthcare budget of a retired year before any Medicare surcharge."""
    def person(years: int) -> float:
        """Pick the budget before or from age 65."""
        return _number(inputs, 42) if years < 65 else _number(inputs, 43)

    if household == 'Single':
        mix = person(age)
    elif household == 'Survivor':
        mix = person(age) * _number(inputs, 57)
    else:
        mix = (person(age) + person(spouse_age)) / 2
    return mix * medical_index


def _care(inputs: PlanInputs, age: int, medical_index: float) -> float:
    """Return the long-term care cost of a year inside the care window."""
    start = _number(inputs, 58)
    return _number(inputs, 59) * medical_index if start <= age < start + _number(inputs, 60) else 0


def _health(inputs: PlanInputs, row: _Row, care: float) -> Cells:
    """Compute one year's ``Healthcare`` cells: coverage, premiums, Marketplace amounts, Medicare counts."""
    def entered(number: int) -> float:
        """Return an entered number by row."""
        return _number(inputs, number)

    detailed, joint, index = entered(101) == 1, row.household == 'Joint', row.medical_index
    priced = detailed and not row.working
    primary = int(priced and entered(104) < 126 and row.age >= entered(104))
    spouse = int(joint and priced and entered(105) < 126 and row.spouse_age >= entered(105))

    def coverage(medicare: int, choice: int) -> str:
        """Name a person's coverage for the year."""
        if not detailed:
            return 'Legacy budget'
        return 'Working budget' if row.working else 'Medicare' if medicare else COVERAGE[int(entered(choice))]

    def premium(medicare: int, parts: tuple[int, int], choice: int, quote: int) -> float:
        """Price one person's premium: the Medicare parts, or the entered quote unless uncovered."""
        if medicare:
            return (entered(parts[0]) + entered(parts[1])) * index
        return (0 if entered(choice) == 0 else entered(quote)) * index

    first, second = coverage(primary, 102), coverage(spouse, 103) if joint else 'Not covered'
    own = premium(primary, (108, 110), 102, 106) if priced else 0
    partner = premium(spouse, (109, 111), 103, 107) if priced and joint else 0
    exchange = int(first == 'Marketplace' and entered(116) == 1 and (row.age < 65 or entered(102) == 4))
    partner_exchange = int(joint and second == 'Marketplace' and entered(117) == 1
                           and (row.spouse_age < 65 or entered(103) == 4) and row.spouse_age >= entered(72))
    actual = (own if exchange else 0) + (partner if partner_exchange else 0)
    quote = 118 if exchange + partner_exchange == 2 else 119 if exchange else 120
    benchmark = (entered(quote) if exchange or partner_exchange else 0) * index
    guideline: float = 0
    if actual > 0 and benchmark > 0:
        column = 'C' if joint else 'B'
        guideline = (_law(inputs, f'{column}214') if row.year <= _law(inputs, 'A214')
                     else _law(inputs, f'{column}215') * row.prior_tax_index)
    cells: Cells = {
        ('Healthcare', 'D'): first, ('Healthcare', 'E'): second, ('Healthcare', 'F'): own, ('Healthcare', 'G'): partner,
        ('Healthcare', 'H'): entered(112) * index if priced else 0,
        ('Healthcare', 'I'): entered(113) * index if priced and joint else 0,
        ('Healthcare', 'J'): (entered(114) + (entered(115) if joint else 0)) * index if priced else 0,
        ('Healthcare', 'K'): care, ('Healthcare', 'M'): actual, ('Healthcare', 'N'): benchmark,
        ('Healthcare', 'O'): guideline, ('Healthcare', 'W'): primary, ('Healthcare', 'X'): spouse,
    }
    if not detailed:
        budget = _budget(inputs, row.household, row.age, row.spouse_age, index)
        cells['Healthcare', 'P'] = (0 if row.working else budget + 0) + care
    return cells


def _year_cells(inputs: PlanInputs, row: _Row) -> Cells:
    """Compute one plan year's cells, unrounded, each in its workbook formula's order."""
    def entered(number: int) -> float:
        """Return an entered number by row."""
        return _number(inputs, number)

    working, survivor, joint = row.working, row.household == 'Survivor', row.household == 'Joint'
    wages = entered(12) * row.wage_index * power(1 + entered(13), row.step) if working else 0
    primary = wages if row.filing == 'Single' or entered(11) == 1 else wages * entered(126)
    deferral = min(max(0, wages), entered(32) * row.cpi) if working else 0
    owner_first = entered(121) == 1
    medicare_age = entered(104) if owner_first else entered(105)
    may_save = entered(101) == 0 or ((owner_first or joint) and (
        medicare_age == 126 or (row.age if owner_first else row.spouse_age) < medicare_age))
    fixed = entered(38) if row.year < entered(39) else entered(38) * entered(40) / 12 if row.year == entered(39) else 0
    spending = (max(0, entered(36 if working else 37) - entered(38)) * row.cpi + fixed) * (entered(56) if survivor else 1)
    care = _care(inputs, row.age, row.medical_index)
    cells: Cells = {
        ('Projection', 'A'): row.step, ('Projection', 'B'): row.year, ('Projection', 'C'): row.age,
        ('Projection', 'D'): row.spouse_age, ('Projection', 'E'): row.phase, ('Projection', 'F'): row.filing,
        ('Projection', 'G'): row.cpi, ('Projection', 'H'): row.tax_index, ('Projection', 'I'): wages,
        ('Projection', 'J'): deferral,
        ('Projection', 'K'): min(max(0, wages - deferral), entered(34) * row.cpi) if working and may_save else 0,
        ('Projection', 'L'): entered(33) * row.cpi if working else 0,
        ('Projection', 'N'): ((entered(55) if survivor else entered(44)) * row.benefit_index
                              if row.age >= entered(45) else 0),
        ('Projection', 'O'): entered(52) * row.cpi if entered(87) <= row.age <= entered(88) else 0,
        ('Projection', 'AG'): entered(46) * row.cpi, ('Projection', 'AW'): spending,
        ('Projection', 'AX'): inputs.one_offs.get(row.year, 0) * row.cpi, ('Projection', 'AY'): care,
        ('Projection', 'BT'): primary, ('Projection', 'BU'): wages - primary,
        ('Projection', 'CH'): row.household,
    }
    return cells | _health(inputs, row, care)


def _saved(cells: Cells, saved: Rounding) -> Cells:
    """Round each calculated number as its saved cell held it; whole numbers and text stay."""
    return {place: saved(value) if type(value) is float else value for place, value in cells.items()}


def saved_rows(inputs: PlanInputs, inflation: Sequence[float] | None = None, *,
               end_age: int | None = None, as_saved: bool = True) -> tuple[Cells, tuple[Cells, ...]]:
    """Compute the annual cells the v1.7.0 engine read: the opening row, then one row a year.

    Each row maps ``(sheet, column)`` to the cell's value. With the simple healthcare budget
    a retired year's ``Healthcare!P`` is the budget and care cost before any Medicare
    surcharge, and ``Healthcare!L`` is absent: the surcharge is a result, not a fact.
    """
    saved, yearly = _rounding(as_saved), _year_rounding(inputs, inflation, as_saved)
    first, *rows = _calendar(inputs, inflation, end_age)
    return _saved(_opening_cells(inputs, first), saved), tuple(_saved(_year_cells(inputs, row), yearly) for row in rows)


def saved_budget_by_tier(inputs: PlanInputs, year: YearFacts) -> tuple[tuple[float, float], ...] | None:
    """Return a simple-budget year's healthcare cost as v1.7.0 read it, for each surcharge tier.

    Each tier gives the cost and the saved surcharge it was read with.

    The saved budget cell included the year's Medicare surcharge and the engine subtracted
    the saved surcharge again, so the last bits of what it used depend on the tier. ``None``
    means the year has no such dependence: it has no surcharge, or its facts are not saved
    ones on the entered inflation rate. This function goes when ``saved_precision`` goes.
    """
    if _number(inputs, 101) != 0 or year.working or not year.legacy_irmaa_count:
        return None
    index = power(1 + _number(inputs, 14), year.year - BASE_YEAR)
    budget = _budget(inputs, year.household, year.age, year.spouse_age, year.medical_index)
    care = _care(inputs, year.age, year.medical_index)
    if _saved_cell(index) != year.tax_index or _saved_cell(budget + 0 + care) != year.medical:
        return None
    costs = []
    for row in SURCHARGE_ROWS:
        surcharge = (_law(inputs, f'C{row}') + _law(inputs, f'D{row}')) * 12 * index * year.legacy_irmaa_count
        costs.append((_saved_cell(budget + surcharge + care) - _saved_cell(surcharge),
                      _saved_cell(surcharge)))
    return tuple(costs)


def _opening_facts(inputs: PlanInputs, cells: Cells) -> OpeningFacts:
    """Build the opening position from the opening row, as the v1.7.0 engine did."""
    def cell(sheet: str, column: str) -> float:
        """Return a numeric opening cell."""
        return _real(cells[sheet, column], f'{sheet}!{column}')

    def pair(first: str, second: str) -> tuple[float, float]:
        """Return two ``Roth_Access`` cells."""
        return cell('Roth_Access', first), cell('Roth_Access', second)

    lookback = ((_number(inputs, 122), _number(inputs, 123)) if _number(inputs, 101) == 1
                else (cell('Projection', 'AK') + cell('Projection', 'AG'),) * 2)
    return OpeningFacts(
        int(cell('Projection', 'B')), cell('Projection', 'BC'), cell('Projection', 'BD'),
        cell('Projection', 'BE'), cell('Projection', 'BG'), (*pair('AI', 'AJ'), *pair('AK', 'AL')),
        pair('AC', 'AD'), pair('AE', 'AF'), pair('AG', 'AH'),
        (int(cell('Roth_Access', 'N')), int(cell('Roth_Access', 'O'))),
        cell('Projection', 'BW'), cell('Projection', 'BY'), lookback, 0.0)


def _year_facts(inputs: PlanInputs, cells: Cells, rates: Mapping[int, float], tax: Mapping[str, Cell],
                medical_index: float, dating_rate: float) -> YearFacts:
    """Build one year's facts from its cells, with the arithmetic of the v1.7.0 engine's period."""
    def p(column: str) -> float:
        """Return a numeric ``Projection`` cell."""
        return _real(cells['Projection', column], f'Projection!{column}')

    def h(column: str) -> float:
        """Return a numeric ``Healthcare`` cell."""
        return _real(cells['Healthcare', column], f'Healthcare!{column}')

    def entered(row: int) -> float:
        """Return an entered number by row."""
        return _number(inputs, row)

    i = inputs.values
    step, year, age, spouse_age = int(p('A')), int(p('B')), int(p('C')), int(p('D'))
    owner = int(entered(97)) - 1
    owner_age = (age, spouse_age)[owner]
    working, filing_status = cells['Projection', 'E'] == 'Working', str(cells['Projection', 'F'])
    single_filer = filing_status == 'Single'
    primary_only = i.get(PROFILE_ROW) == 'Single'
    survivor = not primary_only and step > 0 and age > entered(54)
    has_spouse = not (primary_only or survivor)
    retired = int(not working)
    baseline = (rates[17 + retired], rates[19 + retired], rates[21 + retired], rates[134 + retired])
    fixed = entered(38) * (1 if year < entered(39) else entered(40) / 12 if year == entered(39) else 0)
    fixed *= entered(56) if survivor else 1
    wages, deferral, hsa_contribution, match = (p(c) for c in ('I', 'J', 'K', 'L'))
    ss, other, exempt = (p(c) for c in ('N', 'O', 'AG'))
    cash_income = wages - deferral - hsa_contribution + ss + other * entered(86) + exempt * entered(89)
    qualified: float
    if entered(101) == 1:
        medicare_count = int(h('W') + h('X'))
        # A workbook without the dated return history saved the status its own formula gave.
        return_status = (projected_return_status(i, step) if HISTORY[0].status in i
                         else older_return_status(i, step, covered=medicare_count > 0))
        irmaa_single = return_status == 'Single'
        medical = sum(h(c) for c in 'FGHIJK')
        owner_alive = entered(121) == 1 or has_spouse
        surcharge_qualifies = not working and owner_alive and (age if entered(121) == 1 else spouse_age) >= 65
        qualified = 0
        if not working and owner_alive:
            qualified = h('H') + h('I') + h('K') * entered(124)
            qualified += h('F') if cells['Healthcare', 'D'] == 'COBRA' else 0
            qualified += h('G') if cells['Healthcare', 'E'] == 'COBRA' else 0
            if surcharge_qualifies:
                qualified += (h('W') * entered(108) + h('X') * entered(109)) * medical_index
        legacy_irmaa_count = 0
    else:
        medicare_count = 0
        irmaa_single = single_filer
        legacy_irmaa_count = (1 + int(has_spouse and spouse_age >= 65)) if age >= 65 else 0
        if 130 in i:
            legacy_irmaa_count = int(not working) * (int(age >= 65) + int(has_spouse and spouse_age >= 65))
        medical = p('AY') if working else h('P')
        qualified, surcharge_qualifies = (medical, True) if not working else (0, False)
    divisors = (27.4, *(tax[f'B{row}'] for row in range(99, 132)), *(tax[f'H{row}'] for row in range(99, 114)))
    divisor = _real(divisors[min(owner_age, 120) - 72], 'The distribution period') if owner_age >= max(72, entered(67)) else 0
    sepp_owner_age = int(entered(8 + owner)) + max(1, int(entered(10)) - int(entered(8)))
    sepp = entered(68) == 1 and not working and sepp_owner_age < 60 and owner_age < max(60, sepp_owner_age + 5)
    limits = annual_limits(tax, year, p('H'), dating_rate, single_filer)
    roth_phaseout: tuple[float, float] | None = None
    if limits is None:
        limit, catchup = (_law(inputs, c) * p('G') for c in ('B61', 'B62'))
    else:
        limit, catchup, low, high = limits
        roth_phaseout = (low, high)
    core = p('AW')
    flexible = max(0, core - fixed)
    return YearFacts(
        year=year, step=step, household=str(cells['Projection', 'CH']), age=age, spouse_age=spouse_age,
        owner_age=owner_age, working=working, filing_status=filing_status, survivor=survivor, has_spouse=has_spouse,
        cpi=p('G'), tax_index=p('H'), medical_index=medical_index, baseline=baseline, wages=wages,
        primary_wages=p('BT'), spouse_wages=p('BU'), deferral=deferral, hsa_contribution=hsa_contribution,
        match=match, social_security=ss, other_income=other, exempt=exempt, cash_income=cash_income,
        core_spending=core, fixed_spending=core - flexible, flexible_base=flexible, one_off=p('AX'),
        medical=medical, qualified_medical=qualified, long_term_care=h('K'), medicare_count=medicare_count,
        surcharge_qualifies=surcharge_qualifies, legacy_irmaa_count=legacy_irmaa_count, irmaa_single=irmaa_single,
        aca=(h('M'), h('N'), h('O')), roth_target=entered(35) * p('G') if working else 0,
        savings_capacity=(limit + (catchup if age >= 50 else 0),
                          limit + (catchup if spouse_age >= 50 else 0) if has_spouse else 0),
        roth_phaseout=roth_phaseout, savings_share=entered(91) if has_spouse else 1, rmd_divisor=divisor,
        sepp_window=sepp, dating_rate=dating_rate)


def plan_facts(inputs: PlanInputs, inflation: Sequence[float] | None = None, *,
               end_age: int | None = None, as_saved: bool = True) -> PlanFacts:
    """Compute every year's facts; pure, so equal arguments give equal results.

    ``inflation`` is one rate a plan year; ``None`` means the entered rate in every year, and
    a path of the entered rate gives the same facts bit for bit. ``end_age`` replaces the
    entered last age (the longevity stresses), and the shared years do not change with it.

    ``as_saved`` passes each fact v1.7.0 read from a saved cell through ``saved_precision``,
    which is what keeps the first v1.8.0 engine change from moving a figure. v1.7.0 had saved
    cells only for the entered inflation rate, so a year's facts on any other path are never
    rounded. ``False`` gives the unrounded values everywhere. The parameter goes when
    ``saved_precision`` is removed.
    """
    saved, yearly = _rounding(as_saved), _year_rounding(inputs, inflation, as_saved)
    first, *rows = _calendar(inputs, inflation, end_age)
    rates = input_rows(inputs, as_saved=as_saved)
    tax = law_cells(inputs, as_saved=as_saved)
    base = assumptions(inputs, as_saved=as_saved)
    return PlanFacts(
        Assumptions(base.returns_working, base.returns_retired, base.yields_working, base.yields_retired, len(rows)),
        _opening_facts(inputs, _saved(_opening_cells(inputs, first), saved)),
        tuple(_year_facts(inputs, _saved(_year_cells(inputs, row), yearly), rates, tax, row.medical_index,
                           row.dating_rate)
              for row in rows))
