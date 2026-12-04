"""Bind editable Missouri to the common native trial transaction."""

from contextlib import closing
from io import BytesIO
from unittest import TestCase
from zipfile import ZipFile

from openpyxl import Workbook

from package_macro import _runner_source
from package_model import read
from shared_cash_native_source import (
    EDITABLE_MISSOURI_POLICY, EDITABLE_MISSOURI_POLICY_VERSION, _context, _editable_missouri_market_check,
    _editable_missouri_market_prefix, require_editable_missouri_policy,
)
from shared_cash_retirement_writer import _gate, _trial_gate, prepare_installation
from test_native_funding_proof_overlay import procedure

SOURCE = 'b' * 64


class EditableMissouriWriterTests(TestCase):
    def test_admission_requires_live_policy_and_ordinary_checks(self) -> None:
        """Use today's saved inputs and the common selected trial validation."""
        gate = _gate(SOURCE, editable_missouri=True)
        self.assertIn('missouri-editable-policy-v1', gate)
        self.assertIn("_xlfn.ISFORMULA('Missouri_Policy'!$B$4)", gate)
        self.assertIn('IF(AL6="OK",AL4,AL6)', gate)
        self.assertIn(SOURCE, gate)
        self.assertNotIn('Missouri Retirement Receipt', gate)
        selected = _trial_gate('=CommonCapture', editable_missouri=True)
        self.assertIn('CommonCapture', selected)
        self.assertIn("'Missouri_Policy'!$B$4", selected)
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
            'RequireKansasTrialYears book', 'RequireEditableMissouriTrial book, code',
            'source.Calculate', 'RequireSharedCaptureIdentity book, context',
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
        self.assertIn(f"'{EDITABLE_MISSOURI_POLICY}'!$B$2", fields[f'BB{policy_row}'])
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

    def test_editable_mode_cannot_use_a_prepared_runner(self) -> None:
        """Reject missing source digests and the incompatible legacy recovery mode."""
        with self.assertRaisesRegex(ValueError, 'source'):
            _runner_source(False, None, ordered=True, retirement_editable_missouri=True)
        with self.assertRaisesRegex(ValueError, 'editable Missouri'):
            _runner_source(False, None, ordered=True, retirement_source_sha256=SOURCE,
                           retirement_editable_missouri=True, retirement_receipt_recovery=True)
        with self.assertRaisesRegex(ValueError, 'changed after it was approved'):
            prepare_installation(b'changed source', SOURCE, editable_missouri=True)
