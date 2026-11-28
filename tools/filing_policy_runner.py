"""Compose the isolated VBA preflight for the native filing-history candidate."""

from pathlib import Path

from openpyxl import Workbook

from filing_profile import HOUSEHOLD_COLUMN, HOUSEHOLD_LABEL, PROFILE_ROW
from filing_risk_identity import (
    FILING_NATIVE_CONTEXT, FILING_NATIVE_SCHEMA, FILING_ROWS, FILING_SELECTOR_FORMULAS,
    OPENING_FILING_STATUS_ROW, PRIOR_FILING_STATUS_ROW, WORKBOOK_FILING_SCHEMA, WORKBOOK_FILING_SCHEMA_CELL,
    WORKBOOK_FILING_SCHEMA_LABEL, WORKBOOK_FILING_SCHEMA_LABEL_CELL, has_filing_layout_markers,
)
from irmaa_history import FILING_STATUSES, HISTORY_CHECK_ROW
from native_risk import BATCH_HISTORY_ADDRESS, BATCH_HISTORY_HORIZON, INSPECTION_HISTORY_ADDRESS
from state_policy_runner import state_policy_runner_source
from vba_declarations import audit_vba_declarations


PROJECTION_ADDRESS = f'{HOUSEHOLD_COLUMN}4'
FRAGMENT = Path(__file__).resolve().parent / 'vba' / 'RunnerFilingPreflight.fragment'


def reject_filing_runner_layout(workbook: Workbook) -> None:
    """Keep complete and partially removed filing layouts out of shipped runners."""
    sheets = set(workbook.sheetnames)
    schema = workbook['Risk_Data']['Z2'].value if 'Risk_Data' in sheets else None
    context = workbook['Market_Paths']['BB3'].value if 'Market_Paths' in sheets else None
    inputs = {}
    if 'Inputs' in sheets:
        rows = workbook['Inputs'].iter_rows(min_row=min(FILING_ROWS), max_row=HISTORY_CHECK_ROW, max_col=6,
                                            values_only=True)
        inputs = {f'{col}{row}': value for row, values in enumerate(rows, min(FILING_ROWS))
                  for col, value in zip('ABCDEF', values, strict=True)}
    tables = {address: workbook['Tax_Tables'][address].value
              for address in (WORKBOOK_FILING_SCHEMA_LABEL_CELL, WORKBOOK_FILING_SCHEMA_CELL)} if 'Tax_Tables' in sheets else {}
    header = workbook['Projection'][PROJECTION_ADDRESS].value if 'Projection' in sheets else None
    markers = (
        isinstance(schema, str) and FILING_NATIVE_SCHEMA in schema.lower(),
        isinstance(context, str) and any(token in context.lower() for token in (FILING_NATIVE_CONTEXT, WORKBOOK_FILING_SCHEMA)),
        'Market_Paths' in sheets and any(
            workbook['Market_Paths'][address].value not in (None, '')
            for address in (INSPECTION_HISTORY_ADDRESS, BATCH_HISTORY_ADDRESS)
        ),
        has_filing_layout_markers(inputs, tables, projection_header=header),
    )
    if any(markers):
        raise ValueError('A filing-profile workbook requires its separate native v3 runner.')


def _declarations() -> str:
    """Emit the candidate's fixed workbook identity and layout."""
    text = {
        'NATIVE_SCHEMA': FILING_NATIVE_SCHEMA, 'NATIVE_CONTEXT': FILING_NATIVE_CONTEXT,
        'WORKBOOK_SCHEMA': WORKBOOK_FILING_SCHEMA, 'SCHEMA_LABEL': WORKBOOK_FILING_SCHEMA_LABEL,
        'SCHEMA_LABEL_ADDRESS': WORKBOOK_FILING_SCHEMA_LABEL_CELL, 'SCHEMA_ADDRESS': WORKBOOK_FILING_SCHEMA_CELL,
        'PROJECTION_ADDRESS': PROJECTION_ADDRESS, 'PROJECTION_MARKER': HOUSEHOLD_LABEL,
        'HISTORY_GATE_ADDRESS': f'B{HISTORY_CHECK_ROW}',
        'INSPECTION_HISTORY_ADDRESS': INSPECTION_HISTORY_ADDRESS, 'BATCH_HISTORY_ADDRESS': BATCH_HISTORY_ADDRESS,
        'BATCH_HORIZON': BATCH_HISTORY_HORIZON, 'JOINT_STATUS': FILING_STATUSES[0], 'SINGLE_STATUS': FILING_STATUSES[1],
    }
    numbers = {
        'PROFILE_ROW': PROFILE_ROW, 'PRIOR_STATUS_ROW': PRIOR_FILING_STATUS_ROW, 'OPENING_STATUS_ROW': OPENING_FILING_STATUS_ROW,
        'HISTORY_GATE_ROW': HISTORY_CHECK_ROW,
    }
    return ('\n'.join(f'Private Const FILING_{name} As String = "{value}"' for name, value in text.items()) + '\n'
            + '\n'.join(f'Private Const FILING_{name} As Long = {value}' for name, value in numbers.items()) + '\n')


def _selectors() -> str:
    """Generate the exact row order and selector formulas owned by the workbook author."""
    rows = ', '.join(str(row) for row in FILING_ROWS)
    lines = [
        'Private Function FilingRows() As Variant', f'    FilingRows = Array({rows})', 'End Function', '',
        'Private Function FilingSelectorFormula(ByVal row As Long) As String', '    Select Case row',
    ]
    for row, formula in FILING_SELECTOR_FORMULAS:
        escaped = formula.replace('"', '""')
        lines.append(f'        Case {row}: FilingSelectorFormula = "{escaped}"')
    lines.extend(('    End Select', 'End Function', ''))
    return '\n'.join(lines)


def filing_policy_runner_source(source: str) -> str:
    """Compose v3 dispatch without replacing the published or California-only source."""
    code = state_policy_runner_source(source)
    anchors = (
        ('Option Explicit\n', 'Option Explicit\n\n' + _declarations()),
        ('    Dim seed As Double, context As String, code As Long, index As Long, jurisdiction As String\n',
         '    Dim seed As Double, context As String, code As Long, index As Long, jurisdiction As String\n'
         '    Dim filingIdentity As String\n'),
        ('    jurisdiction = ReadWorkbookStatePolicy(book)\n',
         '    jurisdiction = ReadWorkbookStatePolicy(book)\n'
         '    filingIdentity = ReadWorkbookFilingIdentity(book, False)\n'),
        ('    RequireStatePolicyContext book, jurisdiction, context\n',
         '    RequireStatePolicyContext book, jurisdiction, context\n'
         '    RequireFilingRiskContext book, filingIdentity, context\n'),
        ('    RequireStatePolicyContext book, jurisdiction, AssumptionRecord(book)\n',
         '    RequireStatePolicyContext book, jurisdiction, AssumptionRecord(book)\n'
         '    RequireFilingRiskContext book, filingIdentity, AssumptionRecord(book)\n'),
        ('    If SameStateText(schemaCell.Value2, STATE_NATIVE_SCHEMA) Then\n',
         '    If SameStateText(schemaCell.Value2, STATE_NATIVE_SCHEMA) Or _\n'
         '        SameStateText(schemaCell.Value2, FILING_NATIVE_SCHEMA) Then\n'),
        ('    If Len(jurisdiction) > 0 Then prefix = STATE_NATIVE_CONTEXT\n',
         '    If Len(jurisdiction) > 0 Then prefix = STATE_NATIVE_CONTEXT\n'
         '    If SameStateText(book.Worksheets("Risk_Data").Range("Z2").Value2, FILING_NATIVE_SCHEMA) Then _\n'
         '        prefix = FILING_NATIVE_CONTEXT\n'),
    )
    for before, after in anchors:
        if code.count(before) != 1:
            raise ValueError(f'Expected one filing preflight anchor for {before.strip().splitlines()[0]!r}.')
        code = code.replace(before, after, 1)
    result = code + '\n' + FRAGMENT.read_text(encoding='ascii') + '\n' + _selectors()
    audit_vba_declarations(result)
    return result
