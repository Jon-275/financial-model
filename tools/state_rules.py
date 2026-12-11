"""Generic state income tax rules that read every rate and threshold from the shared table.

Each builder returns a formula (without '=') for one candidate. ``p`` resolves a candidate
key to a parenthesised reference, ``single`` is the candidate's Single-filing test and
``col`` returns the table cell of a parameter: column H for the selected state, or one
state's column (``column('E')`` is Kansas). The formulas hold no state amount: only 0, 1,
2, 100, year numbers and references.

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


def social_security(p: Resolve, single: str, col: Column) -> str:
    """Return the Social Security subtraction: each owner's half on a Joint return, from the minimum age."""
    age = col('Social Security subtraction minimum age')
    primary = f'--({p("C")}>={age})'
    return (f'{col("Subtract taxable Social Security")}*IF({single},{p("AI")}*{primary},'
            f'{p("AI")}/2*({primary}+--({p("D")}>={age})))')


def _priced(p: Resolve, col: Column, formula: str) -> str:
    """Give #N/A in a year before the state's first priced year."""
    return f'IF({p("B")}<{col("First priced year (0 = every year)")},NA(),{formula})'


def _subtracted_from(col: Column, taxable: bool) -> str:
    """Return 1 where the Social Security subtraction belongs to this step, else 0."""
    switch = col('Subtract Social Security from taxable income (0 = from state AGI)')
    return switch if taxable else f'(1-{switch})'


def state_agi(p: Resolve, single: str, col: Column) -> str:
    """Return state AGI where it is federal AGI less the Social Security subtraction (KS, OR; 0 in FL, TX)."""
    agi = f'{col("Levies an income tax")}*({p("AK")}-{_subtracted_from(col, False)}*{social_security(p, single, col)})'
    return _priced(p, col, agi)


def california_agi(p: Resolve) -> str:
    """Return California AGI: ordinary income without Social Security, HSA add-back, capital and dividends."""
    return f'SUM({p("AD")},{p("K")},{p("CaCapitalIncome")},{p("AF")})'


def deduction(p: Resolve, single: str, col: Column) -> str:
    """Return the standard deduction with its age additions, or the federal one, plus the personal exemption."""
    standard = indexed(p, col, 'standard deduction', _pick(single, col, 'Standard deduction'),
                       _pick(single, col, '2025 baseline standard deduction'))
    aged = _aged(p, single, col('Age at which a filer counts as aged'))
    state = f'{standard}+{_pick(single, col, "Age addition per aged filer")}*{aged}'
    return (f'IF({col("Use the federal standard deduction")}=1,{p("AL")},{state})'
            f'+{_pick(single, col, "Personal exemption")}')


def private_pension(p: Resolve, single: str, col: Column) -> str:
    """Return the private pension subtraction: draws up to the cap, less the AGI over the limit."""
    limit = _pick(single, col, 'Private pension phase-out AGI')
    return (f'MAX(0,MIN({col("Private pension subtraction cap per owner")},{p("W")})'
            f'-MAX(0,{p("CaAgi")}-{p("AI")}-{limit}))')


def federal_tax_subtraction(p: Resolve, single: str, col: Column) -> str:
    """Return the federal tax subtraction: the tier's rate of federal tax, up to the tier's indexed cap."""
    name = 'Federal tax subtraction tier floor'
    agi = f'IF({col("Tier uses federal AGI (0 = state AGI)")}=1,{p("AK")},{p("CaAgi")})'
    floors = (f'{_span(col, name, 2, table.TIERS)}'
              f'*IF({col("Tier floors multiply by the number of filers")}=1,{_filers(single)},1)')
    above = f'SUMPRODUCT(--({agi}>{floors}))'
    equal = f'{col("AGI equal to a tier floor falls in the higher tier")}*SUMPRODUCT(--({agi}={floors}))'
    tier = f'(1+{above}+{equal})'
    rate = f'INDEX({_span(col, "Federal tax subtraction rate", 1, table.TIERS)},{tier})'
    single_cap = f'INDEX({_span(col, "Federal tax subtraction cap, Single", 1, table.TIERS)},{tier})'
    cap = (f'{indexed(p, col, "federal tax subtraction caps", single_cap)}'
           f'*IF({single},1,{col("Federal tax subtraction cap joint multiplier")})')
    federal_tax = f'MAX(0,{p("AN")}+{p("AO")}+{p("AQ")}-{p("PremiumCredit")})'
    return f'MIN({cap},{federal_tax}*{rate})'


def state_deduction(p: Resolve, single: str, col: Column) -> str:
    """Return the return's deduction step: Social Security from taxable income, the pension and the deduction.

    It is 0 where the state levies no income tax (FL, TX) and #N/A before its first priced year.
    """
    subtractions = (f'{_subtracted_from(col, True)}*{social_security(p, single, col)}'
                    f'+{private_pension(p, single, col)}+{deduction(p, single, col)}')
    return _priced(p, col, f'{col("Levies an income tax")}*({subtractions})')


def federal_tax_step(p: Resolve, single: str, col: Column) -> str:
    """Return the return's federal tax subtraction step: 0 where the state levies no income tax."""
    return _priced(p, col, f'{col("Levies an income tax")}*{federal_tax_subtraction(p, single, col)}')


def taxable_income(p: Resolve, single: str, col: Column) -> str:
    """Return state taxable income: state AGI (CaAgi) less the deduction and federal tax subtraction steps.

    The steps are added before they are subtracted, as one sum of subtractions was before
    the split, so taxable income keeps every bit.
    """
    subtractions = f'{p("StateDeduction")}+{p("FederalTaxSubtraction")}'
    return _priced(p, col, f'{col("Levies an income tax")}*MAX(0,{p("CaAgi")}-({subtractions}))')


def _floors(p: Resolve, col: Column, first: int) -> str:
    """Return bracket floors ``first`` to 10 for the year, indexed and rounded, before the cap."""
    published, factor = _published(p, col, 'brackets'), _factor(p, col, 'brackets')
    floors = (f'({_span(col, "Bracket floor", first, table.BRACKETS)}*IF({published},{factor},0)'
              f'+{_span(col, "2025 baseline bracket floor", first, table.BRACKETS)}*IF({published},0,{p("H")}))')
    return _rounded(floors, col, 'brackets')


def _chart_rounding(owner: str, p: Resolve, col: Column) -> str:
    """Return one owner's chart base tax rounding: the base tax below their band, rounded to the dollar."""
    floors, factor = _span(col, 'Bracket floor', 2, table.BRACKETS), _factor(p, col, 'brackets')
    widths = f'{floors}-{_span(col, "Bracket floor", 1, table.BRACKETS - 1)}'
    base = f'SUMPRODUCT(--({floors}<{owner}/{factor}),{widths},{_span(col, "Bracket rate", 1, table.BRACKETS - 1)})'
    return f'(1/2-MOD({base}+1/2,1))'  # ROUND(base,0)-base, with the base written once


def bracket_tax(p: Resolve, single: str, col: Column, share: str) -> str:
    """Return tax on the brackets for taxable income (AS), both owners at once.

    ``share`` is the primary owner's whole-percent share of taxable income, read only when
    the table splits a Joint return by owner. Each owner's part u is compared with the
    floors r capped at c, using sum(dR * (u - MIN(r, c))+) = sum(dR * (MIN(u, c) - r)+)
    + (u - c)+ * sum(dR). MIN(u, c) is written (u > c) * c + (u <= c) * u, exact and with
    u twice, since u holds the owner share and the formula reads it many times.
    """
    taxable = p('AS')
    percent = f'IF({col("Joint return splits taxable income by owner share")}=1,{share},100)'
    joint = f'IF({single},1,MAX(1,{col("Joint bracket multiplier")}))'  # FL and TX leave it empty
    owners = f'({taxable}*({{0,1}}+{{1,-1}}*{percent}/100)/{joint})'
    cap = col('Bracket floor cap before the joint multiplier')
    capped = f'(({owners}>{cap})*{cap}+({owners}<={cap})*{owners})'
    floors = _floors(p, col, 2)
    first, last = col('Bracket rate 1'), col(f'Bracket rate {table.BRACKETS}')
    steps = f'{_span(col, "Bracket rate", 2, table.BRACKETS)}-{_span(col, "Bracket rate", 1, table.BRACKETS - 1)}'
    above = (f'SUMPRODUCT(({capped}>{floors})*({capped}-{floors})*({steps}))'
             f'+SUMPRODUCT(({owners}>{cap})*({owners}-{cap}))*({last}-{first})')
    owner_parts = (f'{taxable}*({percent}/100)', f'{taxable}*(1-{percent}/100)')
    rounding = '+'.join(_chart_rounding(part, p, col) for part in owner_parts)
    return (f'{first}*{taxable}+{joint}*({above})'
            f'+{col("Chart base tax rounded to the nearest dollar")}*{_factor(p, col, "brackets")}*({rounding})')


def exemption_credit(p: Resolve, single: str, col: Column) -> str:
    """Return the exemption credit: per filer and aged filer, less steps over the phase-out, none past the cliff."""
    filers = _filers(single)
    count = (f'({filers}*{col("Exemption credit counts each filer")}+'
             f'{_aged(p, single, col("Age at which a filer counts as aged"))}'
             f'*{col("Exemption credit counts each aged filer")})')
    unit = indexed(p, col, 'exemption credit', col('Exemption credit per exemption'),
                   col('2025 baseline exemption credit per exemption'))
    start = indexed(p, col, 'credit phase-out', _pick(single, col, 'Credit phase-out start'),
                    _pick(single, col, '2025 baseline credit phase-out start'))
    step = col('Credit phase-out step of AGI')
    steps = f'IF({step}>0,ROUNDUP(MAX(0,ROUND({p("AK")},0)-{start})/{step},0),0)'
    credit = f'{count}*MAX(0,{unit}-{col("Credit reduction per exemption and step")}*{steps})'
    return f'IF({p("AK")}<={col("Credit ends above federal AGI per filer")}*{filers},{credit},0)'


def tax_before_credit(p: Resolve, single: str, col: Column, share: str) -> str:
    """Return the return's tax before the credit: brackets plus surtax on taxable income (AS)."""
    surtax = f'MAX(0,{p("AS")}-{col("Surtax threshold")})*{col("Surtax rate")}'
    return _priced(p, col, f'{bracket_tax(p, single, col, share)}+{surtax}')


def income_tax(p: Resolve, single: str, col: Column, credit: str | None = None) -> str:
    """Return state income tax: the tax before credit step less the exemption credit, never below 0.

    ``credit`` is a reference to the exemption credit where a cell already holds it.
    """
    credit = credit or exemption_credit(p, single, col)
    return _priced(p, col, f'MAX(0,{p("TaxBeforeCredit")}-{credit})')
