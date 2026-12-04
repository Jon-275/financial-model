"""Bind combined-credit Oregon cash to the shared native transaction."""

from collections import defaultdict
from pathlib import Path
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
from vba_declarations import audit_vba_declarations


BATCH_REF = f"'{AUTOMATIC_SHEET}'!{absolute_coordinate(BATCH_INPUTS_CELL)}"
CAPTURE_REF = f"'{AUTOMATIC_SHEET}'!{absolute_coordinate(CAPTURE_CELL)}"
_COVERAGE = f'{RECEIPT_SHEET}!$B$2'
BATCH_GUARD = (f'IFERROR(AND(_xlfn.ISFORMULA({BATCH_REF}),ISLOGICAL({BATCH_REF}),{BATCH_REF},'
               f'_xlfn.ISFORMULA({_COVERAGE}),ISLOGICAL({_COVERAGE}),{_COVERAGE},'
               'Risk_Settings!$B$36<=0.05,EXACT(Market_Paths!$AL$6,"OK")),FALSE())')
_LAST_LEDGER_ROW = 4 + OREGON_SAMPLED_PERIODS
_FIELDS = (*details.ira_entries(EDITOR), *details.continuation_entries(EDITOR))
_FRAGMENT = Path(__file__).with_name('vba') / 'RunnerCombinedOregon.fragment'
_PRIVATE_ENTRY = 'Private Sub RunPrivateQualifiedMarketRisk()'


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


def _replace(source: str, before: str, after: str) -> str:
    """Replace one audited transaction anchor and refuse unknown variants."""
    if source.count(before) != 1:
        raise ValueError(f'The combined Oregon writer anchor changed at {before.strip()!r}.')
    return source.replace(before, after)


def _constant(name: str, formula: str) -> str:
    """Emit a VBA formula literal using Excel's canonical future-function name."""
    plain = formula.replace('_xlfn.ISFORMULA(', 'ISFORMULA(')
    parts = (plain[start:start + 140] for start in range(0, len(plain), 140))
    literals = ' & _\n'.join('    "' + part.replace('"', '""') + '"' for part in parts)
    return f'Private Const {name} As String = _\n{literals}\n'


def audit_runner(source: str) -> None:
    """Require recalculation, a current receipt, and atomic publication in that order."""
    routines = {
        'Public Sub RunMarketRisk()': (
            'mPrivateRoute = ReadPrivateRoute(ThisWorkbook)', 'RunPrivateQualifiedMarketRisk',
        ),
        'Private Function CaptureTrial(': (
            'FinishTrialCalculation', 'RequireOregonTrialYears book',
            'RequireCombinedOregonCapture book, code', 'source.Calculate',
        ),
        _PRIVATE_ENTRY: (
            'rawCombinedOregon = ReadCombinedOregonFacts(book)', 'RequireCombinedOregonBatch book',
            'RequireCombinedOregonRelays book, rawCombinedOregon',
            'BeginOregonReceipt book, savedReceipt, context',
            'If useOregon Then canCheckCuts = False',
            'RequireCombinedOregonUnchanged book, rawCombinedOregon',
            'oldReceipt = savedReceipt.Value2', 'publishing = True',
            'If useOregon Then savedReceipt.Value2 = mOregonReceipt',
            '"OregonReceiptMatches"', 'completed = True', 'If publishing Then',
            'RestoreOregonReceipt(savedReceipt, oldReceipt)',
        ),
    }
    for declaration, operations in routines.items():
        _, separator, following = source.partition(declaration)
        if not separator:
            raise ValueError(f'The combined Oregon writer is missing {declaration}')
        body = following.split('End Function' if 'Function ' in declaration else 'End Sub', 1)[0]
        position = 0
        for operation in operations:
            position = body.find(operation, position)
            if position < 0:
                raise ValueError(f'The combined Oregon transaction changed at {operation}.')
            position += len(operation)


def adapt_runner(source: str) -> str:
    """Add Oregon checks after the shared private writer installs its route guard."""
    if source.count(_PRIVATE_ENTRY + '\n') != 1:
        raise ValueError('Compose the guarded private six-state writer before adding Oregon.')
    marker = next((line for line in source.splitlines()
                   if line.startswith('Private Const ORDERED_OREGON_VERSION As String = ')), '')
    if not marker:
        raise ValueError('The shared writer has no ordered Oregon reader.')
    old = '        If SameStateText(mSharedState, "OR") Then RequireOregonTrialYears book\n'
    checks = (
        (marker + '\n', f'Private Const ORDERED_OREGON_VERSION As String = "{EDITOR}"\n'
         + _constant('COMBINED_OREGON_BATCH_FORMULA', batch_input_formula())
         + _constant('COMBINED_OREGON_CAPTURE_FORMULA', capture_check_formula(_LAST_LEDGER_ROW))),
        ('    Dim rawCoverage As Variant, ', '    Dim rawCombinedOregon As Variant\n    Dim rawCoverage As Variant, '),
        ('        rawCoverage = ReadOrderedMarketplaceCoverage(book)\n',
         '        rawCoverage = ReadOrderedMarketplaceCoverage(book)\n'
         '        rawCombinedOregon = ReadCombinedOregonFacts(book)\n'),
        ('        RequireOrderedMarketplaceRelay book, rawCoverage\n',
         '        RequireOrderedMarketplaceRelay book, rawCoverage\n'
         '        RequireCombinedOregonBatch book\n'
         '        RequireCombinedOregonRelays book, rawCombinedOregon\n'),
        ('        RequireOrderedMarketplaceUnchanged book, rawCoverage\n',
         '        RequireOrderedMarketplaceUnchanged book, rawCoverage\n'
         '        RequireCombinedOregonUnchanged book, rawCombinedOregon\n'),
        ('    If VarType(proofFormulas) = vbBoolean Then canCheckCuts = proofFormulas\n',
         '    If VarType(proofFormulas) = vbBoolean Then canCheckCuts = proofFormulas\n'
         '    If useOregon Then canCheckCuts = False\n'),
        (old, old + '        If SameStateText(mSharedState, "OR") Then RequireCombinedOregonCapture book, code\n'),
    )
    for before, after in checks:
        source = _replace(source, before, after)
    layout = ', _\n        '.join(
        f'Array({entry.canonical}, {entry.visible}, {entry.year}, "{entry.adult}", "{entry.label}")'
        for entry in _FIELDS
    )
    source += '\n' + _FRAGMENT.read_text(encoding='ascii')
    source += ('\nPrivate Function CombinedOregonDetailRows() As Variant\n'
               f'    CombinedOregonDetailRows = Array({layout})\nEnd Function\n')
    audit_vba_declarations(source)
    audit_runner(source)
    return source
