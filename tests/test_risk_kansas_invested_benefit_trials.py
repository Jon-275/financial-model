"""Reconcile live Kansas benefit taxation with the selected invested funding path."""

from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
from io import StringIO
from os import environ
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple
import unittest

from kansas_variable_cpi import funding_check_address
from model_plan import _arguments
from package_macro import package_macro
from risk_engine.scenario import ScenarioError, load_scenario
from risk_engine.tax import TaxTables
from test_risk_kansas_dated_settlement import SOFFICE
from test_risk_kansas_invested_live_trial import LegacyMedicare, kansas_standard_deduction, reference, stage
from test_risk_kansas_invested_social_security import CASES as ANNUAL_FIXTURES, build
from test_risk_kansas_invested_stresses import STRESS_SETTINGS, stress_references, stressed_market
from test_risk_kansas_social_security import published_inclusion
from test_risk_kansas_standard_stresses import STRESS_CODES
from test_risk_kansas_variable_cpi import tamper_formula
from workbook_recalc import recalculate
from xlsx_read import Workbook


FLAG = '--test-kansas-invested-benefit-trials'
SCHEMA = 'workbook-kansas-invested-benefit-trials-v1'
SINGLE = ANNUAL_FIXTURES['single'][0]
JOINT = {**ANNUAL_FIXTURES['joint'][0], 'D52': 23_000}
LONG_SINGLE = {**SINGLE, 'D26': 340_000, 'D37': 135_000, 'D52': 99_000, 'D88': 105}
LONG_JOINT = {**JOINT, 'D26': 600_000, 'D37': 222_000, 'D52': 175_000, 'D88': 105}


class TrialCase(NamedTuple):
    """Bind each fictional household to one verified market selector and price policy."""

    inputs: dict
    code: int
    risk: dict = STRESS_SETTINGS
    cutoff: bool = False


ACTIVE = {
    'single-seeded': TrialCase(SINGLE, 2, cutoff=True),
    'joint-seeded': TrialCase(JOINT, 1002, cutoff=True),
    'single-early-loss': TrialCase(SINGLE, 2001),
    'joint-flexible-loss': TrialCase(JOINT, 2101),
    'single-inflation': TrialCase(SINGLE, 2201, cutoff=True),
    'joint-inflation': TrialCase(JOINT, 2201, cutoff=True),
    'single-deflation': TrialCase(SINGLE, 3, {**STRESS_SETTINGS, 'B33': .04}),
    'long-single-2204': TrialCase(LONG_SINGLE, 2204),
    'long-joint-2205': TrialCase(LONG_JOINT, 2205),
}
STANDARD = {f'{profile}-{code}': TrialCase(inputs, code)
            for profile, inputs in (('single', SINGLE), ('joint', JOINT))
            for code in STRESS_CODES}
REPRESENTATIVE = (2013, 2113, *range(2202, 2208))
INACTIVE = {
    'unlisted-stress': TrialCase(SINGLE, 2208),
    'fractional-claim': TrialCase({**JOINT, 'D45': 67.5}, 1002),
    'wrong-claim-relay': TrialCase(JOINT, 1002),
    'wrong-benefit-index': TrialCase(SINGLE, 2),
    'wrong-benefit-formula': TrialCase(SINGLE, 2),
    'wrong-carry': TrialCase(SINGLE, 2),
    'spouse-over-stress-age': TrialCase({**JOINT, 'D9': 65}, 2204),
    'worthless-stress': TrialCase(SINGLE, 2001, {**STRESS_SETTINGS, 'B14': -1}),
}
CHANGES = {
    'wrong-claim-relay': ('Trial_Inputs', 'B45', '68'),
    'wrong-benefit-index': ('Market_Paths', 'AG9', '1.9'),
    'wrong-benefit-formula': ('Trial_Projection', 'N8', '12345'),
    'wrong-carry': ('Trial_Projection', 'BW7', '0'),
}
CASES = ACTIVE | STANDARD | INACTIVE


def check_identity(unit: unittest.TestCase, book: Workbook) -> None:
    """Admit only the separate live worksheet identity and keep saved rows unavailable."""
    unit.assertEqual(book['Tax_Tables']['B266'].value, SCHEMA)
    unit.assertEqual(book['Risk_Data']['Z2'].value, SCHEMA)
    unit.assertEqual(book['Risk_Data']['Z1'].value, 'invalid')
    unit.assertEqual(book['Risk_Trials']['C7'].value, 0)
    unit.assertIn(book['Market_Paths']['BB3'].value, ('', None))


def check_trial(unit: unittest.TestCase, book: Workbook, name: str, tables: TaxTables,
                divisors: dict[int, float], medicare: LegacyMedicare) -> None:
    """Compare base and selected funding to the independent annual and market calculations."""
    check_identity(unit, book)
    trial = book['Risk_Trials']
    projection = book['Trial_Projection']
    if name in INACTIVE:
        unit.assertNotEqual(trial['B7'].value, 'OK')
        unit.assertIn(trial['H7'].value, ('', None))
        start = 8 if name in ('wrong-benefit-index', 'wrong-benefit-formula', 'wrong-carry') else 6
        if start == 8:
            unit.assertIsInstance(projection['AT7'].value, (int, float))
        elif name != 'worthless-stress':
            unit.assertEqual(book['Trial_Inputs']['B70'].value, 0)
        for row in range(start, 10):
            for col in ('AI', 'AT', 'V'):
                unit.assertIn(projection[f'{col}{row}'].value, ('', None))
        return
    inputs, code, settings, cutoff = CASES[name]
    unit.assertEqual(book['Risk_Trials']['B3'].value, code)
    unit.assertEqual(book['Inputs']['B129'].value, 'OK')
    unit.assertEqual((book['Trial_Inputs']['B44'].value, book['Trial_Inputs']['B45'].value),
                     (inputs['D44'], inputs['D45']))
    unit.assertEqual(trial['B7'].value, 'OK')
    base = reference(tables, inputs, 0, settings, divisors=divisors, medicare=medicare)
    market = stressed_market(inputs, code, settings) if code >= 2001 else None
    expected = reference(tables, inputs, code, settings, base, path=market, divisors=divisors, medicare=medicare)
    unit.assertEqual(book['Trial_Inputs']['B70'].value, len(expected) + 1)
    for prefix, years in (('', base), ('Trial_', expected)):
        for row, year in enumerate(years, 6):
            p, cash = book[prefix + 'Projection'], book[prefix + 'Cash_Flow']
            health = book[prefix + 'Healthcare']
            for col, amount in year.projection.items():
                tolerance = 0 if col in ('B', 'C', 'D') else 1e-10 if col == 'H' else .011
                unit.assertAlmostEqual(p[f'{col}{row}'].value, amount, delta=tolerance, msg=f'{prefix}Projection!{col}{row}')
            if prefix:
                for col, amount in year.market.items():
                    tolerance = .011 if col == 'AE' else 1e-10
                    unit.assertAlmostEqual(book['Market_Paths'][f'{col}{row+1}'].value, amount,
                                           delta=tolerance, msg=f'Market_Paths!{col}{row+1}')
                unit.assertAlmostEqual(health[f'AH{row}'].value, year.medical, delta=.011, msg=f'{prefix}Healthcare!AH{row}')
            unit.assertAlmostEqual(health[f'L{row}'].value, year.surcharge, delta=.011, msg=f'{prefix}Healthcare!L{row}')
            p = year.projection
            for col, amount in {'C': p['N'] + p['O'], 'M': p['AV'], 'Q': year.unpaid,
                                'Y': sum(p[key] for key in ('N', 'O', 'V', 'W'))}.items():
                unit.assertAlmostEqual(cash[f'{col}{row}'].value, amount, delta=.011, msg=f'{prefix}Cash_Flow!{col}{row}')
    unit.assertAlmostEqual(trial['H7'].value, expected[-1].closing_portfolio, delta=.011)
    unit.assertIn(projection[f'AT{6+len(expected)}'].value, ('', None))
    loss, carry, claim, after = (year.projection for year in expected[:4])
    unit.assertEqual((loss['N'], carry['AI']), (0, 0))
    unit.assertLess(loss['AE'], 0)
    unit.assertGreater(loss['BW'], 0)
    if cutoff:
        unit.assertGreater(carry['BW'], 0)
        single = inputs['D137'] == 'Single'
        threshold = 25_000 if single else 44_000
        without_sale = claim['O'] + claim['AC'] + claim['AF'] + max(-3_000, -carry['BW'])
        unit.assertLess(without_sale + claim['N'] / 2, threshold)
        unit.assertGreater(claim['AH'], threshold)
        unit.assertGreater(claim['AI'], published_inclusion(claim['N'], without_sale, single=single))
        unit.assertGreater(claim['AE'], claim['BV'])
        unit.assertEqual(claim['W'], 0)
        if not single:
            unit.assertEqual((projection['D7'].value, projection['D8'].value), (64, 65))
        deduction = kansas_standard_deduction(claim['C'], claim['D'], single=single)
        unit.assertAlmostEqual(projection['AK8'].value - projection['AS8'].value - deduction,
                               projection['AI8'].value, delta=.011)
    if name == 'single-deflation':
        unit.assertLess(after['H'], claim['H'])
        unit.assertEqual(after['N'], claim['N'])
    if name == 'joint-flexible-loss':
        unit.assertGreater(expected[1].market['AE'], 0)
    if name.startswith('long-'):
        unit.assertEqual(expected[-1].projection['C'], 105)
        unit.assertGreater(expected[-1].projection['N'], 0)
        first_rmd_age = next(year.projection['C'] for year in expected if year.projection['S'] > 0)
        first_surcharge_age = next(year.projection['C'] for year in expected if year.surcharge > 0)
        unit.assertEqual((first_rmd_age, first_surcharge_age), (73, 69) if name == 'long-single-2204' else (75, 71))


class KansasInvestedBenefitTrialTests(unittest.TestCase):
    def test_separate_trial_mode(self) -> None:
        """Reserve a new macro-free mode alongside annual and native builds."""
        paths = ['template.xlsx', 'plan.json']
        self.assertTrue(_arguments([FLAG, *paths]).test_kansas_invested_benefit_trials)
        for mode in ('--test-kansas-invested-social-security', '--test-kansas-invested-stresses',
                     '--test-kansas-invested-native', '--test-single-native-profile'):
            with self.subTest(mode=mode), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                _arguments([FLAG, mode, *paths])

    @unittest.skipUnless(SOFFICE, 'Calc is required for Kansas invested benefit trial parity')
    def test_live_settlements_and_invalid_paths(self) -> None:
        """Recalculate both filing profiles and verify all admission and fiscal gates."""
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            workbook = build(folder, flag=FLAG)
            with Workbook(workbook) as authored:
                # Read the packaged guard after trial_scope rewrites the logical sheet references.
                guard = authored['Trial_Funding_Calc'][funding_check_address(8)].formula
                self.assertIsInstance(guard, str)
                for operand in ('Trial_Projection!$C$8', 'Trial_Projection!$G$8', 'Trial_Projection!$N$8',
                                'Trial_Projection!$CG$7', 'Trial_Projection!$CG$8', 'Trial_Inputs!$B$8',
                                'Trial_Inputs!$B$44', 'Trial_Inputs!$B$45', 'Market_Paths!$G$9', 'Market_Paths!$AG$9'):
                    self.assertIn(operand, guard)
                self.assertNotRegex(guard, r'(?<!\w)(Projection|Inputs)!')
            with self.assertRaisesRegex(ScenarioError, 'Kansas annual preview'):
                load_scenario(workbook)
            with self.assertRaisesRegex(ValueError, 'macro-free'):
                package_macro(workbook, folder / 'with-macros.xlsm')
            out = folder / 'saved'
            out.mkdir()

            def calculate(name: str) -> Path:
                """Calculate one isolated fictional path or a controlled invalid workbook."""
                draft = folder / f'{name}.xlsx'
                inputs, code, risk, _ = CASES[name]
                stage(workbook, draft, inputs, code, risk)
                if name in CHANGES:
                    patched = folder / f'{name}-changed.xlsx'
                    tamper_formula(draft, patched, *CHANGES[name])
                    draft = patched
                return recalculate(draft, out, folder / f'{name}-profile', str(SOFFICE), 360)

            tables, divisors, medicare = stress_references()
            standards = (tuple(STANDARD) if environ.get('KANSAS_INVESTED_BENEFIT_STRESS_MATRIX') == 'all'
                         else tuple(name for name, case in STANDARD.items() if case.code in REPRESENTATIVE))
            cases = (*ACTIVE, *standards, *INACTIVE)
            workers = int(environ.get('KANSAS_INVESTED_BENEFIT_STRESS_WORKERS', '2'))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for name, path in zip(cases, pool.map(calculate, cases), strict=True):
                    with self.subTest(name=name), Workbook(path) as book:
                        check_trial(self, book, name, tables, divisors, medicare)


def main() -> None:
    """Stage or verify a fictional desktop path on demand."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('case', choices=CASES)
    parser.add_argument('workbook', type=Path)
    parser.add_argument('--stage', type=Path, metavar='AUTHORED_XLSX')
    args = parser.parse_args()
    if args.stage is not None:
        if args.case in CHANGES:
            parser.error('The unsupported formula overrides are supplied by the Calc tests.')
        inputs, code, risk, _ = CASES[args.case]
        stage(args.stage, args.workbook, inputs, code, risk)
    else:
        with Workbook(args.workbook) as book:
            check_trial(unittest.TestCase(), book, args.case, *stress_references())
        print(f'Kansas invested benefit trial checks passed for {args.case}.')


if __name__ == '__main__':
    main()
