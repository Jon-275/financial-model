"""Verify the Missouri owner's annual cash ledger and dated opening handoff."""

from dataclasses import replace
from decimal import Decimal
from unittest import TestCase

import test_risk_missouri_2027_funding as funding_cases
from risk_engine.missouri_annual import (
    MissouriAnnualOpening, MissouriAnnualSettlement, MissouriOpeningOwner, pay_missouri_cash,
    settle_missouri_2027_annual,
)
from risk_engine.missouri_cash_oracle import settle_missouri_2027_cash


class MissouriAnnualTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Load the same published federal workbook inputs as the independent quote."""
        cls.funding = funding_cases.Missouri2027FundingTests
        cls.funding.setUpClass()

    def assert_closed(self, year: MissouriAnnualSettlement) -> None:
        """Reconcile cash, both obligations and each account with separate ledger equations."""
        opening, later = year.opening, year.next_opening
        dollars = Decimal(100)
        owner_draws = tuple(Decimal(cents) / dollars for cents in year.funding.owner_draw_cents)
        self.assertEqual(later.year, opening.year + 1)
        self.assertEqual(later.filing, opening.filing)
        self.assertEqual(
            opening.cash + Decimal(year.ordinary_income_cents) / dollars + sum(owner_draws),
            year.prior_tax_paid + year.current_tax_paid + year.prior_bills_paid + year.current_bills_paid + later.cash,
        )
        self.assertEqual(opening.tax_payable + year.funding.quote.cash_tax_due,
                         year.prior_tax_paid + year.current_tax_paid + later.tax_payable)
        self.assertEqual(opening.bills_payable + Decimal(year.bills_due_cents) / dollars,
                         year.prior_bills_paid + year.current_bills_paid + later.bills_payable)
        self.assertEqual(later.cash - later.tax_payable - later.bills_payable, year.funding.cash_margin)
        for source, draw, next_owner in zip(opening.owners, owner_draws, later.owners, strict=True):
            self.assertEqual((next_owner.owner_number, next_owner.age), (source.owner_number, source.age + 1))
            self.assertEqual(source.balance, draw + next_owner.balance)

    def test_exact_cash_payment_preserves_partial_prior_bills_after_owner_advance(self) -> None:
        """Keep prior bills ahead of current bills and carry exact fractions."""
        opening = MissouriAnnualOpening(
            year=2027, filing='Single', owners=(MissouriOpeningOwner(1, 61, Decimal('10000')),),
            cash=Decimal('.50'), tax_payable=Decimal('1.123'), bills_payable=Decimal('3.831'),
        )
        prepayment = MissouriAnnualOpening(
            year=2028, filing='Single', owners=(MissouriOpeningOwner(1, 62, Decimal('9990.25')),),
            cash=Decimal('5.678'),
        )
        paid, close = pay_missouri_cash(opening, prepayment, Decimal('2.25'), Decimal('4.12'))
        self.assertEqual(paid, (Decimal('1.123'), Decimal('2.25'), Decimal('2.305'), Decimal(0)))
        self.assertEqual((close.cash, close.tax_payable, close.bills_payable),
                         (Decimal(0), Decimal(0), Decimal('5.646')))
        self.assertEqual((close.year, close.filing, close.owners),
                         (prepayment.year, prepayment.filing, prepayment.owners))

    def test_single_exact_payment_consumes_precise_prior_carry(self) -> None:
        """Two taxable dollars plus payroll cost exactly thirty cents."""
        opening = MissouriAnnualOpening(
            year=2027, filing='Single', owners=(MissouriOpeningOwner(1, 61, Decimal('10000')),),
            cash=Decimal('.004'), tax_payable=Decimal('.001'), bills_payable=Decimal('.003'),
        )
        year = settle_missouri_2027_annual(
            self.funding.brackets, self.funding.tables, opening,
            self.funding.income(16_602, .10), (self.funding.owner(16_602, accessible=0),),
            first_owner=1, bills_due_cents=1_660_170,
        )
        self.assertEqual(year.funding.owner_draw_cents, (0,))
        self.assertTrue(year.funding.funded)
        self.assertEqual(year.prior_tax_paid, Decimal('.001'))
        self.assertEqual(year.current_tax_paid, Decimal('.30'))
        self.assertEqual(year.prior_bills_paid, Decimal('.003'))
        self.assertEqual(year.current_bills_paid, Decimal('16601.70'))
        self.assertEqual(year.next_opening.cash, 0)
        self.assert_closed(year)

    def test_single_carry_switches_the_first_funded_draw_without_rounding(self) -> None:
        """A genuine $0.001 of prior tax can make the current zero draw insufficient."""
        opening = MissouriAnnualOpening(
            year=2027, filing='Single', owners=(MissouriOpeningOwner(1, 61, Decimal('10000')),),
            tax_payable=Decimal('.001'),
        )
        income = self.funding.income(16_602, .10)
        owners = (self.funding.owner(16_602, accessible=.02),)
        annual = settle_missouri_2027_annual(
            self.funding.brackets, self.funding.tables, opening, income, owners,
            first_owner=1, bills_due_cents=1_660_170,
        )
        exhaustive = settle_missouri_2027_cash(
            self.funding.brackets, 'Single', self.funding.tables, income, owners, first_owner=1,
            cash_before_draw_cents=1_660_200, bills_due_cents=1_660_170, cash_adjustment=Decimal('-.001'),
        )
        self.assertEqual(annual.funding.owner_draw_cents, (1,))
        self.assertEqual(annual.funding.cash_margin, exhaustive.cash_margin)
        self.assertEqual(annual.next_opening.owners[0].balance, Decimal('9999.99'))
        self.assert_closed(annual)

    def test_prior_tax_precedes_current_tax_and_bills(self) -> None:
        """Keep a funding shortfall in the correct dated liability categories."""
        opening = MissouriAnnualOpening(
            year=2027, filing='Single', owners=(MissouriOpeningOwner(1, 61, Decimal('10000')),),
            cash=Decimal('.001'), tax_payable=Decimal('17000'), bills_payable=Decimal('25.005'),
        )
        year = settle_missouri_2027_annual(
            self.funding.brackets, self.funding.tables, opening,
            self.funding.income(16_602, .10), (self.funding.owner(16_602, accessible=0),),
            first_owner=1, bills_due_cents=4_000,
        )
        self.assertFalse(year.funding.funded)
        self.assertEqual(year.prior_tax_paid, Decimal('16602.001'))
        self.assertEqual((year.current_tax_paid, year.prior_bills_paid, year.current_bills_paid), (0, 0, 0))
        self.assertEqual(year.next_opening.tax_payable, Decimal('398.299'))
        self.assertEqual(year.next_opening.bills_payable, Decimal('65.005'))
        self.assert_closed(year)

    def test_joint_fractional_bill_shortfall_survives_the_handoff(self) -> None:
        """Preserve a sub-cent shortage after taxes and previous bills are covered."""
        opening = MissouriAnnualOpening(
            year=2027, filing='MFJ',
            owners=(MissouriOpeningOwner(1, 61, Decimal('10000')), MissouriOpeningOwner(2, 61, Decimal('12000'))),
            tax_payable=Decimal('.001'), bills_payable=Decimal('.004'), cash=Decimal('.004'),
        )
        owners = (self.funding.owner(16_602, accessible=0),
                  self.funding.owner(16_600, opening=12_000, accessible=0, owner_number=2))
        year = settle_missouri_2027_annual(
            self.funding.brackets, self.funding.tables, opening, self.funding.income(33_202, .10), owners,
            first_owner=2, bills_due_cents=3_320_170,
        )
        self.assertEqual(year.funding.cash_margin, Decimal('-.001'))
        self.assertFalse(year.funding.funded)
        self.assertEqual(year.prior_bills_paid, Decimal('.004'))
        self.assertEqual(year.next_opening.tax_payable, 0)
        self.assertEqual(year.next_opening.bills_payable, Decimal('.001'))
        self.assert_closed(year)

    def test_joint_owner_draws_close_and_roll_forward_exact_balances(self) -> None:
        """Preserve both private accounts after a $140,784.89 combined draw."""
        opening = MissouriAnnualOpening(
            year=2027, filing='MFJ',
            owners=(MissouriOpeningOwner(1, 61, Decimal('125000')), MissouriOpeningOwner(2, 61, Decimal('135000'))),
        )
        owners = (
            self.funding.owner(30_000, opening=125_000, accessible=70_000),
            self.funding.owner(20_000, opening=135_000, accessible=80_000, owner_number=2),
        )
        year = settle_missouri_2027_annual(
            self.funding.brackets, self.funding.tables, opening, self.funding.income(50_000), owners,
            first_owner=1, bills_due_cents=16_000_000,
        )
        self.assertEqual(year.funding.owner_draw_cents, (7_000_000, 7_078_489))
        self.assertEqual(tuple(owner.balance for owner in year.next_opening.owners),
                         (Decimal('55000'), Decimal('64215.11')))
        self.assertGreater(year.next_opening.cash, 0)
        self.assertLess(year.next_opening.cash, Decimal('.01'))
        self.assert_closed(year)
        with self.assertRaisesRegex(ValueError, 'dated tax policy'):
            settle_missouri_2027_annual(
                self.funding.brackets, self.funding.tables, year.next_opening, self.funding.income(50_000), owners,
                first_owner=1, bills_due_cents=16_000_000,
            )

    def test_annual_refuses_changed_owner_opening_facts(self) -> None:
        """Require the actual opening-year owner, age and account without silent rounding."""
        opening = MissouriAnnualOpening(
            year=2027, filing='Single', owners=(MissouriOpeningOwner(1, 61, Decimal('10000.009')),),
        )
        owner = self.funding.owner(20_000, opening=10_000.009, accessible=0)
        for wrong in (replace(owner, opening_balance=10_000),
                      replace(owner, income=replace(owner.income, age=63)),
                      replace(owner, owner_number=2)):
            with self.subTest(wrong=wrong), self.assertRaisesRegex(ValueError, 'opening account'):
                settle_missouri_2027_annual(
                    self.funding.brackets, self.funding.tables, opening, self.funding.income(20_000), (wrong,),
                    first_owner=1, bills_due_cents=500,
                )
        year = settle_missouri_2027_annual(
            self.funding.brackets, self.funding.tables, opening, self.funding.income(20_000), (owner,),
            first_owner=1, bills_due_cents=500,
        )
        self.assertEqual(year.next_opening.owners[0].balance, Decimal('10000.009'))
        self.assert_closed(year)

    def test_annual_refuses_undated_or_invalid_carry(self) -> None:
        """Keep unsupported carry facts separate from the dated settlement."""
        owners = (MissouriOpeningOwner(1, 61, Decimal('10000')),)
        for invalid in (float('nan'), Decimal('NaN'), Decimal('-1')):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, 'opening cash'):
                MissouriAnnualOpening(year=2027, filing='Single', owners=owners, cash=invalid)
        with self.assertRaisesRegex(ValueError, 'cash carry'):
            settle_missouri_2027_annual(
                self.funding.brackets, self.funding.tables,
                MissouriAnnualOpening(year=2027, filing='Single', owners=owners, cash=Decimal('1000000.01')),
                self.funding.income(20_000), (self.funding.owner(20_000, accessible=0),),
                first_owner=1, bills_due_cents=500,
            )
