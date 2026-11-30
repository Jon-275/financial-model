"""Task order and cell links for the Inputs worksheet."""

from collections.abc import Callable

from input_validation import WORKBOOK_HOUSEHOLD_PROFILE_ROW
from state_policy import WORKBOOK_JURISDICTION_ROW

HEADER_MERGES = ('C5:D5', 'E5:F5')


def links(*, with_state: bool, with_profile: bool) -> dict[str, tuple[str, str]]:
    """Use one set of labels and destinations to author the header and full index."""
    if with_state and with_profile:
        household = ('State and filing', f'Inputs!A{WORKBOOK_HOUSEHOLD_PROFILE_ROW}')
    elif with_state:
        household = ('State tax jurisdiction', f'Inputs!A{WORKBOOK_JURISDICTION_ROW}')
    elif with_profile:
        household = ('Household filing profile', f'Inputs!A{WORKBOOK_HOUSEHOLD_PROFILE_ROW}')
    else:
        household = ('Plan settings', 'Inputs!A130')
    return {
        'A5': household,
        'B5': ('More inputs', 'Inputs!J7'),
        'C5': ('Ages and pay', 'Inputs!A8'),
        'E5': ('Savings and contributions', 'Inputs!A25'),
        'G5': ('Spending and healthcare', 'Inputs!A36'),
        'J7': ('Social Security and other income', 'Inputs!A44'),
        'J8': ('End age, survivor and care', 'Inputs!A53'),
        'J9': ('Shared one-time expenses', 'Inputs!A73'),
        'J10': ('Account access and owners', 'Inputs!A85'),
        'J11': ('Marketplace and Medicare', 'Inputs!A101'),
        'J12': ('Shared year and cost settings', 'Inputs!A130'),
    }


def configure(put: Callable[[str, str, str, str], None], *, with_state: bool, with_profile: bool) -> None:
    """Show the active household and put links beside the scenario selector."""
    put('Inputs', 'J4', 'More inputs', 'report_section')
    for address, (label, _) in links(with_state=with_state, with_profile=with_profile).items():
        put('Inputs', address, label, 'report_link')
    context = 'LEFT(B7,31)'
    if with_state:
        context += f'&" · "&B{WORKBOOK_JURISDICTION_ROW}'
    if with_profile:
        context += f'&" · "&B{WORKBOOK_HOUSEHOLD_PROFILE_ROW}'
    put('Inputs', 'C4', f'=IFERROR({context},"Choose a scenario")', 'report_caption')
