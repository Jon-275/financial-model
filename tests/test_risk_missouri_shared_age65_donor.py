"""Exercise the ordered sources used to produce the private age-65 donor."""

from contextlib import closing
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from openpyxl import Workbook, load_workbook

import input_order
from missouri_age65_binding import BINDING, read_shared_age65_layout, _binding_cells
from missouri_age65_followup_workbook import build_missouri_shared_2029_age65_donor
from missouri_age65_worksheet import build_missouri_shared_age65_donor
from missouri_ordered_two_years import CALC_2029, CASE_2029
from missouri_two_year_worksheet import CASE_2028
import test_risk_missouri_2029_age65 as dated
import test_risk_missouri_age65_worksheet as prepared_load
from test_risk_ordered_state_catalog_preflight import SOFFICE, build, calculate
from xlsx_read import Workbook as SavedWorkbook, scan_errors


FOLLOWUP = 'Missouri 2029 Evidence'


class MissouriSharedAge65DonorTests(TestCase):
    def test_ordered_source_requires_the_macro_free_preflight_markers(self) -> None:
        """Refuse a source used by the earlier standalone or native state modes."""
        with TemporaryDirectory() as directory:
            source = Path(directory) / 'incorrect.xlsx'
            workbook = Workbook()
            workbook.active.title = 'Inputs'
            workbook['Inputs'][input_order.MARKER] = input_order.NATIVE_VERSION
            workbook.save(source)
            with self.assertRaisesRegex(ValueError, 'five-state receipt preflight'):
                read_shared_age65_layout(source)

    def test_binding_requires_literal_typed_source_and_isolates_2028_budget(self) -> None:
        """The captured plan entries and the dated spending exception use separate guards."""
        canonical = input_order.ENTRIES['E37']
        physical = f"'Plan Inputs'!${canonical[0]}${canonical[1:]}"
        binding = _binding_cells('a' * 64, 2, 'Joint', {'B4': 2, 'B8': 2026, 'E9': 'MO', 'E25': None},
                                 budget=canonical, expenses=Decimal('100.01'), other_bills=Decimal('500.01'))
        self.assertEqual((binding['B8'], binding['B9']), (2027, 2028))
        self.assertIn('_xlfn.ISFORMULA', binding['C13'])
        self.assertIn('ISNUMBER', binding['C14'])
        self.assertIn('=2026', binding['C14'])
        self.assertIn('B14=2026', binding['C14'])
        self.assertIn('EXACT', binding['C15'])
        self.assertIn('ISBLANK', binding['C16'])
        self.assertNotIn(physical, str(binding['B3']))
        self.assertIn(f'NOT(_xlfn.ISFORMULA({physical}))', binding['D3'])
        self.assertIn('+B7', binding['D4'])
        with self.assertRaisesRegex(ValueError, 'must not begin'):
            _binding_cells('a' * 64, 2, 'Joint', {'A120': '=unreviewed'},
                           budget=canonical, expenses=Decimal(0), other_bills=Decimal(0))


    @skipUnless(SOFFICE, 'Calc is needed for the bound Missouri donors')
    def test_shared_donors_recalculate_and_withhold_changed_2029_evidence(self) -> None:
        """Check the actual shared editor, compiled receipts and linked cash results."""
        cases = dated.MissouriAge65FollowupTests
        cases.setUpClass()
        sample = cases.examples
        with TemporaryDirectory() as directory:
            root = Path(directory)
            base = build(root / 'source', '--test-ordered-five-state-receipt-preflight')
            single, joint = root / 'single-source.xlsx', root / 'joint-source.xlsx'
            sample.seeds().write(single, dated.fixtures.SINGLE, source=base)
            sample.seeds().write(joint, {**dated.fixtures.JOINT, 'E26': 70_000}, source=base)
            single_donor, joint_donor = root / 'single.xlsx', root / 'joint.xlsx'
            prepared = build_missouri_shared_age65_donor(single, single_donor, sample.forecast,
                sample.single_2027, sample.single_2028, access_2028=Decimal(0))
            arguments = (sample.joint_2027, sample.joint_2028, cases.joint_2029)
            caps = {'access_2028': Decimal(60_000), 'access_2029': Decimal(50_000)}
            forecast = replace(cases.policy, federal_index=Decimal('1.026'))
            with self.assertRaisesRegex(ValueError, 'floors in whole cents'):
                build_missouri_shared_2029_age65_donor(joint, joint_donor,
                    replace(forecast, federal_index=Decimal('1.025')), *arguments, **caps)
            self.assertFalse(joint_donor.exists())
            reference = build_missouri_shared_2029_age65_donor(joint, joint_donor, forecast, *arguments, **caps)
            for source, donor in ((single, single_donor), (joint, joint_donor)):
                with closing(load_workbook(source, read_only=True)) as approved, closing(load_workbook(donor)) as book:
                    # Supply the actual physical cells addressed by the raw donor's binding.
                    editor = book.create_sheet(input_order.SHEET)
                    for row in approved[input_order.SHEET].iter_rows():
                        editor.append([cell.value if cell.data_type != 'f' else None for cell in row])
                    book.save(donor)
                    if donor == joint_donor:
                        book[FOLLOWUP]['D1'] = "=ROUND('MO Calculation'!B49*1.025,0)"
                        opening = book[CASE_2029]['B17'].value
                        book[CASE_2029]['B17'] = '=1'
                        book.save(root / 'broken.xlsx')
                        book[CASE_2029]['B17'] = opening
                        book[FOLLOWUP]['B5'] = None
                        book.save(root / 'stale.xlsx')
            single_save = calculate(single_donor, root, 'single-calc', {})
            prepared_load.MissouriAge65WorksheetTests().assert_settlement(single_save, prepared.review)
            with SavedWorkbook(calculate(joint_donor, root, 'joint-calc', {})) as book:
                self.assertFalse(scan_errors(book))
                self.assertIs(book[BINDING]['B3'].value, True)
                self.assertIs(book[FOLLOWUP]['B3'].value, True)
                self.assertEqual((book[CALC_2029]['B71'].value, book[CALC_2029]['C71'].value), (174_420, 215_460))
                self.assertEqual(book[CASE_2029]['B22'].value, 'Ready')
                annual = reference.annual_2029
                self.assertEqual(Decimal(str(book[CASE_2029]['C14'].value)).scaleb(2), annual.funding.owner_draw_cents[1])
                self.assertAlmostEqual(book[CASE_2029]['B36'].value, float(annual.next_opening.bills_payable), delta=1e-8)
            for variant in ('broken', 'stale'):
                with SavedWorkbook(calculate(root / f'{variant}.xlsx', root, variant, {})) as book:
                    self.assertFalse(scan_errors(book))
                    self.assertEqual(book[FOLLOWUP]['D1'].value, 5_332_563)
                    self.assertEqual(book[CASE_2028]['B22'].value, 'Ready')
                    self.assertIs(book[FOLLOWUP]['B3'].value, False)
                    self.assertIsNone(book[CASE_2029]['B36'].value)
