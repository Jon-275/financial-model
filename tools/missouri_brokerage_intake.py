"""Validate the active Missouri household's opening brokerage ownership."""

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from openpyxl.worksheet._read_only import ReadOnlyWorksheet

from filing_profile import PROFILE_ROW
from ordered_input_reader import Cell, OrderedInputWorkbook
from oregon_state_details import SHEET as DETAILS
from state_policy import WORKBOOK_JURISDICTION_ROW


MARKER_CELL = 'H38'
VERSION = 'missouri-opening-brokerage-v1'
PRIMARY_ROWS = (39, 40)
SPOUSE_ROWS = (41, 42)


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
