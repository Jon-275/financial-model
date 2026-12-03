"""Read the dated Oregon editor without entering the saved-market reader."""

from collections import defaultdict
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from math import inf, isfinite
from pathlib import Path
from types import ModuleType

from openpyxl import load_workbook
from openpyxl.workbook.workbook import Workbook
from openpyxl.worksheet._read_only import ReadOnlyWorksheet

import input_order
from ordered_input_reader import OrderedInputs
from oregon_dated_settlement import (
    DATED_SCHEDULE, MARKETPLACE_BASIS, MARKETPLACE_BASIS_ADDRESS, configure as author_dated_schedule, full_horizon_calendar,
)
from oregon_market_receipt import SHEET as RECEIPT_SHEET
from oregon_market_runner import ORDERED_SCHEMA
import oregon_state_details as details
import oregon_retirement_credit_admission as retirement_credit
from risk_engine.oregon_marketplace import OregonMarketplaceCoverage, _PUBLISHED_BANDS, _PUBLISHED_GUIDELINE
from risk_engine.oregon_projection import OregonProjectionYear
from risk_engine.scenario import _allocation
from state_catalog import ORDERED_NATIVE_EDITOR, ORDERED_NATIVE_SCHEMA, ORDERED_PREVIEW_EDITOR, ORDERED_PREVIEW_SCHEMA
from state_catalog import (
    KANSAS_MARKETPLACE_EDITOR, KANSAS_MARKETPLACE_TRIAL_SCHEMA,
    ORDERED_MARKETPLACE_NATIVE_EDITOR, ORDERED_MARKETPLACE_NATIVE_SCHEMA, ORDERED_MARKETPLACE_PREVIEW_EDITOR,
    ORDERED_MARKETPLACE_PREVIEW_SCHEMA, ORDERED_RETIREMENT_GUARD_EDITOR, ORDERED_RETIREMENT_GUARD_SCHEMA, OREGON_PREVIEW_SCHEMA,
    ORDERED_IRA_CREDIT_PREVIEW_EDITOR, ORDERED_IRA_CREDIT_PREVIEW_SCHEMA,
)


def _number(value: object, label: str, minimum: float, maximum: float) -> float:
    """Accept only numeric finite values in the declared range."""
    if type(value) not in (int, float) or not isfinite(value) or not minimum <= value <= maximum:
        raise ValueError(f'Enter a numeric {label} in the supported range.')
    return float(value)


def _whole(value: object, label: str, minimum: int, maximum: int) -> int:
    """Require a literal whole scenario or household value."""
    number = _number(value, label, minimum, maximum)
    if not number.is_integer():
        raise ValueError(f'Enter a whole {label}.')
    return int(number)


def _verified_form(raw: Workbook, version: str, schema: str, entries: tuple[details.Entry, ...]) -> OrderedInputs:
    """Check immutable editor identities before reading any dated selections."""
    model = raw['Inputs']
    if (model[input_order.MARKER].value != version or details.SHEET not in raw.sheetnames
            or raw['Risk_Data']['Z2'].value != schema):
        raise ValueError('Expected the matching ordered Oregon diagnostic.')
    form = OrderedInputs(model, raw[input_order.SHEET])
    editor = raw[details.SHEET]
    if editor['H1'].value != version:
        raise ValueError('The Oregon State Details version has changed.')
    for entry in entries:
        row = entry.visible
        identities = tuple(editor[f'{column}{row}'].value for column in 'ABC')
        if identities != (entry.year, entry.adult, entry.label):
            raise ValueError(f'Restore the Oregon year or adult on State Details row {row}.')
        if model[f'B{entry.canonical}'].value != details.selector(entry.canonical):
            raise ValueError(f'The Oregon calculation link to State Details row {row} has changed.')
    return form


def _coverage(
    members: tuple[float, ...], ages: tuple[int, int], retirement: int, year: int,
    scenario: Callable[[int], object],
) -> OregonMarketplaceCoverage | None:
    """Check literal eligibility against that year's ages, jobs and premiums."""
    if any(members):
        if ages[0] < retirement:
            raise ValueError('Confirm Oregon Marketplace eligibility only after retirement.')
        for covered, age, plan_row, medicare_row, premium_row in zip(
            members, ages, (102, 103), (104, 105), (106, 107), strict=True,
        ):
            if covered:
                medicare = _whole(scenario(medicare_row), 'Medicare start age', 0, 126)
                if not 18 <= age < min(65, medicare):
                    raise ValueError('Confirm Oregon Marketplace eligibility before Medicare and age 65.')
                _whole(scenario(101), 'detailed healthcare choice 1', 1, 1)
                _whole(scenario(plan_row), 'Marketplace coverage code 1', 1, 1)
                if _number(scenario(premium_row), 'Marketplace enrollment premium', 0, inf) == 0:
                    raise ValueError('Enter a positive Marketplace enrollment premium.')
        benchmark = 118 if all(members) else 119 if members[0] else 120
        if _number(scenario(benchmark), 'Marketplace benchmark premium', 0, inf) == 0:
            raise ValueError('Enter a positive Marketplace benchmark premium.')
    return (OregonMarketplaceCoverage(year=year, primary_full_year=bool(members[0]),
                                      spouse_full_year=bool(members[1])) if any(members) else None)


def _read(raw: Workbook, cached: Workbook | None) -> tuple[OregonProjectionYear, ...]:
    """Read the admitted two-year Marketplace facts."""
    form = _verified_form(raw, details.VERSION, OREGON_PREVIEW_SCHEMA, details.ENTRIES)
    editor = raw[details.SHEET]

    selected = _whole(form['B4'].value, 'scenario number', 1, 3)
    column = 'DEF'[selected - 1]

    def scenario(row: int) -> object:
        """Read the selected Plan Inputs literal through the verified link."""
        value = form[f'{column}{row}'].value
        if cached is not None and cached['Inputs'][f'B{row}'].value != value:
            raise ValueError(f'Recalculate the saved Oregon Plan Inputs value at row {row}.')
        return value

    jurisdiction, filing = scenario(136), scenario(137)
    if jurisdiction != 'OR' or filing not in ('Single', 'Joint'):
        raise ValueError('Choose Oregon and a Single or Joint household on Plan Inputs.')
    _whole(form['B130'].value, 'opening year', 2026, 2026)
    opening = _whole(scenario(8), 'opening age', 0, 70)
    end = _whole(scenario(53), 'end age', opening + 1, min(opening + 2, 71))
    joint = filing == 'Joint'
    spouse = _whole(scenario(9), 'spouse age', 0, 71 - (end - opening)) if joint else 0
    owner = _whole(scenario(97), 'traditional account owner', 1, 2 if joint else 1)
    retired = _whole(scenario(10), 'retirement age', 0, 125)
    workers = _whole(scenario(11), 'number of employees', 1, 2) if joint else 1
    wages = _number(scenario(12), 'wage amount', 0, inf) if retired > opening + 1 else 0.
    growth = _number(scenario(13), 'wage growth', -1, inf) if wages else 0.
    primary_share = _number(scenario(126), 'primary wage share', 0, 1) if workers == 2 else 1.

    if cached is not None:
        active = {4: selected, 8: opening, 9: spouse, 10: retired, 53: end, 130: 2026, 136: 'OR', 137: filing}
        if (cached['Inputs']['B147'].value != 'OK'
                or any(cached['Inputs'][f'B{row}'].value != value
                       for row, value in active.items() if joint or row != 9)):
            raise ValueError('Recalculate the ordered Oregon plan to verify its saved setup.')

    def state_input(row: int, label: str, high: int, *, required: bool) -> float:
        """Read a physical State Details literal and verify its saved calculation."""
        entry = details.BY_CANONICAL[row]
        value = editor[f'{column}{entry.visible}'].value
        result = 0. if value is None and not required else _number(value, label, 0, high)
        if not required and result != 0:
            raise ValueError(f'Clear {label} for this adult and year.')
        if cached is not None and cached['Inputs'][f'B{row}'].value != result:
            raise ValueError(f'Recalculate the saved Oregon {label}.')
        return result

    facts = []
    for elapsed, (year, rows) in enumerate(details.COVERAGE.items(), 1):
        if opening + elapsed > end:
            break
        members = tuple(state_input(row, f'{adult} Marketplace eligibility', 1, required=required)
                        for row, adult, required in zip(rows, ('primary', 'spouse'), (True, joint), strict=True))
        if any(value not in (0, 1) for value in members):
            raise ValueError('Confirm Marketplace eligibility with a literal 0 or 1.')
        coverage = _coverage(members, (opening + elapsed, spouse + elapsed), retired, year, scenario)
        working = opening + elapsed < retired and wages > 0 and growth > -1
        primary_hours, spouse_hours = (
            state_input(row, f'{adult} assessable hours', 8784, required=working and has_wages)
            for row, adult, has_wages in zip(details.HOURS[year], ('primary', 'spouse'),
                                            (primary_share > 0, primary_share < 1), strict=True)
        )
        if cached is not None:
            row = elapsed + 5
            health = cached['Healthcare']
            if (health[f'A{row}'].value, health[f'U{row}'].value, health[f'V{row}'].value) != (year, *members):
                raise ValueError(f'Recalculate the saved Oregon coverage for {year}.')
            if cached['Cash_Flow'][f'L{row}'].value not in ('Funded', 'Unfunded'):
                raise ValueError(f'The saved Oregon funding row for {year} is unavailable.')
        facts.append(OregonProjectionYear(year=year, primary_hours=primary_hours, spouse_hours=spouse_hours,
                                          primary_deferral_share=float(owner == 1), aca_eligible=any(members),
                                          marketplace_coverage=coverage))
    return tuple(facts)


def read_details(path: Path, *, require_calculated: bool = True) -> tuple[OregonProjectionYear, ...]:
    """Read the versioned raw facts and optionally require matching saved calculation cells."""
    with closing(load_workbook(path, read_only=True, data_only=False)) as raw:
        if require_calculated:
            with closing(load_workbook(path, read_only=True, data_only=True)) as cached:
                return _read(raw, cached)
        return _read(raw, None)


@dataclass(frozen=True, slots=True)
class OregonMarketPreflight:
    """Retain the literal worker pairs and the approved fiscal interval."""

    selected: int
    filing: str
    base_through_year: int
    stress_through_year: int
    hours: tuple[tuple[float, float], ...]
    calendar_identity: str
    coverage: tuple[OregonMarketplaceCoverage | None, ...] = ()
    ira_literals: tuple[int | None, ...] = ()


def _validate_full_calendar(raw: Workbook) -> None:
    """Compare the input schedule's complete literal columns to the v7 source."""
    expected = ModuleType('ordered_oregon_calendar')
    expected.MODULES = []
    expected.cells = defaultdict(dict)

    def put(sheet: str, address: str, value: object, _style: str | None = None) -> None:
        """Retain the exact source values without a workbook calculation."""
        expected.cells[sheet][address] = value

    expected.put = put
    author_dated_schedule(expected, full_horizon=True)
    literals = {address: value for address, value in expected.cells[DATED_SCHEDULE].items()
                if not (isinstance(value, str) and value.startswith('='))}
    observed = {
        cell.coordinate: cell.value for row in raw[DATED_SCHEDULE].iter_rows()
        for cell in row if hasattr(cell, 'coordinate') and cell.coordinate in literals
    }
    for address, wanted in literals.items():
        actual = observed.get(address)
        if actual != wanted or type(actual) is bool:
            raise ValueError(f'Restore the Oregon fiscal policy at {DATED_SCHEDULE}!{address}.')


def _validate_marketplace_policy(raw: Workbook) -> None:
    """Reject substituted federal guidelines or contribution inputs before reading coverage."""
    tax = raw['Tax_Tables']
    guideline = {'A214': 2026, 'A215': 2027,
                 'B215': _PUBLISHED_GUIDELINE['Single'], 'C215': _PUBLISHED_GUIDELINE['MFJ']}
    bands = {f'{column}{row}': value for row, band in enumerate(_PUBLISHED_BANDS, 221)
             for column, value in zip('ABCD', band, strict=True)}
    for address, wanted in (guideline | bands).items():
        cell = tax[address]
        if type(cell.value) not in (int, float) or cell.value != wanted:
            raise ValueError(f'Restore the Oregon Marketplace policy at Tax_Tables!{address}.')


def _read_ira_literals(editor: ReadOnlyWorksheet, column: str, joint: bool,
                       scenario: Callable[[int], object], cached: Workbook | None) -> tuple[int | None, ...]:
    """Validate the physical IRA classification and first cash year's ages."""
    actual = [editor[f'{column}{entry.visible}'].value for entry in details.IRA_CREDIT_ENTRIES]
    confirmation = _whole(actual[0], 'qualifying IRA confirmation', 1, 1)
    primary = _whole(actual[1], 'primary December 31, 2027 age', 0, 120)
    opened = _whole(scenario(8), 'opening age before the IRA calculation', 18, 104)
    if primary not in (opened, opened+1):
        raise ValueError('Confirm the primary December 31, 2027 Oregon age.')
    spouse = None if not joint and actual[2] is None else _whole(actual[2], 'spouse December 31, 2027 age', 0, 120)
    spouse_opening = _whole(scenario(9), 'spouse opening age', 0, 120) if joint else 0
    if (joint and spouse not in (spouse_opening, spouse_opening+1)) or (not joint and spouse not in (None, 0)):
        raise ValueError('Confirm the spouse December 31, 2027 Oregon age.')
    ordinary = _number(scenario(52), 'ordinary nonpension income', 0, inf)
    ordinary_confirmation = None if actual[3] is None else _whole(actual[3], 'nonpension cash confirmation', 0, 1)
    if ordinary and (ordinary_confirmation != 1 or scenario(86) != 1):
        raise ValueError('Confirm fully taxable nonpension cash for Oregon other income.')
    _whole(scenario(97), 'qualifying IRA owner', 1, 2 if joint else 1)
    if any(scenario(row) != 0 for row in (27, 31, 34, 35, 44, 46, 47, 68, 127)):
        raise ValueError('Use the Oregon IRA estimate without HSA, Roth, Social Security, conversion or loss facts.')
    if scenario(25) != scenario(51):
        raise ValueError('Use Oregon brokerage cash held at cost.')
    facts = (confirmation, primary, spouse, ordinary_confirmation)
    if cached is not None and any(
        cached['Inputs'][f'B{row}'].value != (0 if value is None else value)
        for row, value in zip(details.IRA_CREDIT_ROWS, facts, strict=True)
    ):
        raise ValueError('Recalculate the selected Oregon IRA and age facts.')
    return facts


def _read_market_preflight(raw: Workbook, cached: Workbook | None, version: str, schema: str, *,
                           allow_matching: bool = False, marketplace: bool = False) -> OregonMarketPreflight:
    """Bind exact physical worker hours to active and stress year coverage."""
    entries = details.ENTRIES if marketplace else details.WORKER_ENTRIES
    ira_credit = version == ORDERED_IRA_CREDIT_PREVIEW_EDITOR
    if ira_credit:
        entries = (*entries, *details.IRA_CREDIT_ENTRIES)
    form = _verified_form(raw, version, schema, entries)
    _validate_full_calendar(raw)
    native_marketplace = marketplace and version in details.NATIVE_MARKETPLACE_VERSIONS
    if native_marketplace and raw[DATED_SCHEDULE][MARKETPLACE_BASIS_ADDRESS].value != MARKETPLACE_BASIS:
        raise ValueError('Restore the Oregon Marketplace forecast basis.')
    selected = _whole(form['B4'].value, 'scenario number', 1, 3)
    column = 'DEF'[selected - 1]

    def scenario(row: int) -> object:
        """Read a scoped plan literal and compare its saved relay."""
        value = form[f'{column}{row}'].value
        if cached is not None and cached['Inputs'][f'B{row}'].value != value:
            raise ValueError(f'Recalculate the saved Oregon Plan Inputs value at row {row}.')
        return value

    state, filing = scenario(136), scenario(137)
    if state != 'OR' or filing not in ('Single', 'Joint'):
        raise ValueError('Choose Oregon and a Single or Joint household.')
    opened = _whole(form['B130'].value, 'opening year', 2026, 2026)
    opening_age = _whole(scenario(8), 'opening age', 18, 104)
    end_age = _whole(scenario(53), 'end age', opening_age + 1, 105)
    retirement_age = _whole(scenario(10), 'retirement age', 0, opening_age + 3)
    joint = filing == 'Joint'
    workers = _whole(scenario(11), 'number of workers', 1, 2) if joint else 1
    share = _number(scenario(126), 'primary wage share', 0, 1) if workers == 2 else 1.
    wages = _number(scenario(12), 'wage amount', 0, inf) if retirement_age > opening_age + 1 else 0.
    growth = _number(scenario(13), 'wage growth', -1, inf) if wages else 0.
    for credit_row in ((116, 117) if joint or marketplace else (116,)):
        _whole(scenario(credit_row), 'Marketplace credit (0 in this preflight)', 0, 0)
    if cached is not None:
        # B147 is a saved formula result. Its scoped literals may have changed
        # since that formula was last calculated.
        for row in (14, 25, 27, 34, 35, 44, 46, 47, 48, 51, 52, 68, 127, *((9, 54) if joint else ())):
            scenario(row)
        profiles = {row: _whole(scenario(row), 'investment profile', 1, 3) for row in (15, 16)}
        fee = _number(form['B131'].value, 'annual investment fee', 0, 1)
        if cached['Inputs']['B131'].value != fee:
            raise ValueError('Recalculate the saved Oregon Plan Inputs investment fee.')
        # Reprice the at-cost sleeve from the editable allocations. Cached
        # computed return and yield cells alone cannot prove that scope.
        _allocation(raw, {**profiles, 131: fee, **dict.fromkeys((17, 18, 63, 64, 65, 66), 0.)})

    editor = raw[details.SHEET]
    pairs = []
    typed_hours: list[float | str] = []
    for offset, (year, rows) in enumerate(details.HOURS.items(), 1):
        working = opening_age + offset < retirement_age and wages > 0 and growth > -1
        pair = []
        for row, employed in zip(rows, (share > 0, share < 1), strict=True):
            field = details.BY_CANONICAL[row]
            value = editor[f'{column}{field.visible}'].value
            label = f'{year} {field.adult.lower()} assessable hours'
            required = working and employed
            hours = 0. if value is None and not required else _number(value, label, 0, 8784)
            if not required and hours:
                raise ValueError(f'Clear {label} when this adult has no wages.')
            if cached is not None and cached['Inputs'][f'B{row}'].value != hours:
                raise ValueError(f'Recalculate the saved Oregon {label}.')
            pair.append(hours)
            typed_hours.append('b' if value is None else hours)
        pairs.append((pair[0], pair[1]))
    coverage = []
    typed_coverage: list[float | str] = []
    if marketplace:
        _validate_marketplace_policy(raw)
        spouse_age = _whole(scenario(9), 'spouse opening age', 18, 120) if joint else 0
        for index, age in enumerate((opening_age, spouse_age) if joint else (opening_age,)):
            medicare = _whole(scenario(104 + index), 'Medicare start age', 0, 126)
            if age + 3 < min(65, medicare):
                raise ValueError('Use Marketplace eligibility ending by 2028 for both adults.')
            if scenario(101) == 1 and medicare < 126 and medicare <= age + 105 - opening_age:
                premiums = tuple(0 if value is None else _number(value, 'Medicare premium', 0, inf)
                                 for value in map(scenario, (108 + index, 110 + index)))
                if not any(premiums):
                    raise ValueError('Enter Medicare costs through the required stress years.')
        for offset, (year, rows) in enumerate(details.COVERAGE.items(), 1):
            members = []
            for canonical, required in zip(rows, (True, joint), strict=True):
                entry = details.BY_CANONICAL[canonical]
                value = editor[f'{column}{entry.visible}'].value
                label = f'{year} {entry.adult.lower()} Marketplace eligibility'
                flag = 0 if value is None and not required else _whole(value, label, 0, 1)
                if not required and flag:
                    raise ValueError('Leave spouse Marketplace eligibility blank or 0 for Single.')
                if cached is not None and cached['Inputs'][f'B{canonical}'].value != flag:
                    raise ValueError(f'Recalculate the saved Oregon {label}.')
                members.append(flag)
                typed_coverage.append('b' if value is None else flag)
            coverage.append(_coverage(tuple(members), (opening_age + offset, spouse_age + offset),
                                      retirement_age, year, scenario))
    ira_literals = _read_ira_literals(editor, column, joint, scenario, cached) if ira_credit else ()
    if version == ORDERED_RETIREMENT_GUARD_EDITOR:
        if any(scenario(row) != 0 for row in (34, 44, 46, 47, 52, 127)) or scenario(25) != scenario(51):
            raise ValueError('Use the guarded ordinary-income Oregon facts for this retirement-income credit check.')
        if editor[retirement_credit.STATUS_CELL].value != retirement_credit.worksheet_check():
            raise ValueError('Restore the Oregon retirement-income credit calculation.')
        owner = _whole(scenario(97), 'traditional account owner', 1, 2 if joint else 1)
        owner_age = opening_age if owner == 1 else _whole(scenario(9), 'spouse opening age', 18, 120)
        bound = retirement_credit.RetirementCreditAdmission(
            opening_age=opening_age, opening_owner_age=owner_age, retirement_age=retirement_age, joint=joint,
            opening_balance=_number(scenario(26), 'opening traditional balance', 0, inf),
            wages=_number(scenario(12), 'gross wages', 0, inf),
            wage_growth=_number(scenario(13), 'annual wage growth', -1, inf),
            employee_deferral=_number(scenario(32), 'employee deferral', 0, inf),
            employer_deposit=_number(scenario(33), 'employer deposit', 0, inf),
        )
        if not retirement_credit.credit_excluded(bound):
            raise ValueError(retirement_credit.MESSAGE)
    if cached is not None:
        receipt = cached[RECEIPT_SHEET]
        active = cached['Inputs']
        columns = 'NOPQRSTUVW' if native_marketplace else 'NOPQRSTUV' if marketplace or ira_credit else 'NOPQR'
        if native_marketplace:
            typed_coverage.append('t' + MARKETPLACE_BASIS)
        if ira_credit:
            typed_coverage.extend('b' if value is None else value for value in ira_literals)
        bound_fields = tuple(receipt[f'{col}6'].value for col in columns)
        statuses = ('missing', 'matching') if allow_matching else ('missing',)
        if (active['B4'].value != selected or active['B130'].value != opened or active['B147'].value != 'OK'
                or receipt['B2'].value is not True or receipt['B5'].value is not True
                or receipt['B3'].value not in statuses
                or bound_fields != ('t' + version, *typed_hours, *typed_coverage)):
            raise ValueError('Recalculate the ordered Oregon fiscal preflight.')
    return OregonMarketPreflight(selected, filing, opened + end_age - opening_age, opened + 105 - opening_age,
                                 tuple(pairs), full_horizon_calendar().identity, tuple(coverage), ira_literals)


def read_ordered_market_facts(raw: Workbook, cached: Workbook | None,
                              *, shared: bool = False) -> OregonMarketPreflight:
    """Read the exact ordered native identity, worker facts and fiscal schedule."""
    version, schema = ((ORDERED_NATIVE_EDITOR, ORDERED_NATIVE_SCHEMA) if shared else
                       (details.NATIVE_VERSION, ORDERED_SCHEMA))
    return _read_market_preflight(raw, cached, version, schema, allow_matching=True)


def read_catalog_oregon_facts(raw: Workbook, cached: Workbook | None) -> OregonMarketPreflight:
    """Verify the active Oregon identity and live receipt in the shared preview."""
    return _read_market_preflight(raw, cached, ORDERED_PREVIEW_EDITOR, ORDERED_PREVIEW_SCHEMA)


def read_catalog_marketplace_facts(raw: Workbook, cached: Workbook | None, *,
                                   with_kansas: bool = False) -> OregonMarketPreflight:
    """Check actual active and stress inputs for the shared Marketplace preview."""
    editor, schema = ((KANSAS_MARKETPLACE_EDITOR, KANSAS_MARKETPLACE_TRIAL_SCHEMA) if with_kansas else
                      (ORDERED_MARKETPLACE_PREVIEW_EDITOR, ORDERED_MARKETPLACE_PREVIEW_SCHEMA))
    return _read_market_preflight(raw, cached, editor, schema, marketplace=True)


def read_catalog_marketplace_native_facts(raw: Workbook, cached: Workbook | None) -> OregonMarketPreflight:
    """Require the exact coverage-aware writer and forecast basis in a saved workbook."""
    return _read_market_preflight(raw, cached, ORDERED_MARKETPLACE_NATIVE_EDITOR,
                                  ORDERED_MARKETPLACE_NATIVE_SCHEMA, allow_matching=True, marketplace=True)


def read_catalog_retirement_guard_facts(raw: Workbook, cached: Workbook | None) -> OregonMarketPreflight:
    """Require independently sufficient evidence that a retirement credit is unavailable."""
    return _read_market_preflight(raw, cached, ORDERED_RETIREMENT_GUARD_EDITOR,
                                  ORDERED_RETIREMENT_GUARD_SCHEMA, marketplace=True)


def read_catalog_ira_credit_facts(raw: Workbook, cached: Workbook | None) -> OregonMarketPreflight:
    """Verify the explicit non-ACA private IRA mode and receipt before reconciliation."""
    return _read_market_preflight(raw, cached, ORDERED_IRA_CREDIT_PREVIEW_EDITOR, ORDERED_IRA_CREDIT_PREVIEW_SCHEMA)


def read_market_preflight(path: Path, *, require_calculated: bool = True) -> OregonMarketPreflight:
    """Read ordinary-income layout facts without admitting a saved market batch."""
    version, schema = details.MARKET_PREFLIGHT_VERSION, details.PREFLIGHT_SCHEMA
    with closing(load_workbook(path, read_only=True, data_only=False)) as raw:
        if require_calculated:
            with closing(load_workbook(path, read_only=True, data_only=True)) as cached:
                return _read_market_preflight(raw, cached, version, schema)
        return _read_market_preflight(raw, None, version, schema)
