"""Compare the pure quote with the hand-priced cash equations of ``tests/reference/cash.py``.

The reference equations use exact arithmetic on the law fixtures and never import the
engine. Each expected figure is also typed here from the paper arithmetic in the
equation's docstring. The years priced are the first years of recorded v1.7.0 audit cases,
whose fictional facts the equations state. The Oregon figures are on the ``lro`` basis,
which v1.7.0 used.
"""

from __future__ import annotations

import sys
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from types import ModuleType
from unittest import TestCase

import schedule_cases
from risk_engine.quote import Quote, quote, quote_cash

CHECK = 1e-9   # floats against exact decimals at amounts up to 200,000 dollars; a check tolerance only
COMPARED = [0]


def reference() -> tuple[ModuleType, object]:
    """Load the reference cash equations and the law fixtures, which live outside the engine's path."""
    folder = str(Path(__file__).with_name('reference'))
    sys.path.insert(0, folder)
    try:
        import cash
        import law
    finally:
        sys.path.remove(folder)
    return cash, law.load()


def tearDownModule() -> None:
    """Say how many hand-priced figures were compared."""
    print(f'\nquote reference: {COMPARED[0]} hand-priced figures compared')


class HandPricedQuoteTests(TestCase):
    """The quote reproduces figures a person can check on paper."""

    cash: ModuleType
    law: object

    @classmethod
    def setUpClass(cls) -> None:
        """Load the reference once."""
        cls.cash, cls.law = reference()

    def first(self, household: str, draw: float) -> Quote:
        """Price a draw in the first year of an audit case, without a conversion, and check the cash quote agrees."""
        facts = schedule_cases.years(household)[0].facts
        full = quote(facts, draw, False)
        self.assertEqual(quote_cash(facts, draw, False), full.cash)
        return full

    def near(self, actual: object, typed: str, exact: Decimal | Fraction) -> None:
        """Compare a float with the typed figure and with the reference's exact figure."""
        self.assertIsInstance(actual, float)
        assert isinstance(actual, float)
        self.assertAlmostEqual(actual, float(Decimal(typed)), delta=CHECK)
        self.assertAlmostEqual(actual, float(exact), delta=CHECK)
        COMPARED[0] += 1

    def test_the_oregon_margin_at_five_draws(self) -> None:
        """H3 (other/oregon): 199,250 + draw - federal tax - Oregon tax - 160,063, across the credit cutoff at 750."""
        for draw, typed in (('0', '-499.50'), ('721', '-0.2075'), ('750', '19.875'), ('750.01', '-506.118075'),
                            ('760', '-499.20')):
            with self.subTest(draw=draw):
                priced = self.first('audit-other-oregon', float(draw))
                self.near(priced.cash.margin, typed, self.cash.h3_margin(self.law, Decimal(draw), basis='lro'))
        federal, oregon = self.cash.h3_taxes(self.law, Fraction(760), 'lro')
        priced = self.first('audit-other-oregon', 760.0)
        self.near(priced.tax.total_tax - priced.tax.state_income_tax, '25033.20', federal)
        self.near(priced.tax.state_income_tax, '15413.00', oregon)
        assert priced.state_income is not None
        self.assertEqual(priced.state_income[1], priced.tax.state_income_tax)

    def test_the_draw_that_leaves_exactly_zero(self) -> None:
        """E8 (control/smaller): the margin is zero at 199,800 / 277 = 721.2996..., the tax there 39,908.2996...

        Since P-5 the posted request is the first whole dollar at or above it, 722; 721 does not pay.
        """
        year = schedule_cases.years('audit-control-smaller')[0]
        root, tax = self.cash.e8_zero_margin_draw(self.law, 'lro')
        self.assertEqual(root, Fraction(199_800, 277))
        priced = self.first('audit-control-smaller', float(root))
        self.near(priced.tax.total_tax, '39908.299638989', tax)
        self.near(priced.cash.margin, '0', Fraction(0))
        self.assertEqual((year.result.requested_draw, year.result.lower_draw), (722.0, 721.0))
        self.assertGreaterEqual(self.first('audit-control-smaller', 722.0).cash.margin, 0)
        self.assertLess(self.first('audit-control-smaller', 721.0).cash.margin, 0)

    def test_federal_tax_without_a_draw(self) -> None:
        """E1 (edge/senior) 4,700.00; E5 (claim/employed62) 25,510.8375 with payroll tax."""
        self.near(self.first('audit-edge-senior', 0.0).tax.total_tax, '4700.00', self.cash.e1_single_age_66(self.law))
        self.near(self.first('audit-claim-employed62', 0.0).tax.total_tax, '25510.8375',
                  self.cash.e5_income_dividend_and_payroll_tax(self.law))

    def test_a_required_distribution_is_drawn_and_taxed(self) -> None:
        """E7 (cohort/cohort73): a draw of zero still takes 1,000,000 / 26.5 = 37,735.8490..., taxed 11,929.3868..."""
        required, tax = self.cash.e7_required_distribution(self.law)
        priced = self.first('audit-cohort-cohort73', 0.0)
        self.near(priced.traditional_draw, '37735.849056604', required)
        self.near(priced.tax.total_tax, '11929.386792453', tax)

    def test_a_shortfall_at_full_capacity(self) -> None:
        """E6 (age/all): every accessible dollar drawn, 20,000, leaves 36,375.00 unpaid."""
        year = schedule_cases.years('audit-age-all')[0]
        self.assertEqual(year.facts.allocation.capacity, 20_000)
        priced = self.first('audit-age-all', 20_000.0)
        self.near(-priced.cash.margin, '36375.00', self.cash.e6_sources_less_uses(self.law))
