"""Assemble the native Oregon runner with its independent policy receipt."""

from lxml.etree import _Element
from openpyxl import Workbook
from openpyxl.utils.cell import range_boundaries

from native_results import ENGINE
from state_market_runner import state_market_runner_source


SCHEMA = 'retirement-risk-native-v7'
CONTEXT_PREFIX = 'native-risk-v7|'
RECEIPT_SHEET = 'Oregon_Market_Receipt'
POLICY_VERSION = 'or-cash-market-v1'
POLICY_VERSION_CELL = 'B274'
BATCH_GATE = (f'=IF(IFERROR({RECEIPT_SHEET}!$B$2,FALSE()),IF(AL6="OK",AL4,AL6),'
              '"Review the Oregon policy calendar through the required stress years.")')


def oregon_market_runner_source(source: str) -> str:
    """Add the Oregon policy receipt while preserving its reviewed VBA."""
    return state_market_runner_source(source, state='Oregon', code='OR', schema=SCHEMA, context_prefix=CONTEXT_PREFIX)


def receipt_freshness(original: str) -> str:
    """Make a calendar change stale while preserving the other risk statuses."""
    if not original.startswith('='):
        raise ValueError('The Oregon risk status requires the regular batch check.')
    return (f'=IF(AND(Z6="complete",{RECEIPT_SHEET}!$B$2,NOT({RECEIPT_SHEET}!$B$4)),'
            f'"stale",{original[1:]})')


def require_oregon_market_layout(workbook: Workbook, xml: _Element) -> None:
    """Require the dated Oregon workbook contract before installing its runner."""
    from native_funding_paths import DATA_SHEET
    from native_results import _status
    from native_risk import MODEL_SHEETS, NATIVE_SHEETS

    required = {'Inputs', 'Projection', 'Tax_Tables', 'Risk_Data', 'Risk_Settings', 'Market_Paths',
                'Oregon_Dated_Schedule', RECEIPT_SHEET, DATA_SHEET, *MODEL_SHEETS.values(), *NATIVE_SHEETS}
    if not required.issubset(workbook.sheetnames):
        raise ValueError('The Oregon market workbook is missing its annual, trial or receipt sheets.')
    results = workbook['Risk_Data']
    if results['Z2'].value != SCHEMA or results['Z4'].value != ENGINE:
        raise ValueError('Oregon market qualification requires the native v7 workbook and matching engine.')
    if workbook['Tax_Tables'][POLICY_VERSION_CELL].value != POLICY_VERSION:
        raise ValueError('The Oregon market workbook has an unexpected tax policy version.')
    market = workbook['Market_Paths']
    if market['AL3'].value != BATCH_GATE:
        raise ValueError('The Oregon workbook must check policy coverage before admitting market runs.')
    context = market['BB3'].value
    if not isinstance(context, str) or not context.startswith(f'="{CONTEXT_PREFIX}'):
        raise ValueError('The Oregon market assumption record has the wrong schema.')
    formulas: dict[str, str] = {}

    def put(cell: str, value: str, _style: str) -> None:
        """Collect the regular authored batch freshness formula."""
        formulas[cell] = value

    _status(put)
    if results['Z1'].value != receipt_freshness(formulas['Z1']):
        raise ValueError('The Oregon market workbook must compare the live and saved policy receipts.')
    sheet_id = str(workbook.sheetnames.index(RECEIPT_SHEET))
    _require_receipt_names(xml, sheet_id)


def _require_receipt_names(xml: _Element, sheet_id: str) -> None:
    """Validate the local receipt ranges in the macro package."""
    prefixes = (f"'{RECEIPT_SHEET}'!", f'{RECEIPT_SHEET}!')
    names: dict[str, str] = {}
    for entry in xml.findall('{*}definedNames/{*}definedName'):
        if entry.get('localSheetId') != sheet_id:
            continue
        key, target = entry.get('name', ''), entry.text or ''
        prefix = next((option for option in prefixes if target.startswith(option)), None)
        if key in names or prefix is None:
            raise ValueError('The Oregon workbook has an invalid local policy receipt name.')
        names[key] = target.removeprefix(prefix)
    for name, location in (
        ('OregonReceiptCoverage', '$B$2'), ('OregonReceiptMatches', '$B$4'), ('OregonTrialPolicyYears', '$B$5'),
    ):
        if names.get(name) != location:
            raise ValueError('The Oregon workbook is missing a required policy receipt check.')
    rectangles = []
    for name in ('OregonLiveReceipt', 'OregonSavedReceipt'):
        try:
            left, first, right, last = range_boundaries(names[name])
        except (KeyError, ValueError):
            raise ValueError('The Oregon workbook needs two rectangular policy receipt ranges.') from None
        if None in (left, first, right, last) or first != 6 or not 7 <= last <= 131 or not 9 <= right - left + 1 <= 81:
            raise ValueError('The Oregon workbook policy receipt ranges have an unsupported shape.')
        rectangles.append((left, right, last))
    live, saved = rectangles
    if live[0] != 5 or live[1] >= saved[0] or live[2] != saved[2] or live[1] - live[0] != saved[1] - saved[0]:
        raise ValueError('The Oregon workbook policy receipts must have matching, disjoint dimensions.')
