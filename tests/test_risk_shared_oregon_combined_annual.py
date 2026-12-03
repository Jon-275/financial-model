"""Reconcile combined-credit funding through the common annual cash ledger."""

from dataclasses import replace
from unittest import TestCase

from risk_engine.native_annual import price_path
from risk_engine.oregon_ira_credit_funding import OregonIraFundingFacts
from risk_engine.oregon_marketplace import OregonMarketplaceCoverage
from risk_engine.oregon_projection import OregonProjectionModel, OregonProjectionYear
from risk_engine.scenario import Scenario
import test_risk_oregon_projection as existing


class SharedOregonCombinedAnnualTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Use the same reference workbook and calendar as the shared model."""
        existing.OregonProjectionTests.setUpClass()
        cls.source = existing.OregonProjectionTests()

    def fixture(self, joint: bool) -> tuple[Scenario, tuple[OregonProjectionYear, ...]]:
        """Use known dated budgets and actual Marketplace member changes."""
        scenario, old_facts = self.source.fixture(joint=joint)
        age, spouse = (60, 61) if joint else (62, 0)
        owner = 2 if joint else 1
        cash, ira = (250.0375, 20_000.) if joint else (100.0125, 15_000.)
        inputs = {**scenario.inputs, 8: age, 9: spouse, 10: age+1, 12: 0, 14: .01,
                  25: cash, 26: ira, 27: 0, 31: 0, 44: 0, 46: 0, 51: cash, 52: 31_000 if joint else 16_000,
                  53: age+2, 86: 1, 97: owner, 102: 1, 103: int(joint), 104: 65, 105: 65,
                  106: 10_000 if joint else 12_000, 107: 2_000 if joint else 0,
                  118: 13_000 if joint else 0, 119: 11_400 if joint else 12_000,
                  127: 0, 131: 0, 132: .02}
        annual = ((31_310, 43_045, 12_240, 10_200, 11_628, 21_640),
                  (31_623.1, 43_597.85, 12_484.8, 12_484.8, 13_525.2, 21_856.4)) if joint else (
                  (16_160, 31_532, 12_240, 12_240, 12_240, 15_960),
                  (16_321.6, 32_001.343, 12_484.8, 12_484.8, 12_484.8, 16_119.6))
        rows, facts = [], []
        for elapsed, (row, dated, year) in enumerate(zip(scenario.years, old_facts, annual, strict=True), 1):
            other, expense, gross, actual, benchmark, guideline = year
            covered_spouse = joint and elapsed == 2
            tax_year = 2026 + elapsed
            primary_age, spouse_age = age + elapsed, spouse + elapsed if joint else 0
            primary_premium = gross * (5 / 6) if joint else gross
            spouse_premium = gross - primary_premium
            projection = {**row.projection, 'C': primary_age, 'D': spouse_age, 'E': 'Pre-Medicare',
                          'G': 1.01**elapsed, 'H': 1.01**elapsed, 'I': 0, 'O': other, 'BT': 0, 'BU': 0,
                          'AW': expense-gross}
            health = {**row.health, 'D': 'Marketplace', 'E': 'Marketplace' if joint else 'Not covered',
                      'F': primary_premium, 'G': spouse_premium, 'M': actual, 'N': benchmark, 'O': guideline,
                      'U': 1, 'V': int(covered_spouse)}
            rows.append(replace(row, projection=projection, health=health))
            coverage = OregonMarketplaceCoverage(
                year=tax_year, primary_full_year=True, spouse_full_year=covered_spouse,
            )
            ira_facts = OregonIraFundingFacts(
                traditional_owner=owner, primary_year_end_age=primary_age,
                spouse_year_end_age=spouse_age if joint else None, nonpension_household_income=other,
            )
            facts.append(replace(dated, primary_hours=0, spouse_hours=0, aca_eligible=True,
                                 marketplace_coverage=coverage, ira_facts=ira_facts))
        opening = {**scenario.opening_projection, 'BC': cash, 'BD': cash, 'BE': ira}
        return replace(scenario, inputs=inputs, years=tuple(rows), opening_projection=opening), tuple(facts)

    def model(self, scenario: Scenario, facts: tuple[OregonProjectionYear, ...]) -> OregonProjectionModel:
        """Run the common projection through an explicitly confirmed at-cost sleeve."""
        return OregonProjectionModel(scenario, self.source.calendar, facts, cash_brokerage=True)

    def test_common_projection_matches_independent_workbook_cash_settlement(self) -> None:
        """Match both years of previously independently certified workbook amounts."""
        for joint, expected in (
            (False, ((4868.49, 853.67975625, 11790.03773375, 1286.52750625, .0002275, 10231.5225),
                     (5005.8, 896.17595961875, 12026.2609048912, 1352.31593686875, .0019680225, 5225.7227275))),
            (True, ((2796.95, 1060.00771875, 10063.7498439963, 1125.69896875, .0008752463, 17453.0875),
                    (851.56, 1034.57985218812, 12157.7750832843, 1034.57985218812, .0052310962, 16601.5283752463))),
        ):
            with self.subTest(joint=joint):
                scenario, facts = self.fixture(joint)
                engine = self.model(scenario, facts)
                returns = ((0., 0., 0., 0.),) * 2
                for year, prior in zip(engine.run(returns, audit=True).years, expected, strict=True):
                    projection, cash = year.audit['Projection'], year.audit['Cash_Flow']
                    observed = (projection['V']+projection['W'], projection['AT'], cash['AC'], cash['N'],
                                projection['BD'], projection['BE'])
                    for actual, wanted in zip(observed, prior, strict=True):
                        self.assertAlmostEqual(actual, wanted, places=6)
                    self.assertAlmostEqual(cash['O']+cash['Q'], 0, places=6)
                ordinary_only = self.model(scenario, tuple(replace(fact, ira_facts=None) for fact in facts))
                no_credit = ordinary_only.run(returns, audit=True).years[0]
                self.assertGreater(no_credit.audit['Projection']['V'] + no_credit.audit['Projection']['W'], expected[0][0])

    def test_exhausted_sleeves_keep_the_prior_unpaid_expenses(self) -> None:
        """Keep the certified endpoint and settle older unpaid expenses before new costs."""
        scenario, facts = self.fixture(False)
        opening = {**scenario.opening_projection, 'BE': 250}
        engine = self.model(replace(scenario, opening_projection=opening), facts)
        first, second = engine.run(((0., 0., 0., 0.),) * 2, audit=True).years
        self.assertEqual(first.audit['Projection']['V'], 100.0125)
        self.assertEqual(first.audit['Projection']['W'], 250)
        self.assertEqual(first.audit['Projection']['BD'], 0)
        self.assertEqual(first.audit['Projection']['BE'], 0)
        before, after = first.audit['Cash_Flow'], second.audit['Cash_Flow']
        self.assertEqual(before['Q'], 31_532 - before['P'])
        self.assertGreater(before['Q'], 0)
        self.assertEqual(after['AR'], before['Q'])
        self.assertEqual(after['AS'], before['Q'])
        self.assertEqual(after['AT'], after['P'] - before['Q'])
        self.assertAlmostEqual(after['Q'], 32_001.343 - after['AT'], places=8)
        self.assertEqual(second.audit['Projection']['V'] + second.audit['Projection']['W'], 0)

    def test_requires_complete_year_owner_and_fixed_cash_facts(self) -> None:
        """Reject partial confirmation, year aliases and unproved market paths."""
        scenario, facts = self.fixture(True)
        first, second = facts
        for altered, message in (
            ((first, replace(second, ira_facts=None)), 'both dated'),
            ((replace(first, ira_facts=replace(first.ira_facts, traditional_owner=1)), second), 'owner'),
            ((first, replace(second, ira_facts=replace(second.ira_facts, primary_year_end_age=61))), 'age'),
            ((replace(first, ira_facts=replace(first.ira_facts, nonpension_household_income=1)), second), 'ordinary'),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                self.model(scenario, altered)
        with self.assertRaisesRegex(ValueError, 'at-cost'):
            OregonProjectionModel(scenario, self.source.calendar, facts)
        with self.assertRaisesRegex(ValueError, 'opening Roth'):
            self.model(replace(scenario, opening_roth={**scenario.opening_roth, 'AL': 1}), facts)
        with self.assertRaisesRegex(ValueError, 'zero-return'):
            self.model(scenario, facts).run(((0., .01, 0., 0.), (0., 0., 0., 0.)))
        with self.assertRaisesRegex(ValueError, 'fixed inflation'):
            price_path(self.model(scenario, facts), (.01, .02))
