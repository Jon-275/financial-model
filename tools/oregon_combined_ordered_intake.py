"""Validate the real shared editor before populating the private Oregon credit path."""

from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from zipfile import ZipFile

from openpyxl import load_workbook
from openpyxl.workbook.workbook import Workbook

import oregon_combined_credit_path as path
import oregon_combined_credit_quote as quote
import oregon_combined_credit_search as search
import oregon_state_details as details
from input_order import SHEET as PLAN_INPUTS
from oregon_dated_settlement import DATED_SCHEDULE
from oregon_ordered_reader import (
    _coverage, _read_ira_literals, _validate_full_calendar, _validate_marketplace_policy, _verified_form, _whole,
)
from published_tax import FEDERAL, SCALARS
from risk_engine.scenario import ASSET_ROWS, asset_profile_start
from state_catalog import ORDERED_COMBINED_CREDIT_EDITOR as EDITOR, ORDERED_COMBINED_CREDIT_SCHEMA as SCHEMA


_INCOME_LIMIT = Decimal(quote.MAX_AMOUNT)
_UNIT = Decimal('.0001')
_ZERO_ROWS = {
    12: 'wages', 27: 'Roth balance', 31: 'HSA balance', 32: 'employee contributions',
    33: 'employer contributions', 34: 'HSA contributions', 35: 'Roth savings target',
    38: 'fixed mortgage spending', 44: 'Social Security', 46: 'tax-exempt income',
    47: 'conversions', 59: 'long-term care', 68: 'periodic withdrawals',
    116: 'undated primary credit', 117: 'undated spouse credit', 127: 'federal loss carryover',
}


@dataclass(frozen=True, slots=True)
class _Year:
    """Keep the exact annual assumptions accepted by the two-year worksheet."""

    income: Decimal
    expenses: Decimal
    actual: Decimal
    benchmark: Decimal
    covered: tuple[int, int | None]


@dataclass(frozen=True, slots=True)
class OregonCombinedIntake:
    """Carry validated facts, with the account opening confined to year one."""

    scenario: int
    filing: str
    primary_age: int
    spouse_age: int | None
    owner: int
    inflation_bps: int
    brokerage: Decimal
    ira: Decimal
    years: tuple[_Year, _Year]

    def path_overrides(self) -> dict[str, dict]:
        """Populate only editable literals. Leave the audited 2028 links intact."""
        first, second = self.years

        def annual(item: _Year, inflation: int) -> dict:
            """Carry this year's confirmed coverage, premiums and taxable receipts."""
            return {'B17': inflation, 'B21': 1, 'B22': float(item.income), 'B26': item.covered[0],
                    'B27': item.covered[1], 'B28': float(item.actual), 'B29': float(item.benchmark), 'B30': 1}

        return {quote.SHEET: annual(first, 0) | {'B16': self.filing, 'B18': self.primary_age,
                                                'B19': self.spouse_age, 'B20': self.owner},
                path.QUOTE: annual(second, self.inflation_bps),
                search.SHEET: {'B14': float(first.income), 'B15': float(first.expenses), 'B16': 0,
                               'B17': float(self.brokerage), 'B18': float(self.ira), 'B19': 0,
                               'B20': 0, 'B21': float(self.ira)},
                path.SEARCH: {'B14': float(second.income), 'B15': float(second.expenses),
                              'B18': float(self.ira), 'B19': 0},
                'Inputs': {'B4': 1, 'D136': 'OR'}}


def _exact(value: object, label: str) -> Decimal:
    """Read a finite raw number without converting through a binary operation."""
    if type(value) not in (int,float,Decimal):
        raise ValueError(f'Enter a literal number for {label}.')
    amount = Decimal(str(value))
    if not amount.is_finite() or not 0 <= amount <= _INCOME_LIMIT:
        raise ValueError(f'{label} is outside the supported range.')
    return amount


def _dollars(value: object, label: str) -> Decimal:
    """Use the certified four-decimal input domain without rounding source data."""
    amount = _exact(value,label)
    if amount != amount.quantize(_UNIT):
        raise ValueError(f'{label} exceeds the destination’s four-decimal precision.')
    return amount


def federal_inputs() -> dict[str, int | float | str]:
    """Return the federal literals and rate formulas reviewed for this scope."""
    wanted: dict[str, int | float | str] = {'B219': 1, 'B82': .5, 'B83': .26, 'B84': .28}
    wanted.update({f'B{row}': SCALARS[row][1] for row in range(231, 240)})
    for base in (6, 144):
        cumulative = Decimal(0)
        for row, (floor, slope) in enumerate(zip(FEDERAL[base], quote._FEDERAL_SLOPES, strict=True), base):
            cumulative += Decimal(slope)
            wanted[f'B{row}'] = float(cumulative)
            wanted[f'D{row}'] = f'=B{row}' if row == base else f'=B{row}-B{row-1}'
            wanted[f'E{row}'] = floor
    return wanted


def _check_policy(raw: Workbook) -> None:
    """Bind the approved federal input table and the dated Oregon amounts."""
    _validate_full_calendar(raw)
    _validate_marketplace_policy(raw)
    wanted = federal_inputs()
    table = raw['Tax_Tables']
    values = {cell.coordinate:cell.value for row in table.iter_rows(min_row=1,max_row=239,max_col=5)
              for cell in row if hasattr(cell,'coordinate') and cell.coordinate in wanted}
    for address,expected in wanted.items():
        actual = values.get(address)
        valid_type = type(actual) is str if type(expected) is str else type(actual) in (int, float)
        if not valid_type or actual != expected:
            raise ValueError(f'Restore the published federal policy at Tax_Tables!{address}.')


def _check_assets(raw: Workbook, profile: int) -> None:
    """Reject a selected brokerage or IRA sleeve whose source moves its balances."""
    grid = raw['Asset_Allocation']
    rows = tuple(tuple(_exact(grid[f'{col}{row}'].value, f'asset profile {col}{row}') for col in 'DE')
                 for row in ASSET_ROWS)
    # Published profile returns can be negative. The only eligible selected
    # rate is zero, and inactive holdings may retain any literal forecast.
    means = tuple(grid[f'B{row}'].value for row in ASSET_ROWS)
    start = asset_profile_start(profile)
    for column in 'BC':
        weights = tuple(_exact(grid[f'{column}{row}'].value,'retirement asset weight')
                        for row in range(start,start+len(ASSET_ROWS)))
        if sum(weights) != 1:
            raise ValueError('Selected retirement account weights must total 100%.')
        if any(weight and (type(mean) not in (int,float) or mean != 0 or (column == 'B' and any(yields)))
               for weight,mean,yields in zip(weights,means,rows,strict=True)):
            raise ValueError('Use a zero-return brokerage and IRA profile without brokerage yield.')


def _year(
    get: Callable[[int], object], *, elapsed: int, ages: tuple[int, int], retirement: int,
    members: tuple[int, int], joint: bool, cpi: Decimal, medical: Decimal, one_off: Decimal,
) -> _Year:
    """Price unrounded dated cash and premium assumptions from opening-year inputs."""
    year = 2026+elapsed
    coverage = _coverage(members,ages,retirement,year,get)
    if coverage is None:
        raise ValueError(f'Confirm at least one Marketplace adult for {year}.')
    adults = 2 if joint else 1
    premiums = []
    for index, age in enumerate(ages[:adults]):
        medicare = _whole(get(104+index),'Medicare start age',0,126)
        if age >= min(65,medicare):
            raise ValueError('Use a two-year path before Medicare for each participating adult.')
        plan = _whole(get(102+index),'pre-Medicare coverage',0,1)
        premium = _dollars(get(106+index),'pre-Medicare premium')
        if bool(plan) != bool(premium):
            raise ValueError('Match the pre-Medicare plan and its actual premium.')
        premiums.append(premium)
    out_of_pocket = sum(_dollars(get(first+index),'out-of-pocket health cost')
                        for first in (112,114) for index in range(adults))
    benchmark_row = 118 if all(members) else 119 if members[0] else 120
    costs = (_dollars(get(37),'retirement spending')+one_off)*cpi+(sum(premiums)+out_of_pocket)*medical
    actual = sum(value for value,covered in zip(premiums,members[:adults],strict=True) if covered)*medical
    start = _whole(get(87),'other income start age',0,125)
    stop = _whole(get(88),'other income end age',start,125)
    income = _dollars(get(52),'ordinary income')*cpi if start <= ages[0] <= stop else Decimal(0)
    return _Year(_dollars(income,f'{year} nominal income'),_dollars(costs,f'{year} nominal expenses'),
                 _dollars(actual,f'{year} eligible premium'),
                 _dollars(_dollars(get(benchmark_row),'benchmark premium')*medical,f'{year} nominal benchmark'),
                 (members[0],members[1] if joint else None))


def read_ordered_combined(raw: Workbook, *, schema: str = SCHEMA) -> OregonCombinedIntake:
    """Use the visible selected facts without trusting a workbook’s cached results."""
    required = {'Inputs', 'Risk_Data', PLAN_INPUTS, details.SHEET, DATED_SCHEDULE, 'Asset_Allocation', 'Tax_Tables'}
    if not required.issubset(raw.sheetnames):
        raise ValueError('Expected the complete ordered Oregon combined-credit intake.')
    form = _verified_form(raw,EDITOR,schema,(*details.ENTRIES,*details.IRA_CREDIT_ENTRIES))
    if raw[details.SHEET]['G17'].value != details.COMBINED_TAX_CONFIRMATION:
        raise ValueError('Restore the Oregon residency, deduction and IRA confirmation in State Details.')
    selected = _whole(form['B4'].value,'scenario number',1,3)
    col = 'DEF'[selected-1]

    def get(row: int) -> object:
        """Read the verified physical Plan Inputs cell in the chosen scenario."""
        return form[f'{col}{row}'].value

    def state(row: int) -> object:
        """Read the verified physical fact in the matching State Details column."""
        return raw[details.SHEET][f'{col}{details.BY_CANONICAL[row].visible}'].value

    filing = get(137)
    if get(136) != 'OR' or filing not in ('Single','Joint'):
        raise ValueError('Choose Oregon and a Single or Joint household on Plan Inputs.')
    _whole(form['B130'].value,'opening year',2026,2026)
    joint = filing == 'Joint'
    opening = _whole(get(8),'primary opening age',18,62)
    spouse = _whole(get(9),'spouse opening age',18,62) if joint else 0
    _whole(get(53),'end age for the two-year estimate',opening+2,opening+2)
    retirement = _whole(get(10),'already-retired age',18,opening+1)
    if joint:
        _whole(get(54),'survivor age outside the estimate',opening+2,999)
    for row,label in _ZERO_ROWS.items():
        _whole(get(row),f'{label} (must be zero)',0,0)
    _whole(get(48),'taxable-first withdrawal order',1,1)
    _whole(get(101),'detailed healthcare choice',1,1)
    _whole(form['B131'].value,'investment fee (must be zero)',0,0)
    ira_facts = _read_ira_literals(raw[details.SHEET],col,joint,get,None)
    if ira_facts[1] != opening+1 or (joint and ira_facts[2] != spouse+1):
        raise ValueError('Match each verified 2027 age to the selected opening household.')
    owner = _whole(get(97),'qualifying IRA owner',1,2 if joint else 1)
    owner_age = opening+1 if owner == 1 else spouse+1
    if owner_age < 60:
        raise ValueError('Use a qualifying IRA owner aged 60 or older in 2027.')
    for members in details.HOURS.values():
        for row in members:
            value = state(row)
            if value is not None:
                _whole(value,'Oregon assessable hours while retired',0,0)
    brokerage = _dollars(get(25),'opening brokerage cash')
    basis = _dollars(get(51),'opening brokerage basis')
    ira = _dollars(get(26),'full opening IRA')
    if brokerage != basis:
        raise ValueError('Use brokerage cash held at cost.')
    inflation = _exact(get(14),'inflation')
    if inflation > 1 or inflation*10_000 != int(inflation*10_000):
        raise ValueError('Use prior-year inflation in whole basis points through 100%.')
    raw_medical = form['B132'].value
    medical = inflation if raw_medical in (None,'') else _exact(raw_medical,'medical inflation')
    if medical > 1:
        raise ValueError('Use medical inflation through 100%.')
    one_time = {2027:Decimal(0),2028:Decimal(0)}
    for row in range(75,83):
        label,date,amount = (form[f'{column}{row}'].value for column in 'ABC')
        if all(value in (None,'') for value in (label,date,amount)):
            continue
        if not isinstance(label,str) or not label.strip() or label.startswith('='):
            raise ValueError('Give each one-time expense a literal label.')
        event_year = _whole(date,'one-time expense year',2027,2028)
        one_time[event_year] += _dollars(amount,'one-time expense')
    _check_policy(raw)
    _check_assets(raw,_whole(get(16),'retirement asset profile',1,3))
    years = []
    for offset, (year, pair) in enumerate(details.COVERAGE.items(),1):
        primary = _whole(state(pair[0]),f'{year} primary Marketplace eligibility',0,1)
        spouse_flag = _whole(state(pair[1]),f'{year} spouse Marketplace eligibility',0,1) if joint or state(pair[1]) is not None else 0
        if not joint and spouse_flag:
            raise ValueError('Leave spouse Marketplace eligibility blank or 0 for Single.')
        item = _year(get,elapsed=offset,ages=(opening+offset,spouse+offset),retirement=retirement,
                     members=(primary,spouse_flag),joint=joint,cpi=(1+inflation)**offset,
                     medical=(1+medical)**offset,one_off=one_time[year])
        if item.income+brokerage+ira > _INCOME_LIMIT:
            raise ValueError('Opening income plus available accounts exceeds the supported quote amount.')
        years.append(item)
    return OregonCombinedIntake(selected,filing,opening+1,spouse+1 if joint else None,owner,
                               int(inflation*10_000),brokerage,ira,(years[0],years[1]))


def read_intake(source: Path) -> OregonCombinedIntake:
    """Open a disposable macro-free workbook and validate the ordered facts."""
    if source.suffix.lower() != '.xlsx':
        raise ValueError('Use the disposable macro-free Oregon intake workbook.')
    with ZipFile(source) as package:
        if any('vbaproject' in name.lower() for name in package.namelist()):
            raise ValueError('Use the disposable macro-free Oregon intake workbook.')
    with closing(load_workbook(source,read_only=True,keep_links=False)) as raw:
        return read_ordered_combined(raw)


def configure(model: ModuleType) -> None:
    """Mark the dedicated scope and keep the legacy Oregon projection withheld."""
    model.put('Risk_Data','Z2',SCHEMA,'note')
    model.put('Inputs','B147','=IF(EXACT(B136,"OR"),"Use the private combined-credit intake adapter","")','note')
