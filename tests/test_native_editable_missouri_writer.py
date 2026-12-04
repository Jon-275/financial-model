"""Bind editable Missouri to the common native trial transaction."""

from contextlib import closing
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl import Workbook, load_workbook

from author_model import author
from package_macro import _runner_source, package_macro, verify_retirement_release_project
from package_model import pack, paths, read, x
from shared_cash_native_source import (
    EDITABLE_MISSOURI_POLICY, EDITABLE_MISSOURI_POLICY_VERSION, _context, _editable_missouri_market_check,
    _editable_missouri_market_prefix, require_editable_missouri_policy,
)
from shared_cash_retirement_writer import (
    EDITABLE_MISSOURI_MARKER, _gate, _trial_gate, installed_writer_marker, prepare_installation,
)
from test_native_funding_proof_overlay import procedure

SOURCE = 'b' * 64
ROOT = Path(__file__).resolve().parents[1]


def unopened_source(directory: Path) -> Path:
    """Compile an unmounted package with the editable policy deliberately closed."""
    template = ROOT / 'workbook/build-template.xlsx'
    plan_path, draft, unhidden, source = (
        directory / name for name in ('plan.json', 'draft.xlsx', 'unhidden.xlsx', 'source.xlsx')
    )
    run([executable, str(ROOT / 'tools/model_plan.py'), '--test-ordered-six-state-retirement-native-source',
         str(template), str(plan_path)], check=True, capture_output=True, text=True)
    plan = json.loads(plan_path.read_text())
    plan['order'].append(EDITABLE_MISSOURI_POLICY)
    plan['cells'][EDITABLE_MISSOURI_POLICY] = {'B2': EDITABLE_MISSOURI_POLICY_VERSION, 'B4': '=FALSE()'}
    market, tax = (plan['cells'][name] for name in ('Market_Paths', 'Tax_Tables'))

    def put(address: str, value: str, _style: str) -> None:
        """Install the actual editable context on the full compiled market sheet."""
        market[address] = value

    with closing(load_workbook(template, read_only=True)) as baseline:
        _context(put, lambda cell: tax[cell] if cell in tax else baseline['Tax_Tables'][cell].value,
                 stable_parameters=True, editable_missouri=True)
    market['AL4'] = f'{_editable_missouri_market_prefix()}{market["AL4"][1:]})'
    market['AL7'] = _editable_missouri_market_check()
    plan_path.write_text(json.dumps(plan))
    author(plan, draft)
    run([executable, str(ROOT / 'tools/package_model.py'), str(template), str(plan_path), str(draft), str(unhidden)],
        check=True, capture_output=True, text=True)
    # This branch prepares the writer before the live worksheet authoring lands.
    with ZipFile(unhidden) as original, ZipFile(source, 'x', ZIP_DEFLATED) as output:
        workbook = 'xl/workbook.xml'
        tabs = read(original, workbook)
        tabs.find(f'{x("sheets")}/{x("sheet")}[@name="{EDITABLE_MISSOURI_POLICY}"]').set('state', 'hidden')
        for item in original.infolist():
            output.writestr(item.filename, pack(tabs) if item.filename == workbook else original.read(item))
    return source


class EditableMissouriWriterTests(TestCase):
    def test_admission_requires_live_policy_and_ordinary_checks(self) -> None:
        """Use today's saved inputs and the common selected trial validation."""
        gate = _gate(SOURCE, editable_missouri=True)
        self.assertIn('missouri-editable-policy-v1', gate)
        self.assertIn("_xlfn.ISFORMULA(Missouri_Policy!$B$4)", gate)
        self.assertIn('IF(AL6="OK",AL4,AL6)', gate)
        self.assertIn(SOURCE, gate)
        self.assertNotIn("'Missouri_Policy'!", gate)
        runner = _runner_source(False, None, ordered=True, retirement_source_sha256=SOURCE,
                                retirement_editable_missouri=True)
        self.assertNotIn("'Missouri_Policy'!", runner)
        self.assertNotIn('Missouri Retirement Receipt', gate)
        selected = _trial_gate('=CommonCapture', editable_missouri=True)
        self.assertIn('CommonCapture', selected)
        self.assertIn("Missouri_Policy!$B$4", selected)
        self.assertNotIn('Missouri Retirement Receipt', selected)
        self.assertEqual(_editable_missouri_market_prefix(), '=IF(EXACT(Inputs!$B$136,"MO"),AL7,')
        trial = _editable_missouri_market_check()
        for check in ('Trial_Inputs!$B$136', 'Inputs!$B$129', 'Risk_Settings!B29', 'AL5="OK"'):
            self.assertIn(check, trial)

    def test_selected_trial_reconciles_through_common_transaction(self) -> None:
        """Keep route, trial and portfolio checks ahead of atomic publication."""
        source = _runner_source(False, None, ordered=True, retirement_source_sha256=SOURCE,
                                retirement_editable_missouri=True)
        entry = procedure(source, 'Private Function ReadPrivateRoute(')
        self.assertIn('RequireEditableMissouriPolicy book', entry)
        capture = procedure(source, 'Private Function CaptureTrial(')
        events = (
            'FinishTrialCalculation', 'RequireCombinedOregonCapture book, code',
            'RequireKansasTrialYears book', 'source.Calculate',
            'CheckCancelled\n        If SameStateText(mSharedState, "MO") Then RequireEditableMissouriTrial book, code',
            'RequireSharedCaptureIdentity book, context',
            'values = source.Value2', 'CaptureBalancesAgree',
        )
        self.assertEqual([capture.index(event) for event in events],
                         sorted(capture.index(event) for event in events))
        self.assertNotIn('Missouri Retirement Receipt', source)
        self.assertNotIn('RebuildMissouriTrial', source)
        self.assertIn('AnnualClosingsAgree(book, years, detail)', source)
        self.assertIn('RestoreResults(', source)

    def test_policy_identity_enters_the_assumption_record(self) -> None:
        """Recompute the signed context when the selected Missouri policy changes."""
        fields: dict[str, str] = {}

        def put(address: str, value: str, _style: str) -> None:
            """Collect the exact authored capture formulas without a workbook build."""
            fields[address] = value

        _context(put, lambda _address: None, stable_parameters=True, editable_missouri=True)
        policy_row = next(addr[2:] for addr, value in fields.items() if value == 'Missouri editable policy')
        self.assertIn(f'{EDITABLE_MISSOURI_POLICY}!$B$2', fields[f'BB{policy_row}'])
        self.assertIn(f'BB{policy_row}', fields[f'BC{policy_row}'])
        self.assertTrue(any(f'BC{policy_row}' in formula for address, formula in fields.items() if address.startswith('BD')))

    def test_policy_requires_a_protected_formula_and_a_clean_source(self) -> None:
        """Reject copied values, exposed logic, and any prepared-case overlay."""
        with closing(Workbook()) as book:
            policy = book.create_sheet(EDITABLE_MISSOURI_POLICY)
            policy.sheet_state = 'hidden'
            policy.protection.sheet = True
            policy['B2'], policy['B4'] = EDITABLE_MISSOURI_POLICY_VERSION, '=TRUE()'
            market = book.create_sheet('Market_Paths')
            market['AL4'] = _editable_missouri_market_prefix() + '"OTHER")'
            market['AL7'] = _editable_missouri_market_check()

            def verify() -> None:
                """Inspect the actual zipped sheet controls through the source guard."""
                staged = BytesIO()
                book.save(staged)
                with ZipFile(staged) as archive:
                    require_editable_missouri_policy(book, archive, read(archive, 'xl/workbook.xml'))

            verify()
            policy['B4'] = True
            with self.assertRaisesRegex(ValueError, 'live admission formula'):
                verify()
            policy['B4'] = '=TRUE()'
            policy.sheet_state = 'visible'
            with self.assertRaisesRegex(ValueError, 'Protect and hide'):
                verify()
            policy.sheet_state = 'hidden'
            market['AL4'] = '=TRUE()'
            with self.assertRaisesRegex(ValueError, 'household and risk checks'):
                verify()
            market['AL4'] = _editable_missouri_market_prefix() + '"OTHER")'
            market['AL7'] = 'OK'
            with self.assertRaisesRegex(ValueError, 'Market_Paths!AL7'):
                verify()
            book.create_sheet('MS 001')
            with self.assertRaisesRegex(ValueError, 'no prepared cases'):
                verify()

    def test_packages_unmounted_editable_runner_with_missouri_admission_closed(self) -> None:
        """Exercise the real archive install and verification without a live Missouri case."""
        with TemporaryDirectory(prefix='missouri-editable-package-') as folder:
            root = Path(folder)
            source = unopened_source(root)
            approved = sha256(source.read_bytes()).hexdigest()
            packaged = root / 'candidate.xlsm'
            package_macro(source, packaged, retirement_source_sha256=approved, retirement_editable_missouri=True)
            with ZipFile(packaged) as archive:
                self.assertEqual(installed_writer_marker(archive), EDITABLE_MISSOURI_MARKER)
                self.assertNotIn('Missouri Retirement Receipt', paths(archive))
            with closing(load_workbook(packaged, read_only=True)) as workbook:
                self.assertEqual(workbook[EDITABLE_MISSOURI_POLICY]['B4'].value, '=FALSE()')
                self.assertEqual(workbook['Risk_Data']['Z13'].value, approved)
            runner = verify_retirement_release_project(packaged, approved)
            self.assertIn('RequireEditableMissouriPolicy book', runner)
            self.assertNotIn('Missouri Retirement Receipt', runner)
            self.assertEqual(sha256(source.read_bytes()).hexdigest(), approved)

    def test_editable_mode_cannot_use_a_prepared_runner(self) -> None:
        """Reject missing source digests and the incompatible legacy recovery mode."""
        with self.assertRaisesRegex(ValueError, 'source'):
            _runner_source(False, None, ordered=True, retirement_editable_missouri=True)
        with self.assertRaisesRegex(ValueError, 'editable Missouri'):
            _runner_source(False, None, ordered=True, retirement_source_sha256=SOURCE,
                           retirement_editable_missouri=True, retirement_receipt_recovery=True)
        with self.assertRaisesRegex(ValueError, 'changed after it was approved'):
            prepare_installation(b'changed source', SOURCE, editable_missouri=True)
