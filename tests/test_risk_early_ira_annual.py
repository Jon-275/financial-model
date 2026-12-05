"""Exercise a taxable IRA bridge through the shared annual cash ledger."""

from dataclasses import replace
from datetime import date
from unittest import TestCase

from legacy_risk_fixture import legacy_risk_fixture
from risk_engine.annual import AnnualModel
from risk_engine.early_ira_access import TraditionalIraPlan
from risk_engine.scenario import load_scenario


class EarlyIraAnnualTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Retire a fictional Texas owner at age 45 with $1 million in a taxable IRA."""
        loaded = load_scenario(legacy_risk_fixture(use_override=False))
        row = loaded.years[0]
        retired = replace(row, projection={**row.projection, 'C': 45, 'E': 'Retired',
                                           'I': 0, 'J': 0, 'K': 0, 'L': 0, 'N': 0, 'AW': 50000,
                                           'AX': 0, 'BT': 0, 'BU': 0})
        cls.scenario = replace(
            loaded, years=(retired,),
            inputs={**loaded.inputs, 8: 44, 10: 45, 47: 0, 68: 0},
            opening_projection={**loaded.opening_projection, 'BC': 0, 'BD': 0, 'BE': 1_000_000, 'BG': 0},
            opening_roth={**loaded.opening_roth, **dict.fromkeys(('AI', 'AJ', 'AK', 'AL', 'AC', 'AD'), 0)},
        )
        cls.terms = TraditionalIraPlan(
            age_59_half_date=date(2041, 7, 1), distribution_dates=(date(row.year, 1, 1),), elect_early_cash=True,
        )

    def test_election_funds_the_spending_and_records_additional_tax(self) -> None:
        """Distinguish exhausted accessible assets from an elected paid withdrawal."""
        no_access = AnnualModel(self.scenario).run(((0, 0, 0, 0),), audit=True).years[0]
        self.assertGreaterEqual(no_access.nominal_shortfall, 50000)
        model = AnnualModel(self.scenario, confirmed_traditional_ira=self.terms)
        funded = model.run(((0, 0, 0, 0),), audit=True).years[0]
        self.assertAlmostEqual(funded.nominal_shortfall, 0, places=2)
        draw = funded.audit['Projection']['W']
        self.assertGreater(draw, 50000)
        self.assertAlmostEqual(funded.audit['Early IRA']['Federal additional tax'], draw * .10)
        self.assertEqual(funded.audit['Early IRA']['State additional tax'], 0.0)
        self.assertEqual(funded.audit['Cash_Flow']['I'], 1_000_000)
        self.assertAlmostEqual(funded.audit['Projection']['BE'], 1_000_000 - draw)

    def test_missing_dates_and_combined_plan_balances_are_rejected(self) -> None:
        """Require a complete date schedule and a traditional balance free of workplace contributions."""
        with self.assertRaisesRegex(ValueError, 'date'):
            AnnualModel(self.scenario, confirmed_traditional_ira=replace(self.terms, distribution_dates=()))
        active = self.scenario.years[0]
        added_workplace = replace(active, projection={**active.projection, 'J': 10})
        with self.assertRaisesRegex(ValueError, 'workplace'):
            AnnualModel(replace(self.scenario, years=(added_workplace,)), confirmed_traditional_ira=self.terms)
