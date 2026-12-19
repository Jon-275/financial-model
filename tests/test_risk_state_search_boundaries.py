"""Check how each state quote tells the funding search which search to use."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace
from unittest import TestCase

from risk_engine.california_exemption import CaliforniaExemptionPolicy
from risk_engine.state_quote import CaliforniaQuote
from risk_engine.tax import TaxInputs, TaxTables, YearTax
from risk_engine.tax_charts import _Brackets
from risk_engine.workbook_cent_requests import LegacyGrid, SearchBoundaries, funding_requirements, search_boundaries
from state_policy import CALIFORNIA_POLICY, FLORIDA_POLICY, KANSAS_PLANNING_POLICY, TEXAS_POLICY
from state_quote_baseline import tax_cells


def year(policy: object, tax_year: int = 2027, exemption: CaliforniaExemptionPolicy | None = None) -> YearTax:
    """A joint tax year priced from the tracked workbook's tables."""
    return TaxTables.from_cells(tax_cells(), state_policy=policy).for_year(
        tax_year, .03, 1.03 ** (tax_year - 2026), 'MFJ', 66, 64, california_exemption=exemption)


class SearchBoundaryTests(TestCase):
    """A quote names its search: dated boundaries, or the released grid with a reason."""

    def test_states_without_dated_steps_keep_the_released_grid_and_say_why(self) -> None:
        """CA v1, Kansas, Florida and Texas use the released grid; the reason is never blank."""
        for policy in (CALIFORNIA_POLICY, KANSAS_PLANNING_POLICY, FLORIDA_POLICY, TEXAS_POLICY):
            with self.subTest(state=policy.jurisdiction):
                tax = year(policy)
                boundaries = search_boundaries(tax.state)
                self.assertIsInstance(boundaries, LegacyGrid)
                assert isinstance(boundaries, LegacyGrid)
                self.assertTrue(boundaries.reason.strip())
                self.assertEqual(funding_requirements(tax, TaxInputs(50_000.0), marketplace=True), boundaries)

    def test_the_dated_california_credit_supplies_its_form_540_steps(self) -> None:
        """Each dated credit step becomes a federal AGI cutoff for the certified search."""
        exemption = CaliforniaExemptionPolicy(2026, 'MFJ', personal=2)
        tax = year(CALIFORNIA_POLICY, 2026, exemption)
        boundaries = search_boundaries(tax.state)
        self.assertEqual(boundaries, SearchBoundaries(exemption.agi_cutoffs()))
        cutoffs = funding_requirements(tax, TaxInputs(50_000.0, social_security=30_000.0), marketplace=True)
        assert isinstance(cutoffs, tuple)
        self.assertEqual(tuple(Decimal(str(cutoff.value)) for cutoff in cutoffs), exemption.agi_cutoffs())
        self.assertTrue(all(cutoff.metric == 'federal_agi' for cutoff in cutoffs))

    def test_a_state_quote_of_an_unknown_kind_is_refused(self) -> None:
        """The workbook has no search for a quote the rule does not name: refused, never the grid by default."""
        with self.assertRaisesRegex(TypeError, "The workbook's request rule has no search for a SimpleNamespace"):
            search_boundaries(SimpleNamespace(policy=FLORIDA_POLICY))


class FederalCertifierTests(TestCase):
    """The federal chart checks stand alone from any state's rates."""

    def test_a_federal_chart_that_falls_is_refused_for_every_state(self) -> None:
        """Falling federal capital gains rates are refused whatever the state."""
        for policy in (CALIFORNIA_POLICY, FLORIDA_POLICY, KANSAS_PLANNING_POLICY):
            tax = year(policy)
            gains = tax._gains
            falling = replace(tax, _gains=_Brackets(gains.floors, tuple(reversed(gains.rates)), gains.bases))
            with self.subTest(state=policy.jurisdiction), self.assertRaisesRegex(ValueError, 'monotone tax charts'):
                falling.certify_federal_search(marketplace=False)
            year(policy).certify_federal_search(marketplace=True)

    def test_a_negative_state_rate_is_refused_before_cutoffs_are_returned(self) -> None:
        """The state's own rates are certified separately from the federal charts."""
        exemption = CaliforniaExemptionPolicy(2026, 'MFJ', personal=2)
        tax = year(CALIFORNIA_POLICY, 2026, exemption)
        assert isinstance(tax.state, CaliforniaQuote)
        broken = replace(tax, state=replace(tax.state, surtax_rate=-.01))
        broken.certify_federal_search(marketplace=True)
        with self.assertRaisesRegex(ValueError, 'monotone tax charts'):
            funding_requirements(broken, TaxInputs(50_000.0), marketplace=True)
