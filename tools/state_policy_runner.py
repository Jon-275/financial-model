"""Build the state-policy risk runners from the released VBA source."""

from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter

from native_capture import CONTEXT_PREFIX, write_context
from native_results import ENGINE, SCHEMA
from native_risk import _validation
from risk_engine.scenario import validate_native_state_policy_format
from state_policy import (
    CALIFORNIA_POLICY, FLORIDA_POLICY, LEGACY_CA_POLICY_HEADERS, MULTI_STATE_NATIVE_CONTEXT, MULTI_STATE_NATIVE_SCHEMA,
    MULTI_STATE_WORKBOOK_SCHEMA, WORKBOOK_CA_POLICY_VERSION_CELL, WORKBOOK_FLORIDA_POLICY_VERSION_CELL,
    WORKBOOK_FLORIDA_POLICY_VERSION_LABEL, WORKBOOK_JURISDICTION_LABEL, WORKBOOK_JURISDICTION_NOTE,
    WORKBOOK_JURISDICTION_ROW, WORKBOOK_STATE_POLICY_NATIVE_CONTEXT, WORKBOOK_STATE_POLICY_NATIVE_SCHEMA,
    WORKBOOK_STATE_POLICY_NATIVE_SUFFIX, WORKBOOK_STATE_POLICY_SCHEMA, WORKBOOK_STATE_POLICY_SCHEMA_CELL,
    WORKBOOK_STATE_POLICY_SELECTOR_FORMULA,
    WORKBOOK_STATE_POLICY_TABLE_LABELS,
)
from vba_declarations import audit_vba_declarations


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


def declarations(*, with_multi_state_runtime: bool = False) -> str:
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
    if with_multi_state_runtime:
        constants.update({
            'NATIVE_SCHEMA': MULTI_STATE_NATIVE_SCHEMA,
            'NATIVE_CONTEXT': MULTI_STATE_NATIVE_CONTEXT,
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


def state_policy_runner_source(source: str, *, with_multi_state_runtime: bool = False) -> str:
    """Add state-policy validation ahead of the released runner's mutations."""
    source = source.replace('\r\n', '\n').rstrip() + '\n'
    engine = ('    RequireText results.Range("Z4").Value2, EXPECTED_ENGINE, '
              '"The workbook\'s risk engine version does not match the runner."\n')
    schema = ('    RequireText results.Range("Z2").Value2, EXPECTED_SCHEMA, '
              '"Use the workbook and runner from the same release."\n')
    calculation = '    Application.Calculation = xlCalculationManual\n'
    context = '    context = AssumptionRecord(book)\n'
    cleanup = '    selectorRestored = True\n'
    trial_inputs = '    inputs.Range("B4:C133").Calculate\n'
    changes = (
        ('Option Explicit\n', 'Option Explicit\n\n' + declarations(with_multi_state_runtime=with_multi_state_runtime)),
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
    if with_multi_state_runtime:
        # The trial ledger reads its own state across worksheet boundaries.
        state_input = f'    inputs.Range("B{WORKBOOK_JURISDICTION_ROW}").Calculate\n'
        # The v4 funding source bank adds one shared state formula to the first block.
        first_bank_end = 234
        old_first_year = 'solver.Range("BE2:BE233").Calculate'
        new_first_year = f'solver.Range("BE2:BE{first_bank_end}").Calculate'
        if source.count(old_first_year) != 2:
            raise ValueError('Expected the two ordered first-year funding refreshes.')
        source = source.replace(old_first_year, new_first_year)
        changes += (
            (trial_inputs, state_input + trial_inputs),
            ('firstSourceRow = 234 + (yearRow - 7) * 36',
             f'firstSourceRow = {first_bank_end + 1} + (yearRow - 7) * 36'),
        )
    for before, after in changes:
        if source.count(before) != 1:
            raise ValueError(f'Expected one state preflight anchor for {before.strip().splitlines()[0]!r}.')
        source = source.replace(before, after, 1)
    fragment = MULTI_STATE_FRAGMENT if with_multi_state_runtime else FRAGMENT
    result = source + '\n' + fragment.read_text(encoding='ascii')
    audit_vba_declarations(result)
    return result


def _verify_multi_state_formulas(workbook: Workbook) -> None:
    """Check that every compiled v4 record field uses its intended formula."""
    from risk_engine.scenario import validate_state_runtime_layout

    validate_state_runtime_layout(workbook)
    if workbook['Market_Paths']['AL3'].value != _validation(with_state_policy=True):
        raise ValueError('Market_Paths!AL3 does not match the multi-state runner preflight.')

    tax = {f'{get_column_letter(column)}{row}': value
           for row, values in enumerate(workbook['Tax_Tables'].iter_rows(
               max_row=265, max_col=8, values_only=True), 1)
           for column, value in enumerate(values, 1)}
    formulas: dict[str, str] = {}

    def collect(address: str, value: str, _style: str) -> None:
        """Record the compiler's formulas without mutating the workbook."""
        if value.startswith('='):
            formulas[address] = value

    write_context(collect, tax.get, with_state_policy=True, with_multi_state_runtime=True)
    for row in workbook['Market_Paths'].iter_rows(min_row=3, min_col=54, max_col=56):
        for cell in row:
            if cell.value is None:
                continue
            expected = formulas.pop(cell.coordinate, None)
            if expected is not None and cell.value != expected:
                raise ValueError(f'Market_Paths!{cell.coordinate} does not match the multi-state assumption record.')
    if formulas:
        raise ValueError(f'Market_Paths!{next(iter(formulas))} is missing from the multi-state assumption record.')


def verify_pairing(draft: Path, *, with_multi_state_runtime: bool = False) -> None:
    """Check that the workbook layout and assumption formula match the candidate."""
    workbook = load_workbook(draft, read_only=True, keep_links=False)
    try:
        required = {'Inputs', 'Tax_Tables', 'Projection', 'Risk_Data', 'Market_Paths'}
        if not required.issubset(workbook.sheetnames) or workbook['Risk_Data']['Z4'].value != ENGINE:
            raise ValueError('Use a native workbook that matches the state-policy runner engine.')
        if with_multi_state_runtime:
            _verify_multi_state_formulas(workbook)
            return
        explicit = validate_native_state_policy_format(workbook, legacy_schema=SCHEMA)
        prefix = WORKBOOK_STATE_POLICY_NATIVE_CONTEXT if explicit else CONTEXT_PREFIX
        formula = workbook['Market_Paths']['BB3']
        if formula.data_type != 'f' or not formula.value.startswith(f'="{prefix}'):
            raise ValueError('The draft assumption record formula does not match the native risk schema.')
    finally:
        workbook.close()
