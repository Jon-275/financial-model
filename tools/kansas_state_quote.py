"""Price Kansas in the shared candidate rows, every year, from the household's own figures.

Kansas joins the state quote like Missouri: its entry fills the state AGI, taxable income
and income tax slots of one candidate. The other slots are declared zeros.

Rules (sources in ``risk_engine.kansas_tax``):

- Kansas AGI is federal AGI less federally taxable Social Security, which Kansas exempts
  in full. The shared model has no input for the other Kansas modifications (KPERS,
  military or federal civil service pensions, U.S. obligation interest, non-Kansas
  municipal interest), so it prices none of them.
- One return for the household: Single, or Married Filing Jointly.
- The Kansas standard deduction, with the age-65 addition for each filer 65 or older,
  and the personal exemption. No dependents or itemized deductions.
- Two rates: 5.2% up to the band limit and 5.58% above it.

Years: 2026 and 2027 use the published amounts. Kansas does not index its amounts, so
later years carry the 2027 dollar amounts and rates unchanged, and no further rate cuts
are assumed. A year before 2026 has no published schedule and gives #N/A, never 0.

Left out, because the shared model has no input for them: the subtractions for KPERS,
military and federal civil service pensions and for U.S. obligation interest (tax may be
too high for those households), and the additions for non-Kansas municipal interest and
KPERS employee contributions (tax may be too low).
"""

from __future__ import annotations

from collections.abc import Callable

from risk_engine.kansas_tax import (
    KANSAS_JOINT_AMOUNTS, KANSAS_LOWER_RATE, KANSAS_SINGLE_AMOUNTS, KANSAS_UPPER_RATE,
)
from state_policy import KANSAS_SHARED_POLICY


VERSION = KANSAS_SHARED_POLICY.version
FIRST_YEAR = 2026
AGE = 65


def quote_fields(p: Callable[[str], str], single: str) -> dict[str, str]:
    """Return the Kansas state AGI, taxable income and income tax for one candidate.

    ``p`` resolves a candidate or projection key to a parenthesized reference, and
    ``single`` is the candidate's Single-filing test.
    """
    solo, joint = KANSAS_SINGLE_AMOUNTS, KANSAS_JOINT_AMOUNTS
    aged = f'--({p("C")}>={AGE})'
    deduction = (f'IF({single},{solo.standard_deduction}+{solo.age_addition}*{aged},'
                 f'{joint.standard_deduction}+{joint.age_addition}*({aged}+--({p("D")}>={AGE})))')
    exemption = f'IF({single},{solo.personal_exemption},{joint.personal_exemption})'
    band = f'IF({single},{solo.lower_band_limit},{joint.lower_band_limit})'
    taxable = p('AS')
    formulas = {
        'CaAgi': f'{p("AK")}-{p("AI")}',
        'AS': f'MAX(0,{p("CaAgi")}-{deduction}-{exemption})',
        'AT': f'{KANSAS_LOWER_RATE:g}*MIN({taxable},{band})+{KANSAS_UPPER_RATE:g}*MAX(0,{taxable}-{band})',
    }
    # A year without a published schedule is not priced: every Kansas figure is #N/A.
    return {key: f'IF({p("B")}<{FIRST_YEAR},NA(),{formula})' for key, formula in formulas.items()}
