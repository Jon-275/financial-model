"""Check the Missouri risk and funding capture with the exact prepared receipts."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from zipfile import ZIP_DEFLATED, ZipFile

from missouri_mount_parts import _cells, _write
from missouri_shared_capture import READY, STATE, _formulas, compile_parts, verify_parts
from package_macro import SOURCE
from package_model import pack, paths, read, x
from shared_cash_private_report import data_formulas
from shared_cash_private_writer import audit_transaction_order, runner_source
from test_risk_missouri_dual_profile import FIXTURES, MOUNTED, digest


class MissouriSharedCaptureFormulas(TestCase):
    def test_derived_shared_writer_and_report_keep_the_freshness_gates(self) -> None:
        """Keep the inherited transaction and report checks before attaching the new routes."""
        runner = runner_source(SOURCE.read_text(encoding='ascii'), stable_parameters=True)
        audit_transaction_order(runner)
        self.assertIn('RequirePrivateRoute book', runner)
        formulas = data_formulas(stable_parameters=True)
        self.assertIn('EXACT(Risk_Data!$Z$8,Market_Paths!$BB$3)', formulas['AA6'])
        self.assertIn('EXACT(Market_Paths!$AL$3,"OK")', formulas['AA6'])

    def test_capture_has_cash_ledger_units_and_protected_horizon(self) -> None:
        """Keep owner IRA cents, nominal debt and current-value funding distinct."""
        authored = _formulas()
        self.assertEqual(authored['Trial_Inputs']['B70'], f"IF({READY},'Missouri Retirement Receipt'!$B$5,0)")
        first, cash = authored['Trial_Projection'], authored['Trial_Cash_Flow']
        self.assertIn('SUM(BC6,BE6)', first['BH6'])
        self.assertIn('BH6/G6', first['BN6'])
        self.assertIn('SUM(Trial_Cash_Flow!O6,Trial_Cash_Flow!Q6)', first['BR6'])
        self.assertIn("SUM('Missouri Retirement Receipt'!Z9,'Missouri Retirement Receipt'!AA9)/100", first['W6'])
        self.assertIn("'Missouri Retirement Receipt'!AU9", cash['O6'])
        self.assertIn("'Missouri Retirement Receipt'!AV9", cash['Q6'])
        self.assertIn("AE7/Trial_Projection!G6", authored['Market_Paths']['AF7'])


@skipUnless(FIXTURES, 'Set MISSOURI_MOUNT_FIXTURES to the exact retained fictional workbook directory.')
class MissouriSharedCaptureReplay(TestCase):
    def test_compiles_approved_formulas_and_refuses_stale_parts(self) -> None:
        """Require both active receipt formulas and untouched formulas for other states."""
        source = Path(FIXTURES) / 'closed-dual-assembled.xlsx'
        self.assertEqual(digest(source), MOUNTED)
        with TemporaryDirectory() as directory, ZipFile(source) as approved:
            result = Path(directory) / 'capture.xlsx'
            compiled = compile_parts(approved)
            tabs = paths(approved)
            self.assertEqual(set(compiled), {tabs[sheet] for sheet in _formulas()})
            self.copy_parts(approved, result, compiled)
            with ZipFile(result) as issued:
                verify_parts(issued, approved_source=approved)
                checks = {
                    ('Trial_Inputs', 'B70'), ('Trial_Projection', 'W6'), ('Trial_Projection', 'BH6'),
                    ('Trial_Cash_Flow', 'Q6'), ('Market_Paths', 'AF7'), ('Trial_Checks', 'N6'),
                }
                for name, address in checks:
                    former = _cells(read(approved, tabs[name]))[address].findtext(x('f'))
                    changed = _cells(read(issued, tabs[name]))[address].findtext(x('f'))
                    expected = _formulas()[name][address]
                    self.assertEqual(changed, f'IF({STATE},{expected},{former})')
                projection = tabs['Trial_Projection']
                draft = read(issued, projection)
                _write(draft, 'BH6', f'=IF({STATE},{_formulas()["Trial_Projection"]["BH6"]},0)')
                replaced = Path(directory) / 'fallback.xlsx'
                self.copy_parts(issued, replaced, {projection: pack(draft)})
                with ZipFile(replaced) as invalid, self.assertRaisesRegex(ValueError, 'approved worksheet Trial_Projection'):
                    verify_parts(invalid, approved_source=approved)

            receipt = tabs['Missouri Retirement Receipt']
            draft = read(approved, receipt)
            _write(draft, 'K51', '=1')
            replaced = Path(directory) / 'receipt.xlsx'
            self.copy_parts(approved, replaced, {receipt: pack(draft)})
            with ZipFile(replaced) as invalid, self.assertRaisesRegex(ValueError, 'receipt changed at K51'):
                compile_parts(invalid)

    @staticmethod
    def copy_parts(archive: ZipFile, result: Path, changed: dict[str, bytes]) -> None:
        """Write the disposable package without saving through a workbook application."""
        with ZipFile(result, 'x', ZIP_DEFLATED) as copy:
            for part in archive.namelist():
                copy.writestr(part, changed[part] if part in changed else archive.read(part))
