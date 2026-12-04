"""Execute the protected Missouri receipt identity checks without desktop Excel."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Protection
from pyopenvba.apps.excel import ExcelApplication

from package_macro import _runner_source, retirement_publication_project
from shared_cash_retirement_writer import INSTALL_MARKER, RECEIPT_RECOVERY_MARKER, installed_writer_marker
from test_native_funding_proof_overlay import procedure


SOURCE = 'a' * 64
RECEIPT = 'Missouri Retirement Receipt'
ADDRESSES = ('B3', 'K9', 'K10')
HELPERS = (
    'Sub RequireMissouriRetirement', 'Function ReadMissouriTrial', 'Function MissouriReceiptTrialID',
    'Sub RequireOregonBoolean', 'Sub RequireStateLiteral', 'Sub RequireNoFormulas', 'Sub RequireText',
    'Function WholeNumber', 'Function IsNumericInput', 'Sub RaiseRunError',
)
HARNESS = '''
Private Const MO_SCHEMA As String = "private-mo-live-retirement-trial-v1"
Private Const ANNUAL_CAPACITY As Long = 126
Private Const RUN_ERROR As Long = vbObjectError + 5200
Private attempts As Long

Public Function CheckReceipt(ByVal rebuilt As Boolean, ByVal strictRead As Boolean) As String
    On Error GoTo Refused
    attempts = 0
    If strictRead Then
        If ReadMissouriTrial(ThisWorkbook, ThisWorkbook.Worksheets("Missouri Retirement Receipt"), 895) <> 895 Then _
            RaiseRunError "The unpaid balance receipt has changed."
    Else
        RequireMissouriRetirement ThisWorkbook, 895, rebuilt
    End If
    CheckReceipt = "accepted:" & CStr(attempts)
    Exit Function
Refused:
    CheckReceipt = "refused:" & CStr(attempts) & ":" & Err.Description
End Function

Private Sub RebuildMissouriTrial(ByVal book As Workbook, ByRef rebuilt As Boolean)
    attempts = attempts + 1
    rebuilt = True
    If Not book.Worksheets("Switch").Range("B4").Value2 Then
        book.Worksheets("Switch").Range("B3").Value2 = 0
    End If
End Sub
'''


def _fixture(
    path: Path, stale: dict[str, str], *, persistent: bool = False, unlocked: str = '', literal: str = '',
    ready: bool = True, physical: int | str = 895, market_formula: str = '=Risk_Trials!$B$3',
) -> None:
    """Stage locked formulas with a deterministic previous cache for a specific read."""
    workbook = Workbook()
    trials = workbook.active
    trials.title = 'Risk_Trials'
    trials['B3'] = physical
    market = workbook.create_sheet('Market_Paths')
    market['B3'] = market_formula
    market.protection.sheet = True
    receipt = workbook.create_sheet(RECEIPT)
    receipt.protection.sheet = True
    receipt['B2'] = 'private-mo-live-retirement-trial-v1'
    receipt['B4'], receipt['B5'] = '=TRUE()', '=3'
    receipt['B6'] = '=TRUE()' if ready else '=FALSE()'
    for address in ADDRESSES:
        current = 'Risk_Trials!$B$3'
        receipt[address] = f'=IF(Switch!B3=1,{stale[address]},{current})' if address in stale else f'={current}'
    if unlocked:
        receipt[unlocked].protection = Protection(locked=False)
    if literal:
        receipt[literal] = 895
    switch = workbook.create_sheet('Switch')
    switch['B3'], switch['B4'] = 1, persistent
    workbook.save(path)
    workbook.close()


class MissouriReceiptRecoveryTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Run the exact helpers for both installed writer versions."""
        cls.modules = {}
        for recovery in (False, True):
            source = _runner_source(False, None, ordered=True, retirement_source_sha256=SOURCE,
                                    retirement_receipt_recovery=recovery)
            cls.modules[recovery] = '\n'.join(
                (HARNESS, *(procedure(source, f'Private {helper}(') for helper in HELPERS)),
            )
        source = _runner_source(False, None, ordered=True, retirement_source_sha256=SOURCE,
                                retirement_receipt_recovery=True)
        cls.refresh = procedure(source, 'Private Sub RefreshMissouriUnpaidCapture(')

    def _read(self, path: Path, *, recovery: bool = True, used: bool = False, strict: bool = False) -> str:
        """Read the exact compiled helper while recording any rebuild attempt."""
        app = ExcelApplication.open(path, with_vba=False)
        app.add_module(self.modules[recovery], name='MissouriPendingWitness')
        return app.run('CheckReceipt', used, strict)

    def test_blank_receipt_rebuilds_once_and_then_requires_exact_ids(self) -> None:
        """Recover only from a transient blank on any of the three verified formula cells."""
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'capture.xlsx'
            for address in ADDRESSES:
                with self.subTest(address=address):
                    _fixture(path, {address: '""'})
                    self.assertRegex(self._read(path, recovery=False), '^refused:0:')
                    self.assertEqual(self._read(path), 'accepted:1')
                    self.assertRegex(self._read(path, used=True), rf'^refused:0:Trial 895.*{address}\.$')
                    _fixture(path, {address: '""'}, persistent=True)
                    self.assertRegex(self._read(path), rf'^refused:1:Trial 895.*{address}\.$')

            _fixture(path, {})
            self.assertEqual(self._read(path), self._read(path, recovery=False))
            self.assertEqual(self._read(path), 'accepted:0')
            _fixture(path, dict.fromkeys(ADDRESSES, '894'))
            self.assertEqual(self._read(path), self._read(path, recovery=False))
            self.assertEqual(self._read(path), 'accepted:1')

    def test_mixed_rows_invalid_types_and_changed_inputs_fail(self) -> None:
        """Reject prohibited evidence before resorting to a rebuild."""
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'rejected.xlsx'
            for invalid in ('"text"', '"895"', 'TRUE()', '0', '0.5', '2014', '2208', '#N/A'):
                with self.subTest(invalid=invalid):
                    _fixture(path, {'B3': '""', 'K9': invalid})
                    self.assertRegex(self._read(path), '^refused:0:')
            _fixture(path, {'K9': '894'})
            self.assertRegex(self._read(path), '^refused:0:The Missouri annual receipts')
            _fixture(path, {'B3': '""'})
            workbook = load_workbook(path)
            workbook[RECEIPT]['K9'] = '=894'
            workbook.save(path)
            workbook.close()
            self.assertRegex(self._read(path), '^refused:1:The Missouri annual receipts')
            options = (
                {'unlocked': 'B3'}, {'literal': 'K10'}, {'ready': False}, {'physical': 894},
                {'physical': '=895'}, {'market_formula': '=Risk_Trials!B3'},
            )
            for bad in options:
                with self.subTest(bad=bad):
                    _fixture(path, {'K9': '""'}, **bad)
                    self.assertRegex(self._read(path), '^refused:0:')

    def test_unpaid_refresh_has_strict_reads_before_and_after_recalculation(self) -> None:
        """Keep debt refresh from borrowing a second pending receipt recovery."""
        strict = 'ReadMissouriTrial(book, receipt, code) <> code'
        self.assertEqual(self.refresh.count(strict), 2)
        self.assertLess(self.refresh.index(strict), self.refresh.index('nominal.Calculate'))
        self.assertGreater(self.refresh.rindex(strict), self.refresh.index('aggregate.Calculate'))
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'debt.xlsx'
            for address in ADDRESSES:
                with self.subTest(address=address):
                    _fixture(path, {address: '""'})
                    self.assertRegex(self._read(path, strict=True), rf'^refused:0:Trial 895.*{address}\.$')

    def test_installed_writer_requires_the_known_literal(self) -> None:
        """Reject unknown or formula-based version claims."""
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'registered.xlsx'
            for value in (INSTALL_MARKER, RECEIPT_RECOVERY_MARKER, None, 'v3', f'="{RECEIPT_RECOVERY_MARKER}"'):
                with self.subTest(value=value):
                    workbook = Workbook()
                    workbook.active.title = 'Risk_Data'
                    workbook.active['Z12'] = value
                    workbook.save(path)
                    workbook.close()
                    with ZipFile(path) as archive:
                        if value in (INSTALL_MARKER, RECEIPT_RECOVERY_MARKER):
                            self.assertEqual(installed_writer_marker(archive), value)
                        else:
                            with self.assertRaisesRegex(ValueError, 'retirement writer identity'):
                                installed_writer_marker(archive)

    def test_cleaned_publication_requires_the_candidate_writer_version(self) -> None:
        """Refuse a changed known version even when the candidate module verifies."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            candidate, saved = root / 'qualified.xlsm', root / 'mac-save.xlsm'
            for path, writer in ((candidate, INSTALL_MARKER), (saved, RECEIPT_RECOVERY_MARKER)):
                workbook = Workbook()
                workbook.active.title = 'Risk_Data'
                workbook.active['Z12'] = writer
                workbook.save(path)
                workbook.close()
            with patch('package_macro.verify_retirement_release_project', return_value='reviewed runner'):
                with self.assertRaisesRegex(ValueError, 'changed the installed retirement writer version'):
                    retirement_publication_project(candidate, saved, SOURCE)
