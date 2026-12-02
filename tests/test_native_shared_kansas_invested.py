"""Check the isolated Kansas invested native transaction."""

from hashlib import sha256
from pathlib import Path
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
from shared_kansas_invested_runner import (
    AUDIT_NAME, AUDIT_RANGE, AUDIT_WIDTH, CASH_YEARS, CONTEXT, EDITOR, LIVE_RECEIPT, RECEIPT_VERSION,
    SAVED_RECEIPT, SCHEMA, configure_receipt, runner_source, verify_receipt_layout,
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
    Dim target As Range, choices As Variant, batch As Variant, prior As Variant
    Set target = ValidateKansasAuditRange(ThisWorkbook.Worksheets("{SHEET}"))
    ReDim choices(1 To 3, 1 To 1)
    ReDim batch(1 To 3 * KANSAS_REVIEW_CASH_YEARS, 1 To KANSAS_REVIEW_WIDTH)
    StageKansasTaxPath ThisWorkbook, 7, 1, choices, batch
    choices(1, 1) = 7
    StageKansasTaxPath ThisWorkbook, 7, 2, choices, batch
    prior = target.Value2
    target.Value2 = batch
    If ThisWorkbook.Worksheets("{SHEET}").Range("B1").Value2 = "damage" Then
        target.Cells(1, 7).Value2 = "damaged"
        On Error GoTo DamagedPath
    End If
    RequireKansasTaxPathReadback target, batch
    If Not IsEmpty(target.Cells(KANSAS_REVIEW_CASH_YEARS + 1, 1).Value2) Then _
        RaiseRunError "Repeated ranks should not duplicate stored tax years."
    WriteRankedKansasPaths = CStr(target.Cells(1, 1).Value2) & "|" & CStr(target.Cells(2, 2).Value2) & "|" & _
        CStr(target.Cells(1, 7).Value2)
    If Len(RestoreKansasTaxPaths(target, prior)) <> 0 Then RaiseRunError "Failed to restore the exact tax path."
    RequireKansasTaxPathReadback target, prior
    Exit Function
DamagedPath:
    WriteRankedKansasPaths = Err.Description
    If Len(RestoreKansasTaxPaths(target, prior)) <> 0 Then RaiseRunError "Failed to restore after a damaged tax path."
    RequireKansasTaxPathReadback target, prior
End Function
'''


def receipt_model() -> SimpleNamespace:
    """Compile the prior receipt in isolation before applying the v11 extension."""
    def put(sheet: str, address: str, value: object, _style: str) -> None:
        cells[sheet][address] = value

    cells: dict[str, dict[str, object]] = {SHEET: {}}
    model = SimpleNamespace(MODULES=[], cells=cells, native_names={}, put=put)
    author_receipt(model, stress_end_age=trial_end_age(CONTROL, 'Inputs!$B$53'), variable_cpi=True, shared=True,
                   invested_trial=True, invested_stresses=True, invested_settlement=True)
    return model


def source_fixture(directory: Path, profile: str, edits: dict[tuple[str, str], object]) -> Path:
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
    for (sheet, address), value in edits.items():
        workbook[sheet][address] = value
    path = directory / 'review.xlsx'
    workbook.save(path)
    return path


class SharedKansasInvestedTransactionTests(TestCase):
    def test_old_runner_and_new_identifiers_are_separate(self) -> None:
        """Preserve the exact v10 generator while changing all v11 identities together."""
        original = SOURCE.read_text(encoding='ascii')
        old = v10_source(original, marketplace=True, kansas=True)
        self.assertEqual(sha256(old.encode('ascii')).hexdigest(),
                         'e9fa4ca09e764e3b70c9cc5c2d45e5697b27c6b7e6fa92ce2697e76df9ae1ace')
        for options, expected in (
            ({}, '3f57268314dafa620d18a551bd54c2742d4d959aea0b72aff52c6d6c5c538bc3'),
            ({'marketplace': True}, 'c92972376b569d3fc426ba5e9a519effd75fada5f1d69453f26cad057e0cf985'),
        ):
            self.assertEqual(sha256(v10_source(original, **options).encode('ascii')).hexdigest(), expected)
        reviewed = runner_source(original)
        self.assertEqual(sha256(reviewed.encode('ascii')).hexdigest(),
                         'e259e8ddc30251a9bbc1880666e7121b46fe2096868157b3b75580a739397593')
        for marker in (SCHEMA, CONTEXT, EDITOR, RECEIPT_VERSION, AUDIT_NAME):
            self.assertIn(marker, reviewed)
            self.assertNotIn(marker, old)
        self.assertNotIn('retirement-risk-native-v10-ordered-five-state', reviewed)

    def test_capture_and_publication_order(self) -> None:
        """Back up, write, verify and roll back the Kansas rows with the existing batch."""
        source = runner_source(SOURCE.read_text(encoding='ascii'))
        run = source.split('Public Sub RunMarketRisk()', 1)[1].split('End Sub', 1)[0]
        self.assertLess(run.index('mKansasReviewedFacts = ReadKansasReviewedFacts(book)'), run.index('SaveExcelState'))
        self.assertLess(run.index('ValidateKansasAuditRange(receipt)'), run.index('runBegan = True'))
        self.assertIn('If pairedRow > 0 And Not useKansas Then', run)
        self.assertLess(run.index('captured = CaptureTrial(book, selector, pathCurrent'),
                        run.index('StageKansasTaxPath book, code'))
        self.assertLess(run.index('RestoreInspection book, selector, previousSelector'),
                        run.index('oldKansasTaxPaths = savedKansasTaxPaths.Value2'))
        self.assertLess(run.index('oldKansasTaxPaths = savedKansasTaxPaths.Value2'), run.index('publishing = True'))
        self.assertLess(run.index('savedKansasTaxPaths.Value2 = kansasTaxPaths'),
                        run.index('RequireKansasTaxPathReadback savedKansasTaxPaths'))
        self.assertLess(run.index('RequireKansasTaxPathReadback savedKansasTaxPaths'),
                        run.index('results.Range("Z6:Z11").Value2 = metadata'))
        self.assertLess(run.index('If publishing Then'), run.index('RestoreKansasTaxPaths(savedKansasTaxPaths'))
        self.assertLess(run.index('RestoreKansasTaxPaths(savedKansasTaxPaths'), run.index('RestoreProtection(receipt'))
        capture = source.split('Private Function CaptureTrial(', 1)[1].split('End Function', 1)[0]
        self.assertLess(capture.index('FinishTrialCalculation'), capture.index('RequireKansasTrialYears book'))
        self.assertLess(capture.index('RequireKansasTrialYears book'), capture.index('source.Calculate'))
        self.assertEqual(source.count('RequireSharedCaptureIdentity book, context'), 3)

    def test_ranked_evidence_has_a_small_fixed_shape(self) -> None:
        """Reserve only room for three ranked paths and their cash years."""
        self.assertEqual((CASH_YEARS, AUDIT_WIDTH, AUDIT_RANGE), (105, 18, '$S$9:$AJ$323'))
        source = runner_source(SOURCE.read_text(encoding='ascii'))
        self.assertIn('If SameKansasReceiptField(CDbl(previousCodes(period, 1)), CDbl(code)) Then Exit Sub', source)
        self.assertIn('RequireKansasBoolean values(period + 1, KANSAS_CHECK_INDEX)', source)
        self.assertIn('If CDbl(values(period + 1, 1)) <> openingYear + period Then', source)

    def test_receipt_appends_qualified_facts_and_rejects_aliased_publication_targets(self) -> None:
        """Keep fiscal coordinates and refuse a substituted or pre-filled native output."""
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
        source = runner_source(SOURCE.read_text(encoding='ascii')) + EXERCISE
        for name, profile, edits, procedure, error in cases:
            with self.subTest(name=name), TemporaryDirectory() as directory:
                app = ExcelApplication.open(source_fixture(Path(directory), profile, edits), with_vba=False)
                app.add_module(source, name='MarketRiskRunner')
                if error is None:
                    app.run(procedure)
                else:
                    with self.assertRaisesRegex(VBARuntimeError, error):
                        app.run(procedure)

    def test_interpreter_stages_only_verified_ranked_paths_and_restores_literals(self) -> None:
        """Exercise the typed annual vector and restoration under a local VBA interpreter."""
        cases = (
            ('matching', {}, None),
            ('false-proof', {('Trial_Projection', 'CP6'): False}, 'no verified settlement'),
            ('text-proof', {('Trial_Projection', 'CP6'): 'TRUE'}, 'no verified settlement'),
            ('wrong-year', {('Trial_Projection', 'B7'): 2030}, 'out of order'),
            ('extra-year', {('Trial_Projection', 'CP8'): True}, 'beyond its final year'),
            ('wrong-selector', {('Risk_Trials', 'B3'): 2}, 'not the selected'),
        )
        source = runner_source(SOURCE.read_text(encoding='ascii')) + EXERCISE
        for name, edits, error in cases:
            with self.subTest(name=name), TemporaryDirectory() as directory:
                app = ExcelApplication.open(source_fixture(Path(directory), 'Joint', edits), with_vba=False)
                app.add_module(source, name='MarketRiskRunner')
                if error is None:
                    self.assertEqual(app.run('WriteRankedKansasPaths'), '7|2028|-38')
                else:
                    with self.assertRaisesRegex(VBARuntimeError, error):
                        app.run('WriteRankedKansasPaths')

        with TemporaryDirectory() as directory:
            app = ExcelApplication.open(source_fixture(Path(directory), 'Joint', {(SHEET, 'B1'): 'damage'}),
                                        with_vba=False)
            app.add_module(source, name='MarketRiskRunner')
            self.assertIn('differs from the reviewed batch', app.run('WriteRankedKansasPaths'))
