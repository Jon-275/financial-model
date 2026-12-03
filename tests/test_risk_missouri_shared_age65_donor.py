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
from missouri_age65_followup_workbook import (
    build_missouri_shared_2029_age65_donor, build_missouri_shared_aged_horizon_donor,
)
from missouri_age65_worksheet import build_missouri_shared_age65_donor
from missouri_ordered_two_years import CALC_2029, CASE_2029
from missouri_two_year_worksheet import CASE_2028
from risk_engine.missouri_annual import MissouriAnnualSettlement
import test_risk_missouri_2029_age65 as dated
import test_risk_missouri_age65_worksheet as prepared_load
import test_risk_missouri_aged_horizon as aged
from test_risk_ordered_state_catalog_preflight import SOFFICE, build, calculate
from xlsx_read import Workbook as SavedWorkbook, scan_errors


FOLLOWUP = 'Missouri 2029 Evidence'


def copy_physical_editor(source: Path, donor: Workbook) -> None:
    """Supply the original literal cells referenced by the macro-free donor."""
    editor = donor.create_sheet(input_order.SHEET)
    with closing(load_workbook(source, read_only=True)) as approved:
        for row in approved[input_order.SHEET].iter_rows():
            editor.append([cell.value if cell.data_type != 'f' else None for cell in row])


class MissouriSharedAge65DonorTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Build the protected shared fixture once for both desktop-backed tests."""
        if SOFFICE:
            directory = TemporaryDirectory()
            cls.addClassCleanup(directory.cleanup)
            cls.shared_source = build(Path(directory.name) / 'source', '--test-ordered-five-state-receipt-preflight')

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
            base = self.shared_source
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
                with closing(load_workbook(donor)) as book:
                    copy_physical_editor(source, book)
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


    def assert_dated_cash(self, book: SavedWorkbook, annual: MissouriAnnualSettlement) -> None:
        """Compare the annual draw and settlement with the next model opening."""
        opening, closing = annual.opening, annual.next_opening
        year = opening.year
        sheet = book[f'Missouri {year}']
        self.assertIs(book[f'Missouri {year} Evidence']['B3'].value, True)
        self.assertEqual((sheet['B4'].value, sheet['B22'].value, sheet['B31'].value),
                         (year, 'Ready', closing.year))
        for column, prior, next_owner, cents in zip(
            'BC'[:len(opening.owners)], opening.owners, closing.owners, annual.funding.owner_draw_cents, strict=True,
        ):
            self.assertEqual(sheet[f'{column}10'].value, prior.age)
            self.assertEqual(sheet[f'{column}32'].value, next_owner.age)
            self.assertEqual(Decimal(str(sheet[f'{column}12'].value)), prior.balance)
            self.assertEqual(Decimal(str(sheet[f'{column}33'].value)), next_owner.balance)
            self.assertEqual(Decimal(str(sheet[f'{column}14'].value)).scaleb(2), cents)
        quote = annual.funding.quote
        for address, expected in (
            ('B17', opening.cash), ('B18', opening.tax_payable), ('B19', opening.bills_payable),
            ('B24', quote.eligible_federal_income_tax), ('B25', quote.missouri.tax.total_tax),
            ('B26', quote.cash_tax_due), ('B28', annual.current_tax_paid),
            ('B34', closing.cash), ('B35', closing.tax_payable), ('B36', closing.bills_payable),
        ):
            self.assertAlmostEqual(sheet[address].value, float(expected), delta=1e-8, msg=f'{year} {address}')

    @skipUnless(SOFFICE, 'Calc is needed for the aged Missouri donors')
    def test_aged_donors_recalculate_through_2031_and_withhold_damaged_inputs(self) -> None:
        """Reconcile two real staged profiles and their independently calculated 2032 openings."""
        horizon = aged.MissouriAgedHorizonTests
        horizon.setUpClass()
        sample = horizon.ex
        cases = (
            ('Single', aged.SINGLE_INPUTS, (sample.single_2027, sample.single_2028, horizon.single_2029),
             horizon.single_years, Decimal(0), Decimal(0)),
            ('Joint', {**aged.JOINT_INPUTS, 'E37': 46_599.76},
             (sample.joint_2027, sample.joint_2028, horizon.cases.joint_2029),
             horizon.joint_years, Decimal(60_000), Decimal(55_000)),
        )
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for filing, values, facts, later, access_2028, access_2029 in cases:
                with self.subTest(filing=filing):
                    source, donor = root / f'{filing}-source.xlsx', root / f'{filing}-donor.xlsx'
                    sample.seeds().write(source, values, source=self.shared_source)
                    result = build_missouri_shared_aged_horizon_donor(
                        source, donor, horizon.cases.policy, *facts, later,
                        access_2028=access_2028, access_2029=access_2029,
                    )
                    with closing(load_workbook(donor)) as book:
                        copy_physical_editor(source, book)
                        book.save(donor)
                    with SavedWorkbook(calculate(donor, root, filing, {})) as book:
                        scan_errors(book)
                        self.assertIs(book[BINDING]['B3'].value, True)
                        self.assertEqual(book['Missouri 2031']['B31'].value, 2032)
                        self.assert_dated_cash(book, result.review_2029.annual_2029)
                        for item in result.later_years:
                            self.assert_dated_cash(book, item.annual)
            self.assert_aged_refusals(root / 'Joint-donor.xlsx', root)

    def assert_aged_refusals(self, donor: Path, root: Path) -> None:
        """Keep an earlier verified year ready and withhold the invalid period and dependents."""
        inputs = (
            ('prior-balance', 'MO 2029 Calculation', 'C39', '=0', 2030),
            ('prior-link', 'Missouri 2030', 'B17', "='MO Calculation'!B34/100000000000", 2030),
            ('dated-receipt', 'Missouri 2031 Evidence', 'B5', None, 2031),
        )
        for name, title, address, value, rejected in inputs:
            with self.subTest(edits=name):
                edited = root / f'{name}.xlsx'
                with closing(load_workbook(donor)) as book:
                    book[title][address] = value
                    book.save(edited)
                with SavedWorkbook(calculate(edited, root, name, {})) as book:
                    scan_errors(book)
                    self.assertEqual(book[f'Missouri {rejected - 1}']['B22'].value, 'Ready')
                    self.assertIs(book[f'Missouri {rejected} Evidence']['B3'].value, False)
                    for year in range(rejected, 2032):
                        sheet = book[f'Missouri {year}']
                        reason = (f'Restore the reviewed {year} dates, basis or input links' if year == rejected
                                  else f'Complete the {year - 1} review first')
                        self.assertEqual(sheet['B22'].value, reason)
                        for cell in ('B24', 'B25', 'B26', 'B33', 'C33', 'B34', 'B35', 'B36'):
                            self.assertIsNone(sheet[cell].value)
