"""Validate the active Missouri household's opening brokerage ownership."""

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from lxml.etree import _Element
from openpyxl.worksheet._read_only import ReadOnlyWorksheet

from filing_profile import PROFILE_ROW
from ordered_input_reader import Cell, OrderedInputWorkbook
from oregon_state_details import SHEET as DETAILS
from state_policy import WORKBOOK_JURISDICTION_ROW


MARKER_CELL = 'H38'
VERSION = 'missouri-opening-brokerage-v1'
PRIMARY_ROWS = (39, 40)
SPOUSE_ROWS = (41, 42)
ENTRY_ROWS = (*PRIMARY_ROWS, *SPOUSE_ROWS)
TITLE = 'Missouri opening brokerage'
BASE_HOLD = 'Missouri owner inputs only. Base projection and market risk are unavailable.'
MARKET_HOLD = 'This private workbook checks Missouri owner inputs. Market risk is unavailable.'
BASE_GUARD = f'=IF(EXACT(B136,"MO"),"{BASE_HOLD}",'
ACTIVE_PLAN_LINK = '="Scenario "&Inputs!$B$4&" · "&Inputs!$B$136&" · "&Inputs!$B$137'
POOL_LINKS = {
    f'G{row}': f'=IF(EXACT(Inputs!$B$136,"MO"),Inputs!$B${field},"")'
    for row, field in ((43, 25), (44, 51))
}
_X = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'


def configure(put: Callable[[str, str, object, str | None], None], previous_status: str) -> None:
    """Author the private editor section and keep Missouri calculation closed."""
    if not previous_status.startswith('='):
        raise ValueError('Use the shared plan status formula for Missouri brokerage intake.')
    put(DETAILS, MARKER_CELL, VERSION, 'note')
    put(DETAILS, 'D3', ACTIVE_PLAN_LINK, 'report_caption')
    for scenario, column in enumerate('DEF', 1):
        put(DETAILS, f'{column}37', f'Scenario {scenario}', 'report_table_head')
    put(DETAILS, 'A38', TITLE, 'detail_band')
    for row, label in zip(ENTRY_ROWS, ('Your brokerage value', 'Your brokerage cost basis',
                                       'Spouse brokerage value', 'Spouse brokerage cost basis'), strict=True):
        put(DETAILS, f'C{row}', label, 'label')
        for column in 'DEF':
            put(DETAILS, f'{column}{row}', '', 'decimal_input')
    put(DETAILS, 'G39', 'Use opening dollars. Enter 0 if the amount is zero.', 'report_caption')
    put(DETAILS, 'G41', 'Joint only. Use the same scenario column as on Plan Inputs.', 'report_caption')
    put(DETAILS, 'C43', 'Plan Inputs brokerage value', 'label')
    put(DETAILS, 'C44', 'Plan Inputs brokerage cost basis', 'label')
    for address, formula in POOL_LINKS.items():
        put(DETAILS, address, formula, 'money')
    put('Inputs', 'B129', f'{BASE_GUARD}{previous_status[1:]})', 'note')
    put('Market_Paths', 'AL3', MARKET_HOLD, 'report_caption')


def check_editor_layout(sheet: _Element, styles: _Element) -> None:
    """Verify physical input rows and require locked metadata and pooled links."""
    protection = sheet.find(_X + 'sheetProtection')
    if protection is None or protection.get('sheet') not in ('1', 'true'):
        raise ValueError('Keep the Missouri brokerage section protected on State Details.')
    formats = styles.find(_X + 'cellXfs')
    if formats is None:
        raise ValueError('The Missouri brokerage section is missing its input formats.')
    entries = {f'{column}{row}' for column in 'DEF' for row in ENTRY_ROWS}
    for address in sorted(entries | {'D3', MARKER_CELL, *POOL_LINKS}):
        cells = sheet.findall(f'.//{_X}c[@r="{address}"]')
        if len(cells) != 1 or cells[0].getparent().get('r') != address[1:]:
            raise ValueError(f'Use the authored State Details input layout at {address}.')
        style = cells[0].get('s', '0')
        if not style.isdecimal() or int(style) >= len(formats):
            raise ValueError(f'Restore the State Details format at {address}.')
        format_record = formats[int(style)]
        flags = format_record.find(_X + 'protection')
        unlocked = flags is not None and flags.get('locked') in ('0', 'false')
        if unlocked != (address in entries) or (unlocked and format_record.get('applyProtection') not in ('1', 'true')):
            raise ValueError(f'Restore State Details cell protection at {address}.')
        if address == MARKER_CELL and cells[0].find(_X + 'f') is not None:
            raise ValueError('Keep a literal Missouri brokerage marker on State Details.')


@dataclass(frozen=True, slots=True)
class BrokerageAmounts:
    """Opening value and adjusted cost basis in nominal dollars."""

    value: Decimal
    basis: Decimal


@dataclass(frozen=True, slots=True)
class MissouriBrokerageOpening:
    """Retain the original pool and the reconciled owner amounts in filing order."""

    scenario: int
    filing_profile: str
    pool: BrokerageAmounts
    owners: tuple[BrokerageAmounts, ...]


def _money(cell: Cell, sheet: str, label: str) -> Decimal:
    """Read a literal, nonnegative amount while distinguishing zero from blank."""
    value = cell.value
    if value is None or value == '':
        raise ValueError(f'Enter {label} on {sheet}. Use 0 when the amount is zero.')
    if cell.data_type in ('f', 'e'):
        raise ValueError(f'Enter a literal number for {label} on {sheet}.')
    if type(value) not in (float, int):
        raise ValueError(f'{label.capitalize()} on {sheet} must be a number.')
    money = Decimal(str(value))
    if not money.is_finite() or money < 0:
        raise ValueError(f'{label.capitalize()} on {sheet} must be a finite, nonnegative number.')
    return money


def _owner(details: ReadOnlyWorksheet, column: str, rows: tuple[int, int], who: str) -> BrokerageAmounts:
    """Read both amounts for an applicable owner before comparing the pool."""
    value, basis = rows
    opening = BrokerageAmounts(
        _money(details[f'{column}{value}'], DETAILS, f'{who} opening brokerage value'),
        _money(details[f'{column}{basis}'], DETAILS, f'{who} opening brokerage cost basis'),
    )
    if opening.value == 0 and opening.basis > 0:
        name = 'you' if who == 'your' else 'your spouse'
        raise ValueError(f'Enter a positive brokerage value for {name} on State Details when cost basis remains.')
    return opening


def read_missouri_brokerage(ordered: OrderedInputWorkbook) -> MissouriBrokerageOpening | None:
    """Read the active editor before pricing. Ignore Missouri facts in other states."""
    editor = ordered.inputs
    scenario = editor['B4'].value
    if type(scenario) not in (int, float) or scenario not in (1, 2, 3):
        raise ValueError('Select scenario 1, 2 or 3 on Plan Inputs.')
    column = 'DEF'[int(scenario) - 1]
    jurisdiction = editor[f'{column}{WORKBOOK_JURISDICTION_ROW}']
    if jurisdiction.data_type in ('f', 'e'):
        raise ValueError('Select a state tax jurisdiction on Plan Inputs without a formula.')
    if jurisdiction.value != 'MO':
        return None
    filing = editor[f'{column}{PROFILE_ROW}'].value
    if filing not in ('Single', 'Joint'):
        raise ValueError('Select Single or Joint for the Missouri scenario on Plan Inputs.')
    details = ordered.workbook[DETAILS] if DETAILS in ordered.sheetnames else None
    if details is None or details[MARKER_CELL].value != VERSION:
        raise ValueError('Open the workbook with the Missouri brokerage section on State Details.')

    pool = BrokerageAmounts(
        _money(editor[f'{column}25'], 'Plan Inputs', 'the pooled opening brokerage value'),
        _money(editor[f'{column}51'], 'Plan Inputs', 'the pooled opening brokerage cost basis'),
    )
    owners: tuple[BrokerageAmounts, ...] = (_owner(details, column, PRIMARY_ROWS, 'your'),)
    if filing == 'Joint':
        owners += (_owner(details, column, SPOUSE_ROWS, 'your spouse’s'),)
    # Compare decimal input amounts exactly, regardless of binary addition or their relative scale.
    if sum(Fraction(owner.value) for owner in owners) != Fraction(pool.value):
        raise ValueError(f'Make the brokerage values on State Details add to ${pool.value:,f} from Plan Inputs.')
    if sum(Fraction(owner.basis) for owner in owners) != Fraction(pool.basis):
        raise ValueError(f'Make the cost bases on State Details add to ${pool.basis:,f} from Plan Inputs.')
    return MissouriBrokerageOpening(int(scenario), filing, pool, owners)


def main() -> None:
    """Verify inputs in a saved private shared workbook."""
    from argparse import ArgumentParser
    from pathlib import Path
    from zipfile import BadZipFile

    from shared_cash_native_source import require_retirement_source_bytes

    parser = ArgumentParser(description=__doc__)
    parser.add_argument('workbook', type=Path)
    options = parser.parse_args()
    if options.workbook.suffix.lower() != '.xlsx':
        parser.error('Choose the private macro-free .xlsx workbook.')
    try:
        result = require_retirement_source_bytes(options.workbook.read_bytes(), missouri_intake=True)
    except (OSError, BadZipFile, ValueError) as problem:
        parser.exit(1, f'{problem}\n')
    if result is None:
        print('Missouri inputs are inactive in the selected scenario.')
    else:
        print(f'Scenario {result.scenario}, Missouri {result.filing_profile}. Owner brokerage matches Plan Inputs.')


if __name__ == '__main__':
    main()
