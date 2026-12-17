"""Hold the local quote's brokerage income to the plain quote in every year that sells with a yield.

The plain quote taxes the interest and dividends of what a sale leaves invested, so they fall
as the brokerage draw rises. ``quote_local`` describes that with the measure
``retained_share``: its value is the plain quote's own share kept, and its slope is minus
one over the opening value while the brokerage account pays the draw. Here, at three points
inside the brokerage phase of every recorded year with a yield, for each conversion pass:

- a local quote asked twice, with other quotes asked between, is the same quote;
- its value is the plain cash margin at the point, and its slope is the plain margin's
  slope measured across a step inside the piece, both within the check tolerance of
  ``schedule_cases.tolerance``;
- the share kept is ``quote.pooled_sale``'s share, and its slope is minus one over the value.

No recorded year is in Kansas with U.S. obligation interest, so a constructed Kansas year
(200,000 at cost, interest of 3,850 of which 3,850, 1,925 or none is U.S. obligation
interest) is held the same way at four brokerage draws: the Kansas subtraction must follow
the share kept, as the plain quote's subset does.

A local quote that holds the income at its sale-zero amount is shown to be caught.
All data is fictional.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from unittest import TestCase
from unittest.mock import patch

import brokerage_reference_check as check
import schedule_cases
from risk_engine import quote_local
from risk_engine.allocation import plain_draws
from risk_engine.funding import FundingInputs
from risk_engine.quote import QuoteFacts, pooled_sale, quote_cash, quote_facts
from risk_engine.quote_local import local_quote
from risk_engine.schedule import Local, NeedsReview, Trace
from risk_engine.tax import KansasTaxInputs, TaxTables
from state_policy import KANSAS_CANDIDATE_POLICY

COUNTED: Counter[str] = Counter()


def tearDownModule() -> None:
    """Say how much was compared, so a run that compared nothing cannot pass unnoticed."""
    print('\nbrokerage local quote: ' + ', '.join(f'{count} {name}' for name, count in sorted(COUNTED.items())))


def selling_points() -> Iterator[tuple[str, QuoteFacts, float, bool]]:
    """Yield every recorded year with a yield and a brokerage phase, at three points inside that phase."""
    for year in schedule_cases.all_years():
        facts = year.facts
        income, allocation = facts.income, facts.allocation
        if facts.ownership is not None or not (income.investment_interest or income.qualified_dividends):
            continue
        low, high = max(allocation.broker_low, allocation.mandatory), allocation.broker_high
        if high - low < 1.0:
            continue
        for convert in schedule_cases.passes(facts):
            for share in (0.25, 0.5, 0.75):
                yield f'{year.household} {year.year} convert={convert}', facts, low + share * (high - low), convert


def plain(facts: QuoteFacts, draw: float, convert: bool) -> float:
    """Return the plain cash margin at a draw."""
    return float(quote_cash(facts, draw, convert).margin)


def kept_share(facts: QuoteFacts, pos: float, convert: bool) -> Local:
    """Return the local ``retained_share`` measure at a point, read from inside one local quote."""
    found: list[Local] = []
    original = quote_local._federal

    def spy(tr: Trace, facts_: QuoteFacts, m: quote_local._Measures) -> tuple[Local, Local, Local]:
        """Keep the share the federal steps read."""
        found.append(m.need('retained_share'))
        return original(tr, facts_, m)

    with patch.object(quote_local, '_federal', spy):
        local_quote(facts, pos, convert)
    return found[0]


def kansas_year(subset: float) -> QuoteFacts:
    """Return a fictional Kansas year: 200,000 of brokerage at cost, interest 3,850, ``subset`` of it U.S. obligations."""
    cells = check.plan('texas-example')[0].scenario.tax
    year_tax = TaxTables.from_cells(cells, state_policy=KANSAS_CANDIDATE_POLICY).for_year(2027, .02, 1.02, 'Single', 66, 0)
    income = KansasTaxInputs(
        ordinary_income=30000.0, investment_interest=3850.0, qualified_dividends=2170.0,
        full_year_kansas_resident=True, standard_deduction=True, matches_federal_capital_basis=True,
        unsupported_items=(), federal_taxable_kansas_exempt_retirement=0.0,
        federal_taxable_us_obligation_interest=subset, federal_exempt_non_kansas_municipal_interest=0.0,
        federal_excluded_kpers_contributions=0.0)
    cash = FundingInputs(
        cash_income=30000.0, required_spending=90000.0, hsa_paid=0.0, opening_tax_payable=0.0,
        taxable_available=200000.0, traditional_available=0.0, roth_available=0.0, mandatory=0.0, headroom=0.0,
        opening_traditional=0.0, basis_ratio=1.0, requested_conversion=0.0, order=1, conversion_allowed=False,
        opening_brokerage_basis=200000.0)
    return quote_facts(year_tax, income, cash)


class LocalBrokerageTests(TestCase):
    """The local quote of a sale year against the plain quote."""

    def test_a_local_quote_asked_again_is_the_same(self) -> None:
        """Each point is asked, then every other point, then itself again: the two answers are equal."""
        points = [point for point in selling_points()]
        first = {}
        for where, facts, pos, convert in points:
            try:
                first[where, pos] = local_quote(facts, pos, convert)
            except NeedsReview:
                COUNTED['points needing review (not compared)'] += 1
        for where, facts, pos, convert in points:
            if (where, pos) in first:
                self.assertEqual(local_quote(facts, pos, convert), first[where, pos], where)
                COUNTED['local quotes asked twice and equal'] += 1
        self.assertGreater(COUNTED['local quotes asked twice and equal'], 1000)

    def test_the_value_and_slope_are_the_plain_quotes(self) -> None:
        """Value at the point and slope across a step inside the piece agree with the plain margin."""
        for where, facts, pos, convert in selling_points():
            try:
                local = local_quote(facts, pos, convert)
            except NeedsReview:
                continue
            tol = schedule_cases.tolerance(facts)
            value, slope, curve = local.piece
            self.assertLessEqual(abs(value - plain(facts, pos, convert)), tol, where)
            step = min(local.distance / 2, 1.0)
            rise = plain(facts, pos + step, convert) - plain(facts, pos, convert)
            self.assertAlmostEqual(rise / step, slope + curve * step, delta=4 * tol / step + 1e-12, msg=where)
            COUNTED['points whose value and slope equal the plain quote'] += 1
        self.assertGreater(COUNTED['points whose value and slope equal the plain quote'], 1000)

    def test_the_share_kept_falls_by_one_over_the_value(self) -> None:
        """The share is the plain quote's own share kept, and it falls by 1 / V per dollar the brokerage pays."""
        for where, facts, pos, convert in selling_points():
            try:
                share = kept_share(facts, pos, convert)
            except NeedsReview:
                continue
            value = facts.cash.taxable_available
            taxable = plain_draws(facts.allocation, pos, convert)[0]
            self.assertEqual(share[0], pooled_sale(value, 0.0, facts.cash.basis_ratio, taxable, 0.0, 0.0).share, where)
            self.assertEqual((share[1], share[2]), (-1.0 / value, 0.0), where)
            COUNTED['shares kept equal to the plain share'] += 1
        self.assertGreater(COUNTED['shares kept equal to the plain share'], 1000)

    def test_a_local_quote_with_income_held_at_its_sale_zero_amount_is_caught(self) -> None:
        """With the share held at one, the local value misses the plain margin in a year that sells with a yield."""
        where, facts, pos, convert = next(point for point in selling_points()
                                          if point[1].income.investment_interest > 1000)
        original = quote_local._Measures.need

        def unsold(self: quote_local._Measures, name: str) -> Local:
            """Read every measure, but the share kept as one: the income of a year with no sale."""
            return (1.0, 0.0, 0.0) if name == 'retained_share' else original(self, name)

        with patch.object(quote_local._Measures, 'need', unsold):
            stale = local_quote(facts, pos, convert)
        self.assertGreater(abs(stale.piece[0] - plain(facts, pos, convert)), 1000 * schedule_cases.tolerance(facts), where)

    def test_the_kansas_subtraction_follows_the_share_kept(self) -> None:
        """Kansas years with a U.S. obligation subset: local value and slope equal the plain quote at four draws."""
        for subset in (3850.0, 1925.0, 0.0):
            facts = kansas_year(subset)
            tol = schedule_cases.tolerance(facts)
            for pos in (1000.0, 50000.0, 120000.0, 180000.0):
                where = (subset, pos)
                value, slope, curve = (local := local_quote(facts, pos, False)).piece
                self.assertLessEqual(abs(value - plain(facts, pos, False)), tol, where)
                step = min(local.distance / 2, 1.0)
                rise = plain(facts, pos + step, False) - plain(facts, pos, False)
                self.assertAlmostEqual(rise / step, slope + curve * step, delta=4 * tol / step + 1e-12, msg=where)
                COUNTED['Kansas points whose value and slope equal the plain quote'] += 1
