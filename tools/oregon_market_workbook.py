"""Bind the long-horizon Oregon workbook to the native market contract."""

from types import ModuleType

from openpyxl import Workbook

from native_capture import _context
from oregon_dated_settlement import CALENDAR_ID_ADDRESS, DATED_SCHEDULE, FIRST_YEAR, HOURS_ROWS, Year
from oregon_market_receipt import configure as configure_receipt
from oregon_market_runner import (
    BATCH_GATE, CONTEXT_PREFIX, ORDERED_CONTEXT_PREFIX, ORDERED_SCHEMA, POLICY_VERSION, POLICY_VERSION_CELL,
    RECEIPT_SHEET, SCHEMA, ordered_receipt_refs, receipt_freshness, receipt_inspection,
)
import oregon_state_details as details
import state_catalog


DISPLAY_FIELDS = (('Summary', 'F13'), ('Summary', 'B31'), ('Risk Results', 'B3'), ('Risk Results', 'B4'))


def _bind_receipt(model: ModuleType, years: dict[int, Year], annual_end: int, *,
                  extra_header_refs: tuple[str, ...] = (), state_scoped: bool = False) -> None:
    """Author the common typed schedule and inspected trial-year check."""
    columns = {key: column for key, column in years[FIRST_YEAR].columns.items() if key != 'verified'}
    configure_receipt(model, schedule_end=max(years) - FIRST_YEAR + 2, annual_end=annual_end,
                      schedule_columns=columns, extra_header_refs=extra_header_refs, state_scoped=state_scoped)


def _check_inspection(model: ModuleType, *, state_scoped: bool = False, stable_benefits: bool = False) -> None:
    """Withhold the selected trial when its annual fiscal records do not match."""
    valid = model.cells['Risk_Trials']['C7']
    if stable_benefits:
        # The path selector runs before the trial inputs have been refreshed.
        active = 'AND(EXACT(Inputs!$B$136,"OR"),OR(Inputs!$B$44>0,Trial_Inputs!$B$44>0))'
        matching = 'AND(Trial_Inputs!$B$44=Inputs!$B$44,Trial_Inputs!$B$45=Inputs!$B$45)'
        valid = f'=IF(IF({active},{matching},TRUE()),{valid[1:]},0)'
    model.put('Risk_Trials', 'C7', receipt_inspection(valid, shared=state_scoped), 'whole')


def configure_preflight(model: ModuleType, years: dict[int, Year], annual_end: int, *,
                        shared: bool = False, marketplace: bool = False, credit_guard: bool = False,
                        ira_credit: bool = False, combined_editor: str | None = None) -> None:
    """Expose the live v7 fiscal checks in the ordered, macro-free package."""
    first = years[FIRST_YEAR]
    if (not first.full_horizon or not first.ordered or first.marketplace != marketplace
            or first.ira_credit != ira_credit or ((marketplace or ira_credit) and not shared)):
        raise ValueError('Use the matching ordered Oregon full-horizon diagnostic.')
    if combined_editor is not None and not marketplace:
        raise ValueError('The native Marketplace header requires dated coverage.')
    typed_marketplace = combined_editor is not None
    refs = ordered_receipt_refs(marketplace=typed_marketplace, combined_editor=combined_editor)
    if marketplace and not typed_marketplace:
        refs += tuple(details.selected(row, sheet=RECEIPT_SHEET) for rows in details.COVERAGE.values() for row in rows)
    if ira_credit and combined_editor is None:
        refs += tuple(details.selected(row, sheet=RECEIPT_SHEET) for row in details.IRA_CREDIT_ROWS)
    _bind_receipt(model, years, annual_end, extra_header_refs=refs, state_scoped=shared)
    _check_inspection(model, state_scoped=shared, stable_benefits=first.stable_benefits)
    if credit_guard and not marketplace:
        raise ValueError('Use the shared Marketplace preflight for the retirement-income credit guard.')
    schema = (state_catalog.ORDERED_IRA_CREDIT_PREVIEW_SCHEMA if ira_credit else
              state_catalog.ORDERED_RETIREMENT_GUARD_SCHEMA if credit_guard else
              state_catalog.ORDERED_MARKETPLACE_PREVIEW_SCHEMA if marketplace else
              state_catalog.ORDERED_PREVIEW_SCHEMA if shared else details.PREFLIGHT_SCHEMA)
    model.put('Risk_Data', 'Z2', schema, 'note')
    if shared:
        for sheet, cell in (('Market_Paths', 'AL3'), ('Summary', 'B31'), ('Risk Results', 'B3'), ('Risk_Data', 'AA4')):
            model.put(sheet, cell, state_catalog.ORDERED_PREVIEW_MARKET_DISABLED, 'report_caption')


def configure(
    model: ModuleType, baseline: Workbook, years: dict[int, Year], annual_end: int,
    market_display: dict[tuple[str, str], str], *, ordered: bool = False, shared: bool = False,
    marketplace: bool = False, kansas: bool = False, kansas_invested: bool = False,
) -> None:
    """Install policy and result gates after the ordinary trial worksheets are authored."""
    first = years[FIRST_YEAR]
    if (not first.full_horizon or first.marketplace != marketplace or first.ordered != ordered
            or (shared and not ordered) or (marketplace and not shared) or (kansas and not marketplace)
            or (kansas_invested and not kansas)):
        raise ValueError('The Oregon native workbook requires the full stress-year calculation.')
    _bind_receipt(model, years, annual_end,
                  extra_header_refs=ordered_receipt_refs(marketplace=marketplace) if ordered else (),
                  state_scoped=shared)
    model.put('Tax_Tables', 'A274', 'Oregon market policy version', 'label')
    model.put('Tax_Tables', POLICY_VERSION_CELL, POLICY_VERSION, 'note')
    schema = (state_catalog.ORDERED_FIVE_STATE_INVESTED_NATIVE_SCHEMA if kansas_invested else
              state_catalog.ORDERED_FIVE_STATE_NATIVE_SCHEMA if kansas else
              state_catalog.ORDERED_MARKETPLACE_NATIVE_SCHEMA if marketplace else
              state_catalog.ORDERED_NATIVE_SCHEMA if shared else ORDERED_SCHEMA if ordered else SCHEMA)
    model.put('Risk_Data', 'Z2', schema, 'note')
    gate = (state_catalog.ORDERED_FIVE_STATE_NATIVE_BATCH_GATE if kansas else
            state_catalog.ORDERED_NATIVE_BATCH_GATE if shared else BATCH_GATE)
    model.put('Market_Paths', 'AL3', gate, 'report_caption')
    model.put('Risk_Data', 'Z1', receipt_freshness(model.cells['Risk_Data']['Z1'], shared=shared), 'report_caption')

    _context(model, baseline, with_state_policy=True, with_state_filing_runtime=True, with_state_catalog=True,
             shared_catalog=shared, marketplace=marketplace, kansas=kansas, kansas_invested=kansas_invested)
    if not shared:
        formula = model.cells['Market_Paths']['BB3']
        expected = f'="{state_catalog.NATIVE_CONTEXT}"'
        if not formula.startswith(expected):
            raise ValueError('The Oregon compiler needs the original native assumption expression.')
        formula = f'="{ORDERED_CONTEXT_PREFIX if ordered else CONTEXT_PREFIX}"' + formula[len(expected):]
        if not ordered:
            for worker in (row for year in HOURS_ROWS.values() for row in year):
                formula += f'&"n"&TEXT(Inputs!$B${worker},"0.00000000000000E+00")&"|"'
        formula += f'&"t"&{DATED_SCHEDULE}!{CALENDAR_ID_ADDRESS}&"|"'
        model.put('Market_Paths', 'BB3', formula, 'report_caption')

    _check_inspection(model, state_scoped=shared)
    for (sheet, cell), formula in market_display.items():
        model.put(sheet, cell, formula)
    message = 'Run market risk on Summary to refresh the results.' if shared else (
        'Run market risk on Summary to refresh the Oregon results.')
    model.put('Risk_Data', 'AA4', message, 'report_caption')
    model.put('Risk_Trials', 'A2', 'Enter a trial number to inspect it. Enter 0 to return to the main plan.',
              'report_caption')
