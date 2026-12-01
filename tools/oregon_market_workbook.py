"""Bind the long-horizon Oregon workbook to the native market contract."""

from types import ModuleType

from openpyxl import Workbook

from native_capture import _context
from oregon_dated_settlement import CALENDAR_ID_ADDRESS, DATED_SCHEDULE, FIRST_YEAR, HOURS_ROWS, Year
from oregon_market_receipt import configure as configure_receipt
from oregon_market_runner import (
    BATCH_GATE, CONTEXT_PREFIX, POLICY_VERSION, POLICY_VERSION_CELL, RECEIPT_SHEET, SCHEMA, receipt_freshness,
)
import oregon_state_details as details
from state_catalog import NATIVE_CONTEXT


DISPLAY_FIELDS = (('Summary', 'F13'), ('Summary', 'B31'), ('Risk Results', 'B3'), ('Risk Results', 'B4'))


def _bind_receipt(model: ModuleType, years: dict[int, Year], annual_end: int, *,
                  extra_header_refs: tuple[str, ...] = ()) -> None:
    """Author the common typed schedule and inspected trial-year check."""
    columns = {key: column for key, column in years[FIRST_YEAR].columns.items() if key != 'verified'}
    configure_receipt(model, schedule_end=max(years) - FIRST_YEAR + 2, annual_end=annual_end,
                      schedule_columns=columns, extra_header_refs=extra_header_refs)


def _check_inspection(model: ModuleType) -> None:
    """Withhold the selected trial when its annual fiscal records do not match."""
    valid = model.cells['Risk_Trials']['C7']
    model.put('Risk_Trials', 'C7', f'=IF(IFERROR({RECEIPT_SHEET}!$B$5,FALSE()),{valid[1:]},0)', 'whole')


def configure_preflight(model: ModuleType, years: dict[int, Year], annual_end: int) -> None:
    """Expose the live v7 fiscal checks in the ordered, macro-free package."""
    first = years[FIRST_YEAR]
    if not first.full_horizon or not first.ordered or first.marketplace:
        raise ValueError('Use the ordered, ordinary-income Oregon full horizon.')
    worker_refs = tuple(details.selected(entry.canonical, sheet=RECEIPT_SHEET) for entry in details.WORKER_ENTRIES)
    _bind_receipt(model, years, annual_end, extra_header_refs=(details.reference('H1'), *worker_refs))
    _check_inspection(model)
    model.put('Risk_Data', 'Z2', details.PREFLIGHT_SCHEMA, 'note')


def configure(
    model: ModuleType, baseline: Workbook, years: dict[int, Year], annual_end: int,
    market_display: dict[tuple[str, str], str],
) -> None:
    """Install policy and result gates after the ordinary trial worksheets are authored."""
    if not years[FIRST_YEAR].full_horizon:
        raise ValueError('The Oregon native workbook requires the full stress-year calculation.')
    _bind_receipt(model, years, annual_end)
    model.put('Tax_Tables', 'A274', 'Oregon market policy version', 'label')
    model.put('Tax_Tables', POLICY_VERSION_CELL, POLICY_VERSION, 'note')
    model.put('Risk_Data', 'Z2', SCHEMA, 'note')
    model.put('Market_Paths', 'AL3', BATCH_GATE, 'report_caption')
    model.put('Risk_Data', 'Z1', receipt_freshness(model.cells['Risk_Data']['Z1']), 'report_caption')

    _context(model, baseline, with_state_policy=True, with_state_filing_runtime=True, with_state_catalog=True)
    formula = model.cells['Market_Paths']['BB3']
    expected = f'="{NATIVE_CONTEXT}"'
    if not formula.startswith(expected):
        raise ValueError('The Oregon compiler needs the original native assumption expression.')
    formula = f'="{CONTEXT_PREFIX}"' + formula[len(expected):]
    for worker in (row for year in HOURS_ROWS.values() for row in year):
        formula += f'&"n"&TEXT(Inputs!$B${worker},"0.00000000000000E+00")&"|"'
    formula += f'&"t"&{DATED_SCHEDULE}!{CALENDAR_ID_ADDRESS}&"|"'
    model.put('Market_Paths', 'BB3', formula, 'report_caption')

    _check_inspection(model)
    for (sheet, cell), formula in market_display.items():
        model.put(sheet, cell, formula)
    model.put('Risk_Data', 'AA4', 'Run market risk on Summary to refresh the Oregon results.', 'report_caption')
    model.put('Risk_Trials', 'A2', 'Enter a trial number to inspect it. Enter 0 to return to the main plan.',
              'report_caption')
