"""Validate the private Kansas invested batch's raw facts and settled receipt."""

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

from model_plan import _arguments
from package_macro import package_macro
from risk_engine.scenario import ScenarioError, load_scenario
from test_risk_kansas_dated_settlement import ROOT, SOFFICE
from test_risk_kansas_invested_stresses import KANSAS_SINGLE, STRESS_SETTINGS, stage
from test_risk_kansas_variable_cpi import tamper_formula
from workbook_recalc import recalculate
from xlsx_read import Workbook, q, sheet_parts


FLAG = '--test-kansas-invested-native'
SCHEMA = 'retirement-risk-native-ks-v3'
WORKBOOK_SCHEMA = 'workbook-kansas-invested-native-v3'
RECEIPT = 'Kansas_Market_Receipt'


def formula_for_basis(source: Path, target: Path) -> None:
    """Keep the same numeric basis but remove the literal input provenance."""
    with ZipFile(source) as book, ZipFile(target, 'x', ZIP_DEFLATED) as copy:
        part = sheet_parts(book)['Inputs']
        root = etree.fromstring(book.read(part))
        cell = root.find(f'.//{q("c")}[@r="D51"]')
        for child in tuple(cell):
            cell.remove(child)
        etree.SubElement(cell, q('f')).text = str(KANSAS_SINGLE['D51'])
        for entry in book.infolist():
            copy.writestr(entry, etree.tostring(root) if entry.filename == part else book.read(entry))


class KansasInvestedReceiptTests(unittest.TestCase):
    def test_private_author_mode_is_exclusive(self) -> None:
        """Keep the released, seeded and v1/v2 Kansas modes separate."""
        paths = ['template.xlsx', 'plan.json']
        self.assertTrue(_arguments([FLAG, *paths]).test_kansas_invested_native)
        for other in ('--test-kansas-invested-stresses', '--test-kansas-native-market',
                      '--test-kansas-native-variable-cpi', '--test-ordered-inputs-runtime'):
            with self.subTest(other=other), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                _arguments([FLAG, other, *paths])

    @unittest.skipUnless(SOFFICE, 'Calc is required to exercise the invested Kansas receipt')
    def test_confirmed_facts_and_final_settlement(self) -> None:
        """Require literal basis and the actual last-year capital ledger before capture."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            plan, author, draft = (root / name for name in ('plan.json', 'author.xlsx', 'candidate.xlsx'))
            template = ROOT / 'workbook/build-template.xlsx'
            for tool, args in (('model_plan', (FLAG, template, plan)), ('author_model', (plan, author)),
                               ('package_model', (template, plan, author, draft))):
                result = run((executable, str(ROOT / 'tools' / f'{tool}.py'), *map(str, args)),
                             check=False, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
            with self.assertRaisesRegex(ScenarioError, 'Kansas desktop qualification'):
                load_scenario(draft)
            with self.assertRaisesRegex(ValueError, 'dedicated preflight'):
                package_macro(draft, root / 'legacy.xlsm')
            base = root / 'approved.xlsx'
            stage(draft, base, KANSAS_SINGLE, 2001, STRESS_SETTINGS)
            unconfirmed, bad_carry, bad_basis = (root / name for name in ('formula.xlsx', 'bad-carry.xlsx', 'bad-basis.xlsx'))
            formula_for_basis(base, unconfirmed)
            tamper_formula(base, bad_carry, 'Trial_Projection', 'BW8', '100000')
            tamper_formula(base, bad_basis, 'Trial_Projection', 'BD8', '111111')
            saved = root / 'saved'
            saved.mkdir()

            def calculate(source: Path) -> Path:
                """Recalculate one staged proof in a separate profile."""
                return recalculate(source, saved, root / (source.stem+'-profile'), str(SOFFICE), 360)

            cases = (base, unconfirmed, bad_carry, bad_basis)
            with ThreadPoolExecutor(max_workers=2) as pool:
                for source, path in zip(cases, pool.map(calculate, cases), strict=True):
                    with self.subTest(source=source.name), Workbook(path) as book:
                        receipt = book[RECEIPT]
                        self.assertEqual(book['Tax_Tables']['B266'].value, WORKBOOK_SCHEMA)
                        self.assertEqual(book['Risk_Data']['Z2'].value, SCHEMA)
                        self.assertEqual(receipt['H1'].value, 'kansas-market-receipt-v3')
                        self.assertEqual(tuple(receipt[f'{col}17'].value for col in 'EFGH'),
                                         ('tYes', KANSAS_SINGLE['D25'], KANSAS_SINGLE['D51'], KANSAS_SINGLE['D127']))
                        if source == base:
                            self.assertEqual(book['Market_Paths']['AL3'].value, 'OK')
                            self.assertIs(receipt['B4'].value, True)
                            self.assertIs(receipt['B5'].value, True)
                            self.assertEqual(book['Risk_Trials']['C7'].value, 1)
                            self.assertEqual(receipt['B6'].value, 'missing')
                        else:
                            self.assertIs(receipt['B5'].value, False)
                            self.assertEqual(book['Risk_Trials']['C7'].value, 0)
                            if source == unconfirmed:
                                self.assertIs(receipt['B4'].value, False)
                            else:
                                self.assertIs(receipt['B4'].value, True)
                                self.assertGreater(book['Trial_Projection']['AT8'].value, 0)


if __name__ == '__main__':
    unittest.main()
