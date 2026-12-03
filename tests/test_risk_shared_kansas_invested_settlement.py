"""Reconcile each shared Kansas settlement before the trial is eligible for capture."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from package_macro import package_macro
from risk_engine.scenario import ScenarioError, load_scenario
from test_risk_kansas_variable_cpi import tamper_formula
from test_risk_ordered_state_catalog_preflight import SOFFICE, build, calculate
import test_risk_shared_kansas_invested_stresses as stress
from workbook_recalc import recalculate
from xlsx_read import Workbook


FLAG = '--test-ordered-five-state-invested-settlement'
RECEIPT = 'Kansas_Market_Receipt'
PROJECTION = 'Trial_Projection'


@skipUnless(SOFFICE, 'LibreOffice Calc is required for Kansas settlement reconciliation')
class KansasInvestedSettlementTests(TestCase):
    def test_selected_fiscal_years_are_checked_including_the_last_year(self) -> None:
        """Keep authentic trials eligible and reject altered settled values."""
        tables, costs = stress.oracle()
        cases = {'single-2201': None, 'joint-2201': None, 'wrong-state-tax': ('AT', '1'),
                 'wrong-benefit-inclusion': ('AI', '1'), 'wrong-closing-loss': ('BW', '100000'),
                 'wrong-closing-basis': ('BD', '1')}
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            candidate = build(folder / 'settlement', FLAG)
            stress.annual.SharedKansasInvestedAnnualTests().check_brokerage_confirmation(candidate, invested=True)
            with self.assertRaisesRegex(ScenarioError, 'ordered|catalog'):
                load_scenario(candidate)
            for options, expected in (({}, 'ordered input layout'),
                                      ({'state_catalog_preflight': True}, 'macro-free'),
                                      ({'ordered_catalog_marketplace': True}, 'matching private shared native')):
                with self.assertRaisesRegex(ValueError, expected):
                    package_macro(candidate, folder / 'refused.xlsm', **options)
            self.assertFalse((folder / 'refused.xlsm').exists())

            def run_case(name: str) -> Path:
                """Recalculate a valid selection or change one formula in its final year."""
                changed = cases[name]
                if changed is None:
                    inputs, code = stress.CASES[name]
                    edits = stress.trial.fixture(inputs, code, stress.SETTINGS)
                    return calculate(candidate, folder, name, edits, compact=False)
                out = folder / name
                out.mkdir()
                source, fixture = out / 'original.xlsx', out / 'changed.xlsx'
                stress.stage(candidate, source, 'joint-2201')
                inputs, _ = stress.CASES['joint-2201']
                final_row = 5 + inputs['D53'] - inputs['D8']
                column, formula = changed
                tamper_formula(source, fixture, PROJECTION, f'{column}{final_row}', formula)
                saved = out / 'saved'
                saved.mkdir()
                return recalculate(fixture, saved, out / 'profile', str(SOFFICE), 360)

            with ThreadPoolExecutor(max_workers=2) as worker:
                checks = {name: worker.submit(run_case, name) for name in cases}
                for name, result in checks.items():
                    with self.subTest(case=name), Workbook(result.result()) as book:
                        inputs, code = stress.CASES[name if cases[name] is None else 'joint-2201']
                        final_row = 5 + inputs['D53'] - inputs['D8']
                        self.assertEqual(book['Market_Paths']['J3'].value, 'OK')
                        self.assertIs(book[PROJECTION][f'CP{final_row - 1}'].value, True)
                        self.assertIsNone(book[PROJECTION][f'CP{final_row + 1}'].value)
                        eligible = cases[name] is None
                        self.assertIs(book[PROJECTION][f'CP{final_row}'].value, eligible)
                        self.assertIs(book[RECEIPT]['B5'].value, eligible)
                        self.assertEqual(book['Risk_Trials']['C7'].value, int(eligible))
                        if eligible:
                            path = stress.stress_path(inputs, code, stress.SETTINGS)
                            closing = stress.annual.check_settlement(
                                self, book, tables, inputs, path=path, stress=costs._replace(code=code))
                            self.assertAlmostEqual(book['Risk_Trials']['H7'].value, closing[-1], delta=.011)
                        else:
                            self.assertIsNone(book['Risk_Trials']['H7'].value)
