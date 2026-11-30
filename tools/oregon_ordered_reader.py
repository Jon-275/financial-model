"""Read the dated Oregon editor without entering the saved-market reader."""

from contextlib import closing
from math import inf, isfinite
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.workbook.workbook import Workbook

import input_order
from ordered_input_reader import OrderedInputs
import oregon_state_details as details
from risk_engine.oregon_marketplace import OregonMarketplaceCoverage
from risk_engine.oregon_projection import OregonProjectionYear
from state_catalog import OREGON_PREVIEW_SCHEMA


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


def _read(raw: Workbook, cached: Workbook | None) -> tuple[OregonProjectionYear, ...]:
    """Check immutable editor identities before reading any dated selections."""
    model = raw['Inputs']
    if (model[input_order.MARKER].value != details.VERSION or details.SHEET not in raw.sheetnames
            or raw['Risk_Data']['Z2'].value != OREGON_PREVIEW_SCHEMA):
        raise ValueError('Expected the ordered Oregon Marketplace diagnostic.')
    form = OrderedInputs(model, raw[input_order.SHEET])
    editor = raw[details.SHEET]
    if editor['H1'].value != details.VERSION:
        raise ValueError('The Oregon State Details version has changed.')
    for entry in details.ENTRIES:
        row = entry.visible
        identities = tuple(editor[f'{column}{row}'].value for column in 'ABC')
        if identities != (entry.year, entry.adult, entry.label):
            raise ValueError(f'Restore the Oregon year or adult on State Details row {row}.')
        if model[f'B{entry.canonical}'].value != details.selector(entry.canonical):
            raise ValueError(f'The Oregon calculation link to State Details row {row} has changed.')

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
        if any(members):
            if opening + elapsed < retired:
                raise ValueError('Confirm Oregon Marketplace eligibility only after retirement.')
            for covered, age, plan_row, medicare_row, premium_row in zip(
                members, (opening + elapsed, spouse + elapsed), (102, 103), (104, 105), (106, 107), strict=True,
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
        coverage = (OregonMarketplaceCoverage(year=year, primary_full_year=bool(members[0]),
                                              spouse_full_year=bool(members[1])) if any(members) else None)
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
