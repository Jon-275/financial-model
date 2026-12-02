"""Reconcile dated Missouri owner cash with independently computed two-year cases."""

from dataclasses import replace
from decimal import Decimal
from unittest import TestCase

import test_risk_missouri_2027_funding as funding_cases
from risk_engine.missouri_annual import MissouriAnnualOpening, MissouriOpeningOwner
from risk_engine.missouri_funding import MissouriOwnerDraw, _quote_missouri_forecast_owner_draws
from risk_engine.missouri_tax_forecast import Missouri2028PolicyForecast
from risk_engine.missouri_two_years import MissouriDatedOrdinaryInputs, MissouriDatedOwnerFacts, settle_missouri_two_years


class MissouriTwoYearForecastTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Use the published 2027 federal cells as both years' starting basis."""
        cls.example = funding_cases.Missouri2027FundingTests
        cls.example.setUpClass()
        cls.forecast = Missouri2028PolicyForecast(state_chart=cls.example.brackets, federal_index=Decimal('1.025'))

    def facts(self, year: int, wages: tuple[int | float, ...], access: tuple[str, ...],
              *, payroll: int | float = 0, bills: int = 0, first: int = 1) -> MissouriDatedOrdinaryInputs:
        """Supply round-dollar and cent cases with ages advancing each year."""
        owners = tuple(MissouriDatedOwnerFacts(
            owner_number=n, income=replace(self.example.owner(wage).income, age=year - 1965),
            accessible_balance=Decimal(amount),
        ) for n, (wage, amount) in enumerate(zip(wages, access, strict=True), 1))
        return MissouriDatedOrdinaryInputs(
            year=year, income=self.example.income(round(sum(wages), 2), payroll),
            owners=owners, first_owner=first, bills_due_cents=bills,
        )

    def test_joint_carries_first_year_arrears_and_uses_each_remaining_owner_balance(self) -> None:
        """Check both owner portions, dated cash and repayment with independent arithmetic."""
        opening = MissouriAnnualOpening(
            year=2027, filing='MFJ',
            owners=(MissouriOpeningOwner(1, 61, Decimal(1000)), MissouriOpeningOwner(2, 61, Decimal(2000))),
        )
        before = self.facts(2027, (10_000, 5_000), ('100', '50'), payroll=500, bills=2_000_000)
        after = self.facts(2028, (22_000, 12_000), ('900', '1950'), payroll=700, bills=3_000_000)
        first, second = settle_missouri_two_years(self.forecast, self.example.tables, opening, before, after)

        self.assertEqual(first.funding.quote.missouri.tax_year, 2027)
        self.assertEqual(first.funding.owner_draw_cents, (10_000, 5_000))
        self.assertEqual(first.current_tax_paid, 500)
        self.assertEqual(first.current_bills_paid, 14_650)
        self.assertEqual(first.next_opening.bills_payable, 5_350)
        self.assertIs(second.opening, first.next_opening)
        self.assertEqual(tuple(owner.balance for owner in second.opening.owners), (900, 1_950))
        self.assertEqual(second.prior_bills_paid, 5_350)
        self.assertEqual(second.current_bills_paid, 30_000)
        # At 1.025, the Joint standard deduction is $34,030. With no state tax at
        # the selected owner shares, cash margin is 0.90 times the draw minus $2,047.
        self.assertEqual(second.funding.owner_draw_cents, (90_000, 137_445))
        tax = second.funding.quote.missouri
        self.assertEqual((tax.tax_year, tax.forecast.state_chart.year, tax.forecast.federal_source_year), (2028, 2027, 2027))
        self.assertEqual(tax.tax.standard_deduction, 34_030)
        self.assertEqual(tax.tax.owner_tax, (0, 0))
        self.assertAlmostEqual(second.current_tax_paid, Decimal('924.445'), delta=Decimal('0.000000001'))
        self.assertAlmostEqual(second.next_opening.cash, Decimal('.005'), delta=Decimal('0.000000001'))
        self.assertEqual(second.next_opening.bills_payable, 0)
        self.assertEqual(second.next_opening.year, 2029)
        self.assertEqual(tuple((owner.owner_number, owner.age, owner.balance) for owner in second.next_opening.owners),
                         ((1, 63, Decimal(0)), (2, 63, Decimal('575.55'))))
        with self.assertRaisesRegex(ValueError, 'same Missouri owners'):
            swapped = replace(after, owners=after.owners[::-1])
            settle_missouri_two_years(self.forecast, self.example.tables, opening, before, swapped)

    def test_single_2028_preserves_deduction_cliff_with_inflated_federal_deduction(self) -> None:
        """Preserve a later-year best cent and its fractional unpaid bill through the closing."""
        opening = MissouriAnnualOpening(
            year=2027, filing='Single', owners=(MissouriOpeningOwner(1, 61, Decimal(10_000)),),
        )
        before = self.facts(2027, (0,), ('0',))
        after = self.facts(2028, (49_999.98,), ('.06',), bills=4_498_397)
        first, second = settle_missouri_two_years(
            self.forecast, self.example.tables, opening, before, after, capture_intervals=True,
        )
        self.assertEqual(first.next_opening.owners[0].balance, 10_000)
        self.assertEqual(second.funding.owner_draw_cents, (2,))
        self.assertFalse(second.funding.funded)
        self.assertEqual(second.funding.quote.missouri.tax.standard_deduction, 17_015)
        self.assertAlmostEqual(second.funding.quote.federal.federal_ordinary, 3695.8)
        self.assertAlmostEqual(second.funding.quote.missouri.tax.total_tax, 1320.23035)
        self.assertEqual(second.next_opening.owners[0].balance, Decimal('9999.98'))
        self.assertAlmostEqual(second.next_opening.bills_payable, Decimal('.00035'), delta=Decimal('0.000000001'))
        spans = second.funding.intervals
        self.assertEqual((spans[0].last_cent, spans[1].first_cent), (2, 3))
        self.assertLess(spans[1].first_margin, spans[0].last_margin - 17)

    def test_positive_cash_carry_avoids_an_unnecessary_next_year_draw(self) -> None:
        """Carry the real $0.001 cash surplus and fund the second year exactly."""
        opening = MissouriAnnualOpening(
            year=2027, filing='Single', owners=(MissouriOpeningOwner(1, 61, Decimal(100)),),
        )
        forecast = replace(self.forecast, federal_index=Decimal(1))
        before = self.facts(2027, (16_602,), ('.01',), payroll=.099, bills=1_660_170)
        after = self.facts(2028, (16_602,), ('.01',), payroll=.101, bills=1_660_170)
        first, second = settle_missouri_two_years(forecast, self.example.tables, opening, before, after)
        self.assertEqual(first.funding.owner_draw_cents, (0,))
        self.assertEqual(first.next_opening.cash, Decimal('.001'))
        self.assertIs(second.opening, first.next_opening)
        self.assertIs(second.funding.quote.missouri.forecast.state_chart, forecast.state_chart)
        self.assertEqual(second.current_tax_paid, Decimal('.301'))
        self.assertEqual(second.funding.owner_draw_cents, (0,))
        self.assertEqual(second.funding.cash_margin, 0)
        self.assertEqual(second.next_opening.cash, 0)
        self.assertEqual(second.next_opening.owners[0].balance, 100)

    def test_unpaid_tax_carry_changes_the_required_next_year_draw(self) -> None:
        """Keep unpaid tax distinct from unpaid bills and settle it from owner cash."""
        opening = MissouriAnnualOpening(
            year=2027, filing='Single', owners=(MissouriOpeningOwner(1, 61, Decimal(100)),),
            tax_payable=Decimal('.001'),
        )
        before = self.facts(2027, (0,), ('0',))
        after = self.facts(2028, (1,), ('.01',), bills=100)
        first, second = settle_missouri_two_years(self.forecast, self.example.tables, opening, before, after)
        self.assertEqual(first.prior_tax_paid, 0)
        self.assertEqual(first.next_opening.tax_payable, Decimal('.001'))
        self.assertEqual(second.funding.owner_draw_cents, (1,))
        self.assertEqual(second.prior_tax_paid, Decimal('.001'))
        self.assertEqual(second.current_bills_paid, 1)
        self.assertEqual(second.next_opening.tax_payable, 0)
        self.assertEqual(second.next_opening.cash, Decimal('.009'))
        self.assertEqual(second.next_opening.owners[0].balance, Decimal('99.99'))

    def test_2028_interval_selection_matches_every_cent_at_both_index_bounds(self) -> None:
        """Enumerate adjacent deductible-income and rounded owner-share scenarios."""
        cases = (
            ('Single', (49_999.98,), (8,), 1),
            ('MFJ', (33_879.98, 22_120), (8, 9), 1),
            ('MFJ', (33_879.98, 22_120), (8, 9), 2),
        )
        for index in (Decimal(1), Decimal('1.10')):
            policy = replace(self.forecast, federal_index=index)
            for filing, wages, limits, first_owner in cases:
                owners = tuple(MissouriOpeningOwner(n, 61, Decimal(100)) for n in range(1, len(wages) + 1))
                opening = MissouriAnnualOpening(year=2027, filing=filing, owners=owners)
                before = self.facts(2027, (0,) * len(wages), ('0',) * len(wages))
                after = self.facts(2028, wages, tuple(str(Decimal(cap).scaleb(-2)) for cap in limits), first=first_owner)
                unspent = Decimal(str(after.income.ordinary_income))
                candidates = []
                for total in range(sum(limits) + 1):
                    first = min(total, limits[first_owner - 1])
                    by_owner = (first,) if len(wages) == 1 else (
                        (first, total - first) if first_owner == 1 else (total - first, first)
                    )
                    quote = _quote_missouri_forecast_owner_draws(policy, filing, self.example.tables, after.income, tuple(
                        MissouriOwnerDraw(owner_number=owner.owner_number, income=owner.income, opening_balance=100,
                                          accessible_balance=float(owner.accessible_balance), withdrawal=draw / 100)
                        for owner, draw in zip(after.owners, by_owner, strict=True)
                    ))
                    candidates.append((by_owner, unspent + Decimal(total).scaleb(-2) - quote.cash_tax_due))
                zero = candidates[0][1]
                for offset in (0, 3, 12):
                    bills = int(zero.scaleb(2)) + offset
                    due = Decimal(bills).scaleb(-2)
                    expected = next((pair for pair in candidates if pair[1] >= due), None)
                    if expected is None:
                        expected = max(candidates, key=lambda pair: pair[1])
                    with self.subTest(index=index, filing=filing, first_owner=first_owner, bills=bills):
                        _, later = settle_missouri_two_years(
                            policy, self.example.tables, opening, before, replace(after, bills_due_cents=bills),
                        )
                        self.assertEqual(later.funding.owner_draw_cents, expected[0])
                        self.assertEqual(later.funding.cash_margin, expected[1] - due)

    def test_dated_plan_refuses_mismatched_schedule_or_changed_owner_opening(self) -> None:
        """Reject an unsupported date, age, funds, or future state assumption."""
        opening = MissouriAnnualOpening(
            year=2027, filing='Single', owners=(MissouriOpeningOwner(1, 61, Decimal(100)),),
        )
        first = self.facts(2027, (0,), ('40',), bills=4_000)
        second = self.facts(2028, (0,), ('60',), bills=6_000)
        for invalid in (Decimal('.99'), Decimal('1.1001'), Decimal('NaN'), 1.025):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, 'federal index'):
                Missouri2028PolicyForecast(state_chart=self.example.brackets, federal_index=invalid)
        with self.assertRaisesRegex(ValueError, 'state chart basis'):
            Missouri2028PolicyForecast(state_chart=None, federal_index=Decimal(1))
        for wrong, message in (
            (replace(second, year=2027), 'dated'),
            (replace(second, owners=(replace(second.owners[0], accessible_balance=Decimal('60.01')),)),
             'accessible and opening balance'),
            (replace(second, owners=(replace(second.owners[0], income=replace(second.owners[0].income, age=64)),)),
             'opening account'),
            (replace(second, income=replace(second.income, social_security=10)), 'ordinary income'),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                settle_missouri_two_years(self.forecast, self.example.tables, opening, first, wrong)
        with self.assertRaisesRegex(ValueError, 'explicit Missouri 2028'):
            settle_missouri_two_years(self.example.brackets, self.example.tables, opening, first, second)
        with self.assertRaisesRegex(ValueError, '60 to 64'):
            later_opening = replace(opening, owners=(replace(opening.owners[0], age=63),))
            older_first = replace(first, owners=(replace(first.owners[0], income=replace(first.owners[0].income, age=64)),))
            older_second = replace(second, owners=(replace(second.owners[0], income=replace(second.owners[0].income, age=65)),))
            settle_missouri_two_years(self.forecast, self.example.tables, later_opening, older_first, older_second)
