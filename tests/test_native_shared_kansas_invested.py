"""Check the isolated Kansas invested native transaction."""

from hashlib import sha256
from pathlib import Path
from re import DOTALL, MULTILINE, subn
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from zipfile import ZipFile

from lxml import etree
from openpyxl import Workbook
from openpyxl.workbook.defined_name import DefinedName
from pyopenvba.apps.excel import ExcelApplication
from pyopenvba.exceptions import VBARuntimeError

import input_order
from kansas_market_receipt import SHEET, configure as author_receipt
from native_risk import CONTROL, trial_end_age
from package_macro import SOURCE
from shared_catalog_runner import runner_source as v10_source
from state_policy import CALIFORNIA_POLICY_V1, runner_for
from shared_kansas_invested_runner import (
    AUDIT_NAME, AUDIT_RANGE, AUDIT_WIDTH, CASH_YEARS, CONTEXT, EDITOR, LIVE_RECEIPT, RECEIPT_VERSION,
    SAVED_RECEIPT, configure_receipt, runner_source, verify_receipt_layout,
)


EXERCISE = f'''
Public Sub ReviewKansas()
    mKansasReviewedFacts = ReadKansasReviewedFacts(ThisWorkbook)
    RequireKansasReviewedFacts ThisWorkbook
End Sub

Public Sub ChangeKansasPension()
    ReviewKansas
    ThisWorkbook.Worksheets("Plan Inputs").Range("{input_order.ENTRIES['D52']}").Value2 = 40000.25
    RequireKansasReviewedFacts ThisWorkbook
End Sub

Public Function WriteRankedKansasPaths() As String
    Dim target As Range, choices As Variant, batch As Variant
    Set target = ValidateKansasAuditRange(ThisWorkbook.Worksheets("{SHEET}"))
    ReDim choices(1 To 3, 1 To 1)
    ReDim batch(1 To 3 * KANSAS_REVIEW_CASH_YEARS, 1 To KANSAS_REVIEW_WIDTH)
    StageKansasTaxPath ThisWorkbook, 7, 1, choices, batch
    choices(1, 1) = 7
    StageKansasTaxPath ThisWorkbook, 7, 2, choices, batch
    target.Value2 = batch
    If target.Parent.Range("B1").Value2 = "damage" Then target.Cells(1, 7).Value2 = "damaged"
    RequireKansasTaxPathReadback target, batch
    If Not IsEmpty(target.Cells(KANSAS_REVIEW_CASH_YEARS + 1, 1).Value2) Then _
        RaiseRunError "Repeated ranks should not duplicate stored tax years."
    WriteRankedKansasPaths = CStr(target.Cells(1, 1).Value2) & "|" & CStr(target.Cells(2, 2).Value2) & "|" & _
        CStr(target.Cells(1, 7).Value2)
End Function
'''

SAVED_AREAS = {'Risk_Trials': ('B3', 'E8:K42', 'A8:A42'), 'Risk_Data': ('B8:G10', 'A8:A10', 'Z7:Z8', 'Z10:Z11'),
               SHEET: ('E9:F10', AUDIT_RANGE)}


def recovery_fixture(workbook: Workbook, *, capture_failure: bool) -> None:
    """Add a small prior batch and a gate that fails only once all replacement outputs are written."""
    values = {
        'Inputs': {'B136': 'KS', 'B137': 'Joint', 'B156': 'Yes', 'B157': 100},
        'State Details': {'D17': 'Yes', 'D18': 100},
        'Risk_Trials': {'E7': CONTEXT, 'F7': 1, 'J7': 0, 'K7': CONTEXT, 'L7': CONTEXT, 'M7': 1, 'Q7': CONTEXT},
        'Risk_Settings': {'B29': 1, 'B30': 2026}, 'Market_Paths': {'AL3': 'OK', 'BB3': CONTEXT},
        'Risk_Data': {'Z1': '=IF(Z6="complete","current","stale")', 'Z4': 'Excel 1.0', 'Z6': 'complete'},
        SHEET: {'H9': 'new receipt', 'B4': True, 'B5': "='Risk_Trials'!B3<>1" if capture_failure else True,
                'B7': '''=NOT(AND('Risk_Trials'!F8=1,'Risk_Trials'!A8=1,Risk_Data!C8=1,Risk_Data!A8=1,E9="new receipt",S9=1))'''},
    }
    for sheet, cells in values.items():
        target = workbook[sheet] if sheet in workbook.sheetnames else workbook.create_sheet(sheet)
        for address, value in cells.items():
            target[address] = value
    for owner, target, names in (
        ('Risk_Trials', 'Risk_Trials', {'RiskTrialCurrent': 'E7:K7', 'RiskTrialResults': 'E8:K42',
                                      'RiskTrialIDs': 'A8:A42', 'RiskPathCurrent': 'L7:Q7'}),
        ('Risk_Trials', 'Risk_Data', {'RiskPathResults': 'B8:G10', 'RiskPathTrials': 'A8:A10'}),
        (SHEET, SHEET, {'KansasSavedReceipt': 'E9:F10', 'KansasLiveReceipt': 'H9:I10',
                        'KansasReceiptCoverage': 'B4', 'KansasReceiptMatches': 'B7'}),
    ):
        for name, address in names.items():
            workbook[owner].defined_names.add(DefinedName(name, attr_text=f"'{target}'!{address}"))
    for sheet, areas in SAVED_AREAS.items():
        for area in areas:
            if area != 'B3':
                workbook[sheet][area][0][0].value = f'prior {area}'


def transaction_source(source: str) -> str:
    """Keep the transaction intact and supply fixture-specific calculation and policy results."""
    # The headless interpreter stores enum-backed settings as numbers and has no UI event pump.
    for enum in ('XlCalculation', 'XlEnableCancelKey', 'XlMousePointer'):
        source = source.replace(f' As {enum}\n', ' As Long\n')
    for name, body in {'ReadWorkbookStatePolicy': 'ReadWorkbookStatePolicy = "KS"',
                       'ReadWorkbookFilingIdentity': 'ReadWorkbookFilingIdentity = "MFJ"',
                       'RequireStatePolicyContext': '', 'RequireFilingRiskContext': '',
                       'ValidateRanges': '', 'CaptureBalancesAgree': 'CaptureBalancesAgree = True'}.items():
        source, count = subn(rf'^(Private (?:Function|Sub) {name}\([^\n]+\n).*?^(End (?:Function|Sub))$',
                             lambda match: f'{match[1]}    {body}\n{match[2]}', source, flags=MULTILINE | DOTALL)
        if count != 1:
            raise ValueError(f'The test harness needs one {name} routine.')
    return subn(r'^ +DoEvents\n', '', source, flags=MULTILINE)[0]


def receipt_model() -> SimpleNamespace:
    """Compile the prior receipt in isolation before applying the v11 extension."""
    def put(sheet: str, address: str, value: object, _style: str) -> None:
        cells[sheet][address] = value

    cells: dict[str, dict[str, object]] = {SHEET: {}}
    model = SimpleNamespace(MODULES=[], cells=cells, native_names={}, put=put)
    author_receipt(model, stress_end_age=trial_end_age(CONTROL, 'Inputs!$B$53'), variable_cpi=True, shared=True,
                   invested_trial=True, invested_stresses=True, invested_settlement=True)
    return model


def source_fixture(directory: Path, profile: str, edits: dict[tuple[str, str], object], *,
                   capture_failure: bool | None = None) -> Path:
    """Write a small workbook with exact physical input and native audit seams."""
    workbook = Workbook()
    inputs = workbook.active
    inputs.title = 'Inputs'
    editor = workbook.create_sheet('Plan Inputs')
    details = workbook.create_sheet('State Details')
    receipt = workbook.create_sheet(SHEET)
    trials = workbook.create_sheet('Risk_Trials')
    trial_inputs = workbook.create_sheet('Trial_Inputs')
    projection = workbook.create_sheet('Trial_Projection')
    inputs[input_order.MARKER] = EDITOR
    facts = {
        'B4': 1, 'D137': profile, 'D9': 61 if profile == 'Joint' else '=1/0',
        'D52': 40_000.125, 'D87': 65, 'D88': 105, 'D44': 12_000 if profile == 'Joint' else 0,
        'D45': 67 if profile == 'Joint' else '=1/0', 'D25': 160_000, 'D51': 195_000, 'D127': 2500,
    }
    for address, value in facts.items():
        editor[input_order.ENTRIES[address]] = value
        inputs[address] = input_order.relay(address)
        if address.startswith('D') and address != 'D137':
            inputs[f'B{address[1:]}'] = f'={address}'
    inputs['B130'] = 2026
    inputs['B158'] = "='State Details'!D19"
    details['D19'] = 'Yes'
    receipt['H1'] = RECEIPT_VERSION
    receipt['B5'] = True
    for name, address in ((AUDIT_NAME, AUDIT_RANGE), ('KansasTrialPolicyYears', '$B$5')):
        receipt.defined_names.add(DefinedName(name, attr_text=f"'{SHEET}'!{address}"))
    receipt['S9'] = 999
    trials['B3'] = 7
    trial_inputs['B70'] = 3
    for row in (5, 6, 7):
        projection[f'B{row}'] = 2021 + row
        for col in ('BC', 'BD', 'BW', 'V', 'AE', 'CE', 'CF', 'BV', 'N', 'AI', 'AS', 'AT', 'AV'):
            projection[f'{col}{row}'] = row if col != 'AE' else -38
    projection['CP6'] = projection['CP7'] = True
    if capture_failure is not None:
        recovery_fixture(workbook, capture_failure=capture_failure)
    for (sheet, address), value in edits.items():
        workbook[sheet][address] = value
    path = directory / 'review.xlsx'
    workbook.save(path)
    return path


class SharedKansasInvestedTransactionTests(TestCase):
    def test_old_runner_and_new_identifiers_are_separate(self) -> None:
        """Preserve the exact v10 generator while changing all v11 identities together."""
        original = SOURCE.read_text(encoding='ascii')
        for options, expected in (
            ({'marketplace': True, 'kansas': True}, 'e9fa4ca09e764e3b70c9cc5c2d45e5697b27c6b7e6fa92ce2697e76df9ae1ace'),
            ({}, '3f57268314dafa620d18a551bd54c2742d4d959aea0b72aff52c6d6c5c538bc3'),
            ({'marketplace': True}, 'c92972376b569d3fc426ba5e9a519effd75fada5f1d69453f26cad057e0cf985'),
        ):
            # Pinned when California was ca-individual-v1; only that literal has moved since.
            self.assertEqual(sha256(runner_for(v10_source(original, **options), CALIFORNIA_POLICY_V1)
                                    .encode('ascii')).hexdigest(), expected)
        reviewed = runner_source(original)
        self.assertEqual(sha256(runner_for(reviewed, CALIFORNIA_POLICY_V1).encode('ascii')).hexdigest(),
                         'e259e8ddc30251a9bbc1880666e7121b46fe2096868157b3b75580a739397593')

    def test_capture_and_publication_order(self) -> None:
        """Back up, write, verify and roll back the Kansas rows with the existing batch."""
        source = runner_source(SOURCE.read_text(encoding='ascii'))
        run = source.split('Public Sub RunMarketRisk()', 1)[1].split('End Sub', 1)[0]
        self.assertLess(run.index('mKansasReviewedFacts = ReadKansasReviewedFacts(book)'), run.index('SaveExcelState'))
        self.assertLess(run.index('ValidateKansasAuditRange(receipt)'), run.index('runBegan = True'))
        self.assertIn('If pairedRow > 0 And Not useKansas Then', run)
        self.assertLess(run.index('RequireKansasTaxPathReadback savedKansasTaxPaths'),
                        run.index('results.Range("Z6:Z11").Value2 = metadata'))
        self.assertLess(run.index('RestoreKansasTaxPaths(savedKansasTaxPaths'), run.index('RestoreProtection(receipt'))
        capture = source.split('Private Function CaptureTrial(', 1)[1].split('End Function', 1)[0]
        self.assertLess(capture.index('FinishTrialCalculation'), capture.index('RequireKansasTrialYears book'))
        self.assertLess(capture.index('RequireKansasTrialYears book'), capture.index('source.Calculate'))
        self.assertEqual(source.count('RequireSharedCaptureIdentity book, context'), 3)

    def test_receipt_appends_qualified_facts_and_rejects_aliased_publication_targets(self) -> None:
        """Keep fiscal coordinates and refuse a substituted or pre-filled native output."""
        self.assertEqual((CASH_YEARS, AUDIT_WIDTH, AUDIT_RANGE), (105, 18, '$S$9:$AJ$323'))
        model = receipt_model()
        earlier = model.cells[SHEET].copy()
        configure_receipt(model)
        receipt = model.cells[SHEET]
        self.assertEqual({key for key in earlier if receipt[key] != earlier[key]}, {'H1', 'B3', 'B6'})
        self.assertIn('Inputs!$B$9', receipt['E122'])
        self.assertIn('Inputs!$B$45', receipt['F123'])
        self.assertIn('Inputs!$B$158', receipt['F124'])
        self.assertEqual((model.native_names[SHEET]['KansasLiveReceipt'], model.native_names[SHEET]['KansasSavedReceipt']),
                         (LIVE_RECEIPT, SAVED_RECEIPT))
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'shape.xlsx'
            workbook = Workbook()
            worksheet = workbook.active
            worksheet.title = SHEET
            for address, value in receipt.items():
                worksheet[address] = value
            for name, address in model.native_names[SHEET].items():
                worksheet.defined_names.add(DefinedName(name, attr_text=f"'{SHEET}'!{address}"))
            workbook.save(path)
            with ZipFile(path) as package:
                xml = etree.fromstring(package.read('xl/workbook.xml'))
            verify_receipt_layout(workbook, xml)
            worksheet['S9'] = 1
            with self.assertRaisesRegex(ValueError, 'S9 must remain a literal'):
                verify_receipt_layout(workbook, xml)
            verify_receipt_layout(workbook, xml, require_empty_output=False)
            worksheet['S9'] = '=1'
            with self.assertRaisesRegex(ValueError, 'S9 must remain a literal'):
                verify_receipt_layout(workbook, xml, require_empty_output=False)
            worksheet['S9'] = None
            local_name = next(node for node in xml.iter() if node.get('name') == AUDIT_NAME)
            local_name.text = f"'{SHEET}'!$S$9:$AJ$322"
            with self.assertRaisesRegex(ValueError, 'displaced or duplicate policy receipt range'):
                verify_receipt_layout(workbook, xml)

    def run_exercise(self, profile: str, edits: dict[tuple[str, str], object], procedure: str,
                     error: str | None, expected: str | None = None) -> None:
        """Run one focused receipt or ranked-path check without the full transaction setup."""
        with TemporaryDirectory() as directory:
            app = ExcelApplication.open(source_fixture(Path(directory), profile, edits), with_vba=False)
            app.add_module(runner_source(SOURCE.read_text(encoding='ascii')) + EXERCISE, name='MarketRiskRunner')
            if error is not None:
                with self.assertRaisesRegex(VBARuntimeError, error):
                    app.run(procedure)
            else:
                self.assertEqual(app.run(procedure), expected)

    def test_interpreter_validates_selected_literal_and_effective_facts(self) -> None:
        """Retain fractional numeric facts while ignoring dormant Single entries."""
        cases = (
            ('joint', 'Joint', {}, 'ReviewKansas', None),
            ('dormant-single', 'Single', {}, 'ReviewKansas', None),
            ('edited-pension', 'Joint', {}, 'ChangeKansasPension', 'changed during the run'),
            ('cached-benefit', 'Joint', {('Inputs', 'B44'): '=13000'}, 'ReviewKansas', 'changed during the run'),
            ('fractional-claim', 'Joint', {('Plan Inputs', input_order.ENTRIES['D45']): 67.5}, 'ReviewKansas', 'whole'),
            ('text-basis', 'Single', {('Plan Inputs', input_order.ENTRIES['D51']): '195000'}, 'ReviewKansas', 'literal'),
            ('calculated-confirmation', 'Joint', {('State Details', 'D19'): '="Yes"'}, 'ReviewKansas', 'State Details'),
        )
        for name, profile, edits, procedure, error in cases:
            with self.subTest(name=name):
                self.run_exercise(profile, edits, procedure, error)

    def test_interpreter_stages_only_verified_ranked_paths(self) -> None:
        """Exercise the typed annual vector under a local VBA interpreter."""
        cases = (
            ('matching', {}, None),
            ('damaged-readback', {(SHEET, 'B1'): 'damage'}, 'differs from the reviewed batch'),
            ('false-proof', {('Trial_Projection', 'CP6'): False}, 'no verified settlement'),
            ('text-proof', {('Trial_Projection', 'CP6'): 'TRUE'}, 'no verified settlement'),
            ('wrong-year', {('Trial_Projection', 'B7'): 2030}, 'out of order'),
            ('extra-year', {('Trial_Projection', 'CP8'): True}, 'beyond its final year'),
            ('wrong-selector', {('Risk_Trials', 'B3'): 2}, 'not the selected'),
        )
        for name, edits, error in cases:
            with self.subTest(name=name):
                self.run_exercise('Joint', edits, 'WriteRankedKansasPaths', error, '7|2028|-38')

    def test_run_recovers_prior_batch_after_capture_or_publication_failure(self) -> None:
        """Run the real transaction and require exact recovery of every prior output."""
        source = transaction_source(runner_source(SOURCE.read_text(encoding='ascii')))
        ranges = [f'ThisWorkbook.Worksheets("{sheet}").Range("{area}").Value2'
                  for sheet, areas in SAVED_AREAS.items() for area in areas]
        for capture, error in ((True, "The trial's tax years do not match the Kansas policy calendar."),
                               (False, 'The shared batch does not match the Kansas policy receipt.')):
            with self.subTest(capture=capture), TemporaryDirectory() as directory:
                book = source_fixture(Path(directory), 'Joint', {}, capture_failure=capture)
                app = ExcelApplication.open(book, with_vba=False)
                app.add_module(source, name='MarketRiskRunner')
                prior = [app.evaluate(expression) for expression in ranges]
                app.run('RunMarketRisk')
                self.assertEqual([dialog[1] for dialog in app.dialogs], ['Run stopped: ' + error])
                self.assertEqual([app.evaluate(expression) for expression in ranges], prior)
                self.assertEqual(app.evaluate('ThisWorkbook.Worksheets("Risk_Data").Range("Z6").Value2'), 'failed')
                self.assertEqual(app.evaluate('ThisWorkbook.Worksheets("Risk_Data").Range("Z1").Value2'), 'stale')
