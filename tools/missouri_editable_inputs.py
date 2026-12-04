"""Select Missouri's owner-level tax facts from the active plan scenario."""

from collections.abc import Callable
from dataclasses import dataclass

from missouri_editable_worksheet import SHEET as POLICY
from oregon_state_details import SHEET as DETAILS


JURISDICTION = 'EXACT(Inputs!$B$136,"MO")'
JOINT = 'EXACT(Inputs!$B$137,"Joint")'
SECTION_ROW = 30
STATUS = f"'{POLICY}'!$B$5"


@dataclass(frozen=True)
class Fact:
    """One scenario-specific, literal Missouri classification."""

    key: str
    row: int
    label: str
    note: str
    condition: str
    missing: str
    share: bool = False


def selected(row: int) -> str:
    """Read the editable cell for the active scenario as a worksheet reference."""
    return f"INDEX('{DETAILS}'!$D${row}:$F${row},1,Inputs!$B$4)"


FACTS = (
    Fact('residence', 31, 'Missouri residence and standard deduction',
         'Enter 1 if every filer lives in Missouri all year and uses the standard deduction.', 'TRUE()',
         'Confirm full-year Missouri residence and the standard deduction on State Details.'),
    Fact('brokerage', 32, 'Your share of taxable brokerage',
         'Joint only. Include your share of future deposits, account income, gains and losses.', JOINT,
         'Enter your share of taxable brokerage on State Details.', share=True),
    Fact('social', 33, 'Your share of Social Security',
         'Joint only. Use your benefit divided by the amount entered on Plan Inputs.',
         f'AND({JOINT},Inputs!$B$44>0)', 'Enter your share of Social Security on State Details.', share=True),
    Fact('other', 34, 'Your share of other taxable income',
         'Joint only. Use your part of the other taxable income entered on Plan Inputs.',
         f'AND({JOINT},Inputs!$B$52>0)', 'Enter your share of other taxable income on State Details.', share=True),
    Fact('ira_pension', 35, 'Traditional account qualifies as a private pension',
         'Enter 1 if its taxable distributions qualify for Missouri’s private pension deduction, or 0 if they do not.',
         'OR(Inputs!$B$26>0,Inputs!$B$32>0,Inputs!$B$33>0)',
         'Confirm how Missouri treats your traditional distributions on State Details.'),
    Fact('primary_pension', 36, 'Private pension share of your other income',
         'Enter the qualifying private pension share of your other taxable income. Use 0% for no private pension.',
         f'AND(Inputs!$B$52>0,OR(NOT({JOINT}),{selected(34)}>0))',
         'Enter the private pension share of your other income on State Details.', share=True),
    Fact('spouse_pension', 37, 'Private pension share of your spouse’s other income',
         'Joint only. Use 0% if none of your spouse’s other taxable income is from a qualifying private pension.',
         f'AND({JOINT},Inputs!$B$52>0,{selected(34)}<1)',
         'Enter the private pension share of your spouse’s other income on State Details.', share=True),
)


def context_refs() -> tuple[tuple[str, str], ...]:
    """Bind each applicable active raw fact to the saved market batch signature."""
    return tuple((fact.label, _context_expression(fact)) for fact in FACTS)


def _context_expression(fact: Fact) -> str:
    """Keep a blank selected cell distinct from a literal zero in a saved signature."""
    entry = selected(fact.row)
    return f'IF({JURISDICTION},IF({fact.condition},IF(ISBLANK({entry}),"",{entry}),""),"")'


def _valid(fact: Fact, reference: str) -> str:
    """Reject pasted text, formulas and missing required facts while accepting literal zeros."""
    bounds = f'{reference}>=0,{reference}<=1' if fact.share else (
        f'{reference}=1' if fact.key == 'residence' else f'OR({reference}=0,{reference}=1)'
    )
    return f'AND(NOT(ISBLANK({reference})),COUNT({reference})=1,NOT(_xlfn.ISFORMULA({reference})),{bounds})'


def configure(put: Callable[[str, str, object, str | None], None]) -> None:
    """Write Missouri details and the policy's selected-input status."""
    put(DETAILS, 'A1', 'State details', 'report_title')
    put(DETAILS, 'A2', 'Use the same scenario column as on Plan Inputs. Complete the section for your state.', 'report_body')
    put(DETAILS, f'A{SECTION_ROW}', 'Missouri income and ownership', 'detail_band')
    for fact in FACTS:
        put(DETAILS, f'C{fact.row}', fact.label, 'label')
        put(DETAILS, f'G{fact.row}', fact.note, 'report_caption')
        for col in 'DEF':
            put(DETAILS, f'{col}{fact.row}', '', 'percent_input' if fact.share else 'input')
    status = '"OK"'
    for fact in reversed(FACTS):
        chosen = selected(fact.row)
        status = f'IF(IF({fact.condition},{_valid(fact, chosen)},TRUE()),{status},"{fact.missing}")'
    put(POLICY, 'A5', 'Selected Missouri inputs', 'label')
    put(POLICY, 'B5', f'=IF({JURISDICTION},{status},"")', 'report_caption')


def active_fact(key: str, fallback: str = '0') -> str:
    """Read one accepted fact, using the stated default when the fact is dormant."""
    fact = next(fact for fact in FACTS if fact.key == key)
    return f'IF({fact.condition},{selected(fact.row)},{fallback})'
