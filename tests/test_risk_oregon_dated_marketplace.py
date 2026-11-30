"""Reconcile the opt-in Oregon Marketplace funding worksheet in Calc."""

from pathlib import Path
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from zipfile import ZipFile

from lxml import etree

from fixtures import COMMON
from model_plan import _arguments
from test_risk_oregon_dated_settlement import ROOT, SOFFICE
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook, sheet_parts
from workbook_protection import X


OPTION = '--test-oregon-dated-marketplace'


class OregonDatedMarketplaceTests(TestCase):
    """Keep the household and coverage eligibility bound to each worksheet year."""

    def test_mode_is_explicit(self) -> None:
        """Keep the older authoring modes independent."""
        paths = ('template.xlsx', 'plan.json')
        self.assertTrue(_arguments((OPTION, *paths)).test_oregon_dated_marketplace)
        self.assertFalse(_arguments(('--test-oregon-dated-settlement', *paths)).test_oregon_dated_marketplace)

    @skipUnless(SOFFICE, 'LibreOffice is needed for Oregon Marketplace worksheet parity')
    def test_exact_cutoff_and_trial_shortfall(self) -> None:
        """Price the first funded cent and the largest cash margin when a trial is short."""
        with TemporaryDirectory(prefix='oregon-marketplace-') as scratch:
            out = Path(scratch)
            template = ROOT / 'workbook' / 'build-template.xlsx'
            plan, authored, preview = (out / name for name in ('plan.json', 'authored.xlsx', 'preview.xlsx'))
            for tool, args in (
                ('model_plan', (OPTION, template, plan)),
                ('author_model', (plan, authored)),
                ('package_model', (template, plan, authored, preview)),
            ):
                run([executable, str(ROOT / 'tools' / f'{tool}.py'), *map(str, args)],
                    check=True, capture_output=True, text=True)
            with ZipFile(preview) as packaged:
                sheet = etree.fromstring(packaged.read(sheet_parts(packaged)['Inputs']))
                styles = etree.fromstring(packaged.read('xl/styles.xml')).find(X + 'cellXfs')
                for row in (148, 149):
                    for column in 'DEF':
                        cell = sheet.find(f'.//{X}c[@r="{column}{row}"]')
                        protection = styles[int(cell.get('s'))].find(X + 'protection')
                        self.assertEqual(protection.get('locked') if protection is not None else None, '0')
                validations = sheet.find(X + 'dataValidations')
                self.assertTrue(any(rule.get('sqref') == 'D148:F148 D149:F149' and rule.get('type') == 'whole'
                                    for rule in validations))
            saved = out / 'saved'
            saved.mkdir()
            inputs = {
                **COMMON['Inputs'], 'B130': 2026, 'B131': 0, 'D8': 62, 'D9': 60, 'D10': 64,
                'D26': 68_500, 'D37': 49_181.185, 'D53': 64, 'D98': 0, 'D101': 1, 'D102': 1,
                'D103': 0, 'D104': 65, 'D106': 10_000, 'D116': 0, 'D117': 0, 'D119': 12_000,
                'D127': 0, 'D128': 0, 'D132': 0, 'D136': 'OR', 'D137': 'Single', 'D139': 'Single',
                'D141': 2026, 'D143': 0, 'D144': 0, 'D145': 0, 'D146': 0, 'D148': 0, 'D149': 1,
            }

            def calculate(
                name: str, changes: dict[str, object], *, trial: int = 2201, tax: dict[str, float] | None = None,
            ) -> Path:
                """Save a fresh copy with one set of fictional coverage assumptions."""
                source = out / f'{name}.xlsx'
                prepare_xlsx(preview, source, {
                    'Inputs': inputs | changes, 'Asset_Allocation': COMMON['Asset_Allocation'],
                    'Tax_Tables': {'B219': 1} | (tax or {}), 'Risk_Settings': {'B31': 0, 'B32': 0},
                    'Risk_Trials': {'B3': trial},
                })
                return recalculate(source, saved, out / f'{name}-profile', str(SOFFICE), 360)

            with Workbook(calculate('cutoff', {})) as book:
                self.assertEqual(book['Inputs']['B147'].value, 'OK')
                self.assertEqual(book['Market_Paths']['AL4'].value, 'OK')
                self.assertIn('unavailable', book['Market_Paths']['AL3'].value)
                # Base: 2028 guideline is 15,960. At 400%, PTC is 12,000
                # minus 0.1022 * 63,840. Federal tax 5,412.80 is below PTC,
                # so Oregon's federal subtraction is zero. Repricing on the
                # 4% path gives the best shortfall at 4 * 15,960 * 1.04.
                for prefix, draw, credit, state_tax, total_tax, unpaid, poverty, gross, closes in (
                    ('', 63_840., 5_475.552, 4_721.5625, 10_134.3625, 0., 15_960., 10_000., 4_660.),
                    ('Trial_', 66_393.60, 6_193.77408, 4_945.0025, 10_574.3145, 1_997.310116,
                     16_598.40, 10_816., 2_106.40),
                ):
                    for sheet, expected in (
                        ('Projection', {'W6': 0, 'W7': draw, 'AT7': state_tax, 'AV7': total_tax, 'BE7': closes}),
                        ('Healthcare', {'O6': 0, 'R6': 0, 'U6': 0, 'M7': gross, 'P7': gross,
                                        'O7': poverty, 'U7': 1, 'R7': credit}),
                        ('Cash_Flow', {'AC7': credit, 'N7': total_tax, 'Q7': unpaid}),
                    ):
                        for cell, expected_value in expected.items():
                            with self.subTest(ledger=prefix + sheet, cell=cell):
                                self.assertAlmostEqual(book[prefix + sheet][cell].value, expected_value, places=6)

            with Workbook(calculate('first-year', {
                'D10': 63, 'D37': 49_152.874, 'D53': 63, 'D148': 1, 'D149': None,
            }, trial=2204)) as book:
                self.assertEqual(book['Inputs']['B147'].value, 'OK')
                self.assertEqual(book['Inputs']['B70'].value, 2)
                self.assertEqual(book['Trial_Inputs']['B70'].value, 0)
                self.assertAlmostEqual(book['Projection']['W6'].value, 63_840, places=6)
                self.assertAlmostEqual(book['Projection']['AT6'].value, 4_749.875, places=6)
                self.assertAlmostEqual(book['Healthcare']['O6'].value, 15_960, places=6)
                self.assertAlmostEqual(book['Cash_Flow']['AC6'].value, 5_475.552, places=6)
                self.assertAlmostEqual(book['Cash_Flow']['Q6'].value, 0, places=6)
                self.assertIn(book['Trial_Projection']['W6'].value, ('', None))

            for name, changes, tax, expected in (
                ('missing', {'D149': None}, None, 'eligibility'),
                ('working', {'D148': 1}, None, 'retirement'),
                ('medicare', {'D104': 64}, None, 'Medicare'),
                ('joint', {'D137': 'Joint'}, None, 'Single'),
                ('no-quote', {'D119': 0}, None, 'premium'),
                ('policy', {}, {'C226': .101}, 'contribution'),
            ):
                with self.subTest(invalid=name), Workbook(calculate(name, changes, tax=tax)) as book:
                    self.assertIn(expected.lower(), book['Inputs']['B147'].value.lower())
                    self.assertEqual(book['Inputs']['B70'].value, 0)
                    self.assertEqual(book['Trial_Inputs']['B70'].value, 0)
                    for prefix in ('', 'Trial_'):
                        self.assertIn(book[prefix + 'Projection']['W7'].value, ('', None))
                        self.assertIn(book[prefix + 'Cash_Flow']['AC7'].value, ('', None))
