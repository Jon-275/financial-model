"""Verify the private Missouri owned-IRA floor and its cash search boundaries."""

from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import input_order
from author_model import author
from missouri_age65_binding import SHARED_LAYOUT
from missouri_ordered_intervals import _ordered_interval_pricing, interval_search_cells
from risk_engine.missouri_annual import MissouriAnnualOpening, MissouriOpeningOwner, _settle_missouri_annual
from risk_engine.missouri_cash_intervals import select_cash_cent
from risk_engine.missouri_required_distribution import read_missouri_required_distribution
import test_risk_missouri_2027_funding as fixtures
from xlsx_read import Workbook


D = Decimal


class MissouriRequiredDistributionTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Read the established workbook table rather than duplicate the fixture schedule."""
        template = Path(__file__).resolve().parents[1] / 'workbook' / 'build-template.xlsx'
        with Workbook(template) as book:
            sheet = book['Tax_Tables']
            cls.table = {f'{column}{row}': sheet[f'{column}{row}'].value
                         for columns, rows in (('AB', range(99, 132)), ('GH', range(99, 114)))
                         for column in columns for row in rows}

    def opening(self, year: int, balance: str, *, owner: int = 2, primary_age: int = 62,
                spouse_age: int = 63) -> MissouriAnnualOpening:
        """Build the preceding year-end ledger for a Joint fiscal year."""
        ages = (primary_age + year - 2027, spouse_age + year - 2027)
        return MissouriAnnualOpening(year=year, filing='MFJ', owners=tuple(
            MissouriOpeningOwner(number, age, D(balance) if number == owner else D(0))
            for number, age in enumerate(ages, 1)))

    def source(self, file: Path, *, owner: int = 2, primary_age: int = 62, spouse_age: int = 63,
               edits: dict[str, object] | None = None, table: dict[str, object] | None = None) -> str:
        """Author a minimal ordered fictional source with the same literal owner and age fields."""
        inputs = {address: input_order.relay(address) for address in input_order.ENTRIES}
        inputs[input_order.MARKER] = SHARED_LAYOUT
        editor = {address: 0 for address in input_order.ENTRIES}
        editor.update({'B4': 2, 'B130': 2026, 'E8': primary_age, 'E9': spouse_age, 'E67': 75, 'E97': owner,
                       'E136': 'MO', 'E137': 'Joint'})
        editor.update(edits or {})
        plan = {'Inputs': inputs, 'Plan Inputs': input_order.fixture_entries(editor),
                'Tax_Tables': self.table | (table or {})}
        author({'order': list(plan), 'cells': plan}, file)
        return sha256(file.read_bytes()).hexdigest()

    def test_actual_owner_age_previous_close_and_tenth_divisor(self) -> None:
        """The spouse reaches 75 first. The nominal prior balance prices the next year too."""
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / 'case.xlsx'
            digest = self.source(path)
            policy = read_missouri_required_distribution(
                path, source_sha256=digest, opening=self.opening(2027, '100000'), scenario_number=2,
                traditional_owner=2, regular_owned_ira=True,
            )
            before = policy.requirement(self.opening(2037, '24600'), accessible_balance=D(24600))
            first = policy.requirement(self.opening(2038, '24600'), accessible_balance=D(24600))
            second = policy.requirement(self.opening(2039, '25960'), accessible_balance=D(25960))
            self.assertEqual((before.minimum_draw_cents, before.divisor, first.first_year), (0, None, 2038))
            self.assertEqual((first.owner_number, first.age, first.divisor, first.minimum_draw_cents),
                             (2, 75, D('24.6'), 100000))
            self.assertEqual((second.age, second.divisor, second.minimum_draw_cents), (76, D('23.7'), 109536))
            first = policy.requirement(self.opening(2038, '100000'), accessible_balance=D('4065.05'))
            self.assertEqual(first.minimum_draw_cents, 406505)
            with self.assertRaisesRegex(ValueError, 'accessible'):
                policy.requirement(self.opening(2038, '100000'), accessible_balance=D('4065.04'))
            with self.assertRaisesRegex(ValueError, 'Only the selected owner'):
                policy.requirement(self.opening(2038, '100000', owner=1), accessible_balance=D('4065.05'))
            self.assertEqual(policy.requirement(self.opening(2038, '0'), accessible_balance=D(0)).minimum_draw_cents, 0)

    def test_source_guards_refuse_changed_owner_age_and_divisor(self) -> None:
        """Fail on altered bytes, household facts and even a separately hashed altered denominator."""
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / 'case.xlsx'
            options = dict(opening=self.opening(2027, '100000'), scenario_number=2,
                           traditional_owner=2, regular_owned_ira=True)
            digest = self.source(path)
            with self.assertRaisesRegex(ValueError, 'exact reviewed'):
                read_missouri_required_distribution(path, source_sha256='0' * 64, **options)
            macro_path = path.with_suffix('.xlsm')
            macro_path.write_bytes(path.read_bytes())
            with self.assertRaisesRegex(ValueError, 'macro-free'):
                read_missouri_required_distribution(macro_path, source_sha256=digest, **options)
            for inputs, table, error in (({'E97': 1}, None, 'owner'), ({'E67': 74}, None, 'age 75'),
                                         ({'E9': '=63'}, None, 'literal'), (None, {'B101': 24.5}, 'Table III'),
                                         (None, {'B101': '=24.6'}, 'Table III')):
                with self.subTest(error=error):
                    changed = path.with_name('changed.xlsx')
                    digest = self.source(changed, edits=inputs, table=table)
                    with self.assertRaisesRegex(ValueError, error):
                        read_missouri_required_distribution(changed, source_sha256=digest, **options)
                    changed.unlink()

    def test_table_two_must_be_excluded_for_large_spouse_age_gap(self) -> None:
        """Distinguish the statutory ten-year boundary from unverified beneficiary facts."""
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / 'case.xlsx'
            digest = self.source(path, primary_age=51)
            options = dict(source_sha256=digest, opening=self.opening(2027, '100000', primary_age=51),
                           scenario_number=2, traditional_owner=2, regular_owned_ira=True)
            for sole in (None, True):
                with self.assertRaisesRegex(ValueError, 'Table III'):
                    read_missouri_required_distribution(path, spouse_sole_beneficiary=sole, **options)
            self.assertEqual(read_missouri_required_distribution(path, spouse_sole_beneficiary=False,
                                                                  **options).owner_number, 2)

    def test_floor_excludes_an_earlier_better_margin(self) -> None:
        """A cash cliff before the required draw cannot win the first-funded or best-margin search."""
        margins = {0: D(4), 1: D(-3), 2: D(-2), 3: D(-4), 4: D(-2)}
        self.assertEqual(select_cash_cent(((0, 1), (1, 3), (3, 5)), margins.__getitem__, minimum_cents=1), (2, D(-2)))

    def test_floor_flows_through_the_joint_tax_quote_and_payment_ledger(self) -> None:
        """The fixed owner draw is priced once and retained when cash already covers all bills."""
        factory = fixtures.Missouri2027FundingTests
        factory.setUpClass()
        opening = MissouriAnnualOpening(
            year=2027, filing='MFJ', owners=(MissouriOpeningOwner(1, 61, D(0)), MissouriOpeningOwner(2, 61, D(100))),
            cash=D(20), tax_payable=D(2), bills_payable=D(3),
        )
        owners = (factory.owner(0, opening=0, accessible=0), factory.owner(0, opening=100, accessible=100, owner_number=2))
        operands = (factory.brackets, factory.tables, opening, factory.income(0), owners)
        paid = _settle_missouri_annual(*operands, first_owner=2, bills_due_cents=500, minimum_draw_cents=1000)
        self.assertEqual(paid.funding.owner_draw_cents, (0, 1000))
        self.assertEqual(paid.funding.quote.owner_income[1].qualified_private_pension, 10)
        self.assertEqual((paid.prior_tax_paid, paid.current_tax_paid, paid.prior_bills_paid, paid.current_bills_paid),
                         (D(2), D(0), D(3), D(5)))
        self.assertEqual((paid.next_opening.cash, paid.next_opening.owners[1].balance), (D(20), D(90)))
        intervals = _ordered_interval_pricing(factory.brackets, factory.tables, paid, 10000).spans
        self.assertEqual(intervals[0][0], 1000)
        regular, _ = interval_search_cells('Case', 'Tax', intervals)
        split, _ = interval_search_cells('Case', 'Tax', intervals, split_obligations=True)
        self.assertIn('B6<1000', regular['B3'])
        self.assertIn('B6<U', split['B3'])
        optional = _settle_missouri_annual(*operands, first_owner=2, bills_due_cents=3501, minimum_draw_cents=1000)
        self.assertEqual(optional.funding.owner_draw_cents, (0, 2001))
        with self.assertRaisesRegex(ValueError, 'accessible'):
            _settle_missouri_annual(*operands, first_owner=2, bills_due_cents=500, minimum_draw_cents=10001)
