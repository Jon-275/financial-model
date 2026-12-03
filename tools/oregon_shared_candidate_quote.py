"""Bind the certified two-year quote to an individual shared funding candidate."""

from collections.abc import Callable

from oregon_combined_credit_quote import MAX_AMOUNT, SCALE, dated_formula, formulas
from oregon_combined_credit_search import EPSILON, _adapt
from oregon_dated_settlement import Year
from oregon_marketplace_worksheet import CASH_BREAKS
from risk_engine.oregon_tax import _federal_agi_boundaries


VISIBLE = (6, 7, 8, 9, 10, 11)


def _amount(expression: str, *, whole: bool = False) -> str:
    """Bound the spreadsheet arithmetic in the established dollar domain."""
    integral = f',GESTEP({expression},INT({expression})),GESTEP(INT({expression}),{expression})' if whole else ''
    return f'AND(ISNUMBER({expression}),{expression}>=0,{expression}<={MAX_AMOUNT*SCALE}{integral})'


def candidate_formulas(
    years: dict[int, Year], reference: Callable[[int], str], *,
    ordinary_units: str, ira_units: str, fractional_carry: str, verified: str,
) -> dict[int, str]:
    """Price a supplied withdrawal using validated household and account sources.

    The common workbook supplies the chosen actual IRA payout in $0.0001
    units. It marks unrounded carry only when a fractional brokerage debit
    can affect that payout. The caller binds the calendar, coverage, exact
    ordinary inputs and account endpoints before setting verified. This
    program prices one candidate and does not certify the search or cash
    margin across different requests.
    """
    ordinary, ira, carry = (f'({item})' for item in (ordinary_units, ira_units, fractional_carry))
    joint = f'EXACT({reference(16)},"Joint")'
    taxable, income = reference(45), reference(34)
    subtraction, eligible = reference(42), reference(43)
    deduction, fpl = reference(44), reference(35)

    def schedule(key: str) -> str:
        """Keep the matching dated cutoff and quote on the same source."""
        return _adapt(dated_formula(years, key), reference)

    exact_taxable = f'AND(NOT({carry}),OR(GESTEP(0,{subtraction}),{eligible}-{subtraction}>{EPSILON}))'
    state_gaps = [f'ABS({taxable}-IF({joint},{schedule(f"A{row+6}")},{schedule(f"A{row}")}))>{EPSILON}'
                  for row in (21, 22, 23)]
    aca_gaps = [f'ABS(({income}-{edge}*{fpl})/{SCALE})>{EPSILON}' for edge in CASH_BREAKS]
    single_exemption, single_caps = _federal_agi_boundaries(False)
    joint_exemption, joint_caps = _federal_agi_boundaries(True)
    federal_gaps = [f'ABS({income}/{SCALE}-IF({joint},{joint_edge},{single_edge}))>{EPSILON}'
                    for single_edge, joint_edge in zip((single_exemption, *single_caps),
                                                       (joint_exemption, *joint_caps), strict=True)]
    work = {
        key: _adapt(expression, reference)
        for key, (_, expression) in formulas(years).items()
        if key != 49
    }
    work[22], work[23] = f'{ordinary}/{SCALE}', f'{ira}/{SCALE}'
    work[34] = f'{ordinary}+{ira}'
    work[45] = (f'IF({exact_taxable},MAX(0,({income}-{SCALE}*({deduction}+{subtraction}))/{SCALE}),'
                f'{work[45]})')
    state_verified = f'OR({exact_taxable},AND({",".join(state_gaps)}))'
    income_verified = f'IF({carry},AND({",".join((*aca_gaps, *federal_gaps))}),{_amount(ira, whole=True)})'
    checks = (f'ISLOGICAL({verified}),{verified},ISLOGICAL({carry}),'
              f'{_amount(ordinary, whole=True)},{_amount(ira)},{_amount(income)},'
              f'OR({reference(15)}=2027,{reference(15)}=2028),'
              f'{income_verified},{state_verified}')
    work[5] = f'IFERROR(AND({checks}),FALSE())'
    return work
