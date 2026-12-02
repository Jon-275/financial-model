"""Verify IRA-only cash and owner medical limits for continuing Missouri Single plans."""

from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from unittest import TestCase

from missouri_retirement_medical import MissouriRetirementMedical, require_zero_irmaa
from risk_engine.missouri_funding import _quote_missouri_forecast_owner_draws
from risk_engine.missouri_single_cash import _settle_missouri_single_cash
from risk_engine.missouri_tax_forecast import MissouriLaterSinglePolicy
import test_risk_missouri_2027_funding as funding_cases


class MissouriLaterSinglePolicyTests(TestCase):
    def test_ira_only_cash_includes_the_missouri_pension_reduction(self) -> None:
        """Check pension phaseout, the legal minimum and the continuing age deduction."""
        fixture = funding_cases.Missouri2027FundingTests()
        fixture.setUpClass()
        policy = MissouriLaterSinglePolicy(state_chart=fixture.brackets, year=2038, birth_year=1963,
                                          federal_source_year=2027, federal_index=Decimal('1.14'))
        owner = fixture.owner(0, owner_number=1, accessible=0)
        owner = replace(owner, opening_balance=50_000, accessible_balance=35_000, income=replace(owner.income, age=75))
        income = replace(fixture.income(0), confirmed_senior_owners=(1,))
        for draw, subtraction in ((5_000, 5_000), (6_000, 6_000), (25_000, 6_000),
                                  (25_000.01, 5_999.99), (31_000, 0)):
            with self.subTest(draw=draw):
                quote = _quote_missouri_forecast_owner_draws(
                    policy, 'Single', fixture.tables, income, (replace(owner, withdrawal=draw),),
                )
                self.assertAlmostEqual(quote.missouri.tax.private_pension_subtraction, subtraction, places=8)
                self.assertEqual(quote.enhanced_senior_deduction, 0)
                self.assertEqual(quote.missouri.tax.standard_deduction, 21_318)
        result = _settle_missouri_single_cash(
            policy, fixture.tables, income, owner, cash_before_draw_cents=0, bills_due_cents=100_000,
            minimum_draw_cents=340_123,
        )
        self.assertEqual(result.owner_draw_cents, (340_123,))
        with self.assertRaisesRegex(ValueError, 'same retired owner'):
            _quote_missouri_forecast_owner_draws(
                policy, 'Single', fixture.tables, income, (replace(owner, income=replace(owner.income, age=74)),),
            )

    def test_single_irmaa_keeps_its_own_lookback_threshold(self) -> None:
        """Exercise the inclusive Single limit with a one-cent overage."""
        cost = MissouriRetirementMedical(owner_number=1, year=2032, coverage_months=12, evidence_id='Fictional',
                                       premium=Decimal(1400), irmaa=Decimal(0), other_healthcare=Decimal(100))
        require_zero_irmaa(Decimal('109000'), Fraction(1), Fraction(0), (cost,), filing='Single')
        with self.assertRaisesRegex(ValueError, 'zero IRMAA'):
            require_zero_irmaa(Decimal('109000.01'), Fraction(1), Fraction(0), (cost,), filing='Single')
