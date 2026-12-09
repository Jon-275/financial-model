"""Keep the retirement attachment tied to the same reviewed native transaction."""

from copy import copy
from hashlib import sha256
from os import environ
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl import Workbook as Author
from pyopenvba.apps.excel import ExcelApplication
from pyopenvba.cfb import CFB

from missouri_dual_profile import MissouriFilingSource, mount_missouri_filing_pair
from oregon_combined_native import audit_runner
from package_macro import (
    _runner_source, package_macro, verify_retirement_desktop_project, verify_retirement_release_project,
)
from risk_engine.scenario import ScenarioError, load_scenario
from shared_cash_native_source import RETIREMENT_EDITOR, RETIREMENT_SCHEMA, require_retirement_source_bytes
from shared_cash_retirement_writer import _gate, _trial_gate, prepare_installation
from test_native_funding_proof_overlay import procedure
from state_policy import CALIFORNIA_POLICY_V1, runner_for
from test_risk_missouri_dual_profile import (
    COMMON, FIXTURES, JOINT, MOUNTED, SINGLE, digest, mount_checkout_profiles,
)


RUNNER_SHA256 = '01d21dc096341d6d8a0474209a7f097e3b6e52e949340d871ab06c5e751bd7a4'
SAVED = environ.get('SIX_STATE_QUALIFIED_WORKBOOK')


class SharedRetirementWriterTests(TestCase):
    def test_exact_qualified_runner_orders_receipts_capture_and_rollback(self) -> None:
        """Bind the released source and check both states before reading any result."""
        source = _runner_source(False,None,ordered=True,retirement_source_sha256=MOUNTED)
        # The qualified release runner was written for ca-individual-v1; only that literal moves.
        self.assertEqual(sha256(runner_for(source, CALIFORNIA_POLICY_V1).encode('ascii')).hexdigest(), RUNNER_SHA256)
        capture = source.split('Private Function CaptureTrial(',1)[1].split('End Function',1)[0]
        checks = ('FinishTrialCalculation', 'RequireCombinedOregonCapture book, code',
                  'RequireMissouriRetirement book, code, rebuiltMissouri', 'source.Calculate',
                  'RefreshMissouriUnpaidCapture book, code', 'RequireSharedCaptureIdentity book, context',
                  'values = source.Value2', 'CaptureBalancesAgree')
        offsets = [capture.index(check) for check in checks]
        self.assertEqual(offsets, sorted(offsets))
        self.assertEqual(source.count('Application.CalculateFullRebuild'), 1)
        self.assertIn('If attempt = 2 And primary And SameStateText(mSharedState, "MO") Then', capture)
        for missing in ('RequireCombinedOregonCapture book, code', 'RestoreOregonReceipt(savedReceipt, oldReceipt)'):
            with self.subTest(missing=missing), self.assertRaisesRegex(ValueError,'transaction changed'):
                audit_runner(source.replace(missing,'',1))
        anchors = ('ReadMissouriTrial(book, receipt, code) <> code', 'RequireMissouriDebtFormulas valuation',
                   'nominal.Calculate', 'displayed.Calculate', 'aggregate.Calculate')
        retry = source.split('Private Sub RefreshMissouriUnpaidCapture(',1)[1].split('End Sub',1)[0]
        self.assertEqual(sorted(retry.index(event) for event in anchors), [retry.index(event) for event in anchors])
        self.assertEqual(retry.count('ReadMissouriTrial(book, receipt, code) <> code'), 2)

    def test_batch_stays_separate_from_selected_trials_and_refuses_wrong_source(self) -> None:
        """Keep the selector-zero gate and refuse fallback to an unrelated runner."""
        admission = _gate(MOUNTED)
        selected = _trial_gate('=CommonCapture')
        for field in ('H$50', '$B$4', RETIREMENT_EDITOR, RETIREMENT_SCHEMA, MOUNTED):
            self.assertIn(field,admission)
        self.assertNotIn('H$49',admission)
        self.assertNotIn("'Missouri Retirement Receipt'!$B$6",admission)
        self.assertIn("'Missouri Retirement Receipt'!$B$6",selected)
        self.assertIn('H$49',selected)
        self.assertTrue(selected.endswith('CommonCapture))'))
        with self.assertRaisesRegex(ValueError,'on its own'):
            _runner_source(False,None,ordered=True,ordered_catalog_marketplace=True,retirement_source_sha256=MOUNTED)
        with self.assertRaisesRegex(ValueError,'changed after it was approved'):
            prepare_installation(b'not the approved archive',MOUNTED)

    def test_missouri_rejects_stale_annual_or_max_debt_even_with_current_trial_ids(self) -> None:
        """Execute the generated debt check against protected typed receipt values."""
        source = _runner_source(False, None, ordered=True, retirement_source_sha256=MOUNTED)
        balance = procedure(source, 'Private Function CaptureBalancesAgree(')
        self.assertIn('If primary And SameStateText(mSharedState, "MO") Then\n'
                      '        If Not MissouriUnpaidCaptureAgrees(book, values, years, detail) Then Exit Function', balance)
        self.assertLess(balance.index('AnnualClosingsAgree'), balance.index('MissouriUnpaidCaptureAgrees'))
        self.assertLess(balance.index('MissouriUnpaidCaptureAgrees'), balance.index('If pairedRow > 0'))

        harness = '''
Private Const MAX_UNPAID_FIELD As Long = 5

Public Function CheckDebt(ByVal highest As Double) As String
    Dim values(1 To 1, 1 To 5) As Variant, detail As String
    values(1, 5) = highest
    If MissouriUnpaidCaptureAgrees(ThisWorkbook, values, 3, detail) Then
        CheckDebt = "accepted"
    Else
        CheckDebt = detail
    End If
End Function

Private Function AtTrialAge(ByVal book As Workbook, ByVal period As Long, ByVal label As String) As String
    AtTrialAge = label & " in period " & CStr(period)
End Function
'''
        helpers = ('MissouriUnpaidCaptureAgrees', 'IsNumericInput', 'SameCaptureValue')
        module = '\n'.join((harness, *(procedure(source, f'Private Function {name}(') for name in helpers)))
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'typed-debt.xlsx'
            workbook = Author()
            workbook.active.title = 'Risk_Trials'
            workbook['Risk_Trials']['B3'] = 1735
            market = workbook.create_sheet('Market_Paths')
            market['B3'] = '=Risk_Trials!$B$3'
            market.protection.sheet = True
            receipt = workbook.create_sheet('Missouri Retirement Receipt')
            receipt.protection.sheet = True
            receipt['B3'], receipt['B5'], receipt['B6'] = '=Risk_Trials!$B$3', '=3', '=TRUE()'
            receipt['K9'], receipt['K10'] = '=Risk_Trials!$B$3', '=Risk_Trials!$B$3'
            receipt['AG9'], receipt['AU9'], receipt['AV9'] = '=2', '=20', '=80'
            receipt['AG10'], receipt['AU10'], receipt['AV10'] = '=1', '=10', '=30'
            display = workbook.create_sheet('Trial_Projection')
            cases = (
                ('current', 0, 50, 50, 'accepted'),
                ('stale opening', .01, 50, 50, 'Recalculate the Missouri opening unpaid balance.'),
                ('stale CJ', 0, 49.999999999, 50, 'The unpaid balance compared with the Missouri cash receipt in period 2'),
                ('stale F7', 0, 50, 49.999999999, 'The largest unpaid balance differs from the Missouri cash receipts.'),
            )
            for label, opening, annual, aggregate, expected in cases:
                with self.subTest(case=label):
                    display['CJ5'], display['CJ6'], display['CJ7'] = f'={opening}', f'={annual}', '=40'
                    workbook.save(path)
                    app = ExcelApplication.open(path, with_vba=False)
                    app.add_module(module, name='MissouriDebtTest')
                    self.assertEqual(app.run('CheckDebt', aggregate), expected)

    def test_installs_reviewed_writer_from_checkout(self) -> None:
        """Use ordinary repository inputs to exercise the full attachment and VBA check."""
        with TemporaryDirectory(prefix='retirement-native-checkout-') as directory:
            root = Path(directory)
            _, mounted, _ = mount_checkout_profiles(root)
            installed = root / 'candidate.xlsm'
            source = digest(mounted)
            package_macro(mounted, installed, retirement_source_sha256=source)
            expected = _runner_source(False, None, ordered=True, retirement_source_sha256=source)
            self.assertEqual(verify_retirement_release_project(installed, source), expected)
            saved = root / 'desktop-save.xlsm'
            with ZipFile(installed) as build, ZipFile(saved, 'x', ZIP_DEFLATED) as desktop:
                vba = 'xl/vbaProject.bin'
                project = CFB.from_bytes(build.read(vba))
                project.add_stream_at(('VBA',), '__SRP_1a', b'Excel cache')
                for name in build.namelist():
                    desktop.writestr(name, project.to_bytes() if name == vba else build.read(name))
            self.assertEqual(verify_retirement_desktop_project(saved, source), expected)
            with self.assertRaisesRegex(ValueError, 'unexpected records'):
                verify_retirement_release_project(saved, source)

            recovery = root / 'candidate-recovery.xlsm'
            package_macro(mounted, recovery, retirement_source_sha256=source, retirement_receipt_recovery=True)
            self.assertEqual(verify_retirement_release_project(recovery, source),
                             _runner_source(False, None, ordered=True, retirement_source_sha256=source,
                                            retirement_receipt_recovery=True))
            for candidate in (installed, recovery):
                with self.assertRaisesRegex(ScenarioError, 'use Run market risk on Summary in desktop Excel'):
                    load_scenario(candidate)


    @skipUnless(FIXTURES,'Set MISSOURI_MOUNT_FIXTURES to the exact retained fictional workbook directory.')
    def test_retirement_mount_and_full_archive_installation(self) -> None:
        """Rebuild the initial package from its pinned editor and donor worksheets."""
        fixture = Path(FIXTURES)
        common, mounted = fixture/'closed-dual-ready.xlsx', fixture/'closed-dual-assembled.xlsx'
        self.assertEqual(digest(common),COMMON)
        self.assertEqual(digest(mounted),MOUNTED)
        with TemporaryDirectory(prefix='retirement-native-attachment-') as directory:
            root = Path(directory)
            fresh, candidate = root/'mounted.xlsx', root/'candidate.xlsm'
            mount_missouri_filing_pair(
                common, MissouriFilingSource(fixture/'single-raw.xlsx',SINGLE),
                MissouriFilingSource(fixture/'joint-raw.xlsx',JOINT), fresh,
                approved_common_sha256=COMMON, retirement=True,
            )
            require_retirement_source_bytes(fresh.read_bytes(),mounted=True)
            pinned = root/'reproduced-release-source.xlsx'
            with (ZipFile(fresh) as actual, ZipFile(mounted) as approved,
                  ZipFile(pinned,'x',ZIP_DEFLATED) as reproduced):
                self.assertEqual(actual.namelist(),approved.namelist())
                for member in approved.infolist():
                    payload = actual.read(member.filename)
                    self.assertEqual(payload,approved.read(member.filename),member.filename)
                    reproduced.writestr(copy(member),payload)
            self.assertEqual(digest(pinned),MOUNTED)
            package_macro(pinned,candidate,retirement_source_sha256=MOUNTED)
            self.assertEqual(sha256(verify_retirement_release_project(candidate,MOUNTED).encode('ascii')).hexdigest(),
                             RUNNER_SHA256)

    @skipUnless(SAVED,'Set SIX_STATE_QUALIFIED_WORKBOOK to the retained workbook with the initial runner.')
    def test_qualified_mac_artifact_has_the_reviewed_runner(self) -> None:
        """Verify the exact source and code-name links in the saved native results."""
        runner = verify_retirement_desktop_project(Path(SAVED), MOUNTED)
        self.assertEqual(sha256(runner.encode('ascii')).hexdigest(),RUNNER_SHA256)
