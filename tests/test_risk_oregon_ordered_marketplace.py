"""Verify the ordered, macro-free Oregon Marketplace editor."""

import json
from pathlib import Path
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from zipfile import ZipFile

from lxml import etree
from openpyxl import load_workbook

import input_order
from fixtures import COMMON
from model_plan import _arguments
from test_risk_oregon_dated_settlement import ROOT, SOFFICE
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook, q, sheet_parts

OPTION = '--test-oregon-ordered-marketplace'


def edit_state_cell(source: Path, destination: Path, address: str, *, formula: str | None = None,
                    value: str | None = None, sheet: str = 'State Details') -> None:
    """Mutate one authored cell without losing the existing formula caches."""
    with ZipFile(source) as original, ZipFile(destination, 'w') as modified:
        part = sheet_parts(original)[sheet]
        for member in original.infolist():
            payload = original.read(member)
            if member.filename == part:
                root = etree.fromstring(payload)
                cell = root.find(f'.//{q("c")}[@r="{address}"]')
                for child in list(cell):
                    cell.remove(child)
                cell.attrib.pop('t', None)
                etree.SubElement(cell, q('f' if formula is not None else 'v')).text = (
                    formula if formula is not None else value
                )
                payload = etree.tostring(root)
            modified.writestr(member, payload)


class OregonOrderedMarketplaceTests(TestCase):
    def test_distinct_mode(self) -> None:
        """Give the ordered Oregon diagnostic its own compiler option."""
        options = _arguments((OPTION, 'template.xlsx', 'plan.json'))
        self.assertTrue(options.test_oregon_ordered_marketplace)
        self.assertFalse(options.test_oregon_native_market)

    @skipUnless(SOFFICE, 'LibreOffice is needed for the Oregon ordered worksheet')
    def test_authored_fields_and_stale_facts(self) -> None:
        """Reconcile the ordered editor and reject relabeled or formula entries."""
        from oregon_ordered_reader import read_details
        from oregon_state_details import SHEET, VERSION
        from ordered_input_reader import OrderedInputWorkbook
        from test_risk_oregon_dated_marketplace import OregonDatedMarketplaceTests

        with TemporaryDirectory(prefix='oregon-ordered-marketplace-') as folder:
            out = Path(folder)
            template = ROOT / 'workbook' / 'build-template.xlsx'
            plan, authored, preview = (out / name for name in ('plan.json', 'authored.xlsx', 'preview.xlsx'))
            for tool, args in (
                ('model_plan', (OPTION, template, plan)),
                ('author_model', (plan, authored)),
                ('package_model', (template, plan, authored, preview)),
            ):
                run([executable, str(ROOT / 'tools' / f'{tool}.py'), *map(str, args)],
                    check=True, capture_output=True, text=True)
            formulas = json.loads(plan.read_text())['cells']
            for sheet in ('Inputs', SHEET, 'Funding_Calc', 'Trial_Funding_Calc'):
                self.assertLessEqual(max(len(value) for value in formulas[sheet].values()
                                         if isinstance(value, str) and value.startswith('=')), 8192, sheet)
            with ZipFile(preview) as package:
                self.assertFalse(any('vbaProject' in name for name in package.namelist()))
            package = load_workbook(preview, read_only=True)
            try:
                self.assertEqual(package['Inputs']['J1'].value, VERSION)
                self.assertEqual(package[input_order.SHEET]['A119'].value, 'One-time expenses')
                self.assertEqual(package[input_order.SHEET].max_row, 128)
                self.assertEqual(package[input_order.SHEET]['H19'].value, 'Oregon state details')
                self.assertFalse(package[SHEET]['D6'].protection.locked)
                self.assertTrue(package[SHEET]['B6'].protection.locked)
                with self.assertRaisesRegex(ValueError, 'layout version'):
                    OrderedInputWorkbook(package)
            finally:
                package.close()

            inputs = {
                **COMMON['Inputs'], 'B130': 2026, 'B131': 0, 'D8': 62, 'D9': 64, 'D10': 64,
                'D26': 100_000, 'D31': 0, 'D37': 66_491.87, 'D53': 64, 'D98': 0,
                'D101': 1, 'D102': 1, 'D103': 0, 'D104': 65, 'D105': 65,
                'D106': 10_000, 'D109': 2_000, 'D116': 0, 'D117': 0, 'D119': 12_000,
                'D123': 30_000, 'D127': 0, 'D128': 0, 'D132': 0, 'D136': 'OR', 'D137': 'Joint',
                'D139': 'MFJ', 'D141': 2026,
            }
            source = out / 'ordered-joint.xlsx'
            fields = {'D6': 0, 'D7': 0, 'D8': 1, 'D9': 0}
            overrides = {
                'Inputs': inputs, SHEET: fields, 'Asset_Allocation': COMMON['Asset_Allocation'],
                'Tax_Tables': {'B219': 1}, 'Risk_Settings': {'B31': 0, 'B32': 0}, 'Risk_Trials': {'B3': 2201},
            }
            prepare_xlsx(preview, source, overrides)
            target = out / 'saved'
            target.mkdir()
            saved = recalculate(source, target, out / 'profile', str(SOFFICE), 360)
            with Workbook(saved) as book:
                self.assertEqual(book['Inputs']['B147'].value, 'OK')
                self.assertEqual(book['Market_Paths']['AL4'].value, 'OK')
                self.assertIn('unavailable', book['Market_Paths']['AL3'].value)
                OregonDatedMarketplaceTests().check_joint(
                    book, 100_000, 66_491.87, (64, 66), ((0, 0), (1, 0)), (0, 12_000),
                )
            facts = read_details(saved)
            self.assertEqual([fact.year for fact in facts], [2027, 2028])
            self.assertTrue(facts[1].marketplace_coverage.primary_full_year)
            alternate = out / 'alternate.xlsx'
            other_inputs = {('E' + cell[1:] if cell.startswith('D') else cell): value
                            for cell, value in inputs.items()} | {'B4': 2}
            other_fields = {('E' + cell[1:]): value for cell, value in fields.items()}
            prepare_xlsx(preview, alternate, overrides | {'Inputs': other_inputs, SHEET: other_fields})
            self.assertEqual(read_details(alternate, require_calculated=False), facts)
            workers = out / 'workers.xlsx'
            prepare_xlsx(preview, workers, overrides | {
                'Inputs': other_inputs | {'E11': 2, 'E12': 45_000, 'E97': 2, 'E126': .6},
                SHEET: other_fields | {'E12': 1800, 'E13': 1200},
            })
            first = read_details(workers, require_calculated=False)[0]
            self.assertEqual((first.primary_hours, first.spouse_hours, first.primary_deferral_share), (1800, 1200, 0))
            stale = out / 'stale.xlsx'
            edit_state_cell(saved, stale, 'D8', value='0')
            with self.assertRaisesRegex(ValueError, 'Recalculate the saved Oregon primary'):
                read_details(stale)
            formula_input = out / 'formula.xlsx'
            edit_state_cell(source, formula_input, 'D8', formula='1')
            with self.assertRaisesRegex(ValueError, 'primary Marketplace eligibility'):
                read_details(formula_input, require_calculated=False)
            alias = out / 'alias.xlsx'
            edit_state_cell(source, alias, 'B162', formula="'State Details'!D6", sheet='Inputs')
            with self.assertRaisesRegex(ValueError, 'calculation link to State Details row 8'):
                read_details(alias, require_calculated=False)

            for name, changes, message in (
                ('missing', {'D9': None}, 'spouse Marketplace eligibility'),
                ('year', {'A8': 2027}, 'year or adult'),
                ('adult', {'B8': 'Spouse'}, 'year or adult'),
            ):
                with self.subTest(case=name):
                    malformed = out / f'{name}.xlsx'
                    prepare_xlsx(preview, malformed, overrides | {SHEET: fields | changes})
                    with self.assertRaisesRegex(ValueError, message):
                        read_details(malformed, require_calculated=False)
                    if name in ('year', 'missing'):
                        rejected = recalculate(malformed, target, out / name, str(SOFFICE), 360)
                        with Workbook(rejected) as book:
                            self.assertIn(message, book['Inputs']['B147'].value)
                            self.assertEqual(book['Inputs']['B70'].value, 0)
                            self.assertEqual(book['Trial_Inputs']['B70'].value, 0)
                            self.assertIn(book['Projection']['W7'].value, ('', None))
            rejected = recalculate(formula_input, target, out / 'formula-profile', str(SOFFICE), 360)
            with Workbook(rejected) as book:
                self.assertIn('primary Marketplace eligibility', book['Inputs']['B147'].value)
                self.assertEqual(book['Inputs']['B70'].value, 0)
