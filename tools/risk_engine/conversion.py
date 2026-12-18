"""The Roth conversion comparison of one retirement year, priced by the funding walk (unit P-6).

It is the Python side of ``Income_Targeting`` and ``Conversion Detail`` (v1.7:
``tools/targeting.py``; unit K-8 ports it to VBA): a custom request and a grid of up to 51
requests, each priced alone from the funding question the active plan asked in the selected
year. Only the requested conversion and its allowance change: the comparison may exceed the
plan's conversion age limit, while account and cash limits still apply. Each request is one
pass of the walk with the conversion policy (``exact=True``): it is never retried without a
conversion, and a reduced conversion never counts as meeting the request. Nothing is posted.

States of a row: ``Funded``; ``Request not fully funded`` (the pass pays but converts more than
half a cent less than asked); ``Cash shortfall`` (the pass pays nothing); ``Check funding
calculation`` (the walk sent the pass to review; the row keeps the review's words, no values).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from hashlib import sha256
from math import isfinite
from typing import Any

from .funding import FundingInputs, FundingResult, solve_funding_counted
from .funding_direct import Counters, WalkNeedsReview
from .money_cap import check_money
from .tax import TaxInputs, YearTax

GRID_STEPS = 50  # v1.7 Conversion Detail rows 5 to 55: the $0 row and 50 steps
DISPLAY_LIMIT = 250000.0  # Income_Targeting!B36, the default display limit
MET = 0.005  # v1.7 ``_status``: a conversion within half a cent of the request meets it
SURCHARGE_NOTE = ('Medicare income-related surcharges two years later are outside this one-year comparison.')
ROW_OF_RESULT = {
    'taxable_draw': 'taxable_draw', 'traditional_draw': 'traditional_draw', 'roth_draw': 'roth_draw',
    'conversion': 'modeled', 'premium_credit': 'premium_credit',
}


class ConversionYearRefused(ValueError):
    """The selected year cannot be compared: an age outside the retirement window, or an owned-brokerage plan."""


class ConversionRequestRefused(ValueError):
    """A request or display limit that is not a nonnegative finite amount ("Enter a nonnegative amount").

    A finite amount above the money cap is refused as ``money_cap.InputAboveCap`` instead: the
    request (``Income_Targeting!B21``) and the display limit (``B36``) are typed money inputs.
    """


@dataclass(frozen=True, slots=True)
class Opening:
    """The funding question the active plan asked in the selected year, and its answer.

    ``year_tax``, ``income`` and ``cash`` are the very objects the active plan's run passed to
    the solver; ``active`` is what it posted. ``gross_healthcare`` is that year's healthcare
    before the premium credit (``healthcare.gross_healthcare_cost``) and ``sepp`` its 72(t) payment
    (``projection.sepp_72t_payment``).
    """

    year: int
    age: int
    year_tax: YearTax
    income: TaxInputs
    cash: FundingInputs
    working: bool
    sepp: float
    gross_healthcare: float
    active: FundingResult

    @property
    def digest(self) -> str:
        """Return the SHA-256 of the question's text form; floats print exactly, so equal digests mean equal questions."""
        return question_digest(self.year_tax, self.income, self.cash)


@dataclass(frozen=True, slots=True)
class Row:
    """One request priced alone: the v1.7 ``Conversion Detail`` columns A to V and what the pass cost.

    ``None`` is a blank cell: no values in a review row; net healthcare and its sum only when
    Funded; the cost change and the rate per dollar only beside a Funded row they compare with.
    """

    requested: float
    status: str
    modeled: float | None = None
    agi: float | None = None
    aca_magi: float | None = None
    poverty_ratio: float | None = None
    taxable_ss: float | None = None
    taxable_draw: float | None = None
    traditional_draw: float | None = None
    roth_draw: float | None = None
    premium_credit: float | None = None
    net_healthcare: float | None = None
    federal_regular: float | None = None
    amt: float | None = None
    niit: float | None = None
    state_tax: float | None = None
    current_tax: float | None = None
    shortfall: float | None = None
    tax_and_net_healthcare: float | None = None
    cost_change: float | None = None
    incremental_rate: float | None = None
    traditional_left: float | None = None
    review: str | None = None
    opening_digest: str = ''
    passes: int = 0
    local_quotes: int = field(default=0, compare=False)
    plain_quotes: int = field(default=0, compare=False)
    bisection_steps: int = field(default=0, compare=False)


@dataclass(frozen=True, slots=True)
class Comparison:
    """A year's comparison: the opening, the custom row, the grid rows, the summary against the active plan and notes.

    ``summary`` holds ``Income_Targeting`` rows 24 to 29: (label, active plan, requested,
    change), the change only when both are Funded. ``opening_digest_after`` is the opening's
    digest once every candidate has run.
    """

    opening: Opening
    custom: Row
    rows: tuple[Row, ...]
    summary: tuple[tuple[str, float, float | None, float | None], ...]
    notes: tuple[str, ...]
    opening_digest_after: str


def question_digest(year_tax: YearTax, income: TaxInputs, cash: FundingInputs) -> str:
    """Return the SHA-256 of a funding question's text form."""
    return sha256(repr((year_tax, income, cash)).encode()).hexdigest()


def excel_round(value: float, *, down: bool = False) -> float:
    """Round to the cent as the sheet's ROUND (half away from zero) or ROUNDDOWN does: on 15 significant digits.

    The value is first written to 15 significant digits, then rounded to the cent, as LibreOffice
    Calc does (measured: ROUND(45*142500.05/50, 2) is 128250.05 although the double is
    128250.04499999998, and ROUNDDOWN(176074.99999999997, 2) is 176075). Python's ``round`` gives
    2.67 for ROUND(2.675, 2); the sheet and this give 2.68. A named convention K-8 ports; Excel's
    own answer is measured separately.
    """
    exact = Decimal(f'{value:.15g}').quantize(Decimal('0.01'), rounding=ROUND_DOWN if down else ROUND_HALF_UP)
    return float(exact)


def _amount(value: float, what: str, cell: str) -> float:
    """Refuse a request or limit that is not a nonnegative finite amount, in the sheet's own words, or one above the cap.

    A truth value is not an amount. A finite amount above ``MONEY_CAP`` is ``InputAboveCap``,
    naming the cell (owner ruling of 2026-12-16, round 3, item 2).
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value) or value < 0:
        raise ConversionRequestRefused(f'Enter a nonnegative amount for the {what}: {value!r}.')
    check_money(f'Income_Targeting!{cell} ({what})', value)
    return float(value)


def upper_bound(opening: Opening) -> float:
    """Return ``Income_Targeting!B34``: 0 under SEPP, else max(0, min(T - M, H if order 2 else T))."""
    cash = opening.cash
    if opening.sepp > 0:
        return 0.0
    traditional = cash.opening_traditional
    return max(0.0, min(traditional - cash.mandatory, cash.headroom if cash.order == 2 else traditional))


def grid_requests(bound: float, *, display_limit: float = DISPLAY_LIMIT) -> tuple[float, ...]:
    """Return the v1.7 grid: 0, then ``ROUND(k * L / 50, 2)`` for k = 1..50, L = ROUNDDOWN(MIN(bound, limit), 2).

    ``L = 0`` gives the $0 row alone and ``L < 0.50`` gives 0 and ``L``.
    """
    largest = excel_round(min(bound, _amount(display_limit, 'display limit', 'B36')), down=True)
    if largest == 0:
        return (0,)
    if largest < 0.5:
        return (0, largest)
    return (0, *(excel_round(step * largest / GRID_STEPS) for step in range(1, GRID_STEPS + 1)))


def _period(model: Any, age: int) -> Any:
    """Return the plan's period whose primary age is ``age``."""
    return next(period for period in model.periods if period.age == age)


def opening_of(model: Any, *, age: int | float = 0, returns: Any = None) -> Opening:
    """Run the active plan and return the funding question it asked in the selected year.

    ``age`` 0 selects the first retirement year, ``max(opening age + 1, retirement age)``; any
    other age must be a whole, finite number (not a truth value) from that year to the plan's
    last age. ``returns`` is the active plan's path (default: the plan's baseline returns).
    Owned-brokerage plans, the Missouri preview included, are refused by name. The opening's
    year and age are the selected period's own.
    """
    scenario = model.scenario
    if scenario.brokerage_ownership is not None or scenario.missouri_at_par is not None:
        raise ConversionYearRefused('The conversion comparison does not cover owned brokerage accounts.')
    first = max(model.opening_age + 1, model.retirement_age)
    chosen = first if age == 0 else age
    if (isinstance(chosen, bool) or not isinstance(chosen, (int, float)) or not isfinite(chosen)
            or chosen != int(chosen) or not first <= chosen <= model.ages[-1]):
        raise ConversionYearRefused(f'Choose a retirement age from {first} to {model.ages[-1]}: {age!r}.')
    period = _period(model, int(chosen))
    base, asked, income, cash, active = model.asked_in(period.sheet.year,
                                                       model.baseline_returns if returns is None else returns)
    audit = next(row.audit for row in base.years if row.year == period.sheet.year)
    # The audit row's own keys, as the run writes them: projection.sepp_72t_payment and
    # healthcare.gross_healthcare_cost.
    return Opening(period.sheet.year, period.age, asked.year_tax, income, cash, asked.working,
                   audit['Projection']['R'], audit['Healthcare']['P'], active)


def candidate_inputs(opening: Opening, request: float) -> FundingInputs:
    """Return the opening's cash facts with only the request and its allowance replaced (no age limit, no CPI)."""
    return replace(opening.cash, requested_conversion=request,
                   conversion_allowed=not opening.working and opening.sepp == 0)


def status(result: FundingResult, request: float) -> str:
    """Return the v1.7 row status of a priced request."""
    if result.status == 'Unfunded':
        return 'Cash shortfall'
    if result.status != 'Funded':
        return 'Check funding calculation'
    return 'Request not fully funded' if abs(result.conversion - request) > MET else 'Funded'


def candidate(opening: Opening, request: float) -> Row:
    """Price one request alone from the opening, with the conversion policy and no retry; post nothing."""
    request = _amount(request, 'conversion to test', 'B21')
    cash = candidate_inputs(opening, request)
    # I9a: the question asked, with the two replaced fields put back, must be the opening's.
    digest = question_digest(opening.year_tax, opening.income, replace(
        cash, requested_conversion=opening.cash.requested_conversion,
        conversion_allowed=opening.cash.conversion_allowed))
    try:
        result, _ = solve_funding_counted(opening.year_tax, opening.income, cash, exact=True)
    except WalkNeedsReview as review:
        return Row(request, 'Check funding calculation', review=str(review), opening_digest=digest)
    total = Counters()
    for counters in result.walk:
        total.add(counters)
    tax = result.tax
    row_status = status(result, request)
    funded = row_status == 'Funded'
    fpl = opening.cash.aca_fpl
    net_healthcare = opening.gross_healthcare - result.premium_credit
    current_tax = float(result.total_tax)
    return Row(
        request, row_status, result.conversion, tax.agi, tax.aca_magi, tax.aca_magi / fpl if fpl > 0 else None,
        tax.taxable_ss, result.taxable_draw, result.traditional_draw, result.roth_draw, result.premium_credit,
        net_healthcare if funded else None, tax.federal_ordinary + tax.federal_gains, tax.amt, tax.niit,
        tax.state_income_tax, current_tax, max(0.0, -float(result.margin)),
        current_tax + net_healthcare if funded else None, None, None,
        max(0.0, opening.cash.opening_traditional - result.traditional_draw - result.conversion),
        None, digest, len(result.walk), total.local_quotes, total.plain_quotes, total.bisection_steps,
    )


def candidates(opening: Opening, requests: tuple[float, ...]) -> tuple[Row, ...]:
    """Price each request alone, in the order given; each row depends only on the opening and its request."""
    return tuple(candidate(opening, request) for request in requests)


def _derived(rows: tuple[Row, ...]) -> tuple[Row, ...]:
    """Fill the cost change against the $0 row and the rate per dollar against the row before (columns T and U)."""
    first = rows[0]
    filled = []
    for position, row in enumerate(rows):
        change = rate = None
        if row.status == 'Funded' and first.status == 'Funded':
            change = row.tax_and_net_healthcare - first.tax_and_net_healthcare
        if position:
            before = rows[position - 1]
            if row.status == before.status == 'Funded' and row.modeled > before.modeled:
                rate = (row.tax_and_net_healthcare - before.tax_and_net_healthcare) / (row.modeled - before.modeled)
        filled.append(replace(row, cost_change=change, incremental_rate=rate))
    return tuple(filled)


def _summary(opening: Opening, custom: Row) -> tuple[tuple[str, float, float | None, float | None], ...]:
    """Return ``Income_Targeting`` rows 24 to 29: the active plan, the custom request and the change when both are Funded.

    The active plan's net healthcare is the run's own, gross healthcare less the credit and never
    below zero; the custom row's is gross healthcare less its credit, as the comparison sheet writes it.
    """
    active = opening.active
    credit = active.premium_credit
    lines = (
        ('Modeled Roth conversion', active.conversion, custom.modeled),
        ('Current-year tax', float(active.total_tax), custom.current_tax),
        ('ACA premium credit', credit, custom.premium_credit),
        ('Tax and net healthcare', float(active.total_tax) + max(0.0, opening.gross_healthcare - credit),
         None if custom.current_tax is None else custom.current_tax + opening.gross_healthcare - custom.premium_credit),
        ('Required cash shortfall', max(0.0, -float(active.margin)), custom.shortfall),
        ('Total portfolio withdrawals', active.taxable_draw + active.traditional_draw + active.roth_draw,
         None if custom.taxable_draw is None else custom.taxable_draw + custom.traditional_draw + custom.roth_draw),
    )
    both = active.status == 'Funded' and custom.status == 'Funded'
    return tuple((label, now, asked, asked - now if both and asked is not None else None) for label, now, asked in lines)


def _notes(rows: tuple[Row, ...]) -> tuple[str, ...]:
    """Name the surcharge as outside the comparison and every premium credit lost at a cliff between two rows."""
    notes = [SURCHARGE_NOTE]
    for before, row in zip(rows, rows[1:]):
        if before.premium_credit and row.premium_credit == 0:
            notes.append(f'The premium credit of ${before.premium_credit:,.2f} is lost between requests '
                         f'${before.requested:,.2f} and ${row.requested:,.2f} (a cliff).')
    return tuple(notes)


def compare(opening: Opening, *, custom: float = 0.0, display_limit: float = DISPLAY_LIMIT) -> Comparison:
    """Price the custom request and the grid, each alone from the opening, and compare them with the active plan."""
    custom_row = candidate(opening, custom)
    rows = _derived(candidates(opening, grid_requests(upper_bound(opening), display_limit=display_limit)))
    return Comparison(opening, custom_row, rows, _summary(opening, custom_row), _notes(rows), opening.digest)
