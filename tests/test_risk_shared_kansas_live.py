"""Compare fixed-inflation Kansas trial cash in the ordered shared workbook."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from risk_engine.tax import TaxTables
from state_catalog import KANSAS_TRIAL_SCHEMA, ORDERED_PREVIEW_MARKET_DISABLED
from state_policy import KANSAS_PLANNING_POLICY
import test_risk_kansas_dated_settlement as dated
import test_risk_kansas_standard_stresses as stresses
from test_risk_ordered_state_catalog_preflight import build, calculate
from test_risk_shared_kansas_catalog import KANSAS_DETAILS, kansas_inputs
from xlsx_read import Workbook
from fresh_risk_fixture import fresh_risk_workbook


OPTION = '--test-ordered-five-state-trials'


@skipUnless(dated.SOFFICE, 'LibreOffice Calc is required for Kansas trial comparisons')
class SharedKansasLiveTests(TestCase):
    def test_trial_tax_source_limits_and_neighbor_inflation(self) -> None:
        """Use a fixed stress, a Joint path and age 105 without changing Florida trial scope."""
        with TemporaryDirectory() as area, Workbook(fresh_risk_workbook()) as released:
            desktop = Path(area)
            candidate = build(desktop / 'build', OPTION)
            federal = {cell.coordinate: cell.value for row in released['Tax_Tables'].iter_rows()
                       for cell in row if type(cell.value) in (int, float)}
            taxes = TaxTables.from_cells(federal, state_policy=KANSAS_PLANNING_POLICY)
            divisors = {age: federal[f'B{99 + age - 73}'] for age in range(93, 106)}
            allocation = dated.COMMON['Asset_Allocation']
            fixed = {'B31': 0, 'B32': 0}
            cases = (
                ('single-stress', dated.BASE | {'D14': .02}, allocation, fixed, 2201),
                ('joint-pair', dated.JOINT, allocation, fixed, 1),
                ('single-age105', stresses.INPUTS, stresses.ALLOCATION, stresses.SETTINGS, 2204),
                ('unsupported-index', dated.BASE, allocation, {'B32': 1}, 1),
                ('florida-same-index', dated.BASE | {'D136': 'FL'}, allocation, {'B32': 1}, 1),
            )

            def calculate_case(case: tuple) -> Path:
                name, inputs, assets, risk, trial = case
                details = KANSAS_DETAILS | {'D18': inputs['D149']}
                if inputs['D136'] != 'KS':
                    details = {'D17': 'Not confirmed', 'D18': -1}
                return calculate(candidate, desktop, name, {'Inputs': kansas_inputs(inputs),
                    'State Details': details, 'Asset_Allocation': assets, 'Risk_Settings': risk,
                    'Risk_Trials': {'B3': trial}})

            with ThreadPoolExecutor(max_workers=2) as executor:
                checked = list(executor.map(calculate_case, cases))

            for case, saved in zip(cases, checked, strict=True):
                name, inputs, _, _, trial = case
                with self.subTest(case=name), Workbook(saved) as book:
                    self.assertEqual(book['Risk_Data']['Z2'].value, KANSAS_TRIAL_SCHEMA)
                    self.assertEqual(book['Risk_Data']['Z1'].value, 'invalid')
                    self.assertEqual(book['Market_Paths']['AL3'].value, ORDERED_PREVIEW_MARKET_DISABLED)
                    if name == 'unsupported-index':
                        self.assertIn('Turn off variable inflation', book['Market_Paths']['AL4'].value)
                        self.assertEqual(book['Trial_Inputs']['B70'].value, 0)
                        self.assertIsNone(book['Trial_Cash_Flow']['N6'].value)
                        continue

                    self.assertEqual(book['Market_Paths']['AL4'].value, 'OK')
                    self.assertEqual(book['Risk_Trials']['C7'].value, 1)
                    if name == 'florida-same-index':
                        self.assertIsNone(book['Trial_Projection']['CL6'].value)
                        self.assertEqual(book['Trial_Projection']['AT6'].value, 0)
                    elif trial == 2204:
                        rows = stresses.KansasStressTests().reference(taxes, divisors, inputs, trial)
                        self.assertEqual(book['Trial_Inputs']['B70'].value, 11)
                        for row, expected in enumerate(rows, 6):
                            for sheet, column, value, delta in expected.cells:
                                address = f'{column}{row + (sheet == "Market_Paths")}'
                                self.assertAlmostEqual(book[sheet][address].value, value, delta=delta)
                    else:
                        priced = inputs | {'D14': .04} if trial == 2201 else inputs
                        dated.KansasDatedSettlementTests().check_settlement(book, taxes, priced, trial=True)
