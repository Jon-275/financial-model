"""Build the state-policy risk runners from the released VBA source."""

from pathlib import Path

from typing import BinaryIO
from zipfile import ZipFile

from lxml import etree
from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter

from formula_sources import SourceBank, source_bank
from funding_search import ROWS as FUNDING_ROWS
from native_capture import CONTEXT_PREFIX, write_context
from native_results import ENGINE, SCHEMA
from native_risk import _validation
from risk_engine.scenario import validate_native_state_policy_format
import state_catalog
import state_tax_table
from state_filing import BATCH_STATUS_FORMULA, FILING_SCHEMA as STATE_FILING_SCHEMA
from state_filing import NATIVE_CONTEXT as STATE_FILING_CONTEXT, NATIVE_SCHEMA as STATE_FILING_SCHEMA_ID
from state_filing import PROFILE_LABEL as STATE_FILING_PROFILE_LABEL
from state_policy import (
    CALIFORNIA_POLICY, FLORIDA_POLICY, LEGACY_CA_POLICY_HEADERS, MULTI_STATE_NATIVE_CONTEXT, MULTI_STATE_NATIVE_SCHEMA,
    MULTI_STATE_WORKBOOK_SCHEMA, TEXAS_POLICY, WORKBOOK_CA_POLICY_VERSION_CELL, WORKBOOK_FLORIDA_POLICY_VERSION_CELL,
    WORKBOOK_FLORIDA_POLICY_VERSION_LABEL, WORKBOOK_JURISDICTION_LABEL, WORKBOOK_JURISDICTION_NOTE,
    WORKBOOK_JURISDICTION_ROW, WORKBOOK_STATE_POLICY_NATIVE_CONTEXT, WORKBOOK_STATE_POLICY_NATIVE_SCHEMA,
    WORKBOOK_STATE_POLICY_NATIVE_SUFFIX, WORKBOOK_STATE_POLICY_SCHEMA, WORKBOOK_STATE_POLICY_SCHEMA_CELL,
    WORKBOOK_STATE_POLICY_SELECTOR_FORMULA,
    WORKBOOK_STATE_POLICY_TABLE_LABELS,
)
from vba_declarations import audit_vba_declarations
from xlsx_values import X, sheet_parts


FRAGMENT = Path(__file__).resolve().parent / 'vba' / 'RunnerStatePreflight.fragment'
MULTI_STATE_FRAGMENT = FRAGMENT.with_name('RunnerMultiStatePreflight.fragment')
BEGIN = (
    '    runBegan = True\n'
    '    results.Range("Z6").Value2 = "running"\n'
    '    results.Range("Z9").Value2 = "Running market risk. Use Cancel or press Esc to stop."\n'
)
PROTECT_OUTPUTS = (
    '    PrepareProtection trials, trialProtection, preparedTrials\n'
    '    PrepareProtection results, resultProtection, preparedResults\n'
    '    If Not pathSheet Is trials And Not pathSheet Is results Then PrepareProtection pathSheet, pathProtection, preparedPaths\n'
)
RESET_SELECTOR = '    selectorTouched = True\n    selector.Value2 = 0\n'
# The released runner's per-year funding refresh. Its row numbers are placeholders:
# with_source_bank replaces them with the bank the packaged workbook actually wrote.
FIRST_YEAR_SOURCES = 'solver.Range("BE2:BE233").Calculate'
LATER_YEAR_START = 'firstSourceRow = 234 + (yearRow - 7) * 36'
LATER_YEAR_END = '(firstSourceRow + 35)'
SOLVER_SHEET = 'Trial_Funding_Calc'


def workbook_source_bank(workbook: str | Path | BinaryIO) -> SourceBank | None:
    """Read the trial funding source bank the workbook's formulas actually link, if it has a trial solver."""
    with ZipFile(workbook) as archive:
        part = sheet_parts(archive).get(SOLVER_SHEET)
        if part is None:
            return None
        with archive.open(part) as stream:
            # A shared formula keeps its text on the first cell; its absolute BE links are the same below.
            cells = [(cell.get('r'), cell.findtext(X + 'f') or '')
                     for _, cell in etree.iterparse(stream, tag=X + 'c', huge_tree=True, resolve_entities=False,
                                                    no_network=True)
                     if cell.find(X + 'f') is not None]
    return source_bank(cells, FUNDING_ROWS)


def with_source_bank(source: str, bank: SourceBank) -> str:
    """Refresh exactly the linked values each cash year reads, taken from the workbook."""
    if f'firstSolverRow = 2 + (yearRow - 6) * {FUNDING_ROWS}\n' not in source:
        raise ValueError('The runner solves a different number of funding rows per year.')
    changes = (
        (FIRST_YEAR_SOURCES, f'solver.Range("BE2:BE{bank.first_end}").Calculate', 2),
        (LATER_YEAR_START, f'firstSourceRow = {bank.next_start} + (yearRow - 7) * {bank.stride}', 1),
        (LATER_YEAR_END, f'(firstSourceRow + {bank.stride - 1})', 1),
    )
    for before, after, count in changes:
        if source.count(before) != count:
            raise ValueError(f'Expected {count} funding source refresh anchor(s) for {before!r}.')
        source = source.replace(before, after)
    return source


def declarations(*, with_multi_state_runtime: bool = False, with_state_filing_runtime: bool = False) -> str:
    """Generate the VBA literals from the same contract as the workbook author."""
    (schema_cell, schema_label), (version_cell, version_label) = WORKBOOK_STATE_POLICY_TABLE_LABELS
    (input_sheet, input_cell, input_label), (ledger_sheet, ledger_cell, ledger_label) = LEGACY_CA_POLICY_HEADERS
    constants = {
        'NATIVE_SCHEMA': WORKBOOK_STATE_POLICY_NATIVE_SCHEMA,
        'NATIVE_CONTEXT': WORKBOOK_STATE_POLICY_NATIVE_CONTEXT,
        'LEGACY_CONTEXT': CONTEXT_PREFIX,
        'CONTEXT_SUFFIX': WORKBOOK_STATE_POLICY_NATIVE_SUFFIX,
        'SCHEMA_CELL': WORKBOOK_STATE_POLICY_SCHEMA_CELL,
        'SCHEMA': WORKBOOK_STATE_POLICY_SCHEMA,
        'SCHEMA_LABEL_CELL': schema_cell,
        'SCHEMA_LABEL': schema_label,
        'VERSION_CELL': WORKBOOK_CA_POLICY_VERSION_CELL,
        'VERSION': CALIFORNIA_POLICY.version,
        'VERSION_LABEL_CELL': version_cell,
        'VERSION_LABEL': version_label,
        'JURISDICTION': CALIFORNIA_POLICY.jurisdiction,
        'INPUT_LABEL': WORKBOOK_JURISDICTION_LABEL,
        'INPUT_NOTE': WORKBOOK_JURISDICTION_NOTE,
        'LEGACY_INPUT_SHEET': input_sheet,
        'LEGACY_INPUT_CELL': input_cell,
        'LEGACY_INPUT_HEADER': input_label,
        'LEGACY_LEDGER_SHEET': ledger_sheet,
        'LEGACY_LEDGER_CELL': ledger_cell,
        'LEGACY_LEDGER_HEADER': ledger_label,
    }
    if with_multi_state_runtime or with_state_filing_runtime:
        constants.update({
            'NATIVE_SCHEMA': STATE_FILING_SCHEMA_ID if with_state_filing_runtime else MULTI_STATE_NATIVE_SCHEMA,
            'NATIVE_CONTEXT': STATE_FILING_CONTEXT if with_state_filing_runtime else MULTI_STATE_NATIVE_CONTEXT,
            'SCHEMA': MULTI_STATE_WORKBOOK_SCHEMA,
            'FLORIDA_JURISDICTION': FLORIDA_POLICY.jurisdiction,
            'FLORIDA_VERSION': FLORIDA_POLICY.version,
            'FLORIDA_VERSION_CELL': WORKBOOK_FLORIDA_POLICY_VERSION_CELL,
            'FLORIDA_VERSION_LABEL_CELL': f'A{WORKBOOK_FLORIDA_POLICY_VERSION_CELL[1:]}',
            'FLORIDA_VERSION_LABEL': WORKBOOK_FLORIDA_POLICY_VERSION_LABEL,
            'SELECTOR_FORMULA': f'={WORKBOOK_STATE_POLICY_SELECTOR_FORMULA}',
        })
    lines = [f'Private Const STATE_INPUT_ROW As Long = {WORKBOOK_JURISDICTION_ROW}']
    for key, value in constants.items():
        literal = value.replace('"', '""')
        lines.append(f'Private Const STATE_{key} As String = "{literal}"')
    return '\n'.join(lines) + '\n'


def state_policy_runner_source(source: str, *, with_multi_state_runtime: bool = False,
                               with_state_filing_runtime: bool = False, with_state_catalog: bool = False,
                               shared_catalog: bool = False, marketplace: bool = False, kansas: bool = False) -> str:
    """Add state-policy validation ahead of the released runner's mutations."""
    source = source.replace('\r\n', '\n').rstrip() + '\n'
    if with_multi_state_runtime and with_state_filing_runtime:
        raise ValueError('Select one native state runner.')
    if kansas and not marketplace:
        raise ValueError('The shared Kansas runner requires the dated Marketplace catalog.')
    if marketplace and not shared_catalog:
        raise ValueError('Use the shared state catalog for dated Marketplace results.')
    if shared_catalog and not with_state_catalog:
        raise ValueError('The shared runner requires the four-state catalog.')
    if with_state_catalog:
        if with_multi_state_runtime or with_state_filing_runtime:
            raise ValueError('Select the native state catalog on its own.')
        with_state_filing_runtime = True
    multi_state = with_multi_state_runtime or with_state_filing_runtime
    engine = ('    RequireText results.Range("Z4").Value2, EXPECTED_ENGINE, '
              '"The workbook\'s risk engine version does not match the runner."\n')
    schema = ('    RequireText results.Range("Z2").Value2, EXPECTED_SCHEMA, '
              '"Use the workbook and runner from the same release."\n')
    calculation = '    Application.Calculation = xlCalculationManual\n'
    context = '    context = AssumptionRecord(book)\n'
    cleanup = '    selectorRestored = True\n'
    trial_inputs = '    inputs.Range("B4:C133").Calculate\n'
    changes = (
        ('Option Explicit\n', 'Option Explicit\n\n' + declarations(
            with_multi_state_runtime=with_multi_state_runtime, with_state_filing_runtime=with_state_filing_runtime)),
        ('    Dim seed As Double, context As String, code As Long, index As Long\n',
         '    Dim seed As Double, context As String, code As Long, index As Long, jurisdiction As String\n'),
        (schema + engine, engine + '    jurisdiction = ReadWorkbookStatePolicy(book)\n'),
        (calculation, calculation + '    RecalculateStateSelection book, jurisdiction\n'),
        (PROTECT_OUTPUTS + BEGIN + RESET_SELECTOR, ''),
        (context, context + '    RequireStatePolicyContext book, jurisdiction, context\n'
         '    CheckCancelled\n' + PROTECT_OUTPUTS + BEGIN + RESET_SELECTOR + '    results.Range("Z1").Calculate\n'),
        (cleanup, cleanup + '    RequireText ReadWorkbookStatePolicy(book), jurisdiction, '
         '"The state tax policy changed during the run."\n'
         '    RequireStatePolicyContext book, jurisdiction, AssumptionRecord(book)\n'),
    )
    if multi_state:
        # The trial ledger reads its own state across worksheet boundaries.
        state_input = f'    inputs.Range("B{WORKBOOK_JURISDICTION_ROW}").Calculate\n'
        changes += ((trial_inputs, state_input + trial_inputs),)
    for before, after in changes:
        if source.count(before) != 1:
            raise ValueError(f'Expected one state preflight anchor for {before.strip().splitlines()[0]!r}.')
        source = source.replace(before, after, 1)
    fragment = MULTI_STATE_FRAGMENT if multi_state else FRAGMENT
    result = source + '\n' + fragment.read_text(encoding='ascii')
    if with_state_filing_runtime:
        gate = (state_catalog.ORDERED_FIVE_STATE_NATIVE_BATCH_GATE if kansas else
                state_catalog.ORDERED_NATIVE_BATCH_GATE if shared_catalog else BATCH_STATUS_FORMULA)
        result = _with_state_filing_preflight(result, gate=gate)
    if with_state_catalog:
        result = _with_state_catalog_preflight(result, shared=shared_catalog, marketplace=marketplace, kansas=kansas)
    audit_vba_declarations(result)
    return result


def _with_state_filing_preflight(source: str, *, gate: str = BATCH_STATUS_FORMULA) -> str:
    """Combine the CA/FL guard with dated household identity and trial preparation."""
    from filing_policy_runner import FRAGMENT as filing_fragment, _declarations, _selectors
    from filing_risk_identity import FILING_NATIVE_CONTEXT, FILING_NATIVE_SCHEMA, WORKBOOK_FILING_SCHEMA
    from risk_engine.scenario import _MULTI_STATE_CA_LOSS_FORMULA

    filing_declarations = _declarations()
    for previous, current in ((FILING_NATIVE_SCHEMA, STATE_FILING_SCHEMA_ID), (FILING_NATIVE_CONTEXT, STATE_FILING_CONTEXT),
                              (WORKBOOK_FILING_SCHEMA, STATE_FILING_SCHEMA)):
        filing_declarations = filing_declarations.replace(f'"{previous}"', f'"{current}"')
    for name, value in (('PROFILE_LABEL', STATE_FILING_PROFILE_LABEL), ('BATCH_GATE', gate),
                        ('CA_LOSS', _MULTI_STATE_CA_LOSS_FORMULA)):
        escaped = value.replace('"', '""')
        filing_declarations += f'Private Const STATE_FILING_{name} As String = "{escaped}"\n'
    filing = filing_fragment.read_text(encoding='ascii')
    state_suffix = ('"t" & jurisdiction & "|t" & STATE_SCHEMA & "|t" & STATE_VERSION & "|t" & '
                    'STATE_FLORIDA_VERSION & "|"')
    result = source + '\n' + filing + '\n' + _selectors()
    changes = (
        ('Option Explicit\n', 'Option Explicit\n\n' + filing_declarations),
        ('    Dim seed As Double, context As String, code As Long, index As Long, jurisdiction As String\n',
         '    Dim seed As Double, context As String, code As Long, index As Long, jurisdiction As String\n'
         '    Dim filingIdentity As String\n'),
        ('    jurisdiction = ReadWorkbookStatePolicy(book)\n',
         '    jurisdiction = ReadWorkbookStatePolicy(book)\n'
         '    filingIdentity = ReadWorkbookFilingIdentity(book, False)\n'),
        ('    RequireStatePolicyContext book, jurisdiction, context\n',
         '    RequireStatePolicyContext book, jurisdiction, context\n'
         '    RequireFilingRiskContext book, filingIdentity, jurisdiction, context\n'),
        ('    RequireStatePolicyContext book, jurisdiction, AssumptionRecord(book)\n',
         '    RequireStatePolicyContext book, jurisdiction, AssumptionRecord(book)\n'
         '    RequireFilingRiskContext book, filingIdentity, jurisdiction, AssumptionRecord(book)\n'),
        ('    market.Range("A3:AL3").Calculate\n',
         '    market.Range("F3").Calculate\n'
         '    inputs.Range("B136:B141").Calculate\n'
         '    market.Range("AL5:AL6").Calculate\n'
         '    market.Range("AL4").Calculate\n'
         '    market.Range("A3:AL3").Calculate\n'),
        ('    inputs.Range("B136").Calculate\n', ''),
        ('":CJ" & yearRow)', '":CK" & yearRow)'),
        ('":CJ130").Calculate', '":CK130").Calculate'),
        ('    ReadWorkbookStatePolicy = CStr(jurisdiction)\n',
         '    RequireText market.Range("AL3").Formula, STATE_FILING_BATCH_GATE, _\n'
         '        "The combined market validation formula has changed."\n'
         '    If Not inputs.Range("B128").HasFormula Then RaiseRunError "The active California loss formula is missing."\n'
         '    RequireText inputs.Range("B128").Formula, STATE_FILING_CA_LOSS, _\n'
         '        "The active California loss formula has changed."\n'
         '    ReadWorkbookStatePolicy = CStr(jurisdiction)\n'),
        ('    RequireText book.Worksheets("Market_Paths").Range("AL3").Value2, "OK", "Review state and market inputs."\n',
         '    RequireText book.Worksheets("Market_Paths").Range("AL3").Value2, "OK", "Review state and market inputs."\n'
         '    If SameStateText(jurisdiction, STATE_FLORIDA_JURISDICTION) Then\n'
         '        With book.Worksheets("Inputs").Range("B128")\n'
         '            If Not IsNumericInput(.Value2) Then RaiseRunError "The Florida California loss amount must be zero."\n'
         '            If .Value2 <> 0# Then RaiseRunError "The Florida California loss amount must be zero."\n'
         '        End With\n'
         '    End If\n'),
        ('    RequireStateLiteral tables.Range(FILING_SCHEMA_LABEL_ADDRESS), FILING_SCHEMA_LABEL, _\n',
         '    RequireStateLiteral inputs.Cells(FILING_PROFILE_ROW, 1), STATE_FILING_PROFILE_LABEL, _\n'
         '        "Check the household filing profile label on Inputs."\n'
         '    RequireStateLiteral book.Worksheets("Projection").Range(FILING_PROJECTION_ADDRESS), FILING_PROJECTION_MARKER, _\n'
         '        "The annual projection filing profile marker is missing."\n'
         '    RequireStateLiteral tables.Range(FILING_SCHEMA_LABEL_ADDRESS), FILING_SCHEMA_LABEL, _\n'),
        ('identity & "t" & FILING_WORKBOOK_SCHEMA & "|" & STATE_CONTEXT_SUFFIX',
         'identity & "t" & FILING_WORKBOOK_SCHEMA & "|"'),
        ('ByVal expected As String, ByVal context As String)', 'ByVal expected As String, ByVal jurisdiction As String, ByVal context As String)'),
        ('    tail = Mid$(expected, first + 1)\n', f'    tail = Mid$(expected, first + 1) & {state_suffix}\n'),
        ('Right$(context, Len(tail)), tail,', 'Right$(context, Len(tail) + 1), "|" & tail,'),
    )
    for before, after in changes:
        if result.count(before) != 1:
            raise ValueError(f'Expected one filing and state runner anchor for {before.strip().splitlines()[0]!r}.')
        result = result.replace(before, after, 1)
    return result.replace('The v3 assumption record', 'The combined filing and state assumption record').replace(
        'selected filing and California identity', 'selected filing and state identity')


def _with_state_catalog_preflight(source: str, *, shared: bool = False, marketplace: bool = False,
                                  kansas: bool = False) -> str:
    """Enforce the state catalog before starting or publishing a run.

    The plain catalog (``shared`` off) is state neutral: it admits the states the shared state
    tax table lists on Tax_Tables and builds the record's catalog tail from the table's header
    and version row. The shared Oregon and Kansas previews keep their own named lists.
    """
    if not shared:
        return _with_table_catalog_preflight(source)
    from filing_risk_identity import _typed

    values = state_catalog.ORDERED_FIVE_STATE_NATIVE_VALUES if kansas else state_catalog.ORDERED_NATIVE_VALUES
    catalog_suffix = ''.join(_typed(value) for value in values)
    markers = state_catalog.ORDERED_FIVE_STATE_NATIVE_MARKERS if kansas else state_catalog.OREGON_MARKERS
    schema = (state_catalog.ORDERED_FIVE_STATE_NATIVE_SCHEMA if kansas else
              state_catalog.ORDERED_MARKETPLACE_NATIVE_SCHEMA if marketplace else state_catalog.ORDERED_NATIVE_SCHEMA)
    context = (state_catalog.ORDERED_FIVE_STATE_NATIVE_CONTEXT if kansas else
               state_catalog.ORDERED_MARKETPLACE_NATIVE_CONTEXT if marketplace else state_catalog.ORDERED_NATIVE_CONTEXT)
    table_schema = state_catalog.KANSAS_WORKBOOK_SCHEMA if kansas else state_catalog.OREGON_WORKBOOK_SCHEMA
    state_choices = 'CA, FL, TX, OR or KS' if kansas else 'CA, FL, TX or OR'
    last_guard = ('        And Not SameStateText(jurisdiction, STATE_TEXAS_JURISDICTION) _'
                  '\n        And Not SameStateText(jurisdiction, "OR")')
    last_guard += ' _\n        And Not SameStateText(jurisdiction, "KS") Then _' if kansas else ' Then _'
    constants = (
        f'Private Const STATE_TEXAS_JURISDICTION As String = "{TEXAS_POLICY.jurisdiction}"\n'
        f'Private Const STATE_CATALOG_COUNT As Long = {values[1]}\n'
        f'Private Const STATE_CATALOG_SUFFIX As String = "{catalog_suffix}"\n'
        'Private Const STATE_CATALOG_ERROR As String = "Check the state tax policy catalog on Tax_Tables."\n'
    )
    literal_checks = '\n'.join(
        f'    RequireStateLiteral tables.Range("{address}"), "{value}", STATE_CATALOG_ERROR'
        for address, value in markers if isinstance(value, str)
    )
    catalog_checks = f'''
Private Sub RequireStateCatalog(ByVal tables As Worksheet)
{literal_checks}
    With tables.Range("B271")
        If .HasFormula Or Not IsNumericInput(.Value2) Then RaiseRunError STATE_CATALOG_ERROR
        If CDbl(.Value2) <> STATE_CATALOG_COUNT Then RaiseRunError STATE_CATALOG_ERROR
    End With
End Sub

Private Function StateCatalogSuffix(ByVal jurisdiction As String) As String
    StateCatalogSuffix = "t" & jurisdiction & "|t" & STATE_SCHEMA & "|" & STATE_CATALOG_SUFFIX
End Function
'''
    edits = (
        ('Option Explicit\n', 'Option Explicit\n\n' + constants, 1),
        (f'"{STATE_FILING_SCHEMA_ID}"', f'"{schema}"', 2),
        (f'"{STATE_FILING_CONTEXT}"', f'"{context}"', 2),
        (f'"{MULTI_STATE_WORKBOOK_SCHEMA}"', f'"{table_schema}"', 1),
        ('    RequireStateLiteral inputs.Cells(STATE_INPUT_ROW, 1)',
         '    RequireStateCatalog tables\n    RequireStateLiteral inputs.Cells(STATE_INPUT_ROW, 1)', 1),
        ('"Choose CA or FL as a literal state on Inputs."', f'"Choose {state_choices} as a literal state on Inputs."', 2),
        (_TWO_STATE_GUARD, '    If Not SameStateText(jurisdiction, STATE_JURISDICTION) _\n'
         '        And Not SameStateText(jurisdiction, STATE_FLORIDA_JURISDICTION) _\n' + last_guard, 1),
        (_PRIOR_SUFFIX, 'StateCatalogSuffix(jurisdiction)', 2),
        *_NON_CALIFORNIA_LOSS,
    )
    return _edited(source, edits) + catalog_checks


_TWO_STATE_GUARD = ('    If Not SameStateText(jurisdiction, STATE_JURISDICTION) '
                    'And Not SameStateText(jurisdiction, STATE_FLORIDA_JURISDICTION) Then _')
_PRIOR_SUFFIX = '"t" & jurisdiction & "|t" & STATE_SCHEMA & "|t" & STATE_VERSION & "|t" & STATE_FLORIDA_VERSION & "|"'
_NON_CALIFORNIA_LOSS = (
    ('    If SameStateText(jurisdiction, STATE_FLORIDA_JURISDICTION) Then\n',
     '    If Not SameStateText(jurisdiction, STATE_JURISDICTION) Then\n', 1),
    ('"The Florida California loss amount must be zero."',
     '"The effective California loss must be zero outside California."', 2),
)


def _edited(source: str, edits: tuple[tuple[str, str, int], ...]) -> str:
    """Apply each anchored edit, requiring the anchor the expected number of times."""
    for before, after, count in edits:
        if source.count(before) != count:
            raise ValueError(f'Unexpected state catalog runner anchor for {before.strip()!r}.')
        source = source.replace(before, after)
    return source


def _with_table_catalog_preflight(source: str) -> str:
    """Admit every state the shared state tax table lists and bind the record to the table."""
    from filing_risk_identity import _typed

    header_row, version_row = state_tax_table.HEADER_ROW, state_tax_table.FIRST_DATA_ROW
    first_column = ord(state_tax_table.STATE_COLUMNS[state_tax_table.STATES[0]]) - ord('A') + 1
    head = ''.join(_typed(value) for value in state_catalog.CONTEXT_VALUES[:2])
    choose = f'"Choose a state listed on Tax_Tables row {header_row} as a literal state on Inputs."'
    constants = (
        f'Private Const STATE_CATALOG_COUNT As Long = {len(state_catalog.POLICIES)}\n'
        f'Private Const STATE_CATALOG_HEAD As String = "{head}"\n'
        f'Private Const STATE_TABLE_HEADER_ROW As Long = {header_row}\n'
        f'Private Const STATE_TABLE_VERSION_ROW As Long = {version_row}\n'
        f'Private Const STATE_TABLE_FIRST_COLUMN As Long = {first_column}\n'
        'Private Const STATE_CATALOG_ERROR As String = "Check the state tax policy catalog on Tax_Tables."\n'
    )
    literal_checks = '\n'.join(
        f'    RequireStateLiteral tables.Range("{address}"), "{value}", STATE_CATALOG_ERROR'
        for address, value in state_catalog.MARKERS if isinstance(value, str)
    )
    count, states = state_catalog.COUNT_CELL, state_catalog.STATES_CELL
    catalog_checks = f'''
Private Sub RequireStateCatalog(ByVal tables As Worksheet)
    Dim column As Long, states As String
{literal_checks}
    With tables.Range("{count}")
        If .HasFormula Or Not IsNumericInput(.Value2) Then RaiseRunError STATE_CATALOG_ERROR
        If CDbl(.Value2) <> STATE_CATALOG_COUNT Then RaiseRunError STATE_CATALOG_ERROR
    End With
    For column = STATE_TABLE_FIRST_COLUMN To STATE_TABLE_FIRST_COLUMN + STATE_CATALOG_COUNT - 1
        RequireTableText tables.Cells(STATE_TABLE_HEADER_ROW, column)
        RequireTableText tables.Cells(STATE_TABLE_VERSION_ROW, column)
        If column > STATE_TABLE_FIRST_COLUMN Then states = states & ","
        states = states & CStr(tables.Cells(STATE_TABLE_HEADER_ROW, column).Value2)
    Next column
    RequireText tables.Range("{states}").Value2, states, STATE_CATALOG_ERROR
End Sub

Private Sub RequireTableText(ByVal area As Range)
    If area.HasFormula Or VarType(area.Value2) <> vbString Then RaiseRunError STATE_CATALOG_ERROR
    If Len(CStr(area.Value2)) = 0 Then RaiseRunError STATE_CATALOG_ERROR
End Sub

Private Function TableState(ByVal tables As Worksheet, ByVal jurisdiction As Variant) As Boolean
    Dim column As Long
    For column = STATE_TABLE_FIRST_COLUMN To STATE_TABLE_FIRST_COLUMN + STATE_CATALOG_COUNT - 1
        If SameStateText(jurisdiction, CStr(tables.Cells(STATE_TABLE_HEADER_ROW, column).Value2)) Then
            TableState = True
            Exit Function
        End If
    Next column
End Function

Private Function StateCatalogSuffix(ByVal tables As Worksheet, ByVal jurisdiction As String) As String
    Dim column As Long, suffix As String
    suffix = "t" & jurisdiction & "|t" & STATE_SCHEMA & "|" & STATE_CATALOG_HEAD
    For column = STATE_TABLE_FIRST_COLUMN To STATE_TABLE_FIRST_COLUMN + STATE_CATALOG_COUNT - 1
        suffix = suffix & "t" & CStr(tables.Cells(STATE_TABLE_HEADER_ROW, column).Value2) & "|t" _
            & CStr(tables.Cells(STATE_TABLE_VERSION_ROW, column).Value2) & "|"
    Next column
    StateCatalogSuffix = suffix
End Function
'''
    edits = (
        ('Option Explicit\n', 'Option Explicit\n\n' + constants, 1),
        (f'"{STATE_FILING_SCHEMA_ID}"', f'"{state_catalog.NATIVE_SCHEMA}"', 2),
        (f'"{STATE_FILING_CONTEXT}"', f'"{state_catalog.NATIVE_CONTEXT}"', 2),
        (f'"{MULTI_STATE_WORKBOOK_SCHEMA}"', f'"{state_catalog.WORKBOOK_SCHEMA}"', 1),
        ('    RequireStateLiteral inputs.Cells(STATE_INPUT_ROW, 1)',
         '    RequireStateCatalog tables\n    RequireStateLiteral inputs.Cells(STATE_INPUT_ROW, 1)', 1),
        ('"Choose CA or FL as a literal state on Inputs."', choose, 2),
        (_TWO_STATE_GUARD, '    If Not TableState(tables, jurisdiction) Then _', 1),
        (_PRIOR_SUFFIX, 'StateCatalogSuffix(book.Worksheets("Tax_Tables"), jurisdiction)', 2),
        *_NON_CALIFORNIA_LOSS,
    )
    return _edited(source, edits) + catalog_checks


def _verify_multi_state_formulas(workbook: Workbook, *, with_state_filing_runtime: bool = False,
                                 with_state_catalog: bool = False) -> None:
    """Check that every compiled state-policy record field uses its intended formula."""
    if with_state_filing_runtime:
        from risk_engine.scenario import validate_state_catalog_layout, validate_state_filing_layout

        validate = validate_state_catalog_layout if with_state_catalog else validate_state_filing_layout
        validate(workbook)
        _verify_state_filing_save_formulas(workbook)
        gate = BATCH_STATUS_FORMULA
    else:
        from risk_engine.scenario import validate_state_runtime_layout

        validate_state_runtime_layout(workbook)
        gate = _validation(with_state_policy=True)
    if workbook['Market_Paths']['AL3'].value != gate:
        raise ValueError('Market_Paths!AL3 does not match the state-policy runner preflight.')

    tax = {f'{get_column_letter(column)}{row}': value
           for row, values in enumerate(workbook['Tax_Tables'].iter_rows(
               max_row=265, max_col=8, values_only=True), 1)
           for column, value in enumerate(values, 1)}
    formulas: dict[str, str] = {}

    def collect(address: str, value: str, _style: str) -> None:
        """Record the compiler's formulas without mutating the workbook."""
        if value.startswith('='):
            formulas[address] = value

    write_context(collect, tax.get, with_state_policy=True, with_multi_state_runtime=not with_state_filing_runtime,
                  with_state_filing_runtime=with_state_filing_runtime, with_state_catalog=with_state_catalog)
    for row in workbook['Market_Paths'].iter_rows(min_row=3, min_col=54, max_col=56):
        for cell in row:
            if cell.value is None:
                continue
            expected = formulas.pop(cell.coordinate, None)
            if expected is not None and cell.value != expected:
                raise ValueError(f'Market_Paths!{cell.coordinate} does not match the multi-state assumption record.')
    if formulas:
        raise ValueError(f'Market_Paths!{next(iter(formulas))} is missing from the multi-state assumption record.')


def _verify_state_filing_save_formulas(workbook: Workbook) -> None:
    """Require live capture and saved-batch validation before pairing the writer."""
    from filing_native_candidate import CAPTURE_VALID_FORMULA
    from native_capture import CONTEXT, SIGNATURE
    from native_funding_paths import DATA_SHEET, SIGNATURE as PATH_SIGNATURE
    from native_results import VALID_CAPTURE_COUNT_FORMULA, _status

    def check(sheet: str, address: str, expected: str) -> None:
        """Reject a substituted capture or saved-result expression."""
        cell = workbook[sheet][address]
        if cell.data_type != 'f' or cell.value != expected:
            raise ValueError(f'{sheet}!{address} does not match the combined saved-run contract.')

    _status(lambda address, value, _: check('Risk_Data', address, value))
    check('Risk_Data', 'AB3', VALID_CAPTURE_COUNT_FORMULA)
    check('Risk_Trials', 'C7', CAPTURE_VALID_FORMULA)
    check(DATA_SHEET, 'C7', '=Risk_Trials!$C$7')
    for sheet, trail in (('Risk_Trials', SIGNATURE), (DATA_SHEET, PATH_SIGNATURE)):
        for address in ('B7', f'{trail}7'):
            check(sheet, address, f'={CONTEXT}')


def verify_pairing(draft: Path, *, with_multi_state_runtime: bool = False,
                   with_state_filing_runtime: bool = False, with_state_catalog: bool = False) -> None:
    """Check that the workbook layout and assumption formula match the candidate."""
    from risk_engine.scenario import workbook_has_state_catalog, workbook_has_state_filing

    if with_multi_state_runtime and with_state_filing_runtime:
        raise ValueError('Select one native state runner.')
    if with_state_catalog:
        if with_multi_state_runtime or with_state_filing_runtime:
            raise ValueError('Select the native state catalog on its own.')
        with_state_filing_runtime = True
    workbook = load_workbook(draft, read_only=True, keep_links=False)
    try:
        required = {'Inputs', 'Tax_Tables', 'Projection', 'Risk_Data', 'Market_Paths'}
        if with_state_filing_runtime:
            from native_funding_paths import DATA_SHEET
            from native_risk import MODEL_SHEETS, NATIVE_SHEETS

            required.update((*MODEL_SHEETS.values(), *NATIVE_SHEETS, 'Risk_Settings', DATA_SHEET))
        if not required.issubset(workbook.sheetnames) or workbook['Risk_Data']['Z4'].value != ENGINE:
            raise ValueError('Use a native workbook that matches the state-policy runner engine.')
        if workbook_has_state_catalog(workbook) and not with_state_catalog:
            raise ValueError('The state catalog requires a matching native layout.')
        if workbook_has_state_filing(workbook) and not with_state_filing_runtime:
            raise ValueError('The combined filing and state workbook requires its dedicated runner.')
        if with_multi_state_runtime or with_state_filing_runtime:
            _verify_multi_state_formulas(workbook, with_state_filing_runtime=with_state_filing_runtime,
                                         with_state_catalog=with_state_catalog)
            return
        explicit = validate_native_state_policy_format(workbook, legacy_schema=SCHEMA)
        prefix = WORKBOOK_STATE_POLICY_NATIVE_CONTEXT if explicit else CONTEXT_PREFIX
        formula = workbook['Market_Paths']['BB3']
        if formula.data_type != 'f' or not formula.value.startswith(f'="{prefix}'):
            raise ValueError('The draft assumption record formula does not match the native risk schema.')
    finally:
        workbook.close()
