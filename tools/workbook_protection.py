"""Protect calculations from accidental edits while keeping formulas visible in Excel."""

from copy import deepcopy

from lxml import etree as ET
from openpyxl.utils.cell import get_column_letter, range_boundaries

import input_order
import missouri_brokerage_intake
import oregon_combined_credit_path
import oregon_combined_credit_quote
import oregon_combined_credit_search
import oregon_sampled_cpi_comparison
import oregon_state_details
import kansas_dated_savings_workbook
import state_catalog
from input_order import SPOUSE_MARKETPLACE_START_ROW
from input_validation import WORKBOOK_HOUSEHOLD_PROFILE_ROW
from irmaa_history import HISTORY_CHECK_ROW, HISTORY_ENTRY_ROWS
from plan_report import DOLLAR_VIEW_CELL
from risk_engine.scenario import (
    ASSET_ROWS, CORRELATION_ROWS, ONE_TIME_EXPENSE_ROWS, RISK_CONTROL_ROWS,
    RISK_RETURN_BASIS_ROW, RISK_STRESS_ROWS, SCENARIO_INPUT_ROWS, TAX_TABLE_LAST_ROW,
    asset_profile_start,
)
from state_policy import KANSAS_BROKERAGE_FACTS_ROW, KANSAS_PREVIEW_INPUT_ROWS, WORKBOOK_JURISDICTION_ROW
from state_catalog import OREGON_MARKETPLACE_INPUT_ROWS, OREGON_PAYROLL_ROWS, OREGON_STATUS

X = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'


def _grid(columns, rows):
    return {f'{column}{row}' for row in rows for column in columns}


def _entry_cells(name: str, root: ET._Element, *, oregon_hours_only: bool = False,
                 with_oregon_ira_credit: bool = False, with_shared_kansas: bool = False,
                 with_kansas_invested_annual: bool = False, bound_oregon_credit: bool = False,
                 oregon_ira_editor: str | None = None, with_missouri_brokerage: bool = False,
                 with_kansas_dated_savings: bool = False) -> set[str]:
    """Return the editable coordinates for a worksheet in this package mode."""
    if name in (oregon_combined_credit_quote.SHEET, oregon_combined_credit_path.QUOTE):
        if bound_oregon_credit:
            return set()
        entries = set(oregon_combined_credit_quote.INPUTS)
        if root.find(f'.//{X}c[@r="B23"]/{X}f') is not None:
            entries.remove('B23')
        if root.find(f'.//{X}c[@r="B15"]/{X}v') is not None:
            entries.remove('B15')
        if name == oregon_combined_credit_path.QUOTE:
            entries.difference_update(('B16', 'B18', 'B19', 'B20'))
        return entries
    if name in (oregon_combined_credit_search.SHEET, oregon_combined_credit_path.SEARCH):
        if bound_oregon_credit:
            return set()
        entries = set(oregon_combined_credit_search.INPUTS)
        if root.find(f'.//{X}c[@r="B21"]') is not None:
            entries.update(oregon_combined_credit_search.SETTLEMENT_INPUTS)
        if name == oregon_combined_credit_path.SEARCH:
            entries.difference_update(('B16', 'B17', 'B20', 'B21'))
        return entries
    if name == input_order.SHEET:
        return set(input_order.ENTRIES.values())
    if name == oregon_sampled_cpi_comparison.SHEET:
        return set(oregon_sampled_cpi_comparison.ENTRIES)
    if name == oregon_state_details.SHEET:
        fields = oregon_state_details.WORKER_ENTRIES if oregon_hours_only else oregon_state_details.ENTRIES
        if with_oregon_ira_credit:
            fields = (*fields, *oregon_state_details.ira_entries(oregon_ira_editor))
        fields = (*fields, *oregon_state_details.continuation_entries(oregon_ira_editor))
        rows = [entry.visible for entry in fields]
        if with_shared_kansas:
            rows.extend(state_catalog.KANSAS_ENTRY_ROWS)
        if with_kansas_invested_annual:
            rows.append(state_catalog.KANSAS_BASIS_ENTRY)
        if with_missouri_brokerage:
            rows.extend(missouri_brokerage_intake.ENTRY_ROWS)
        if with_kansas_dated_savings:
            rows.extend(kansas_dated_savings_workbook.ENTRY_ROWS)
        return _grid('DEF', rows)
    if name == 'Inputs':
        selector = root.findtext(f'.//{X}c[@r="B4"]/{X}f')
        if selector == input_order.relay('B4')[1:]:
            return set()
        entries = ({'B4', 'B130', 'B131', 'B132'} | _grid('DEF', (*SCENARIO_INPUT_ROWS, SPOUSE_MARKETPLACE_START_ROW))
                   | _grid('ABC', ONE_TIME_EXPENSE_ROWS))
        for row in (WORKBOOK_JURISDICTION_ROW, WORKBOOK_HOUSEHOLD_PROFILE_ROW):
            if root.find(f'.//{X}c[@r="B{row}"]/{X}f') is not None:
                entries.update(_grid('DEF', (row,)))
        if root.find(f'.//{X}c[@r="B{HISTORY_CHECK_ROW}"]/{X}f') is not None:
            entries.update(_grid('DEF', HISTORY_ENTRY_ROWS))
        if root.find(f'.//{X}c[@r="{OREGON_STATUS}"]/{X}f') is not None:
            entries.update(_grid('DEF', OREGON_PAYROLL_ROWS))
            for row in OREGON_MARKETPLACE_INPUT_ROWS:
                if root.find(f'.//{X}c[@r="B{row}"]/{X}f') is not None:
                    entries.update(_grid('DEF', (row,)))
        if root.find(f'.//{X}c[@r="B{KANSAS_PREVIEW_INPUT_ROWS[0]}"]/{X}f') is not None:
            entries.update(_grid('DEF', KANSAS_PREVIEW_INPUT_ROWS))
            row = KANSAS_BROKERAGE_FACTS_ROW
            if root.find(f'.//{X}c[@r="B{row}"]/{X}f') is not None:
                entries.update(_grid('DEF', (row,)))
        return entries
    if name == 'Summary':
        return {DOLLAR_VIEW_CELL, 'D90'}
    if name == 'Asset_Allocation':
        weights = (row for profile in range(1, 4)
                   for row in range(asset_profile_start(profile), asset_profile_start(profile) + 5))
        return (_grid('BCDE', ASSET_ROWS) | _grid('BCDEF', CORRELATION_ROWS)
                | _grid('BCDE', weights) | {'A24', 'A33', 'A42'})
    if name == 'Income_Targeting':
        return {'B5', 'B21', 'B36'}
    if name == 'Risk_Settings':
        return _grid('B', (*RISK_CONTROL_ROWS, RISK_RETURN_BASIS_ROW, *RISK_STRESS_ROWS, *range(29, 37)))
    if name == 'Risk_Trials':
        return {'B3'}
    if name == 'Tax_Tables':
        return {cell.get('r') for row in root.find(X + 'sheetData') if int(row.get('r')) <= TAX_TABLE_LAST_ROW
                for cell in row if cell.get('t', 'n') == 'n' and cell.find(X + 'v') is not None
                and cell.find(X + 'f') is None}
    return set()


def require_locked_default_format(styles: ET._Element) -> None:
    """Require a locked style for worksheets whose cells use the default format."""
    formats, inherited = styles.find(X + 'cellXfs'), styles.find(X + 'cellStyleXfs')
    if formats is None or not len(formats) or inherited is None:
        raise ValueError('The workbook needs its original default cell format.')
    reference = formats[0].get('xfId', '0')
    if not reference.isdecimal() or int(reference) >= len(inherited):
        raise ValueError('The default cell style has an invalid inherited format.')
    defaults = (formats[0].find(X + 'protection'), inherited[int(reference)].find(X + 'protection'))
    if any(style is not None and style.get('locked', '1') not in ('1', 'true') for style in defaults):
        raise ValueError('The workbook needs a locked default cell format.')


def uses_default_worksheet_format(sheet: ET._Element) -> bool:
    """Check that cells and their row and column defaults use format zero."""
    return all(node.get(attribute) in (None, '0') for tag, attribute in (('c', 's'), ('row', 's'), ('col', 'style'))
               for node in sheet.iter(X + tag))


class WorksheetProtection:
    def __init__(self, styles):
        self.xfs = styles.find(X + 'cellXfs')
        if self.xfs is None or not len(self.xfs):
            raise ValueError('The workbook needs a cell format before its input cells can be unlocked.')
        self.variants = {}
        # Defaults are locked and visible. Enforce that contract if the template's styles change.
        for collection in (styles.find(X + 'cellStyleXfs'), self.xfs):
            if collection is None:
                continue
            for style in collection.findall(X + 'xf'):
                protection = style.find(X + 'protection')
                if protection is not None:
                    protection.set('locked', '1')
                    protection.set('hidden', '0')

    def _unlocked_style(self, source):
        if source not in self.variants:
            style = deepcopy(self.xfs[int(source)])
            style.set('applyProtection', '1')
            protection = style.find(X + 'protection')
            if protection is None:
                protection = ET.Element(X + 'protection')
                extension = style.find(X + 'extLst')
                if extension is None:
                    style.append(protection)
                else:
                    extension.addprevious(protection)
            protection.set('locked', '0')
            protection.set('hidden', '0')
            self.variants[source] = str(len(self.xfs))
            self.xfs.append(style)
            self.xfs.set('count', str(len(self.xfs)))
        return self.variants[source]

    def apply(self, name: str, root: ET._Element, *, oregon_hours_only: bool = False,
              with_oregon_ira_credit: bool = False, with_shared_kansas: bool = False,
              with_kansas_invested_annual: bool = False, bound_oregon_credit: bool = False,
              oregon_ira_editor: str | None = None, with_missouri_brokerage: bool = False,
              with_kansas_dated_savings: bool = False) -> None:
        """Unlock only approved literal fields and enable sheet protection."""
        data = root.find(X + 'sheetData')
        entries = _entry_cells(name, root, oregon_hours_only=oregon_hours_only,
                               with_oregon_ira_credit=with_oregon_ira_credit,
                               with_shared_kansas=with_shared_kansas,
                               with_kansas_invested_annual=with_kansas_invested_annual,
                               bound_oregon_credit=bound_oregon_credit, oregon_ira_editor=oregon_ira_editor,
                               with_missouri_brokerage=with_missouri_brokerage,
                               with_kansas_dated_savings=with_kansas_dated_savings)
        if entries:
            # Excel treats a merged entry as one field. Unlock every component, including blank cells.
            for merge in root.iter(X + 'mergeCell'):
                reference = merge.get('ref')
                if reference.split(':')[0] in entries:
                    left, top, right, bottom = range_boundaries(reference)
                    entries.update(_grid([get_column_letter(col) for col in range(left, right + 1)],
                                         range(top, bottom + 1)))
            rows = {int(row.get('r')): row for row in data}
            for address in sorted(entries):
                column, row_number, _, _ = range_boundaries(address)
                row = rows.get(row_number)
                if row is None:
                    raise ValueError(f'Missing input row {name}!{row_number}')
                cell = row.find(f'{X}c[@r="{address}"]')
                if cell is None:
                    cell = ET.Element(X + 'c', r=address)
                    following = next((other for other in row if range_boundaries(other.get('r'))[0] > column), None)
                    if following is None:
                        row.append(cell)
                    else:
                        following.addprevious(cell)
                if cell.find(X + 'f') is not None:
                    raise ValueError(f'Formula overlaps an editable field at {name}!{address}')
                cell.set('s', self._unlocked_style(cell.get('s', '0')))

        previous = root.find(X + 'sheetProtection')
        if previous is not None:
            root.remove(previous)
        protection = ET.Element(X + 'sheetProtection', sheet='1', objects='1', scenarios='1',
                                selectLockedCells='0', selectUnlockedCells='0', autoFilter='0',
                                formatRows='0', formatColumns='0')
        # sheetCalcPr, when present, precedes sheetProtection in the worksheet schema.
        anchor = root.find(X + 'sheetCalcPr')
        (data if anchor is None else anchor).addnext(protection)
