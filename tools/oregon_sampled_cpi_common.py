"""Relay certified sampled Oregon funding into the common selected trial only."""

from collections.abc import Mapping
from types import ModuleType
from typing import NamedTuple

from openpyxl.utils.cell import absolute_coordinate
from openpyxl.workbook.workbook import Workbook

from funding_search import ROWS
from oregon_dated_settlement import Year
from oregon_market_runner import RECEIPT_SHEET
import oregon_later_medicare
from oregon_sampled_cpi_comparison import AUTOMATIC_SHEET, ira_observation
from oregon_shared_combined_route import STATE, Selection, _matches, withhold_incomplete
from oregon_shared_exhaustive_search import FIRST, _column
from oregon_shared_live_trial import bind_funding_sources, guard_capture_sources, report_trial_detail
from oregon_trial_medicare import SETTLED
import oregon_trial_medicare_positive


class _Period(NamedTuple):
    """Locate one selected year in the worksheet and its certified comparison."""

    year: int
    row: int
    control: str
    quote: str

    def value(self, row: int) -> str:
        """Address a certified cash value from the automatic worksheet."""
        return f"'{AUTOMATIC_SHEET}'!${self.control}${row}"

    def price(self, row: int) -> str:
        """Address the fiscal intermediate from the selected candidate quote."""
        return f"'{AUTOMATIC_SHEET}'!${self.quote}${row}"


_PERIODS = (_Period(2027, 6, 'H', 'L'), _Period(2028, 7, 'P', 'T'))
_VERIFIED = f'AND({",".join(period.value(4) for period in _PERIODS)})'
CAPTURE_CELL = 'H49'
_LINKS = {
    'Trial_Projection': {'G': 9, 'V': 17, 'W': 18, 'AT': 22, 'AV': 23, 'BC': 26, 'BD': 26, 'BE': 27},
    'Trial_Cash_Flow': {
        'H': 28, 'I': 29, 'AB': 12, 'AC': 19, 'N': 33, 'O': 30, 'P': 32, 'Q': 31,
        'AX': 20, 'F': 37, 'AR': 38,
    },
    'Trial_Healthcare': {'M': 13, 'N': 14, 'O': 11},
}
_FUNDING = {'D': 16, 'H': 17, 'I': 18, 'X': 22, 'Y': 23, 'Z': 25, 'AB': 19}


def _bank(model: ModuleType, period: _Period) -> Selection:
    """Provide the single proved proposal using the existing trial quote contract."""
    selected = Selection(period.year, trial=True)
    model.MODULES.append(selected.sheet)
    model.put(selected.sheet, 'A1', f'Oregon {period.year} certified sampled funding', 'report_title')
    model.put(selected.sheet, 'B14', f'=IF({_VERIFIED},{FIRST},"")')
    entries = {
        'B6': period.value(39),
        **{f'B{row}': period.value(source)
           for row, source in {7: 16, 8: 17, 9: 18, 10: 23, 11: 19, 12: 25}.items()},
        **{f'{_column(key)}{FIRST}': period.price(key) for key in (6, 8, 9, 38, 40, 41, 42, 43, 44, 45, 46, 47)},
    }
    for cell, source in entries.items():
        model.put(selected.sheet, cell, f'=IF(ISNUMBER($B$14),{source},"")')
    return selected


def _receipt(model: ModuleType, period: _Period, periods: str) -> None:
    """Reconcile actual common household, fiscal and payment cells before display."""
    row = period.row
    final = 1 + ROWS * (row - 5)
    deductions = 'IF(EXACT(Trial_Inputs!$B$137,"Joint"),Tax_Tables!$B$231,Tax_Tables!$B$232)'
    coverage_row = 160 + 2 * (row - 6)
    checks = [
        _VERIFIED, f'Trial_Inputs!$B$70={periods}', 'EXACT(Trial_Inputs!$B$136,"OR")',
        'EXACT(Trial_Inputs!$B$137,Inputs!$B$137)',
        _matches('Trial_Inputs!$B$97', 'Inputs!$B$97'),
        f'Trial_Projection!$B${row}={period.year}',
        f'EXACT(Trial_Projection!$CH${row},{period.price(16)})',
        f'EXACT(Trial_Cash_Flow!$AM${row},"OK")',
        f'EXACT(Trial_Cash_Flow!$L${row},{period.value(39)})',
        _matches(f'Trial_Cash_Flow!$D${row}', f'({period.value(15)}+{period.value(38)})'),
        _matches(f'Trial_Projection!$AL${row}', f'({deductions}*{period.value(10)})'),
        _matches(f'Trial_Projection!$AK${row}', period.price(6)),
        *(_matches(f'Trial_Inputs!$B${number}', f'Inputs!$B${number}')
          for number in range(coverage_row, coverage_row + 2)),
        *(_matches(f'Trial_Healthcare!${letter}${row}', f'Trial_Inputs!$B${coverage_row + offset}')
          for offset, letter in enumerate('UV')),
        *(_matches(f'{sheet}!${col}${row}', period.value(source))
          for sheet, fields in _LINKS.items() for col, source in fields.items()),
        *(_matches(f'Trial_Funding_Calc!${col}${final}', period.value(source))
          for col, source in _FUNDING.items()),
    ]
    outcome = f'=IFERROR(IF({_VERIFIED},AND({",".join(checks)}),FALSE()),FALSE())'
    model.put(AUTOMATIC_SHEET, f'{period.control}48', outcome)


def capture_check_formula(final: int) -> str:
    """Require the actual dated cash and policy rows for a selected trial."""
    periods = 'Trial_Inputs!$B$70'
    status = f'Trial_Cash_Flow!$AM$5:$AM${final}'
    active_status = f'Trial_Cash_Flow!$AM$5:INDEX({status},MAX(1,MIN({periods},{final - 4})))'
    checks = (
        STATE, 'Market_Paths!$J$3="OK"', f'{RECEIPT_SHEET}!$B$5',
        *(period.value(48) for period in _PERIODS), SETTLED,
        f'AND({periods}>=4,{periods}<={final - 4})',
        f'COUNTIF({active_status},"OK")={periods}',
    )
    return f'=IFERROR(AND({",".join(checks)}),FALSE())'


def configure(
    model: ModuleType, baseline: Workbook, *,
    medicare: Year | None = None, later_medicare: Mapping[int, Year] | None = None,
    retirement_release: bool = False,
) -> None:
    """Populate the common ledger while capture and native packaging remain closed."""
    selections = (_bank(model, _PERIODS[0]), _bank(model, _PERIODS[1]))
    bind_funding_sources(model, selections)
    model.put('Trial_Cash_Flow', 'AX4', 'Oregon retirement-income credit', 'header')
    for period, selected in zip(_PERIODS, selections, strict=True):
        ready = f'AND({STATE},{selected.ready()})'
        model.put('Trial_Cash_Flow', f'AX{period.row}', f'=IF({ready},{selected.work(8)},"")', 'cents')
        _receipt(model, period, 'Market_Paths!$D$3' if medicare is not None else '3')
    ready = None
    if medicare is not None:
        active = _PERIODS[-1]
        zero = f'AND({_VERIFIED},{active.value(27)}=0,ISNUMBER({active.value(27)}))'
        return_check = ira_observation('Market_Paths!$AB$9')
        oregon_trial_medicare_positive.configure(
            model, selections[-1], medicare, return_check=return_check, sampled_prior=(active.value(9), zero),
            explicit_ira_decision=retirement_release, preview_labels=not retirement_release,
        )
        ready = oregon_trial_medicare_positive.PRICED
    later = None if later_medicare is None else oregon_later_medicare.configure(model, later_medicare, trial=True)
    if medicare is not None:
        final = max(later) if later else 8
        model.put(AUTOMATIC_SHEET, 'A49', 'Complete selected cash path', 'label')
        model.put(AUTOMATIC_SHEET, CAPTURE_CELL, capture_check_formula(final))
        capture_ready = f"'{AUTOMATIC_SHEET}'!{absolute_coordinate(CAPTURE_CELL)}"
        guard_capture_sources(model, capture_ready)
        if not retirement_release:
            report_trial_detail(model, ready=capture_ready)
    withhold_incomplete(model, baseline, scope='live trial', medicare_ready=ready, later_medicare=later)
