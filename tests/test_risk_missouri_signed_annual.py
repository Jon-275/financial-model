"""Reconcile privately confirmed Missouri sales in the shared annual model."""

from dataclasses import replace
from decimal import Decimal as D
from unittest import TestCase

from filing_profile import PROFILE_ROW
from risk_engine.missouri_editable_tax import MISSOURI_OWNER_PREVIEW
from risk_engine.missouri_signed_annual import MissouriSignedAnnualModel
from risk_engine.missouri_signed_quote import SignedGainCase
from risk_engine.native_annual import price_path
from risk_engine.owned_brokerage import BrokerageAmounts
from risk_engine.scenario import Scenario
import test_risk_missouri_signed_quote as quote_fixtures
from test_risk_owned_brokerage_annual import scenario


ZERO = ((0., 0., 0., 0.),)


def plan(facts: SignedGainCase, spending: float) -> Scenario:
    """Use the same one-year opening balances in the shared and confirmed inputs."""
    source = scenario()
    first = source.years[0]
    single = facts.filing == 'Single'
    pool = facts.ownership.pool
    age = facts.owners[0].age
    spouse = 0 if single else facts.owners[1].age
    ordinary = float(sum(owner.ordinary_income for owner in facts.owners))
    return replace(
        source, state_policy=MISSOURI_OWNER_PREVIEW, brokerage_ownership=facts.ownership,
        opening_projection=source.opening_projection | {'BC': float(pool.value), 'BD': float(pool.basis)},
        inputs=source.inputs | {8: age - 1, 9: max(0, spouse - 1), 10: age - 1, 25: float(pool.value),
                               51: float(pool.basis), 52: ordinary, 53: age, 86: 1,
                               PROFILE_ROW: 'Single' if single else 'Joint'},
        years=(replace(first, projection=first.projection | {'C': age, 'D': spouse, 'F': facts.filing,
                                                             'O': ordinary, 'AW': spending}),),
    )


class MissouriSignedAnnualTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Keep the accepted holding and restriction facts fixed across the settlement checks."""
        cls.fixture = quote_fixtures.MissouriSignedQuoteTests()
        cls.fixture.setUpClass()

    def test_joint_base_and_repriced_trial_keep_owner_cash_separate(self) -> None:
        """Both routes settle the same sale, and only retained securities receive returns."""
        positions = (('6004.005', '4503.00375'), ('6000.005', '4800.004'))
        for first_owner, proceeds, basis in (
            (1, ('6004.005', '583.975'), ('4503.00375', '467.18')),
            (2, ('587.975', '6000.005'), ('440.98125', '4800.004')),
        ):
            with self.subTest(first_owner=first_owner):
                facts = self.fixture.case(('45000', '15000'), positions, first=first_owner)
                model = MissouriSignedAnnualModel(plan(facts, 63_000), facts=facts)
                base = model.run(ZERO, audit=True)
                trial = price_path(model, (0.,))
                self.assertEqual(trial.run(ZERO, audit=True), base)
                result = base.years[0]
                stressed = trial.run(((-.1, 0., 0., 0.),), audit=True).years[0]
                self.assertEqual(tuple(sale.proceeds for sale in result.brokerage.sales), tuple(map(D, proceeds)))
                self.assertEqual(tuple(sale.basis_removed for sale in result.brokerage.sales), tuple(map(D, basis)))
                self.assertEqual(stressed.brokerage.sales, result.brokerage.sales)
                self.assertEqual(result.brokerage_cash_by_owner, (D(0), D('.0054')))
                self.assertEqual(stressed.brokerage_cash_by_owner, result.brokerage_cash_by_owner)
                self.assertEqual(result.audit['Projection']['CF'], 0)
                self.assertEqual(result.audit['Projection']['AV'], 3587.9746)
                self.assertEqual(stressed.nominal_shortfall, 0)
                self.assertAlmostEqual(stressed.nominal_balance, 4874.4324, places=7)
                if first_owner == 1:
                    self.assertEqual(stressed.brokerage.closing[1], BrokerageAmounts(D('4874.427'), D('4332.824')))

    def test_single_deduction_boundary_and_exact_loss_liquidation(self) -> None:
        """A valid shortfall keeps its loss carry and does not create closing brokerage cash."""
        for income, value, basis, bills, proceeds, cash, carry, shortfall in (
            ('50500', '10000', '14000', 46650, '1250', '8.925', '0', 0),
            ('45000', '10000.005', '14000.007', 51300, '10000.005', '0', '1000.002', 66.35),
        ):
            with self.subTest(value=value):
                facts = self.fixture.case((income,), ((value, basis),))
                model = MissouriSignedAnnualModel(plan(facts, bills), facts=facts)
                result = price_path(model, (0.,)).run(ZERO, audit=True).years[0]
                self.assertEqual(result.brokerage.sales[0].proceeds, D(proceeds))
                self.assertEqual(result.brokerage_cash_by_owner, (D(cash),))
                self.assertEqual(result.audit['Projection']['BW'], float(D(carry)))
                self.assertEqual(result.nominal_shortfall, shortfall)

    def test_refuses_unconfirmed_openings_and_repriced_ordinary_income(self) -> None:
        """Use confirmed dated facts after the actual market repricing step."""
        facts = self.fixture.case(('45000',), (('10000', '7500'),))
        source = plan(facts, 46_000)
        for invalid in (
            replace(source, opening_projection=source.opening_projection | {'BD': 7499.99}),
            replace(source, years=source.years * 2),
        ):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, 'Missouri.*(opening|year)'):
                MissouriSignedAnnualModel(invalid, facts=facts)
        model = MissouriSignedAnnualModel(source, facts=facts)
        with self.assertRaisesRegex(ValueError, 'confirmed.*ordinary'):
            price_path(model, (.02,)).run(ZERO)
