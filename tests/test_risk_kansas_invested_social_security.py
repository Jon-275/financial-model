"""Reconcile Kansas invested withdrawals with federal Social Security inclusion."""

from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
import unittest

from kansas_native_acceptance import references
from model_plan import _arguments
from package_macro import package_macro
from risk_engine.scenario import ScenarioError, load_scenario
from risk_engine.tax import TaxTables
from test_risk_kansas_dated_settlement import ROOT, SOFFICE
from test_risk_kansas_invested_live_trial import (
    INVESTMENTS, JOINT, RISK, SINGLE, kansas_standard_deduction, reference, stage,
)
from test_risk_kansas_social_security import published_inclusion
from workbook_recalc import recalculate
from xlsx_read import Workbook


FLAG = '--test-kansas-invested-social-security'
SCHEMA = 'workbook-kansas-invested-social-security-preview-v1'
CASES = {
    'single': ({**SINGLE, 'D44': 14_000, 'D45': 67, 'D52': 10_000, 'D53': 68,
                'D37': 78_000, 'D51': 275_000, 'D149': 0}, ''),
    'joint': ({**JOINT, 'D9': 62, 'D44': 18_000, 'D45': 67, 'D52': 26_000, 'D53': 68,
               'D37': 63_000, 'D51': 275_000, 'D149': 0}, ''),
}
CASES.update({
    'before-retirement': ({**CASES['single'][0], 'D45': 65}, 'retirement benefits'),
    'spouse-under-age': ({**CASES['joint'][0], 'D9': 58}, 'retirement benefits'),
    'fractional-age': ({**CASES['single'][0], 'D45': 67.5}, 'retirement benefits'),
    'after-age-70': ({**CASES['single'][0], 'D45': 71}, 'retirement benefits'),
    'different-basis': ({**CASES['joint'][0], 'D150': 'No'}, 'tax facts'),
})


def build(folder: Path, *, flag: str = FLAG) -> Path:
    """Build a disposable Kansas worksheet package from the original template."""
    plan, author, workbook = (folder / name for name in ('plan.json', 'author.xlsx', 'combined.xlsx'))
    template = ROOT / 'workbook/build-template.xlsx'
    for tool, args in (('model_plan', (flag, template, plan)), ('author_model', (plan, author)),
                       ('package_model', (template, plan, author, workbook))):
        run((executable, str(ROOT / 'tools' / f'{tool}.py'), *map(str, args)), check=True)
    return workbook


def check_case(unit: unittest.TestCase, book: Workbook, tax: TaxTables, name: str) -> None:
    """Check the selected annual settlement, or that an unsupported case stays blank."""
    inputs, refusal = CASES[name]
    for sheet, facts in (('Inputs', {'B4': 1, **inputs}), ('Asset_Allocation', INVESTMENTS),
                         ('Risk_Settings', RISK), ('Risk_Trials', {'B3': 1})):
        for address, expected in facts.items():
            cell = book[sheet][address]
            unit.assertIsNone(cell.formula, f'{sheet}!{address} should keep its fictional literal.')
            unit.assertEqual(cell.value, expected, f'{sheet}!{address}')
    unit.assertEqual(book['Tax_Tables']['B266'].value, SCHEMA)
    unit.assertEqual(book['Risk_Data']['Z2'].value, SCHEMA)
    unit.assertEqual(book['Risk_Data']['Z1'].value, 'invalid')
    unit.assertEqual(book['Risk_Trials']['C7'].value, 0)
    unit.assertEqual(book['Trial_Inputs']['B70'].value, 0)
    unit.assertIn(book['Trial_Projection']['AT6'].value, ('', None))
    projection, cash = book['Projection'], book['Cash_Flow']
    if refusal:
        unit.assertIn(refusal, book['Inputs']['B129'].value)
        unit.assertEqual(book['Inputs']['B70'].value, 0)
        for column in ('N', 'AI', 'AT', 'V'):
            unit.assertIn(projection[f'{column}6'].value, ('', None))
        return
    unit.assertEqual(book['Inputs']['B129'].value, 'OK')
    unit.assertEqual(book['Inputs']['B70'].value, 5)
    unit.assertEqual(projection['BW5'].value, inputs['D127'])
    expected = reference(tax, inputs, 0, RISK)
    for row, year in enumerate(expected, 6):
        unit.assertEqual(projection[f'CI{row}'].value, 'Published' if row == 6 else 'Nominal forecast')
        unit.assertEqual(projection[f'CJ{row}'].value, 2027)
        for col, amount in year.projection.items():
            tolerance = 0. if col in ('B', 'C', 'D') else 1e-10 if col == 'H' else .011
            unit.assertAlmostEqual(projection[f'{col}{row}'].value, amount, delta=tolerance, msg=f'Projection!{col}{row}')
        # Brokerage yields remain invested. Only the pension, benefit and actual draws enter spendable cash.
        price, benefit, pension, sale, ira, tax_paid = (year.projection[col] for col in ('H', 'N', 'O', 'V', 'W', 'AV'))
        for col, amount in {'C': pension + benefit, 'M': tax_paid, 'P': inputs['D37'] * price,
                            'Q': year.unpaid, 'Y': pension + benefit + sale + ira}.items():
            unit.assertAlmostEqual(cash[f'{col}{row}'].value, amount, delta=.011, msg=f'Cash_Flow!{col}{row}')
    loss, carry_year, claim, _ = (year.projection for year in expected)
    unit.assertLess(loss['AE'], 0)
    unit.assertGreater(carry_year['BW'], 0)
    unit.assertEqual(loss['AI'], 0)
    unit.assertEqual(carry_year['N'], 0)
    unit.assertGreater(claim['AE'], 0)
    unit.assertLess(claim['BV'], claim['AE'])
    unit.assertEqual(claim['W'], 0)
    single = inputs['D137'] == 'Single'
    threshold = 25_000 if single else 44_000
    without_sale = claim['O'] + claim['AC'] + claim['AF'] + max(-3_000, -carry_year['BW'])
    unit.assertLess(without_sale + claim['N'] / 2, threshold)
    unit.assertGreater(claim['AH'], threshold)
    unit.assertGreater(claim['AI'], published_inclusion(claim['N'], without_sale, single=single))
    unit.assertGreater(claim['AT'], 0)
    # Row 5 is the opening balance. The Joint spouse turns 65 in row 8, the third tax year.
    if not single:
        unit.assertEqual((projection['D7'].value, projection['D8'].value), (64, 65))
    for row, year in ((7, carry_year), (8, claim)):
        deduction = kansas_standard_deduction(year['C'], year['D'], single=single)
        state_base, fed_agi, included = (projection[f'{col}{row}'].value for col in ('AS', 'AK', 'AI'))
        unit.assertGreater(state_base, 0)
        unit.assertAlmostEqual(fed_agi - deduction - state_base, included, delta=.011)


class KansasInvestedSocialSecurityTests(unittest.TestCase):
    def test_stays_separate_from_native_and_base_modes(self) -> None:
        """Keep a distinct macro-free worksheet identity for combined facts."""
        paths = ['template.xlsx', 'plan.json']
        self.assertTrue(_arguments([FLAG, *paths]).test_kansas_invested_social_security)
        for other in ('--test-kansas-social-security', '--test-kansas-signed-brokerage',
                      '--test-kansas-invested-native', '--test-single-native-profile'):
            with self.subTest(other=other), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                _arguments([FLAG, other, *paths])

    @unittest.skipUnless(SOFFICE, 'Calc is required for Kansas invested Social Security parity')
    def test_threshold_cash_and_scope(self) -> None:
        """Recalculate real Single and Joint withdrawals and refused claim ages."""
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            candidate = build(folder)
            with self.assertRaisesRegex(ScenarioError, 'Kansas annual preview'):
                load_scenario(candidate)
            with self.assertRaisesRegex(ValueError, 'macro-free'):
                package_macro(candidate, folder / 'unsupported.xlsm')
            out = folder / 'saved'
            out.mkdir()

            def calculate(name: str) -> Path:
                """Give each case its own workbook and Calc profile."""
                draft = folder / f'{name}.xlsx'
                stage(candidate, draft, CASES[name][0], 1, RISK)
                return recalculate(draft, out, folder / f'{name}-profile', str(SOFFICE), 360)

            tax, _ = references()
            with ThreadPoolExecutor(max_workers=2) as pool:
                for name, path in zip(CASES, pool.map(calculate, CASES), strict=True):
                    with self.subTest(name=name), Workbook(path) as book:
                        check_case(self, book, tax, name)


def main() -> None:
    """Stage fictional desktop inputs or check a separately saved copy."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('case', choices=CASES)
    parser.add_argument('workbook', type=Path)
    parser.add_argument('--stage', type=Path, metavar='AUTHORED_XLSX')
    args = parser.parse_args()
    if args.stage is not None:
        stage(args.stage, args.workbook, CASES[args.case][0], 1, RISK)
    else:
        tax, _ = references()
        with Workbook(args.workbook) as book:
            check_case(unittest.TestCase(), book, tax, args.case)
        print(f'Kansas invested Social Security checks passed for {args.case}.')


if __name__ == '__main__':
    main()
