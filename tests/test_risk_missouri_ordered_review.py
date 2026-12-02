"""Recalculate the Missouri review from the same physical ordered fields."""

from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from zipfile import ZipFile

from lxml import etree as E

import input_order
from missouri_ordered_review import EVIDENCE, build_missouri_ordered_review
from missouri_worksheet import CALC, CASE
import test_risk_missouri_ordered_inputs as ordered_cases
from xlsx_read import Workbook, scan_errors
from xlsx_values import X, sheet_parts, write_values


SOFFICE = shutil.which('soffice')


class MissouriOrderedReviewTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Use the ordered fixture builder for exact source coordinates and tax facts."""
        cls.fixtures = ordered_cases.MissouriOrderedInputTests
        cls.fixtures.setUpClass()

    def test_refuses_a_non_missouri_source_and_unpriced_senior_workbook(self) -> None:
        """Never output a review workbook when the calculation contract is unsupported."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            destination = root / 'refused.xlsx'
            with self.assertRaisesRegex(ValueError, 'literal MO'):
                build_missouri_ordered_review(
                    ordered_cases.SOURCE, destination, self.fixtures.policy, self.fixtures.single,
                )
            source = root / 'senior-source.xlsm'
            self.fixtures().write(source, {
                **ordered_cases._SINGLE, 'D8': 64, 'D10': 66, 'D12': 30_000, 'D53': 66,
            })
            facts = replace(self.fixtures.single, year_end_ages=(65,), accessible_traditional=Decimal(0),
                            confirmed_senior_owners=(1,))
            with self.assertRaisesRegex(ValueError, 'ages 60 to 64'):
                build_missouri_ordered_review(source, destination, self.fixtures.policy, facts)
            self.assertFalse(destination.exists())

    @skipUnless(SOFFICE, 'LibreOffice Calc is required for ordered workbook reconciliation')
    def test_live_state_gate_and_both_owner_handoffs_in_calc(self) -> None:
        """Price both profiles, retain the source, and withhold edited or mismatched cases."""
        cases = {
            'single': ({**ordered_cases._SINGLE, 'A75': 'Gutter repair', 'B75': 2027, 'C75': 25},
                       self.fixtures.single),
            'joint': (ordered_cases._JOINT, self.fixtures.joint),
            'spouse': ({**ordered_cases._JOINT, 'E10': 62, 'E37': 1_000},
                       replace(self.fixtures.joint, accessible_traditional=Decimal(2_000))),
            'fractional-payroll': ({**ordered_cases._SINGLE, 'D10': 63, 'D12': 16_602.01},
                                   replace(self.fixtures.single, accessible_traditional=Decimal(0))),
        }
        changes = {
            'non-missouri': ({input_order.SHEET: input_order.fixture_entries({'E136': 'FL'})}, 'Choose MO'),
            'other-scenario': ({input_order.SHEET: input_order.fixture_entries({'B4': 1})}, 'prepared scenario'),
            'changed-wage-share': ({input_order.SHEET: input_order.fixture_entries({'E126': .5})}, 'Inputs changed'),
            'text-in-wages': ({input_order.SHEET: input_order.fixture_entries({'E12': 'Under review'})}, 'Inputs changed'),
            'changed-owner': ({input_order.SHEET: input_order.fixture_entries({'E97': 1})}, 'Inputs changed'),
            'changed-cashness': ({input_order.SHEET: input_order.fixture_entries({'E44': 50})}, 'Inputs changed'),
            'changed-shared-fact': ({input_order.SHEET: input_order.fixture_entries({'B131': .01})}, 'Inputs changed'),
            'changed-policy': ({CALC: {'F54': 100_000_000_000}}, 'Inputs changed'),
            'changed-draw': ({CASE: {'C14': .01}}, 'Inputs changed'),
        }
        with TemporaryDirectory() as directory:
            root = Path(directory)
            results = {}
            for label, (edits, facts) in cases.items():
                source, target = root / f'{label}-source.xlsm', root / f'{label}.xlsx'
                self.fixtures().write(source, edits)
                digest = sha256(source.read_bytes()).hexdigest()
                results[label] = build_missouri_ordered_review(source, target, self.fixtures.policy, facts)
                self.assertEqual(sha256(source.read_bytes()).hexdigest(), digest)
                with ZipFile(target) as archive:
                    self.assertFalse(any(name.endswith('vbaProject.bin') for name in archive.namelist()))
                    editor = E.fromstring(archive.read(sheet_parts(archive)[input_order.SHEET]))
                    choices = editor.find(f'{X}dataValidations/{X}dataValidation')
                    self.assertIn(input_order.ENTRIES['E136'], choices.get('sqref'))
                    self.assertEqual(choices.findtext(X + 'formula1'), '"MO,CA,FL,TX"')
            for label, (edits, _) in changes.items():
                write_values(root / 'joint.xlsx', root / f'{label}.xlsx', edits)
            write_values(root / 'non-missouri.xlsx', root / 'restored.xlsx',
                         {input_order.SHEET: input_order.fixture_entries({'E136': 'MO'})})
            calculated = root / 'calc'
            calculated.mkdir()
            subprocess.run(
                [SOFFICE, f'-env:UserInstallation={(root / "profile").as_uri()}', '--headless',
                 '--convert-to', 'xlsx', '--outdir', str(calculated),
                 *(str(root / f'{name}.xlsx') for name in (*cases, *changes, 'restored'))],
                check=True, capture_output=True, text=True, timeout=45,
            )
            for label in (*cases, 'restored'):
                expected = results['joint' if label == 'restored' else label]
                with self.subTest(label=label), Workbook(calculated / f'{label}.xlsx') as workbook:
                    scan_errors(workbook)
                    review, proof = workbook[CASE], workbook[EVIDENCE]
                    annual = expected.settlement
                    self.assertEqual(review['B22'].value, 'Ready')
                    self.assertEqual(workbook[input_order.SHEET]['A3'].value, 'Review ready on Missouri 2027')
                    self.assertEqual(review['B31'].value, 2028)
                    self.assertEqual(review['B20'].value, annual.bills_due_cents / 100)
                    self.assertAlmostEqual(review['B16'].value, float(expected.federal_payroll), delta=1e-9)
                    self.assertAlmostEqual(review['B25'].value, annual.funding.quote.missouri.tax.total_tax, delta=1e-8)
                    self.assertEqual(proof['B2'].value, expected.source_sha256)
                    self.assertTrue(proof['B5'].value)
                    for col, draw, owner in zip('BC'[:len(annual.opening.owners)], annual.funding.owner_draw_cents,
                                                annual.next_opening.owners, strict=True):
                        self.assertEqual(review[f'{col}14'].value, draw / 100)
                        self.assertEqual(review[f'{col}33'].value, owner.balance)
            for label, (_, message) in changes.items():
                with self.subTest(label=label), Workbook(calculated / f'{label}.xlsx') as workbook:
                    scan_errors(workbook)
                    review = workbook[CASE]
                    self.assertIn(message, review['B22'].value)
                    self.assertEqual(workbook[input_order.SHEET]['A3'].value, review['B22'].value)
                    self.assertFalse(workbook[EVIDENCE]['B5'].value)
                    for address in ('B23', 'B24', 'B25', 'B31', 'B33', 'C33', 'B34', 'B35', 'B36'):
                        self.assertIsNone(review[address].value)
