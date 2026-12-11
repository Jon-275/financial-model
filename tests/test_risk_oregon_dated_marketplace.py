"""Reconcile the opt-in Oregon Marketplace funding worksheet in Calc."""

import json
from pathlib import Path
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from zipfile import ZipFile

from lxml import etree

from fixtures import COMMON
from model_plan import _arguments
from oregon_dated_settlement import FORECAST
from risk_engine.funding import FundingInputs
from risk_engine.oregon_funding import OregonCandidatePricer
from risk_engine.oregon_signed_funding import solve_oregon_signed_funding
from risk_engine.tax import TaxInputs, TaxTables
from state_policy import FLORIDA_POLICY
from test_risk_oregon_dated_settlement import ROOT, SOFFICE
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook, sheet_parts
from workbook_protection import X
from fresh_risk_fixture import fresh_risk_workbook


OPTION = '--test-oregon-dated-marketplace'


class OregonDatedMarketplaceTests(TestCase):
    """Keep the household and coverage eligibility bound to each worksheet year."""

    def test_mode_is_explicit(self) -> None:
        """Keep the older authoring modes independent."""
        paths = ('template.xlsx', 'plan.json')
        self.assertTrue(_arguments((OPTION, *paths)).test_oregon_dated_marketplace)
        self.assertFalse(_arguments(('--test-oregon-dated-settlement', *paths)).test_oregon_dated_marketplace)

    def test_joint_controls_are_authored_by_adult_and_year(self) -> None:
        """Preserve separate entries for each policy year and covered adult."""
        with TemporaryDirectory(prefix='oregon-marketplace-plan-') as scratch:
            plan = Path(scratch) / 'plan.json'
            run([executable, str(ROOT / 'tools' / 'model_plan.py'), OPTION,
                 str(ROOT / 'workbook' / 'build-template.xlsx'), str(plan)], check=True, capture_output=True)
            cells = json.loads(plan.read_text())['cells']
        for row, adult, year in ((148, 'Primary', 2027), (149, 'Primary', 2028),
                                     (150, 'Spouse', 2027), (151, 'Spouse', 2028)):
            self.assertIn(adult, cells['Inputs'][f'A{row}'])
            self.assertIn(str(year), cells['Inputs'][f'A{row}'])
            self.assertIn(f'Inputs!B{row}', cells['Trial_Inputs'][f'B{row}'])
        for sheet in ('Inputs', 'Funding_Calc', 'Trial_Funding_Calc', 'Oregon_Dated_Schedule'):
            self.assertLessEqual(max(len(formula) for formula in cells[sheet].values()
                                     if isinstance(formula, str) and formula.startswith('=')), 8192, sheet)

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
                for row in (148, 149, 150, 151):
                    for column in 'DEF':
                        cell = sheet.find(f'.//{X}c[@r="{column}{row}"]')
                        protection = styles[int(cell.get('s'))].find(X + 'protection')
                        self.assertEqual(protection.get('locked') if protection is not None else None, '0')
                validations = sheet.find(X + 'dataValidations')
                self.assertTrue(any(rule.get('sqref') == 'D148:F148 D149:F149 D150:F150 D151:F151'
                                    and rule.get('type') == 'whole'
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

            joint = {'D137': 'Joint', 'D150': 0, 'D151': 0, 'D31': 0, 'D118': 18_000, 'D120': 9_000}
            medicare = joint | {'D9': 64, 'D26': 100_000, 'D37': 66_491.87, 'D105': 65, 'D109': 2_000,
                                'D123': 30_000, 'D139': 'MFJ', 'D141': 2026}
            with Workbook(calculate('joint-one-enrollee', medicare)) as book:
                self.assertEqual(book['Inputs']['B147'].value, 'OK')
                self.assertEqual(book['Market_Paths']['AL4'].value, 'OK')
                self.assertEqual(book['Healthcare']['E7'].value, 'Medicare')
                self.assertAlmostEqual(book['Projection']['W7'].value, 86_560, places=6)
                self.assertAlmostEqual(book['Healthcare']['R7'].value, 3_153.568, places=6)
                self.assertAlmostEqual(book['Projection']['AT7'].value, 5_534.4947, places=6)
                self.check_joint(book, 100_000, 66_491.87, (64, 66), ((0, 0), (1, 0)), (0, 12_000))

            switched = joint | {'D9': 61, 'D10': 63, 'D26': 200_000, 'D37': 57_000, 'D103': 1, 'D107': 7_000,
                                'D150': 1, 'D151': 1}
            with Workbook(calculate('joint-members-change', switched)) as book:
                self.assertEqual(book['Inputs']['B147'].value, 'OK')
                self.assertEqual(book['Market_Paths']['AL4'].value, 'OK')
                self.check_joint(book, 200_000, 57_000, (64, 63), ((0, 1), (1, 1)), (9_000, 18_000))

            for name, changes, tax, expected in (
                ('missing', {'D149': None}, None, 'eligibility'),
                ('working', {'D148': 1}, None, 'retirement'),
                ('medicare', {'D104': 64}, None, 'Medicare'),
                ('joint-missing', {'D137': 'Joint'}, None, 'eligibility'),
                ('single-spouse', {'D151': 1}, None, 'Single'),
                ('joint-medicare', medicare | {'D151': 1}, None, 'Medicare'),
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

    def check_joint(
        self, book: Workbook, opening: float, spending: float, ages_2028: tuple[int, int],
        members: tuple[tuple[int, int], tuple[int, int]], benchmarks: tuple[float, float],
    ) -> None:
        """Reconcile both paths against the independent signed funding calculation."""
        with Workbook(fresh_risk_workbook()) as released:
            cells = {cell.coordinate: cell.value for row in released['Tax_Tables'].iter_rows()
                     for cell in row if type(cell.value) in (int, float)}
        tables = TaxTables.from_cells(cells, state_policy=FLORIDA_POLICY)
        includes_medicare = ages_2028[1] >= 65
        for prefix, rate in (('', 0.), ('Trial_', .04)):
            available = opening
            brokerage = 0.
            unpaid = 0.
            for step, (eligible, benchmark) in enumerate(zip(members, benchmarks, strict=True), 1):
                year, row = 2026 + step, 5 + step
                primary_age, spouse_age = (age + step - 2 for age in ages_2028)
                index = (1 + rate) ** step
                enrollment = (eligible[0] * 10_000 + eligible[1] * 7_000) * index
                benchmark *= index
                fpl = 21_640 * (1 + rate) ** (step - 1) if any(eligible) else 0.
                working = includes_medicare and step == 1
                gross = 0. if working else (12_000 if includes_medicare else 17_000) * index
                required = (0. if working else spending * index) + gross + unpaid
                pricer = OregonCandidatePricer(
                    year=year, filing_status='MFJ', federal_tax=tables.for_year(
                        year, rate, index, 'MFJ', primary_age, spouse_age),
                    income=TaxInputs(0), primary_age=primary_age, spouse_age=spouse_age,
                    aca_actual=enrollment, aca_benchmark=benchmark, aca_fpl=fpl,
                    income_forecast=FORECAST if step == 2 else None,
                )
                cash = FundingInputs(
                    cash_income=0, required_spending=required, hsa_paid=0, opening_tax_payable=0,
                    taxable_available=brokerage, traditional_available=0 if working else available, roth_available=0,
                    mandatory=0, headroom=0, opening_traditional=available, basis_ratio=1,
                    requested_conversion=0, order=1, conversion_allowed=False,
                    aca_actual=enrollment, aca_benchmark=benchmark, aca_fpl=fpl,
                )
                quote = solve_oregon_signed_funding(
                    pricer, cash, aca_eligible=any(eligible), opening_brokerage_basis=brokerage,
                )
                available -= quote.traditional_draw
                brokerage += max(0, quote.margin) - quote.taxable_draw
                unpaid = max(0, -quote.margin)
                for sheet, values in (
                    ('Healthcare', dict(M=enrollment, N=benchmark, O=fpl, P=gross, R=quote.tax.premium_credit,
                                       U=eligible[0], V=eligible[1])),
                    ('Projection', dict(F='MFJ', V=quote.taxable_draw, W=quote.traditional_draw,
                                        AT=quote.tax.oregon.income_tax, AV=quote.tax.tax_due,
                                        BC=brokerage, BD=brokerage, BE=available)),
                    ('Cash_Flow', dict(AC=quote.tax.premium_credit, Q=unpaid)),
                ):
                    for column, expected in values.items():
                        with self.subTest(ledger=prefix + sheet, cell=f'{column}{row}'):
                            actual = book[prefix + sheet][f'{column}{row}'].value
                            if isinstance(expected, str):
                                self.assertEqual(actual, expected)
                            else:
                                self.assertAlmostEqual(actual, expected, places=6)
