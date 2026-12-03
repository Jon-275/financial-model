"""Require the exact private invested workbook and receipt runner together."""

from pathlib import Path
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
import unittest

from package_macro import _runner_source, package_macro, verify_project
from test_native_kansas_invested_receipt import FLAG, WORKBOOK_SCHEMA
from test_risk_kansas_dated_settlement import ROOT
from test_risk_kansas_invested_stresses import KANSAS_SINGLE, STRESS_SETTINGS, stage
from test_risk_kansas_variable_cpi import tamper_formula


class KansasInvestedPackageTests(unittest.TestCase):
    def test_invested_runner_is_scoped(self) -> None:
        """Publish only after checking the selected settlement and committing its static receipt."""
        current = _runner_source(False, None, kansas_invested_preflight=True)
        self.assertIn('"retirement-risk-native-ks-v3"', current)
        self.assertIn('"native-risk-ks-v3|"', current)
        self.assertIn('RequireKansasTrialYears book', current)
        self.assertIn('savedReceipt.Value2 = mKansasReceipt', current)
        self.assertIn('RestoreKansasReceipt(savedReceipt, oldReceipt)', current)
        self.assertIn('invested brokerage settlement', current)
        for conflict in ('kansas_market_preflight', 'kansas_variable_cpi_preflight', 'state_filing_preflight'):
            with self.subTest(conflict=conflict), self.assertRaisesRegex(ValueError, 'Kansas market preflight'):
                _runner_source(False, None, kansas_invested_preflight=True, **{conflict: True})

    def test_exact_layout_rejects_capture_bypasses(self) -> None:
        """Refuse a damaged receipt, stale year guard or cash-hardwired return."""
        with TemporaryDirectory() as temp:
            root = Path(temp)
            source = ROOT / 'workbook/build-template.xlsx'
            plan, author, draft = (root / name for name in ('plan.json', 'author.xlsx', 'draft.xlsx'))
            for tool, arguments in (('model_plan', (FLAG, source, plan)), ('author_model', (plan, author)),
                                    ('package_model', (source, plan, author, draft))):
                result = run((executable, str(ROOT/'tools'/f'{tool}.py'), *map(str, arguments)),
                             check=False, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(WORKBOOK_SCHEMA, plan.read_text())
            approved = root/'approved.xlsx'
            stage(draft, approved, KANSAS_SINGLE, 2001, STRESS_SETTINGS)
            native = root/'approved.xlsm'
            package_macro(approved, native, kansas_invested_preflight=True)
            verify_project(native, kansas_invested_preflight=True)
            with self.assertRaisesRegex(ValueError, 'reviewed Kansas workbook'):
                verify_project(native, kansas_variable_cpi_preflight=True)
            for name, sheet, cell, formula, reason in (
                ('receipt', 'Kansas_Market_Receipt', 'C20', 'TRUE()', 'fiscal receipt'),
                ('household', 'Kansas_Market_Receipt', 'F123', '0', 'fiscal receipt'),
                ('settlement', 'Market_Paths', 'AL7', '"OK"', 'altered calendar'),
                ('return', 'Market_Paths', 'AA8', '0', 'altered calendar'),
                ('year', 'Trial_Funding_Calc', 'BA125', '"Kansas case ready"', 'funding check'),
            ):
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, reason):
                    impaired = root/f'{name}.xlsx'
                    tamper_formula(approved, impaired, sheet, cell, formula)
                    package_macro(impaired, root/f'{name}.xlsm', kansas_invested_preflight=True)


if __name__ == '__main__':
    unittest.main()
