"""Read a scoped 2027 Missouri cash settlement from ordered Plan Inputs."""

from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.worksheet._read_only import ReadOnlyWorksheet

from filing_profile import PROFILE_ROW
import input_order
from ordered_input_reader import OrderedInputs, OrderedInputWorkbook
from published_tax import FEDERAL, SCALARS
from state_policy import FLORIDA_POLICY, WORKBOOK_JURISDICTION_ROW

from .missouri_annual import MissouriAnnualOpening, MissouriAnnualSettlement, MissouriOpeningOwner, settle_missouri_2027_annual
from .missouri_bracket_forecast import MissouriBracketForecast
from .missouri_funding import MissouriFundingInputs, MissouriOwnerDraw
from .missouri_owner_handoff import MissouriIncomeByOwner
from .tax import TaxTables


_CENT = Decimal('.01')
_ZERO_FIELDS = {
    13: 'Wage growth', 14: 'Inflation', 25: 'Taxable brokerage', 27: 'Roth balance', 31: 'HSA balance',
    32: 'Pre-tax contributions', 33: 'Employer contributions', 34: 'HSA contributions', 35: 'Roth contributions',
    38: 'Housing costs', 42: 'Pre-Medicare healthcare', 43: 'Medicare healthcare', 44: 'Social Security',
    46: 'Tax-exempt interest', 47: 'Roth conversions', 51: 'Taxable basis', 52: 'Other income',
    59: 'Long-term care', 68: '72(t) election', 101: 'Detailed healthcare', 127: 'Federal loss', 128: 'State loss',
}
_PAYROLL_VALUES = {'B50': .062, 'B52': .0145, 'B53': .009, 'B54': 250_000, 'B191': 200_000, 'B240': SCALARS[240][1]}


@dataclass(frozen=True, slots=True, kw_only=True)
class MissouriOrdered2027Facts:
    """Confirm actual tax ages, eligible owners, cash obligations and penalty-free access."""

    full_year_missouri_resident: bool
    standard_deduction: bool
    cash_and_tax_scope_confirmed: bool
    year_end_ages: tuple[int, ...]
    accessible_traditional: Decimal
    confirmed_senior_owners: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        """Require confirmations for facts the shared editor does not collect."""
        if (self.full_year_missouri_resident is not True or self.standard_deduction is not True
                or self.cash_and_tax_scope_confirmed is not True):
            raise ValueError('Confirm Missouri residency, standard deduction and the reviewed wage and withdrawal scope.')
        if (not isinstance(self.year_end_ages, tuple)
                or len(self.year_end_ages) not in (1, 2)
                or any(type(age) is not int or not 60 <= age <= 66 for age in self.year_end_ages)):
            raise ValueError('Confirm each filing owner’s actual 2027 year-end age from 60 to 66.')
        access = self.accessible_traditional
        if (not isinstance(access, Decimal) or not access.is_finite() or not 0 <= access <= 1_000_000
                or access != access.quantize(_CENT)):
            raise ValueError('Confirm the owner’s actual accessible retirement balance in nonnegative Decimal dollars and cents.')


@dataclass(frozen=True, slots=True)
class MissouriOrdered2027Settlement:
    """Record the file, active scenario and owned inputs used for the independent cash year."""

    source_sha256: str
    layout_version: str
    scenario_number: int
    owner_wages: tuple[Decimal, ...]
    federal_payroll: Decimal
    traditional_owner: int
    settlement: MissouriAnnualSettlement


def _literal(editor: OrderedInputs, address: str, label: str) -> object:
    """Read a selected literal through the verified ordered workbook relay map."""
    cell = editor[address]
    if cell.data_type in ('f', 'e'):
        raise ValueError(f'{label} on Plan Inputs must be a literal entry.')
    return cell.value


def _number(value: object, label: str, *, largest: int = 1_000_000) -> Decimal:
    """Check a numeric literal without accepting text, blanks or a boolean."""
    if type(value) not in (int, float):
        raise ValueError(f'{label} on Plan Inputs requires a literal number.')
    amount = Decimal(str(value))
    if not amount.is_finite() or not 0 <= amount <= largest:
        raise ValueError(f'{label} on Plan Inputs is outside the reviewed range.')
    return amount


def _integer(value: object, label: str, low: int, high: int) -> int:
    """Admit a whole choice or age within the stated bounds."""
    amount = _number(value, label, largest=high)
    if amount != amount.to_integral_value() or amount < low:
        raise ValueError(f'{label} on Plan Inputs requires a whole number from {low} to {high}.')
    return int(amount)


def _dollars(value: object, label: str) -> Decimal:
    """Admit nominal amounts only at their actual whole-cent precision."""
    amount = _number(value, label)
    if amount != amount.quantize(_CENT):
        raise ValueError(f'{label} on Plan Inputs requires whole cents.')
    return amount


def _expenses(editor: OrderedInputs, *, year: int = 2027) -> Decimal:
    """Sum the literal one-time expenses for the selected cash year."""
    if any(_literal(editor, address, 'One-time expense') not in (None, '') for address in ('B83', 'C83')):
        raise ValueError('Move expenses into the current One-time expenses table on Plan Inputs.')
    due = Decimal(0)
    for row in range(75, 83):
        label = _literal(editor, f'A{row}', 'One-time expense label')
        year_entry = _literal(editor, f'B{row}', 'One-time expense year')
        cost = _literal(editor, f'C{row}', 'One-time expense cost')
        if label in (None, '') and year_entry in (None, '') and cost in (None, ''):
            continue
        dated = _integer(year_entry, 'One-time expense year', 1900, 9999)
        amount = _dollars(cost, 'One-time expense cost')
        if dated == year:
            due += amount
    return due


def _tables(source: ReadOnlyWorksheet) -> TaxTables:
    """Read the payroll literals and derive federal bracket increments from their reviewed formulas."""
    raw = {cell.coordinate: cell for row in source.iter_rows() for cell in row if cell.value is not None}
    cells = {address: cell.value for address, cell in raw.items()
             if cell.data_type == 'n' and type(cell.value) in (int, float)}
    if any(cells.get(address) != value for address, value in _PAYROLL_VALUES.items()):
        raise ValueError('The ordered workbook must contain the published federal payroll inputs for 2027.')
    for start, floors in FEDERAL.items():
        previous = Decimal(0)
        for row in range(start, start + len(floors)):
            address = f'D{row}'
            expected = f'=B{row}' if row == start else f'=B{row}-B{row - 1}'
            if address not in raw or raw[address].value != expected or f'B{row}' not in cells:
                raise ValueError('The ordered workbook must contain the reviewed federal bracket rate formulas.')
            rate = Decimal(str(cells[f'B{row}']))
            cells[address] = float(rate - previous)
            previous = rate
    return TaxTables.from_cells(cells, state_policy=FLORIDA_POLICY)


def _settle(
    ordered: OrderedInputWorkbook, digest: str, policy: MissouriBracketForecast, facts: MissouriOrdered2027Facts,
) -> MissouriOrdered2027Settlement:
    """Translate only reviewed ordered fields into the dated owner settlement."""
    editor = ordered.inputs
    selected = _integer(_literal(editor, 'B4', 'Active scenario'), 'Active scenario', 1, 3)
    column = 'DEF'[selected - 1]

    def field(row: int, label: str) -> object:
        """Read the chosen scenario. Other scenarios do not supply its facts."""
        return _literal(editor, f'{column}{row}', label)

    if field(WORKBOOK_JURISDICTION_ROW, 'State tax jurisdiction') != 'MO':
        raise ValueError('This diagnostic requires a literal MO jurisdiction on the selected Plan Inputs scenario.')
    if _literal(editor, 'B130', 'Opening year') != 2026:
        raise ValueError('Opening year must be 2026 for a 2027 cash settlement.')
    profile = field(PROFILE_ROW, 'Household filing profile')
    if profile not in ('Single', 'Joint'):
        raise ValueError('This Missouri diagnostic requires a literal Single or Joint filing profile.')
    count = 1 if profile == 'Single' else 2
    filing = 'Single' if count == 1 else 'MFJ'
    opening_ages = (_integer(field(8, 'Your current age'), 'Your current age', 59, 65),)
    if count == 2:
        opening_ages += (_integer(field(9, 'Spouse age'), 'Spouse age', 59, 65),)
        _integer(field(54, 'Survivor transition'), 'Survivor transition', 999, 999)
    if facts.year_end_ages != tuple(age + 1 for age in opening_ages):
        raise ValueError('Confirm the actual 2027 year-end ages and match the Plan Inputs ages to that cash year.')
    _integer(field(53, 'Plan through age'), 'Plan through age', facts.year_end_ages[0], 125)
    traditional_owner = _integer(field(97, 'Traditional owner'), 'Traditional owner', 1, count)
    balance = _dollars(field(26, 'Opening pre-tax balance'), 'Opening pre-tax balance')
    if facts.accessible_traditional > balance:
        raise ValueError('The confirmed accessible amount exceeds the traditional owner’s opening balance.')
    retirement_age = _integer(field(10, 'Retirement age'), 'Retirement age', 0, 125)
    working = facts.year_end_ages[0] < retirement_age
    if working and facts.accessible_traditional:
        raise ValueError('This ordered workbook case withholds traditional withdrawals while working.')
    rmd_age = _integer(field(67, 'Required distribution age'), 'Required distribution age', 1, 125)
    if facts.year_end_ages[traditional_owner - 1] >= rmd_age:
        raise ValueError('This Missouri diagnostic excludes required distributions.')
    _integer(field(48, 'Withdrawal order'), 'Withdrawal order', 1, 1)
    for row, label in _ZERO_FIELDS.items():
        if _number(field(row, label), label) != 0:
            raise ValueError(f'Set {label} to zero for this Missouri Plan Inputs diagnostic.')
    earners = _integer(field(11, 'Wage earners'), 'Wage earners', 1, count)
    gross_wages = _dollars(field(12, 'Gross wages'), 'Gross wages') if working else Decimal(0)
    owner_wages = (gross_wages,)
    if count == 2:
        share = Decimal(1)
        if working and earners == 2:
            share = _number(field(126, 'Primary wage share'), 'Primary wage share', largest=1)
            if not 0 < share < 1 or gross_wages == 0:
                raise ValueError('The two-earner case requires each owner’s positive wage share.')
        primary = gross_wages * share
        if primary != primary.quantize(_CENT):
            raise ValueError('The Joint wage share must allocate whole cents to each owner.')
        owner_wages = (primary, gross_wages - primary)
    bills = _dollars(field(36 if working else 37, 'Active spending budget'), 'Active spending budget') + _expenses(editor)
    owners = tuple(
        MissouriOpeningOwner(number, age, balance if number == traditional_owner else Decimal(0))
        for number, age in enumerate(opening_ages, 1)
    )
    draws = tuple(MissouriOwnerDraw(
        owner_number=owner.owner_number, opening_balance=float(owner.balance),
        accessible_balance=float(facts.accessible_traditional) if owner.owner_number == traditional_owner else 0,
        withdrawal=0,
        income=MissouriIncomeByOwner(age=age, federal_ordinary_before_social_security=float(wages),
                                    federal_qualified_dividends=0, federal_net_capital_gain=0, gross_social_security=0),
    ) for owner, age, wages in zip(owners, facts.year_end_ages, owner_wages, strict=True))
    tables = _tables(ordered['Tax_Tables'])
    year_tax = tables.for_year(2027, 0, 1, filing, facts.year_end_ages[0], facts.year_end_ages[1] if count == 2 else 0)
    primary_pay, spouse_pay = owner_wages if count == 2 else (*owner_wages, Decimal(0))
    payroll, _ = year_tax.payroll_taxes(float(primary_pay), float(spouse_pay))
    # Whole-cent wages and the reviewed four-place rates are exact on this dollar grid.
    payroll_due = Decimal(str(payroll)).quantize(Decimal('.000001'))
    income = MissouriFundingInputs(
        ordinary_income=float(gross_wages), payroll_tax=float(payroll_due),
        full_year_missouri_resident=True, standard_deduction=True, unsupported_items=(),
        confirmed_senior_owners=facts.confirmed_senior_owners,
    )
    annual = settle_missouri_2027_annual(
        policy, tables, MissouriAnnualOpening(year=2027, filing=filing, owners=owners), income, draws,
        first_owner=traditional_owner, bills_due_cents=int(bills.scaleb(2)),
    )
    return MissouriOrdered2027Settlement(digest, ordered.version, selected, owner_wages, payroll_due, traditional_owner, annual)


def settle_missouri_ordered_2027(
    source: str | Path, policy: MissouriBracketForecast, facts: MissouriOrdered2027Facts,
) -> MissouriOrdered2027Settlement:
    """Read one immutable ordered workbook and settle its admitted first cash year before returns."""
    if not isinstance(policy, MissouriBracketForecast):
        raise ValueError('Supply an explicit 2027 Missouri bracket forecast.')
    if not isinstance(facts, MissouriOrdered2027Facts):
        raise ValueError('Supply the explicit Missouri owner, eligibility and account-access facts.')
    try:
        payload = Path(source).read_bytes()
        with BytesIO(payload) as raw, closing(load_workbook(raw, read_only=True, keep_links=False)) as workbook:
            return _settle(OrderedInputWorkbook(workbook), sha256(payload).hexdigest(), policy, facts)
    except (BadZipFile, InvalidFileException, KeyError, OSError, ParseError) as error:
        raise ValueError('Could not read the required ordered Plan Inputs and federal tax tables.') from error
