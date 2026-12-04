"""Verify the active six-state workbook's runner order and editable route."""

import argparse
from pathlib import Path
from zipfile import ZipFile

from lxml import etree

import oregon_state_details as details
from openpyxl.utils.cell import absolute_coordinate
from openpyxl.worksheet.cell_range import MultiCellRange
from package_macro import verify_retirement_release_project
from release_workbook import approved_workbook_receipt, require_retirement_release_identity
from shared_cash_private_writer import _ordered
from state_catalog import ORDERED_OREGON_COMMON_MEDICARE_EDITOR as EDITOR
from xlsx_read import Sheet, Workbook
from xlsx_values import X, sheet_parts


def procedure(source: str, declaration: str, kind: str) -> str:
    """Return one complete VBA procedure body or fail on a missing boundary."""
    _, start, tail = source.partition(f'Private {kind} {declaration}(')
    body, end, _ = tail.partition(f'\nEnd {kind}')
    if not start or not end:
        raise ValueError(f'The active runner is missing {declaration}.')
    return body


def verify_order(source: str) -> None:
    """Require recalculation and route witnesses before reading or publishing results."""
    _ordered(procedure(source, 'ReadPrivateRoute', 'Function'), 'scenario route',
             'selected = WholeNumber(OrderedEntry(inputs, inputs.Range("B4")).Value2',
             'column = selected + 3', 'code = OrderedEntry(inputs, inputs.Cells(136, column)).Value2',
             'profile = OrderedEntry(inputs, inputs.Cells(137, column)).Value2',
             'RequireText inputs.Range("B136").Value2', 'RequireText inputs.Range("B137").Value2',
             'ReadPrivateRoute =')
    _ordered(procedure(source, 'FinishTrialCalculation', 'Sub'), 'dependency calculation',
             'If rebuild Then', 'Application.CalculateFullRebuild', 'Else', 'Application.CalculateFull',
             'Do While Application.CalculationState = xlCalculating')
    _ordered(procedure(source, 'CaptureTrial', 'Function'), 'trial capture',
             'selector.Value2 = code', 'FinishTrialCalculation', 'RequireCombinedOregonCapture book',
             'RequireMissouriRetirement book, code', 'RequireKansasTrialYears book', 'source.Calculate',
             'RequireSharedCaptureIdentity book, context', 'values = source.Value2', 'CaptureBalancesAgree',
             'ValidateCaptureRecord values')
    _ordered(procedure(source, 'RunPrivateQualifiedMarketRisk', 'Sub'), 'publication',
             'oldBatch = trialResults.Value2', 'publishing = True', 'trialResults.Value2 = batch',
             'FinishTrialCalculation', 'RequirePrivateRoute book',
             'RequireText results.Range("Z1").Value2, "current"', 'completed = True')


def literal(sheet: Sheet, address: str, expected: int | str) -> None:
    """Reject an edited literal or a formula displaying the same value."""
    cell = sheet[address]
    if cell.formula or type(cell.value) is not type(expected) or cell.value != expected:
        raise ValueError(f'{sheet.title}!{address} differs from the reviewed scenario.')


def formula(sheet: Sheet, address: str, expected: str) -> None:
    """Require the exact route relay, independently of its cached result."""
    if sheet[address].formula != expected.removeprefix('='):
        raise ValueError(f'{sheet.title}!{address} does not read the active scenario.')


def blank_safe(ref: str) -> str:
    """Keep the distinction between a missing entry and numeric zero."""
    return f'IF(ISBLANK({ref}),"",{ref})'


def verify_routes(book: Workbook, source_sha256: str, case: str) -> None:
    """Check the visible choices and each link into the shared trial route."""
    editor, inputs, trial = (book[name] for name in ('Plan Inputs', 'Inputs', 'Trial_Inputs'))
    state, filing = case.split('-')
    slot = {'mo-single': 1, 'mo-joint': 2}.get(case, 3)
    column = 'DEF'[slot - 1]
    for address, expected in {'B4': slot, 'D9': 'MO', 'E9': 'MO', 'D10': 'Single', 'E10': 'Joint',
                              'D11': 'Missouri Single', 'E11': 'Missouri Joint',
                              column + '9': state.upper(), column + '10': filing.title()}.items():
        literal(editor, address, expected)
    literal(book['Risk_Data'], 'Z13', source_sha256)
    formula(inputs, 'B4', blank_safe("'Plan Inputs'!$B$4"))
    for column in 'DEF':
        for row, physical in ((136, 9), (137, 10)):
            ref = f"'Plan Inputs'!{absolute_coordinate(f'{column}{physical}')}"
            formula(inputs, f'{column}{row}', blank_safe(ref))
    formula(inputs, 'B136', f'IFERROR({blank_safe("INDEX($D$136:$F$136,1,$B$4)")},"")')
    formula(inputs, 'B137', 'INDEX($D$137:$F$137,1,$B$4)')
    for row in (4, 130, 136, 137, 156, 157):
        formula(trial, f'B{row}', blank_safe(f'Inputs!B{row}'))
    formula(trial, 'B158', 'Inputs!B158')
    for row, visible in ((156, 17), (157, 18), (158, 19)):
        formula(inputs, f'B{row}', blank_safe(f"INDEX('State Details'!$D${visible}:$F${visible},1,$B$4)"))
    for entry in (*details.ENTRIES, *details.ira_entries(EDITOR), *details.continuation_entries(EDITOR)):
        formula(inputs, f'B{entry.canonical}', details.selector(entry.canonical, visible=entry.visible))


def verify_dropdowns(path: Path) -> None:
    """Require separate prepared and general scenario lists and editable Kansas facts."""
    with ZipFile(path) as archive:
        parts = sheet_parts(archive)
        editor = etree.fromstring(archive.read(parts['Plan Inputs']))
        facts = etree.fromstring(archive.read(parts['State Details']))
        formats = etree.fromstring(archive.read('xl/styles.xml')).find(X + 'cellXfs')
    for sheet, root, choices in (
        ('Plan Inputs', editor, {'D9': 'MO', 'E9': 'MO', 'F9': 'CA,FL,TX,OR,KS',
                                'D10': 'Single', 'E10': 'Joint', 'F10': 'Joint,Single'}),
        ('State Details', facts, {f'{column}19': 'Yes,No' for column in 'DEF'}),
    ):
        rules = [(MultiCellRange(rule.get('sqref')), rule.get('type'), rule.findtext(X + 'formula1'))
                 for rule in root.iter(X + 'dataValidation')]
        for address, expected in choices.items():
            # Excel groups adjacent cells under one rule on save.
            matching = [(kind, values) for areas, kind, values in rules if address in areas]
            if matching != [('list', f'"{expected}"')]:
                raise ValueError(f'{sheet}!{address} needs its reviewed list of choices.')
    for address in ('D19', 'E19', 'F19'):
        cell = facts.find(f'.//{X}c[@r="{address}"]')
        style = formats[int(cell.get('s', '0'))].find(X + 'protection') if cell is not None else None
        if style is None or style.get('locked') not in ('0', 'false'):
            raise ValueError(f'State Details!{address} must accept the Kansas confirmation.')


def verify(path: Path, source_sha256: str, case: str) -> None:
    """Bind the formula and input checks to the reviewed embedded VBA build."""
    require_retirement_release_identity(source_sha256, case)
    verify_order(verify_retirement_release_project(path, source_sha256))
    with Workbook(path) as book:
        verify_routes(book, source_sha256, case)
    verify_dropdowns(path)


def main() -> None:
    """Verify an exact approved public workbook or an explicitly reviewed candidate."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('workbook', type=Path)
    parser.add_argument('--source-sha256', help='Approved assembled source SHA-256 for a staged candidate.')
    parser.add_argument('--case', help='Reviewed candidate example, such as tx-single.')
    args = parser.parse_args()
    if (args.source_sha256 is None) != (args.case is None):
        parser.error('Supply both the reviewed candidate source and case, or use an approved public workbook.')
    if args.source_sha256 is None:
        receipt = approved_workbook_receipt(args.workbook)
        if receipt.retirement_source_sha256 is None or receipt.retirement_example is None:
            parser.error('Use the archived calculation order check for this workbook.')
        args.source_sha256, args.case = receipt.retirement_source_sha256, receipt.retirement_example
    verify(args.workbook, args.source_sha256, args.case)
    print(f'PASS active six-state VBA order, source identity, and scenario wiring for {args.case}.')


if __name__ == '__main__':
    main()
