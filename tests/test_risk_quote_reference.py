"""Compare the pure quote with the hand-priced cash equations of ``tests/reference/cash.py``.

The reference equations use exact arithmetic on the law fixtures and never import the
engine. Each expected figure is also typed here from the paper arithmetic in the
equation's docstring. The years priced are the first years of recorded v1.7.0 audit cases,
whose fictional facts the equations state. The Oregon figures are on the ``dor`` basis, the
Department of Revenue figures the engine prices since OR-1 (v1.7.0 priced the ``lro`` basis:
margins -499.50, -0.2075, 19.875, -506.118075 and -499.20 at the five draws, a zero-margin
draw of 721.2996... and a request of 722).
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
        """H3 (other/oregon): 199,250 + draw - federal tax - Oregon tax - 160,063, across the credit cutoff at 750.

        On the Department of Revenue basis the deduction is 20 lower and each credit 3 lower: Oregon tax at draw 0 is
        14,828.25, the margin -507.25; 760 loses the 520 credit (Oregon 15,414.75, margin -500.95).
        """
        for draw, typed in (('0', '-507.25'), ('721', '-7.9575'), ('732', '-0.34'), ('733', '0.3525'),
                            ('750', '12.125'), ('750.01', '-507.868075'), ('760', '-500.95')):
            with self.subTest(draw=draw):
                priced = self.first('audit-other-oregon', float(draw))
                self.near(priced.cash.margin, typed, self.cash.h3_margin(self.law, Decimal(draw), basis='dor'))
        for draw, typed in (('0', '14828.25'), ('760', '15414.75')):
            federal, oregon = self.cash.h3_taxes(self.law, Fraction(int(draw)), 'dor')
            priced = self.first('audit-other-oregon', float(draw))
            self.near(priced.tax.state_income_tax, typed, oregon)
        priced = self.first('audit-other-oregon', 760.0)
        self.near(priced.tax.total_tax - priced.tax.state_income_tax, '25033.20', federal)
        assert priced.state_income is not None
        self.assertEqual(priced.state_income[1], priced.tax.state_income_tax)

    def test_the_draw_that_leaves_exactly_zero(self) -> None:
        """E8 (control/smaller): the margin is zero at 202,900 / 277 = 732.4909..., the tax there 39,919.4909...

        Since P-5 the posted request is the first whole dollar at or above it, 733; 732 does not pay. On the v1.7.0
        basis (``lro``) the root was 199,800 / 277 = 721.2996... and the request 722.
        """
        year = schedule_cases.years('audit-control-smaller')[0]
        root, tax = self.cash.e8_zero_margin_draw(self.law, 'dor')
        self.assertEqual(root, Fraction(202_900, 277))
        priced = self.first('audit-control-smaller', float(root))
        self.near(priced.tax.total_tax, '39919.490974729', tax)
        self.near(priced.cash.margin, '0', Fraction(0))
        self.assertEqual((year.result.requested_draw, year.result.lower_draw), (733.0, 732.0))
        self.assertGreaterEqual(self.first('audit-control-smaller', 733.0).cash.margin, 0)
        self.assertLess(self.first('audit-control-smaller', 732.0).cash.margin, 0)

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
