"""Verify signed brokerage cash and a long-term capital loss across Kansas years."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stderr
from io import StringIO
from pathlib import Path
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
import unittest

from openpyxl import Workbook as CreateWorkbook

from kansas_annual_preview import _brokerage_checks, _nonnegative_gain
from kansas_native_acceptance import references
from model_plan import _arguments
from package_macro import package_macro
from risk_engine.funding import FundingInputs, solve_funding
from risk_engine.scenario import ScenarioError, load_scenario
from risk_engine.tax import KansasTaxInputs, TaxTables
from test_risk_kansas_positive_brokerage import ALLOCATION, DIVIDENDS, FEE, INTEREST, SINGLE, stage_case
from test_risk_kansas_dated_settlement import ROOT, SOFFICE
from test_risk_kansas_variable_cpi import tamper_formula
from workbook_recalc import recalculate
from xlsx_read import Workbook, scan_errors
from xlsx_values import write_values


FLAG = '--test-kansas-signed-brokerage'
SCHEMA = 'workbook-kansas-signed-brokerage-preview-v1'
RECOVERY_RETURN = .18
LOSS_RETURN = -.12
RETIRED_SINGLE = {**SINGLE, 'D25': 140_000, 'D51': 154_000, 'D37': 75_000, 'D53': 67, 'D127': 1_250}
RETIRED_JOINT = {**RETIRED_SINGLE, 'D137': 'Joint', 'D9': 63, 'D52': 30_900, 'D127': 0, 'D97': 2}
DOWN_MARKET = {**RETIRED_SINGLE, 'D127': 0}
UNREALIZED_START = {**DOWN_MARKET, 'D51': 140_000, 'D52': 100_000, 'D88': 65}
ACTIVE = {
    'single': (RETIRED_SINGLE, RECOVERY_RETURN),
    'joint': (RETIRED_JOINT, RECOVERY_RETURN),
    'down-market': (DOWN_MARKET, LOSS_RETURN),
    'mark-only-first': (UNREALIZED_START, LOSS_RETURN),
}
DENIED = {
    'different-basis': ({**RETIRED_SINGLE, 'D150': 'No'}, RECOVERY_RETURN, 'tax facts'),
    'separate-carry': ({**RETIRED_SINGLE, 'D128': 100}, RECOVERY_RETURN, 'California'),
    'total-markdown': (RETIRED_SINGLE, -1., 'above'),
}


def signed_case(unit: unittest.TestCase, book: Workbook, tables: TaxTables,
                inputs: dict, gross: float) -> list[tuple[float, float, float]]:
    """Reconcile the selected funding and reproduce Schedule D carry by its worksheet steps."""
    unit.assertEqual(book['Tax_Tables']['B266'].value, SCHEMA)
    unit.assertEqual(book['Inputs']['B129'].value, 'OK')
    unit.assertEqual(book['Inputs']['B70'].value, 4)
    unit.assertEqual(book['Trial_Inputs']['B70'].value, 0)
    unit.assertEqual(book['Risk_Data']['Z1'].value, 'invalid')
    unit.assertEqual(book['Risk_Trials']['C7'].value, 0)
    projection = book['Projection']
    single = inputs['D137'] == 'Single'
    filing = 'Single' if single else 'MFJ'
    balance, basis, tradition, opening_loss = (inputs[key] for key in ('D25', 'D51', 'D26', 'D127'))
    results = []
    unit.assertEqual(projection['BC5'].value, balance)
    unit.assertEqual(projection['BD5'].value, basis)
    unit.assertEqual(projection['BW5'].value, opening_loss)
    for step in range(1, 4):
        year, row = 2026 + step, 5 + step
        age, spouse = inputs['D8'] + step, 0 if single else inputs['D9'] + step
        factor = (1 + inputs['D14']) ** step
        pension, exempt = ((inputs['D52'] * factor, inputs['D149'] * factor)
                           if inputs['D87'] <= age <= inputs['D88'] else (0, 0))
        interest, dividends = balance * INTEREST, balance * DIVIDENDS
        income = KansasTaxInputs(
            ordinary_income=pension, investment_interest=interest, qualified_dividends=dividends,
            opening_federal_loss=opening_loss, full_year_kansas_resident=True, standard_deduction=True,
            matches_federal_capital_basis=True, unsupported_items=(),
            federal_taxable_kansas_exempt_retirement=exempt, federal_taxable_us_obligation_interest=0,
            federal_exempt_non_kansas_municipal_interest=0, federal_excluded_kpers_contributions=0,
        )
        fiscal = tables.for_year(year, inputs['D14'], factor, filing, age, spouse)
        ratio = basis / balance if balance else 0
        cash = FundingInputs(pension, inputs['D37'] * factor, 0, 0, balance, tradition, 0,
                             0, 0, tradition, ratio, 0, 1, False)
        chosen = solve_funding(fiscal, income, cash)
        drawn = chosen.taxable_draw
        removed = drawn * ratio
        realized = drawn - removed
        schedule_d = realized - opening_loss
        claimed = min(3000, max(0, -schedule_d))
        capital_to_agi = schedule_d if schedule_d > 0 else -claimed
        agi = pension + chosen.traditional_draw + dividends + interest + capital_to_agi
        used = min(claimed, max(0, (agi - fiscal.federal_deduction) + claimed))
        carry = max(0, -schedule_d - used)
        age_addition = 850 * (age >= 65) if single else 700 * ((age >= 65) + (spouse >= 65))
        kansas_income = max(0, agi - exempt - (3605 + 9160 if single else 8240 + 18320) - age_addition)
        band = 23_000 if single else 46_000
        kansas_tax = .052 * min(kansas_income, band) + .0558 * max(0, kansas_income - band)
        deposit = max(0, chosen.margin)
        retained = balance - drawn
        reinvested = deposit + retained * (INTEREST + DIVIDENDS)
        balance = (retained + deposit) * (1 + gross) * (1 - FEE)
        basis = basis - removed + reinvested if balance else 0.
        tradition = (tradition - chosen.traditional_draw) * (1 + .7 * gross + .3 * .03) * (1 - FEE)
        for col, value in {
            'B': year, 'V': drawn, 'W': chosen.traditional_draw, 'AC': interest, 'AF': dividends,
            'AE': realized, 'AK': agi, 'AS': kansas_income, 'AT': kansas_tax, 'AV': chosen.tax.total_tax,
            'BC': balance, 'BD': basis, 'BE': tradition, 'BV': capital_to_agi, 'BW': carry, 'BY': 0,
            'CE': removed, 'CF': reinvested,
        }.items():
            unit.assertAlmostEqual(projection[f'{col}{row}'].value, value, delta=.011, msg=f'Projection!{col}{row}')
        unit.assertAlmostEqual(chosen.tax.federal_loss, carry, delta=.001)
        opening_loss = carry
        results.append((realized, capital_to_agi, carry))
    return results


class KansasSignedBrokerageTests(unittest.TestCase):
    def test_candidate_is_separate(self) -> None:
        """Require an explicit candidate mode and keep native and positive modes exclusive."""
        paths = ['template.xlsx', 'plan.json']
        self.assertTrue(_arguments([FLAG, *paths]).test_kansas_signed_brokerage)
        self.assertFalse(_arguments(paths).test_kansas_signed_brokerage)
        for other in ('--test-kansas-native-market', '--test-kansas-native-variable-cpi',
                      '--test-kansas-positive-brokerage', '--test-single-filing-profile'):
            with self.subTest(other=other), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                _arguments([FLAG, other, *paths])

    @unittest.skipUnless(SOFFICE, 'Calc checks comparison boundaries and missing values')
    def test_non_numeric_basis_and_returns_fail_without_formula_errors(self) -> None:
        """Reject blank formula results while preserving the strict Kansas return limits."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'cash.xlsx'
            with closing(CreateWorkbook()) as workbook:
                inputs = workbook.active
                inputs.title = 'Inputs'
                assets = workbook.create_sheet('Asset_Allocation')
                for cell, value in {
                    'B8': 64, 'B10': 65, 'B53': 66, 'A1': 100, 'B1': '="Draft"',
                    'A2': 100, 'B2': 100, 'A3': 100, 'B3': 101, 'A4': 100, 'B4': '=""',
                    'C1': '=' + _nonnegative_gain('A1', 'B1'),
                    'C2': '=' + _nonnegative_gain('A2', 'B2'),
                    'C3': '=' + _nonnegative_gain('A3', 'B3'),
                    'C4': '=' + _nonnegative_gain('A4', 'B4'),
                    'D1': '=' + _brokerage_checks('signed')[2][0],
                    'D2': '=' + _brokerage_checks('positive')[2][0],
                }.items():
                    inputs[cell] = value
                for cell in ('C104', 'C105'):
                    assets[cell] = 0
                for cell in ('B99', 'B104', 'B105'):
                    assets[cell] = 0
                assets['C99'] = '="Draft"'
                workbook.save(source)
                assets['C99'] = -1
                workbook.save(root / 'total-loss.xlsx')
                assets['C99'] = 0
                workbook.save(root / 'zero.xlsx')
                assets['C99'] = .05
                assets['C104'] = .05
                workbook.save(root / 'equal-yield.xlsx')
                assets['C99'] = '="Draft"'
                inputs['B10'], inputs['B53'] = 66, 65
                workbook.save(root / 'before-retirement.xlsx')
            saved = root / 'saved'
            saved.mkdir()
            cases = {'cash.xlsx': (False, False), 'total-loss.xlsx': (False, False),
                     'zero.xlsx': (True, True), 'equal-yield.xlsx': (True, False),
                     'before-retirement.xlsx': (True, True)}
            for filename, expected in cases.items():
                with self.subTest(filename=filename):
                    path = recalculate(root / filename, saved, root / (filename + '-profile'), str(SOFFICE), 60)
                    with Workbook(path) as book:
                        scan_errors(book)
                        self.assertEqual(tuple(book['Inputs'][f'C{row}'].value for row in (1, 2, 3, 4)),
                                         (False, True, False, False))
                        self.assertEqual(tuple(book['Inputs'][f'D{row}'].value for row in (1, 2)), expected)

    @unittest.skipUnless(SOFFICE, 'Calc is required for signed brokerage carryover parity')
    def test_admitted_annual_carry_and_refusal_paths(self) -> None:
        """Exercise the actual workbook from a loss through recovering gains and test broken facts."""
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            plan, author, workbook = (folder / name for name in ('plan.json', 'author.xlsx', 'signed.xlsx'))
            template = ROOT / 'workbook/build-template.xlsx'
            for tool, args in (('model_plan', (FLAG, template, plan)), ('author_model', (plan, author)),
                               ('package_model', (template, plan, author, workbook))):
                result = run((executable, str(ROOT / 'tools' / f'{tool}.py'), *map(str, args)),
                             check=False, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
            with self.assertRaisesRegex(ScenarioError, 'Kansas annual preview'):
                load_scenario(workbook)
            with self.assertRaisesRegex(ValueError, 'macro-free'):
                package_macro(workbook, folder / 'unsupported.xlsm')
            out = folder / 'saved'
            out.mkdir()
            cases = {name: (inputs, rate, '') for name, (inputs, rate) in ACTIVE.items()} | DENIED
            cases['broken-carry'] = (RETIRED_SINGLE, RECOVERY_RETURN, '')
            cases['changed-limit'] = (RETIRED_SINGLE, RECOVERY_RETURN, 'federal limit')

            def save(case: tuple[str, tuple[dict, float, str]]) -> Path:
                """Calculate an isolated candidate after applying only its own fictional facts."""
                name, (inputs, rate, _) = case
                draft = folder / f'{name}.xlsx'
                stage_case(workbook, draft, inputs, {**ALLOCATION, 'B6': rate})
                if name == 'broken-carry':
                    tampered = folder / 'broken-carry-typed.xlsx'
                    tamper_formula(draft, tampered, 'Projection', 'BW6', '"invalid carry"')
                    draft = tampered
                if name == 'changed-limit':
                    tampered = folder / 'changed-limit-typed.xlsx'
                    write_values(draft, tampered, {'Tax_Tables': {'B190': 6000}})
                    draft = tampered
                return recalculate(draft, out, folder / (name + '-profile'), str(SOFFICE), 360)

            tables, _ = references()
            with ThreadPoolExecutor(max_workers=2) as pool:
                for (name, (inputs, rate, error)), saved in zip(cases.items(), pool.map(save, cases.items()), strict=True):
                    with self.subTest(name=name), Workbook(saved) as book:
                        if error:
                            self.assertIn(error, book['Inputs']['B129'].value)
                            self.assertEqual(book['Inputs']['B70'].value, 0)
                            self.assertIn(book['Projection']['AT6'].value, ('', None))
                        elif name == 'broken-carry':
                            self.assertEqual(book['Inputs']['B129'].value, 'OK')
                            self.assertIsInstance(book['Projection']['AT6'].value, (int, float))
                            self.assertEqual(book['Planning Metrics']['B25'].value, 'Check funding calculation')
                            for cell in ('AT7', 'AT8'):
                                self.assertIn(book['Projection'][cell].value, ('', None))
                        else:
                            years = signed_case(self, book, tables, inputs, rate)
                            if name == 'mark-only-first':
                                self.assertEqual(years[0], (0, 0, 0))
                                state = book['Projection']
                                self.assertLess(state['BC6'].value, state['BD6'].value)
                                self.assertLess(years[1][0], -3000)
                                self.assertGreater(years[1][2], 0)
                                continue
                            self.assertLess(years[0][0], -3000)
                            self.assertEqual(years[0][1], -3000)
                            self.assertGreater(years[0][2], 0)
                            if name == 'down-market':
                                self.assertLess(years[1][0], years[0][0])
                                self.assertGreater(years[1][2], years[0][2])
                            else:
                                self.assertGreater(years[1][0], 0)
                                self.assertLess(years[1][1], years[1][0])
                                self.assertEqual(years[2][2], 0)
                                if name == 'joint':
                                    self.assertLess(-years[0][0] - years[0][2], 3000)


if __name__ == '__main__':
    unittest.main()
