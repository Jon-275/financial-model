"""Price Oregon income tax in every year from the household's own figures (or-individual-v1).

The shared model asks no Oregon-only question, so the quote applies only the Oregon rules
that follow from the candidate's federal figures:

- Oregon AGI is federal AGI less taxable Social Security, which Oregon subtracts in full.
- The standard deduction, plus the fixed addition for each filer aged 65 or more.
- The federal tax subtraction: federal income tax less the premium tax credit, capped by
  the federal AGI tier.
- The four-rate chart and the per-filer exemption credit below its federal AGI limit.

Brackets, deductions, caps and the credit start from the Department of Revenue's estimated
2026 figures (OR-ESTIMATE 2026 p.3) and are indexed by the workbook's own tax index for the
year (1 in 2026), rounded as the statute rounds them after adding one billionth of a dollar
(``INDEX_GUARD``), in the order the Python twin rounds. The age additions, AGI tiers and
limits, and the top break are fixed by statute. The chart's bases are whole dollars, each
band's tax rounded to the nearest dollar on the year's floors (unit OR-2), as the Department
of Revenue prints them.

Left out, because each needs an answer only an Oregon filer gives:

- the retirement income credit, the kicker, itemized deductions, the blind addition and
  other subtractions such as the federal pension subtraction: Oregon tax shown is too high;
- the addition for other states' municipal interest: Oregon tax shown is too low.

``risk_engine/oregon_shared_quote.py`` is the Python twin. A year before 2026 has no
published schedule, so every Oregon figure is #N/A.
"""

from __future__ import annotations

from collections.abc import Callable

from risk_engine.oregon_indexed_forecast import _SINGLE_TOP
from risk_engine.oregon_shared_quote import (
    AGE, CAP_STEPS, CAP_TIERS, CHART_RATES, EXEMPTION_CREDIT, EXEMPTION_LIMIT, FIRST_YEAR, INDEX_GUARD,
    JOINT_AGE_ADDITION, JOINT_DEDUCTION, LOWER_RATE, SINGLE_AGE_ADDITION, SINGLE_DEDUCTION, SINGLE_FLOORS, STEPS,
)
from state_policy import OREGON_SHARED_POLICY

VERSION = OREGON_SHARED_POLICY.version


def _array(values: tuple[float, ...]) -> str:
    """Write a one-row array constant."""
    return '{' + ','.join(f'{value:g}' for value in values) + '}'


def quote_fields(p: Callable[[str], str], single: str) -> dict[str, str]:
    """Return the Oregon AGI, taxable income and income tax for one candidate.

    ``p`` resolves a candidate or projection key to a parenthesized reference, and
    ``single`` is the candidate's Single-filing test.
    """
    index, agi_federal = p('H'), p('AK')
    filers = f'IF({single},1,2)'
    aged = f'--({p("C")}>={AGE})'
    guard = f'{INDEX_GUARD!r}'.upper()
    deduction = (f'IF({single},FLOOR({SINGLE_DEDUCTION}*{index}+{guard},5)+{SINGLE_AGE_ADDITION}*{aged},'
                 f'FLOOR({JOINT_DEDUCTION}*{index}+{guard},5)+{JOINT_AGE_ADDITION}*({aged}+--({p("D")}>={AGE})))')
    tier = f'SUMPRODUCT(--({agi_federal}>={_array(CAP_TIERS)}*{filers}))'
    cap = f'FLOOR(INDEX({_array(CAP_STEPS)},1+{tier})*{index}+{guard},50)'
    federal_tax = f'MAX(0,{p("AN")}+{p("AO")}+{p("AQ")}-{p("PremiumCredit")})'
    scale = f'MAX(1,{index})'
    lower = f'MIN(FLOOR({SINGLE_FLOORS[0]}*{scale}+{guard},50),{_SINGLE_TOP})*{filers}'
    middle = f'MIN(FLOOR({SINGLE_FLOORS[1]}*{scale}+{guard},50),{_SINGLE_TOP})*{filers}'
    top = f'{_SINGLE_TOP}*{filers}'
    taxable = p('AS')
    gross = f'{LOWER_RATE:g}*{taxable}' + ''.join(
        f'+{step:g}*MAX(0,{taxable}-{edge})' for step, edge in zip(STEPS, (lower, middle, top), strict=True))
    # The chart's whole-dollar bases: above each floor, the rounding of the band below it, a half up
    # after the guard (oregon_shared_quote.band_roundings), on the Single floors times the filers.
    single = ('0', *(f'MIN(FLOOR({amount}*{scale}+{guard},50),{_SINGLE_TOP})' for amount in SINGLE_FLOORS),
              f'{_SINGLE_TOP}')
    for rate, low, high, edge in zip(CHART_RATES[:3], single[:3], single[1:], (lower, middle, top), strict=True):
        band = f'{filers}*{rate!r}*({high}-{low})'
        gross += f'+({taxable}>{edge})*(ROUNDDOWN({band}+{guard}+1/2,0)-{band})'
    credit = (f'IF({agi_federal}<={EXEMPTION_LIMIT}*{filers},'
              f'ROUNDDOWN({EXEMPTION_CREDIT}*{index}+{guard}+1/2,0)*{filers},0)')
    formulas = {
        'CaAgi': f'{agi_federal}-{p("AI")}',
        'AS': f'MAX(0,{p("CaAgi")}-{deduction}-MIN({federal_tax},{cap}))',
        'AT': f'MAX(0,{gross}-{credit})',
    }
    # Factors keep full precision so a rounding boundary lands where the Python twin's does.
    # A year without a published schedule is not priced: every Oregon figure is #N/A.
    return {key: f'IF({p("B")}<{FIRST_YEAR},NA(),{formula})' for key, formula in formulas.items()}
