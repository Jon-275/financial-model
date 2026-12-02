"""Reconcile taxable brokerage cash, income and basis in the Kansas annual workbook."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree

import test_risk_kansas_standard_stresses as stresses
from kansas_native_acceptance import references
from model_plan import _arguments
from package_macro import package_macro
from risk_engine.funding import FundingInputs, solve_funding
from risk_engine.scenario import ScenarioError, load_scenario
from risk_engine.tax import KansasTaxInputs, TaxTables
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook, q, sheet_parts


FLAG = '--test-kansas-positive-brokerage'
SCHEMA = 'workbook-kansas-positive-brokerage-preview-v1'
INTEREST, DIVIDENDS, RETURN, FEE = .012, .018, .08, .005
TRADITIONAL_RETURN = .7 * RETURN + .3 * .03
SINGLE = {
    **stresses.INPUTS, 'D8': 64, 'D9': 0, 'D10': 65, 'D25': 160_000, 'D26': 350_000,
    'D37': 62_000, 'D51': 80_000, 'D52': 34_000, 'D53': 68, 'D87': 65,
    'D149': 5_000, 'D150': 'Yes', 'B131': FEE,
}
JOINT = {**SINGLE, 'D137': 'Joint', 'D9': 62, 'D97': 2, 'D37': 80_000, 'D52': 100_000}
ALLOCATION = {**stresses.ALLOCATION, 'B6': RETURN, 'D6': INTEREST, 'E6': DIVIDENDS}
ACCEPTED = {'single': SINGLE, 'joint': JOINT}
REJECTED = {
    'loss': ({**SINGLE, 'D51': 161_000}, ALLOCATION, 'opening basis'),
    'unconfirmed': ({**SINGLE, 'D150': 'No'}, ALLOCATION, 'tax facts'),
    'formula': (SINGLE, ALLOCATION, 'tax facts'),
    'basis-erosion': (SINGLE, {**ALLOCATION, 'B6': .02}, 'reinvested yield'),
    'negative-yield': (SINGLE, {**ALLOCATION, 'D6': -.002}, 'reinvested yield'),
}


def stage_case(workbook: Path, target: Path, inputs: dict, allocation: dict) -> None:
    """Copy one fictional scenario into an authored workbook."""
    prepare_xlsx(workbook, target, {'Inputs': inputs, 'Asset_Allocation': allocation,
                                   'Risk_Trials': {'B3': 1}}, compact=True)


def formula_attestation(source: Path, target: Path) -> None:
    """Model a pasted formula that appears to give a Yes answer."""
    with ZipFile(source) as book, ZipFile(target, 'x', ZIP_DEFLATED) as copy:
        part = sheet_parts(book)['Inputs']
        root = etree.fromstring(book.read(part))
        cell = root.find(f'.//{q("c")}[@r="D150"]')
        cell.attrib.pop('t')
        for child in tuple(cell):
            cell.remove(child)
        etree.SubElement(cell, q('f')).text = '"Yes"'
        for entry in book.infolist():
            copy.writestr(entry, etree.tostring(root) if entry.filename == part else book.read(entry))


def check_settlement(test: unittest.TestCase, book: Workbook, tables: TaxTables, inputs: dict) -> None:
    """Verify cash, federal AGI, Kansas brackets and proportional basis independently."""
    test.assertEqual(book['Tax_Tables']['B266'].value, SCHEMA)
    test.assertEqual(book['Inputs']['B129'].value, 'OK')
    test.assertEqual(book['Inputs']['B70'].value, 5)
    p = book['Projection']
    single = inputs['D137'] == 'Single'
    filing = 'Single' if single else 'MFJ'
    balance, basis, tradition = (inputs[key] for key in ('D25', 'D51', 'D26'))
    realized = 0.
    for step in range(1, 5):
        year, row = 2026 + step, 5 + step
        age, spouse = inputs['D8'] + step, 0 if single else inputs['D9'] + step
        factor = (1 + inputs['D14']) ** step
        pension, exempt = inputs['D52'] * factor, inputs['D149'] * factor
        interest, dividends = balance * INTEREST, balance * DIVIDENDS
        taxable = KansasTaxInputs(
            ordinary_income=pension, investment_interest=interest, qualified_dividends=dividends,
            full_year_kansas_resident=True, standard_deduction=True,
            matches_federal_capital_basis=True, unsupported_items=(),
            federal_taxable_kansas_exempt_retirement=exempt, federal_taxable_us_obligation_interest=0,
            federal_exempt_non_kansas_municipal_interest=0, federal_excluded_kpers_contributions=0,
        )
        ratio = basis / balance if balance else 0
        fiscal = tables.for_year(year, inputs['D14'], factor, filing, age, spouse)
        cash = FundingInputs(pension, inputs['D37'] * factor, 0, 0, balance, tradition, 0,
                             0, 0, tradition, ratio, 0, 1, False)
        choice = solve_funding(fiscal, taxable, cash)
        agi = pension + choice.traditional_draw + interest + dividends + choice.realized_gain
        deduction = 3605 + 850 * (age >= 65) if single else 8240 + 700 * ((age >= 65) + (spouse >= 65))
        state_income = max(0, agi - exempt - deduction - (9160 if single else 18320))
        band = 23_000 if single else 46_000
        state_tax = min(state_income, band) * .052 + max(0, state_income - band) * .0558
        retained = balance - choice.taxable_draw
        removed = choice.taxable_draw * ratio
        contribution = max(0, choice.margin)
        reinvested = contribution + retained * (INTEREST + DIVIDENDS)
        balance = (retained + contribution) * (1 + RETURN) * (1 - FEE)
        basis = basis - removed + reinvested if balance else 0.
        tradition = (tradition - choice.traditional_draw) * (1 + TRADITIONAL_RETURN) * (1 - FEE)
        realized += choice.realized_gain
        for column, expected in {
            'B': year, 'V': choice.taxable_draw, 'W': choice.traditional_draw, 'AC': interest,
            'AE': choice.realized_gain, 'AF': dividends, 'AK': agi, 'AS': state_income, 'AT': state_tax,
            'AV': choice.tax.total_tax, 'BB': contribution, 'BC': balance, 'BD': basis,
            'BE': tradition, 'CE': removed, 'CF': reinvested,
        }.items():
            test.assertAlmostEqual(p[f'{column}{row}'].value, expected, delta=.011, msg=f'Projection!{column}{row}')
        test.assertLessEqual(basis, balance)
        test.assertGreater(interest, 0)
        test.assertGreater(dividends, 0)
    if single:
        test.assertGreater(realized, 50_000)
    else:
        test.assertEqual(realized, 0)
        test.assertGreater(basis, inputs['D51'])
    test.assertIn(p['AT10'].value, ('', None))


class KansasPositiveBrokerageTests(unittest.TestCase):
    def test_mode_requires_explicit_selection(self) -> None:
        """Retain earlier preview and native mode choices."""
        paths = ['template.xlsx', 'plan.json']
        self.assertTrue(_arguments([FLAG, *paths]).test_kansas_positive_brokerage)
        self.assertFalse(_arguments(paths).test_kansas_positive_brokerage)
        for mode in ('--test-kansas-native-market', '--test-kansas-native-variable-cpi',
                     '--test-kansas-social-security', '--test-single-filing-profile'):
            with self.subTest(mode=mode), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                _arguments([FLAG, mode, *paths])

    @unittest.skipUnless(stresses.dated.SOFFICE, 'Calc is required for Kansas taxable brokerage parity')
    def test_brokerage_income_and_basis(self) -> None:
        """Compare markets, deposits and realizations, and withhold unqualified cases."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            plan, author, workbook = (root / name for name in ('plan.json', 'author.xlsx', 'brokerage.xlsx'))
            template = stresses.dated.ROOT / 'workbook/build-template.xlsx'
            for tool, args in (('model_plan', (FLAG, template, plan)), ('author_model', (plan, author)),
                               ('package_model', (template, plan, author, workbook))):
                result = run((executable, str(stresses.dated.ROOT / 'tools' / f'{tool}.py'), *map(str, args)),
                             check=False, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
            with ZipFile(workbook) as package:
                inputs = etree.fromstring(package.read(sheet_parts(package)['Inputs']))
                rule = inputs.find(f'.//{q("dataValidation")}[@sqref="D150:F150"]')
                self.assertEqual(rule.findtext(q('formula1')), '"Yes,No"')
                self.assertEqual(rule.get('type'), 'list')
                self.assertEqual(inputs.find(f'.//{q("row")}[@r="150"]').get('ht'), '34')
                self.assertIsNotNone(inputs.find(q('sheetProtection')))
                styles = etree.fromstring(package.read('xl/styles.xml')).find(q('cellXfs'))
                self.assertIsNotNone(inputs.find(f'.//{q("c")}[@r="B150"]/{q("f")}'))
                for col in 'DEF':
                    cell = inputs.find(f'.//{q("c")}[@r="{col}150"]')
                    self.assertEqual(styles[int(cell.get('s'))].find(q('protection')).get('locked'), '0')
            with self.assertRaisesRegex(ScenarioError, 'Kansas annual preview'):
                load_scenario(workbook)
            with self.assertRaisesRegex(ValueError, 'macro-free'):
                package_macro(workbook, root / 'unsupported.xlsm')
            out = root / 'saved'
            out.mkdir()
            cases = {name: (inputs, ALLOCATION, '') for name, inputs in ACCEPTED.items()} | REJECTED

            def save(case: tuple[str, tuple[dict, dict, str]]) -> Path:
                """Recalculate one candidate with its own Calc profile."""
                name, (inputs, allocation, _) = case
                draft = root / f'{name}.xlsx'
                stage_case(workbook, draft, inputs, allocation)
                if name == 'formula':
                    patched = root / 'formula-edited.xlsx'
                    formula_attestation(draft, patched)
                    draft = patched
                return recalculate(draft, out, root / (name + '-profile'), str(stresses.dated.SOFFICE), 360)

            tables, _ = references()
            with ThreadPoolExecutor(max_workers=2) as pool:
                for (name, (inputs, _, error)), saved in zip(cases.items(), pool.map(save, cases.items()), strict=True):
                    with self.subTest(name=name), Workbook(saved) as book:
                        self.assertEqual(book['Risk_Data']['Z1'].value, 'invalid')
                        self.assertEqual(book['Trial_Inputs']['B70'].value, 0)
                        self.assertEqual(book['Risk_Trials']['C7'].value, 0)
                        self.assertIn('unavailable', book['Market_Paths']['AL4'].value)
                        if error:
                            self.assertIn(error, book['Inputs']['B129'].value)
                            self.assertEqual(book['Inputs']['B70'].value, 0)
                            self.assertIn(book['Projection']['AT6'].value, ('', None))
                        else:
                            check_settlement(self, book, tables, inputs)


if __name__ == '__main__':
    unittest.main()
