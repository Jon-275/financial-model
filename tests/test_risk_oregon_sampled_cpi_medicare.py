"""Check the sampled Marketplace-to-Medicare handoff in the common trial."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from math import prod
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from model_plan import _arguments
from oregon_shared_live_trial import DETAIL
from oregon_trial_medicare import SHEET as MEDICARE
from package_macro import package_macro
from risk_engine.oregon_actual_paths import MarketYear
from test_risk_kansas_variable_cpi import tamper_formula
from test_risk_oregon_sampled_cpi_common import SHEET, fixture, kansas, oregon
from test_risk_oregon_sampled_cpi_comparison import assert_readable_preview
from test_risk_oregon_variable_cpi import OregonVariableCpiTests as Reference
from xlsx_read import Workbook, scan_errors


OPTION = '--test-ordered-oregon-sampled-cpi-medicare'


def sampled_medicare_fixture(label: str) -> dict[str, dict]:
    """Apply the same three annual price observations to the selected aged plan."""
    entries = fixture('shortfall' if label != 'positive' else 'single')
    entries['Inputs'].update(E53=65, E108=1800, E110=300)
    entries['State Details']['E27'] = int(label != 'missing-coverage')
    return entries


class OregonCommonSampledMedicareTests(TestCase):
    def test_the_new_option_keeps_prior_modes_distinct(self) -> None:
        """Keep the prior two-year and fixed-inflation modes independently reproducible."""
        arguments = _arguments((OPTION, 'template.xlsx', 'plan.json'))
        self.assertTrue(arguments.test_ordered_oregon_sampled_cpi_medicare)
        self.assertFalse(arguments.test_ordered_oregon_kansas_live_medicare)
        self.assertFalse(arguments.test_ordered_oregon_sampled_cpi_common)

    def verify_depleted(self, workbook: Workbook) -> None:
        """Match actual prices, prior arrears, Medicare cash and exact zero IRA."""
        reference = Reference()
        reference.setUpClass()
        household, _ = reference.fixture.plan('Single')
        household = replace(household, opening_brokerage=Decimal('100.0125'), opening_ira=Decimal(200))
        observations = tuple(
            MarketYear(year, workbook['Market_Paths'][f'F{row}'].value, (0., 0., 0., 0.))
            for row, year in enumerate((2027, 2028, 2029), 7)
        )
        self.assertEqual(len({item.inflation for item in observations}), 3)
        history = reference.settle(household, observations[:2])
        self.assertEqual(history[-1].closing_ira, 0)
        price = prod(1 + Fraction(row.inflation) for row in observations)
        medical = 2200 * price
        bills = history[-1].unpaid_spending + (19000 + 2200) * price
        self.assertEqual(workbook[SHEET]['B3'].value, 'Ready')
        self.assertTrue(workbook[MEDICARE]['B20'].value)
        self.assertEqual(workbook[MEDICARE]['B21'].value, 'Current')
        self.assertEqual(workbook['Trial_Inputs']['B70'].value, 4)
        self.assertEqual(workbook['Trial_Cash_Flow']['L8'].value, 'Unfunded')
        self.assertEqual(workbook['Trial_Cash_Flow']['AM8'].value, 'OK')
        self.assertEqual(workbook['Trial_Healthcare']['D8'].value, 'Medicare')
        self.assertEqual(workbook['Risk_Trials']['C7'].value, 0)
        self.assertEqual(workbook['Funding_Path_Data']['C7'].value, 0)
        self.assertNotEqual(workbook['Market_Paths']['AL3'].value, 'OK')
        self.assertEqual(workbook[DETAIL]['B3'].value, 'Ready')
        for row, year in ((6, 2027), (7, 2028)):
            self.assertEqual(workbook[DETAIL][f'A{row}'].value, year)
            self.assertEqual(workbook[DETAIL][f'D{row}'].value, workbook['Trial_Cash_Flow'][f'L{row}'].value)
            self.assertEqual(workbook[DETAIL][f'E{row}'].value, workbook['Trial_Projection'][f'V{row}'].value)
        amounts = {
            (MEDICARE, 'B4'): price,
            ('Trial_Projection', 'V8'): 0,
            ('Trial_Projection', 'W8'): 0,
            ('Trial_Projection', 'BE8'): 0,
            ('Trial_Cash_Flow', 'AX8'): 0,
            ('Trial_Cash_Flow', 'AR8'): history[-1].unpaid_spending,
            ('Trial_Cash_Flow', 'Q8'): bills,
            ('Trial_Healthcare', 'P8'): medical,
        }
        for (name, address), expected in amounts.items():
            self.assertAlmostEqual(workbook[name][address].value, float(expected), places=7, msg=f'{name}!{address}')

    @skipUnless(oregon.SOFFICE, 'Calc verifies the sampled Medicare worksheet')
    def test_common_selected_cash_handoff_and_refusals(self) -> None:
        """Withhold a positive prior IRA or missing care while preserving neighboring Kansas."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            workbook = oregon.build(root / 'build', OPTION)
            assert_readable_preview(self, workbook, SHEET)
            with self.assertRaisesRegex(ValueError, 'macro-free'):
                package_macro(workbook, root / 'refused.xlsm', state_filing_preflight=True)
            selections = {label: sampled_medicare_fixture(label) for label in ('depleted', 'positive', 'missing-coverage')}
            selections['kansas'] = kansas.fixture(kansas.SINGLE)
            selections['bad-reconciliation'] = sampled_medicare_fixture('depleted')
            corrupted = root / 'corrupted.xlsx'
            tamper_formula(workbook, corrupted, 'Trial_Cash_Flow', 'AX8', '1')
            with ThreadPoolExecutor(max_workers=2) as pool:
                jobs = {label: pool.submit(oregon.calculate, corrupted if label == 'bad-reconciliation' else workbook,
                                           root, label, edits, compact=False)
                        for label, edits in selections.items()}
                for label, job in jobs.items():
                    with self.subTest(label=label), Workbook(job.result()) as saved:
                        scan_errors(saved)
                        editor = 'ordered-catalog-private-oregon-sampled-cpi-medicare-v1'
                        self.assertEqual(saved['Inputs']['J1'].value, editor)
                        self.assertEqual(saved['State Details']['H1'].value, editor)
                        self.assertEqual(saved['Risk_Data']['Z2'].value, f'retirement-risk-{editor}')
                        if label == 'depleted':
                            self.verify_depleted(saved)
                        elif label == 'kansas':
                            tables, _ = kansas.references()
                            kansas.check_settlement(self, saved, tables, kansas.SINGLE)
                            self.assertIsNone(saved['Trial_Cash_Flow']['AX8'].value)
                        else:
                            self.assertFalse(saved[MEDICARE]['B20'].value)
                            if label == 'bad-reconciliation':
                                self.assertEqual(saved[MEDICARE]['B2'].value, 'Current')
                                self.assertEqual(saved[MEDICARE]['B21'].value, 'Check the 2029 cash reconciliation')
                            else:
                                self.assertIsNone(saved['Trial_Projection']['V8'].value)
                            self.assertEqual(saved['Risk_Trials']['C7'].value, 0)
                            self.assertNotEqual(saved[DETAIL]['B3'].value, 'Ready')
                            self.assertIsNone(saved[DETAIL]['E6'].value)
                            self.assertIsNone(saved[DETAIL]['E7'].value)
