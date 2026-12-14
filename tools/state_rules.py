"""Generic state income tax rules that read every rate and threshold from the shared table.

Each builder returns a formula (without '=') for one candidate. ``p`` resolves a candidate
key to a parenthesised reference, ``single`` is the candidate's Single-filing test and
``col`` returns the table cell of a parameter: column H for the selected state, or one
state's column (``column('E')`` is Kansas). The formulas hold no state amount: only 0, 1,
2, 100, year numbers and references.

The amounts that depend only on the year (year, tax index, filing, ages and the federal
deduction) are written once per year by ``year_amounts``, one cell each down one column,
and ``y`` (a ``YearAmounts``) gives the step builders their cells. Each amount is the
expression the step held before, so every figure keeps every bit.

The same formulas price every state:

- Federal AGI less taxable Social Security (from each owner at the minimum age) gives the
  state AGI, unless the state subtracts it from taxable income instead (Missouri).
- Taxable income subtracts the standard deduction (or the federal one), the age additions,
  the personal exemption, the private pension subtraction and the federal tax subtraction,
  whose tier, rate and cap come from the table.
- Tax is the bracket schedule in delta form, the surtax, and the exemption credit with its
  stepwise phase-out and its cliff. A Joint return either multiplies the floors or, where
  the table says so, prices each owner's share of taxable income on the Single floors.
- Each parameter group follows the tax index from its own year, CPI multiplier, rounding
  and floor, or uses its 2025 baseline amounts when published amounts are off.

Left per state, because they are not rates or thresholds: California AGI
(``california_agi``) and Missouri AGI and owner share (``missouri_state_quote``). A Joint
return's owner share is passed in as one reference, since the tax reads it many times.
Two structural rules hold for every column: the first bracket floor is 0, and chart base
tax rounding (Missouri) prices each owner on unrounded Single floors.
"""

from __future__ import annotations

from collections.abc import Callable

import state_tax_table as table


Resolve = Callable[[str], str]
INFLATION = 'Inputs!$B$14'
INDEX_YEAR = 2026  # The tax index H is 1 in this year.
_INDEXING = {'from': 'index from year (0 = not indexed)', 'multiplier': 'CPI multiplier onto that year',
             'mode': 'round mode', 'multiple': 'round to a multiple of', 'floor': 'never below the stored amount'}


class Column:
    """Where the rules read each parameter: one fixed table column, or the column a state index picks.

    A fixed column (H is the selected state) gives plain references. A build that selects
    its state from another cell passes that index instead, and every parameter becomes
    INDEX over the state columns B to G.
    """

    def __init__(self, letter: str = table.SELECTED, index: str | None = None) -> None:
        """Read from ``letter``, or from the state column at ``index`` when one is given."""
        self.letter, self.index, self.numbers = letter, index, table.row_numbers()

    def _rows(self, first: str, last: str) -> str:
        """Return the cells of rows ``first`` to ``last`` that the rules read."""
        top, bottom = self.numbers[first], self.numbers[last]
        if self.index is None:
            return f'{table.SHEET}!${self.letter}${top}:${self.letter}${bottom}'
        states = table.STATE_COLUMNS
        return f'INDEX({table.SHEET}!${states["CA"]}${top}:${states["MO"]}${bottom},0,{self.index})'

    def __call__(self, name: str) -> str:
        """Return the reference of the named parameter."""
        if self.index is None:
            return f'{table.SHEET}!${self.letter}${self.numbers[name]}'
        return self._rows(name, name)

    def span(self, first: str, last: str) -> str:
        """Return the range of parameters ``first`` to ``last``."""
        return self._rows(first, last)


class YearAmounts:
    """Where the year's amounts are: one cell each, down one column from ``first``.

    Numbered amounts sit in consecutive cells, so ``span`` gives the vertical range the
    array formulas read, the same shape as the table rows they read before.
    """

    def __init__(self, column: str, first: int) -> None:
        """Place the first amount at row ``first`` of ``column``."""
        self.column, self.first = column, first

    def row(self, name: str) -> int:
        """Return the row of the named amount."""
        return self.first + AMOUNTS.index(name)

    def __call__(self, name: str) -> str:
        """Return the absolute reference of the named amount."""
        return f'${self.column}${self.row(name)}'

    def span(self, first: str, last: str) -> str:
        """Return the range of amounts ``first`` to ``last``."""
        return f'{self(first)}:{self(last)}'


def column(letter: str = table.SELECTED) -> Column:
    """Return the parameters of one table column: H, the selected state, by default."""
    return Column(letter)


def selected_by(index: str) -> Column:
    """Return the parameters of the state at ``index`` (1 to 6 in dispatch order)."""
    return Column(index=index)


def _span(col: Column, name: str, first: int, last: int) -> str:
    """Return the range of numbered parameters ``name first`` to ``name last``."""
    return col.span(f'{name} {first}', f'{name} {last}')


def _pick(single: str, col: Column, name: str) -> str:
    """Choose the Single or Joint value of a parameter."""
    return f'IF({single},{col(f"{name}, Single")},{col(f"{name}, Joint")})'


def _filers(single: str) -> str:
    """Return the number of filers on the return."""
    return f'IF({single},1,2)'


def _aged(p: Resolve, single: str, age: str) -> str:
    """Count the filers at or over ``age``."""
    primary = f'--({p("C")}>={age})'
    return f'IF({single},{primary},{primary}+--({p("D")}>={age}))'


def _setting(col: Column, group: str, key: str) -> str:
    """Return one indexing setting of a parameter group."""
    return col(f'Indexing, {group}: {_INDEXING[key]}')


def _published(p: Resolve, col: Column, group: str) -> str:
    """Test whether the group prices from published amounts this year."""
    return f'AND({col("Published amounts in use (0 = 2025 baseline)")}=1,{p("B")}>={_setting(col, group, "from")})'


def _factor(p: Resolve, col: Column, group: str) -> str:
    """Return the group's multiplier onto published amounts: 1 when the group is not indexed."""
    start = _setting(col, group, 'from')
    growth = f'{_setting(col, group, "multiplier")}*{p("H")}/(1+{INFLATION})^({start}-{INDEX_YEAR})'
    return f'IF({start}=0,1,MAX({_setting(col, group, "floor")},{growth}))'


def _rounded(amount: str, col: Column, group: str) -> str:
    """Round a nonnegative amount to the group's multiple: down (2), nearest (1) or not at all (0).

    One ROUNDDOWN covers the three modes, so the amount appears once even inside SUMPRODUCT:
    a half multiple is added first to round to the nearest, and mode 0 keeps a hundred digits.
    """
    mode = _setting(col, group, 'mode')
    multiple = f'MAX(1,{_setting(col, group, "multiple")})'
    return f'{multiple}*ROUNDDOWN({amount}/{multiple}+({mode}=1)/2,({mode}=0)*100)'


def indexed(p: Resolve, col: Column, group: str, published: str, baseline: str = '0') -> str:
    """Return a scalar amount for the year: published times the group factor, or the baseline times H."""
    amount = f'IF({_published(p, col, group)},{published}*{_factor(p, col, group)},{baseline}*{p("H")})'
    return _rounded(amount, col, group)


PRICED = 'Priced and levies an income tax (#N/A before the first priced year)'
FACTOR = 'Bracket index factor'
PUBLISHED_FACTOR = 'Factor on published bracket floors'
BASELINE_FACTOR = 'Factor on 2025 baseline bracket floors'
FLOOR = 'Indexed bracket floor'
JOINT = 'Joint bracket multiplier'
STANDARD = 'Standard deduction'
AGE_ADDITIONS = 'Age additions'
DEDUCTION = 'Standard or federal deduction with age additions'
EXEMPTION = 'Personal exemption'
SOCIAL_AGI = 'Share of taxable Social Security subtracted from AGI'
SOCIAL_TAXABLE = 'Share of taxable Social Security subtracted from taxable income'
PENSION_LIMIT = 'Private pension phase-out AGI'
TIER_FLOOR = 'Federal tax subtraction tier floor for the filers'
CAP = 'Indexed federal tax subtraction cap'
COUNT = 'Exemption credit count'
UNIT = 'Exemption credit per exemption'
START = 'Credit phase-out start'
CLIFF = 'Credit ends above federal AGI'
AMOUNTS: tuple[str, ...] = (
    PRICED, FACTOR, PUBLISHED_FACTOR, BASELINE_FACTOR, *(f'{FLOOR} {n}' for n in range(2, table.BRACKETS + 1)),
    JOINT, STANDARD, AGE_ADDITIONS, DEDUCTION, EXEMPTION, SOCIAL_AGI, SOCIAL_TAXABLE, PENSION_LIMIT,
    *(f'{TIER_FLOOR} {n}' for n in range(2, table.TIERS + 1)), *(f'{CAP} {n}' for n in range(1, table.TIERS + 1)),
    COUNT, UNIT, START, CLIFF,
)


def _social_share(p: Resolve, single: str, col: Column, taxable: bool) -> str:
    """Return the share of taxable Social Security a step subtracts: each owner's half on a Joint return.

    The step multiplies it by taxable Social Security (AI); each factor is 0, 1/2 or 1, so
    the product keeps every bit of the subtraction written in one formula.
    """
    age = col('Social Security subtraction minimum age')
    primary = f'--({p("C")}>={age})'
    return (f'{_subtracted_from(col, taxable)}*{col("Subtract taxable Social Security")}'
            f'*IF({single},{primary},({primary}+--({p("D")}>={age}))/2)')


def _subtracted_from(col: Column, taxable: bool) -> str:
    """Return 1 where the Social Security subtraction belongs to this step, else 0."""
    switch = col('Subtract Social Security from taxable income (0 = from state AGI)')
    return switch if taxable else f'(1-{switch})'


def year_amounts(p: Resolve, single: str, col: Column, y: YearAmounts) -> dict[str, str]:
    """Return the formula of every amount that depends only on the year, in ``AMOUNTS`` order.

    They read the year (B), tax index (H), filing (F), ages (C, D) and the federal
    deduction (AL), and earlier amounts through ``y``. Each is the expression a step held
    before the split, so the steps that read them keep every bit.
    """
    filers, aged = _filers(single), _aged(p, single, col('Age at which a filer counts as aged'))
    brackets = _published(p, col, 'brackets')
    amounts = {
        PRICED: f'IF({p("B")}<{col("First priced year (0 = every year)")},NA(),{col("Levies an income tax")})',
        FACTOR: _factor(p, col, 'brackets'),
        PUBLISHED_FACTOR: f'IF({brackets},{y(FACTOR)},0)',
        BASELINE_FACTOR: f'IF({brackets},0,{p("H")})',
        **{f'{FLOOR} {n}': _rounded(f'({col(f"Bracket floor {n}")}*{y(PUBLISHED_FACTOR)}'
                                    f'+{col(f"2025 baseline bracket floor {n}")}*{y(BASELINE_FACTOR)})', col, 'brackets')
           for n in range(2, table.BRACKETS + 1)},
        JOINT: f'IF({single},1,MAX(1,{col("Joint bracket multiplier")}))',  # FL and TX leave it empty
        STANDARD: indexed(p, col, 'standard deduction', _pick(single, col, 'Standard deduction'),
                          _pick(single, col, '2025 baseline standard deduction')),
        AGE_ADDITIONS: f'{_pick(single, col, "Age addition per aged filer")}*{aged}',
        DEDUCTION: f'IF({col("Use the federal standard deduction")}=1,{p("AL")},{y(STANDARD)}+{y(AGE_ADDITIONS)})',
        EXEMPTION: _pick(single, col, 'Personal exemption'),
        SOCIAL_AGI: _social_share(p, single, col, False),
        SOCIAL_TAXABLE: _social_share(p, single, col, True),
        PENSION_LIMIT: _pick(single, col, 'Private pension phase-out AGI'),
        **{f'{TIER_FLOOR} {n}': (f'{col(f"Federal tax subtraction tier floor {n}")}'
                                 f'*IF({col("Tier floors multiply by the number of filers")}=1,{filers},1)')
           for n in range(2, table.TIERS + 1)},
        **{f'{CAP} {n}': (f'{indexed(p, col, "federal tax subtraction caps", col(f"Federal tax subtraction cap, Single {n}"))}'
                          f'*IF({single},1,{col("Federal tax subtraction cap joint multiplier")})')
           for n in range(1, table.TIERS + 1)},
        COUNT: (f'{filers}*{col("Exemption credit counts each filer")}+'
                f'{aged}*{col("Exemption credit counts each aged filer")}'),
        UNIT: indexed(p, col, 'exemption credit', col('Exemption credit per exemption'),
                      col('2025 baseline exemption credit per exemption')),
        START: indexed(p, col, 'credit phase-out', _pick(single, col, 'Credit phase-out start'),
                       _pick(single, col, '2025 baseline credit phase-out start')),
        CLIFF: f'{col("Credit ends above federal AGI per filer")}*{filers}',
    }
    if tuple(amounts) != AMOUNTS:
        raise ValueError('The year amounts must be written in AMOUNTS order.')
    return amounts


def state_agi(p: Resolve, y: YearAmounts) -> str:
    """Return state AGI where it is federal AGI less the Social Security subtraction (KS, OR; 0 in FL, TX)."""
    return f'{y(PRICED)}*({p("AK")}-{p("AI")}*{y(SOCIAL_AGI)})'


def california_agi(p: Resolve) -> str:
    """Return California AGI: ordinary income without Social Security, HSA add-back, capital and dividends."""
    return f'SUM({p("AD")},{p("K")},{p("CaCapitalIncome")},{p("AF")})'


def private_pension(p: Resolve, col: Column, y: YearAmounts) -> str:
    """Return the private pension subtraction: draws up to the cap, less the AGI over the limit."""
    return (f'MAX(0,MIN({col("Private pension subtraction cap per owner")},{p("W")})'
            f'-MAX(0,{p("CaAgi")}-{p("AI")}-{y(PENSION_LIMIT)}))')


def federal_tax_subtraction(p: Resolve, col: Column, y: YearAmounts) -> str:
    """Return the federal tax subtraction: the tier's rate of federal tax, up to the tier's indexed cap."""
    agi = f'IF({col("Tier uses federal AGI (0 = state AGI)")}=1,{p("AK")},{p("CaAgi")})'
    floors = y.span(f'{TIER_FLOOR} 2', f'{TIER_FLOOR} {table.TIERS}')
    above = f'SUMPRODUCT(--({agi}>{floors}))'
    equal = f'{col("AGI equal to a tier floor falls in the higher tier")}*SUMPRODUCT(--({agi}={floors}))'
    tier = f'(1+{above}+{equal})'
    rate = f'INDEX({_span(col, "Federal tax subtraction rate", 1, table.TIERS)},{tier})'
    cap = f'INDEX({y.span(f"{CAP} 1", f"{CAP} {table.TIERS}")},{tier})'
    federal_tax = f'MAX(0,{p("AN")}+{p("AO")}+{p("AQ")}-{p("PremiumCredit")})'
    return f'MIN({cap},{federal_tax}*{rate})'


def state_deduction(p: Resolve, col: Column, y: YearAmounts) -> str:
    """Return the return's deduction step: Social Security from taxable income, the pension and the deduction.

    It is 0 where the state levies no income tax (FL, TX) and #N/A before its first priced year.
    """
    subtractions = (f'{p("AI")}*{y(SOCIAL_TAXABLE)}+{private_pension(p, col, y)}'
                    f'+{y(DEDUCTION)}+{y(EXEMPTION)}')
    return f'{y(PRICED)}*({subtractions})'


def federal_tax_step(p: Resolve, col: Column, y: YearAmounts) -> str:
    """Return the return's federal tax subtraction step: 0 where the state levies no income tax."""
    return f'{y(PRICED)}*{federal_tax_subtraction(p, col, y)}'


def taxable_income(p: Resolve, y: YearAmounts) -> str:
    """Return state taxable income: state AGI (CaAgi) less the deduction and federal tax subtraction steps.

    The steps are added before they are subtracted, as one sum of subtractions was before
    the split, so taxable income keeps every bit.
    """
    subtractions = f'{p("StateDeduction")}+{p("FederalTaxSubtraction")}'
    return f'{y(PRICED)}*MAX(0,{p("CaAgi")}-({subtractions}))'


def _chart_rounding(owner: str, col: Column, y: YearAmounts) -> str:
    """Return one owner's chart base tax rounding: the base tax below their band, rounded to the dollar."""
    floors = _span(col, 'Bracket floor', 2, table.BRACKETS)
    widths = f'{floors}-{_span(col, "Bracket floor", 1, table.BRACKETS - 1)}'
    base = f'SUMPRODUCT(--({floors}<{owner}/{y(FACTOR)}),{widths},{_span(col, "Bracket rate", 1, table.BRACKETS - 1)})'
    return f'(1/2-MOD({base}+1/2,1))'  # ROUND(base,0)-base, with the base written once


def bracket_tax(p: Resolve, col: Column, y: YearAmounts, share: str) -> str:
    """Return tax on the brackets for taxable income (AS), both owners at once.

    ``share`` is the primary owner's whole-percent share of taxable income, read only when
    the table splits a Joint return by owner. Each owner's part u is compared with the
    floors r capped at c, using sum(dR * (u - MIN(r, c))+) = sum(dR * (MIN(u, c) - r)+)
    + (u - c)+ * sum(dR). MIN(u, c) is written (u > c) * c + (u <= c) * u, exact and with
    u twice, since u holds the owner share and the formula reads it many times. The
    year's floors are a vertical range, so each comparison spans floors by owners.
    """
    taxable = p('AS')
    percent = f'IF({col("Joint return splits taxable income by owner share")}=1,{share},100)'
    owners = f'({taxable}*({{0,1}}+{{1,-1}}*{percent}/100)/{y(JOINT)})'
    cap = col('Bracket floor cap before the joint multiplier')
    capped = f'(({owners}>{cap})*{cap}+({owners}<={cap})*{owners})'
    floors = y.span(f'{FLOOR} 2', f'{FLOOR} {table.BRACKETS}')
    first, last = col('Bracket rate 1'), col(f'Bracket rate {table.BRACKETS}')
    steps = f'{_span(col, "Bracket rate", 2, table.BRACKETS)}-{_span(col, "Bracket rate", 1, table.BRACKETS - 1)}'
    above = (f'SUMPRODUCT(({capped}>{floors})*({capped}-{floors})*({steps}))'
             f'+SUMPRODUCT(({owners}>{cap})*({owners}-{cap}))*({last}-{first})')
    owner_parts = (f'{taxable}*({percent}/100)', f'{taxable}*(1-{percent}/100)')
    rounding = '+'.join(_chart_rounding(part, col, y) for part in owner_parts)
    return (f'{first}*{taxable}+{y(JOINT)}*({above})'
            f'+{col("Chart base tax rounded to the nearest dollar")}*{y(FACTOR)}*({rounding})')


def exemption_credit(p: Resolve, col: Column, y: YearAmounts) -> str:
    """Return the exemption credit: per filer and aged filer, less steps over the phase-out, none past the cliff."""
    step = col('Credit phase-out step of AGI')
    steps = f'IF({step}>0,ROUNDUP(MAX(0,ROUND({p("AK")},0)-{y(START)})/{step},0),0)'
    credit = f'{y(COUNT)}*MAX(0,{y(UNIT)}-{col("Credit reduction per exemption and step")}*{steps})'
    return f'IF({p("AK")}<={y(CLIFF)},{credit},0)'


def tax_before_credit(p: Resolve, col: Column, y: YearAmounts, share: str) -> str:
    """Return the return's tax before the credit: brackets plus surtax on taxable income (AS)."""
    surtax = f'MAX(0,{p("AS")}-{col("Surtax threshold")})*{col("Surtax rate")}'
    return f'{y(PRICED)}*({bracket_tax(p, col, y, share)}+{surtax})'


def income_tax(p: Resolve, col: Column, y: YearAmounts, credit: str | None = None) -> str:
    """Return state income tax: the tax before credit step less the exemption credit, never below 0.

    ``credit`` is a reference to the exemption credit where a cell already holds it.
    """
    credit = credit or exemption_credit(p, col, y)
    return f'{y(PRICED)}*MAX(0,{p("TaxBeforeCredit")}-{credit})'


DROP_MARGIN = 0.0001  # How far inside a step the search aims, in AGI dollars: well above the search's rounding.


def drop_axis_is_state_agi(col: Column) -> str:
    """Return whether the state's tax drops along state AGI (Missouri's tiers) rather than federal AGI.

    A state whose federal tax subtraction tiers read state AGI has no exemption credit, so
    one income axis carries every drop the search aims at.
    """
    return (f'AND({col("Tier uses federal AGI (0 = state AGI)")}<>1,'
            f'{col("Federal tax subtraction rate 1")}>0)')


def drop_target(agi: str, state_axis: str, col: Column, y: YearAmounts) -> str:
    """Return the AGI just below the last place under ``agi`` where the state tax jumps up, or 0.

    The state tax rises in a step, not a slope, where AGI crosses an exemption credit
    phase-out step (CA), the credit cliff (OR) or a federal tax subtraction tier floor
    (OR, MO). ``agi`` is the AGI on the state's axis (``state_axis`` is 1 for state AGI) at
    full capacity. The answer is ``DROP_MARGIN`` inside the lower side of the last such step
    below it: for a phase-out step, below the half dollar where rounded AGI reaches the step. Above that step the tax is higher by the drop, so the draw just
    below it can fund a year that full capacity cannot.
    """
    step, reduction = col('Credit phase-out step of AGI'), col('Credit reduction per exemption and step')
    start, unit = y(START), y(UNIT)
    rounded = f'ROUND({agi},0)'
    steps = f'MIN(ROUNDUP(({rounded}-{start})/{step},0),ROUNDUP({unit}/{reduction},0))'
    phase_out = (f'IF(AND({step}>0,{reduction}>0,{unit}>0,{rounded}>{start}),'
                 f'{start}+({steps}-1)*{step}+{0.5 - DROP_MARGIN},0)')
    cliff = f'IF(AND({unit}>0,{agi}>{y(CLIFF)}),{y(CLIFF)}-{DROP_MARGIN},0)'
    tiers = ','.join(f'IF(AND({y(floor)}>0,{agi}>{y(floor)}-{DROP_MARGIN}),{y(floor)}-{DROP_MARGIN},0)'
                     for floor in (f'{TIER_FLOOR} {n}' for n in range(2, table.TIERS + 1)))
    return f'IF({state_axis},MAX({tiers}),MAX({phase_out},{cliff},{tiers}))'
