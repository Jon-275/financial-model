"""Bind combined-credit Oregon cash to the shared native transaction."""

from collections import defaultdict
from types import SimpleNamespace

from lxml.etree import _Element
from openpyxl import Workbook
from openpyxl.utils.cell import absolute_coordinate

import input_order
import oregon_state_details as details
from oregon_dated_settlement import DATED_SCHEDULE, configure as author_schedule, record_marketplace_basis
from oregon_market_runner import RECEIPT_SHEET, _require_receipt_names, ordered_receipt_refs
from oregon_market_workbook import _bind_receipt
from oregon_sampled_cpi_common import CAPTURE_CELL, capture_check_formula
from oregon_sampled_cpi_comparison import AUTOMATIC_SHEET, BATCH_INPUTS_CELL, batch_input_formula
from oregon_shared_combined_route import STATE
from shared_catalog_runner import _require_cells
from state_catalog import ORDERED_OREGON_COMMON_MEDICARE_EDITOR as EDITOR
from state_catalog import ORDERED_OREGON_COMMON_MEDICARE_SCHEMA as SCHEMA
from state_catalog import OREGON_SAMPLED_PERIODS


BATCH_REF = f"'{AUTOMATIC_SHEET}'!{absolute_coordinate(BATCH_INPUTS_CELL)}"
CAPTURE_REF = f"'{AUTOMATIC_SHEET}'!{absolute_coordinate(CAPTURE_CELL)}"
_COVERAGE = f'{RECEIPT_SHEET}!$B$2'
BATCH_GUARD = (f'IFERROR(AND(_xlfn.ISFORMULA({BATCH_REF}),ISLOGICAL({BATCH_REF}),{BATCH_REF},'
               f'_xlfn.ISFORMULA({_COVERAGE}),ISLOGICAL({_COVERAGE}),{_COVERAGE},'
               'Risk_Settings!$B$36<=0.05,EXACT(Market_Paths!$AL$6,"OK")),FALSE())')
_LAST_LEDGER_ROW = 4 + OREGON_SAMPLED_PERIODS
_FIELDS = (*details.ira_entries(EDITOR), *details.continuation_entries(EDITOR))


def capture_formula(original: str) -> str:
    """Install a typed Oregon C7 while leaving other states' capture formula intact."""
    if not original.startswith('='):
        raise ValueError('Use the existing shared capture formula.')
    health = 'Trial_Healthcare!$T$6:$T$130'
    checked = (f'AND(_xlfn.ISFORMULA({CAPTURE_REF}),ISLOGICAL({CAPTURE_REF}),{CAPTURE_REF},'
               f'COUNTIF({health},"Missing*")+COUNTIF({health},"Confirm*")=0)')
    return f'=IF({STATE},IFERROR(--{checked},0),{original[1:]})'


def verify_contract(workbook: Workbook, xml: _Element, *, capture: str | None = None) -> None:
    """Require the exact calendar, typed receipt, physical inputs and cash gates."""
    cells: dict[str, dict[str, object]] = defaultdict(dict)

    def put(sheet: str, address: str, value: object, _style: str | None = None) -> None:
        """Collect the normal workbook authoring formulas for audit."""
        cells[sheet][address] = value

    model = SimpleNamespace(cells=cells, put=put, MODULES=[], native_names={})
    years = author_schedule(model, full_horizon=True, with_marketplace=True, ordered=True, payroll_editor=EDITOR)
    record_marketplace_basis(model)
    _bind_receipt(model, years, 130,
                  extra_header_refs=ordered_receipt_refs(marketplace=True, combined_editor=EDITOR), state_scoped=True)
    entries = (*details.ENTRIES, *_FIELDS)
    for sheet, expected in (
        ('Inputs', {input_order.MARKER: EDITOR, **{f'B{entry.canonical}': details.selector(
            entry.canonical, visible=entry.visible) for entry in entries}}),
        (details.SHEET, {'H1': EDITOR, **{f'{column}{entry.visible}': value for entry in entries
            for column, value in zip('ABC', (entry.year, entry.adult, entry.label), strict=True)}}),
        (DATED_SCHEDULE, cells[DATED_SCHEDULE]),
        (RECEIPT_SHEET, cells[RECEIPT_SHEET]),
        (AUTOMATIC_SHEET, {BATCH_INPUTS_CELL: batch_input_formula(),
                           CAPTURE_CELL: capture_check_formula(_LAST_LEDGER_ROW)}),
    ):
        _require_cells(workbook, sheet, expected)
    _require_receipt_names(xml, str(workbook.sheetnames.index(RECEIPT_SHEET)), ordered=True)
    if capture is not None:
        _require_cells(workbook, 'Risk_Trials', {'C7': capture})
