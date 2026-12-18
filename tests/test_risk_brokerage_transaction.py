"""Hold the pooled brokerage transaction to the states and identities written in ``risk_engine.quote``.

The quote of a candidate draw taxes the interest, the dividends and the gain of the sale that
draw implies; the chosen quote's amounts are posted and the annual ledger books those same
numbers. Each identity of the module text has a test here:

- no sale: the income is the year's own, and the year is priced from the same inputs object;
- full sale: no income, and all the basis leaves; a sale above the value by rounding is the
  full sale, and any other sale outside the account (a larger excess, a sale from an empty
  account, a negative sale) is refused;
- the amounts stay inside their ranges over a seeded grid;
- quote equals post: every candidate the search prices, in every recorded year, is taxed on
  exactly the income ``pooled_sale`` gives for it, and the ledger books the winner's amounts;
- the Kansas U.S. obligation interest is scaled with the interest and never exceeds it;
- bracket room for the second withdrawal order is measured before any sale;
- the cent search still finds the first funded cent where the fix makes tax fall and then
  rise with the draw, and where income falls through a cutoff: both are compared with a
  sweep of every cent.

All data is fictional.
"""

from __future__ import annotations

import random
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from decimal import Decimal
from math import nextafter, ulp
from types import SimpleNamespace
from typing import Any, cast
from unittest import TestCase
from unittest.mock import patch

import brokerage_reference_check as check
import funding_s3
import python_baseline
from risk_engine import funding, funding_direct, workbook_cent_requests
from risk_engine import ledger as fields
from risk_engine.allocation import allocation_facts, plain_draws
from risk_engine.funding import FundingInputs, solve_funding
from funding_s3 import _regions
from risk_engine.funding_domain import CashQuote, Money
from risk_engine.quote import (QuoteFacts, _split, pooled_closing, pooled_sale, post, quote, quote_cash,
                               quote_facts)
from risk_engine.state_quote import SharedHousehold
from risk_engine.workbook_cent_requests import LegacyGrid, funding_requirements, tax_floor
from risk_engine.tax import KansasTaxInputs, TaxInputs, TaxTables, YearTax
from state_policy import KANSAS_CANDIDATE_POLICY, OREGON_SHARED_POLICY
from test_risk_quote_pure import certified_cases

COUNTED: Counter[str] = Counter()
SEED = 20261216


def tearDownModule() -> None:
    """Say how much was compared, so a run that compared nothing cannot pass unnoticed."""
    print('\nbrokerage transaction: ' + ', '.join(f'{count} {name}' for name, count in sorted(COUNTED.items())))


def expected_income(facts: QuoteFacts, sale: float) -> TaxInputs:
    """Return the tax inputs a sale must be taxed on, built here from ``pooled_sale`` alone."""
    income, cash = facts.income, facts.cash
    sold = pooled_sale(cash.taxable_available, 0.0, cash.basis_ratio, sale, income.investment_interest,
                       income.qualified_dividends)
    if isinstance(income, KansasTaxInputs):
        # All three at once: the inputs refuse a subset larger than the interest at any moment.
        return replace(income, investment_interest=sold.interest, qualified_dividends=sold.dividends,
                       federal_taxable_us_obligation_interest=income.federal_taxable_us_obligation_interest * sold.share)
    return replace(income, investment_interest=sold.interest, qualified_dividends=sold.dividends)


@contextmanager
def candidates() -> Iterator[list[tuple[QuoteFacts, Money, bool, CashQuote]]]:
    """Keep every candidate the funding walk prices in full while the block runs, with the cash it was scored at.

    The walk's plain quotes (``funding_direct``) and the settlement's (``funding``) are kept; its
    local quotes describe a piece and are checked against the plain quote by the walk itself.
    """
    priced: list[tuple[QuoteFacts, Money, bool, CashQuote]] = []

    def scored(facts: QuoteFacts, draw: Money, convert: bool) -> CashQuote:
        """Price the candidate as the search does and keep it."""
        cash = quote_cash(facts, draw, convert)
        priced.append((facts, draw, convert, cash))
        return cash

    with patch.object(funding, 'quote_cash', scored), patch.object(funding_direct, 'quote_cash', scored):
        yield priced


class PooledSaleTests(TestCase):
    """The transaction itself: ``pooled_sale`` and ``pooled_closing``."""

    def grid(self) -> Iterator[tuple[float, float, float, float, float]]:
        """Yield seeded values, bases, sales and sale-zero incomes, with every edge of the sale."""
        rng = random.Random(SEED)
        for _ in range(4000):
            value = rng.choice([0.0, 0.01, 1000.0, 15000.0, 1e6, rng.uniform(1, 5e6), round(rng.uniform(1, 5e6), 2)])
            basis = 0.0 if value == 0 else rng.choice([0.0, value, value / 3, value * 1.5, rng.uniform(0, 2 * value)])
            sale = rng.choice([0.0, value, value / 3, value * rng.random(), min(value, 0.01), nextafter(value, 0.0)])
            yield value, basis, sale, value * rng.choice([0.0, 0.01925, rng.uniform(0, 0.08)]), value * rng.choice(
                [0.0, 0.01085, rng.uniform(0, 0.08)])

    def test_no_sale_leaves_the_income_as_it_is(self) -> None:
        """With nothing sold the share is exactly one and the income is the same double, bit for bit."""
        for value, basis, _, interest, dividends in self.grid():
            ratio = basis / value if value > 0 else 0
            sold = pooled_sale(value, basis, ratio, 0.0, interest, dividends)
            self.assertEqual((sold.share, sold.interest.hex(), sold.dividends.hex(), sold.realized_gain, sold.retained),
                             (1.0, interest.hex(), dividends.hex(), 0.0, value))
            self.assertEqual(sold.basis_sold, 0.0 if value > 0 else basis)
            COUNTED['grid years with no sale'] += 1

    def test_a_full_sale_leaves_no_income_and_takes_all_the_basis(self) -> None:
        """All sold: interest and dividends are exactly zero, nothing is retained and the whole basis leaves."""
        for value, basis, _, interest, dividends in self.grid():
            if value == 0:
                continue
            sold = pooled_sale(value, basis, basis / value, value, interest, dividends)
            self.assertEqual((sold.share, sold.interest, sold.dividends, sold.retained, sold.basis_sold),
                             (0.0, 0.0, 0.0, 0.0, basis))
            COUNTED['grid full sales'] += 1

    def test_a_sale_above_the_value_by_one_double_is_refused(self) -> None:
        """No sale above the value is priced, not even one double above: the draw split never asks for one.

        The excess is stopped where a sale is made: ``plain_draws`` returns the balance itself
        at and above the brokerage takeover draw and at most the balance below it. So the
        transaction needs no tolerance in units in the last place, which VBA could not compute.
        """
        refused = [(100.0, 50.0, 0.5, 250.0), (0.0, 0.0, 0.0, 5.0), (0.0, 0.0, 0.0, 5e-324), (100.0, 50.0, 0.5, -10.0),
                   (100.0, 50.0, 0.5, -5e-324), (100.0, 50.0, 0.5, nextafter(100.0, 200.0))]
        for value, basis, _, interest, dividends in self.grid():
            if value:
                refused += [(value, basis, basis / value, nextafter(value, 2 * value)),
                            (value, basis, basis / value, value + 8 * ulp(value)),
                            (value, basis, basis / value, value * (1 + 1e-12))]
        for value, basis, ratio, sale in refused:
            with self.assertRaises(ValueError, msg=(value, sale)):
                pooled_sale(value, basis, ratio, sale, value * 0.02, value * 0.01)
            COUNTED['sales outside the account refused'] += 1

    def test_the_draw_split_never_sells_more_than_the_value(self) -> None:
        """Every draw, at and one double either side of each takeover draw, sells between zero and the value."""
        rng = random.Random(SEED)
        for _ in range(2000):
            taxable = rng.choice([0.01, 1000.0, rng.uniform(1, 5e6), round(rng.uniform(1, 5e6), 2), 0.1 + 0.2])
            mandatory = rng.choice([0.0, rng.uniform(0, 4e4)])
            traditional = mandatory + rng.choice([0.0, rng.uniform(0, 5e5), 0.3])
            cash = SimpleNamespace(taxable_available=taxable, traditional_available=traditional,
                                   roth_available=rng.uniform(0, 3e5), mandatory=mandatory,
                                   headroom=rng.uniform(0, 1e5), opening_traditional=traditional,
                                   requested_conversion=0.0, order=rng.choice([1, 2]))
            facts = allocation_facts(cast(FundingInputs, cash))
            for knot in (facts.broker_low, facts.broker_high, facts.traditional_high, facts.capacity):
                for draw in (nextafter(knot, -1.0), knot, nextafter(knot, 2 * knot + 1), knot + rng.uniform(0, 10)):
                    sale = plain_draws(facts, draw, False)[0]
                    self.assertTrue(0.0 <= sale <= taxable, (taxable, draw, sale))
                    pooled_sale(taxable, taxable, 1.0, sale, 0.0, 0.0)
                    COUNTED['split draws inside the account'] += 1

    def test_the_amounts_stay_inside_their_ranges(self) -> None:
        """Basis sold within the basis, the gain between zero and the gain held, income never above the sale-zero income."""
        for value, basis, sale, interest, dividends in self.grid():
            ratio = basis / value if value > 0 else 0
            sold = pooled_sale(value, basis, ratio, sale, interest, dividends)
            slack = 4 * ulp(max(value, basis))
            self.assertTrue(0.0 <= sold.share <= 1.0 and 0.0 <= sold.basis_sold <= basis)
            self.assertTrue(0.0 <= sold.interest <= interest and 0.0 <= sold.dividends <= dividends)
            held = value - basis
            self.assertTrue(min(0.0, held) - slack <= sold.realized_gain <= max(0.0, held) + slack,
                            (value, basis, sale, sold.realized_gain))
            # To rounding, not to the bit: the gain keeps the released operation order.
            if sold.retained:
                self.assertAlmostEqual(sold.basis_sold + sold.realized_gain, sold.sale, delta=slack)
            # The kept amount is V - B rounded once, so adding the sale back is the value to one unit.
            self.assertLessEqual(abs(sold.retained + sold.sale - value), ulp(value))
            if value == 0:
                self.assertEqual((sold.sale, sold.realized_gain, sold.interest, sold.dividends), (0.0, 0.0, 0.0, 0.0))
            COUNTED['grid sales inside their ranges'] += 1

    def test_income_falls_as_the_sale_rises(self) -> None:
        """A larger sale never leaves more interest or dividends."""
        rng = random.Random(SEED + 1)
        for _ in range(500):
            value = rng.uniform(1000, 3e6)
            sales = sorted(rng.uniform(0, value) for _ in range(6)) + [value]
            kept = [pooled_sale(value, value, 1.0, sale, value * 0.01925, value * 0.01085) for sale in sales]
            for smaller, larger in zip(kept, kept[1:]):
                self.assertGreaterEqual(smaller.interest, larger.interest)
                self.assertGreaterEqual(smaller.dividends, larger.dividends)

    def test_the_basis_grows_by_the_taxed_income_and_the_deposit(self) -> None:
        """Closing basis is basis kept plus deposit plus the taxed income; with no closing value there is no basis."""
        rng = random.Random(SEED + 2)
        for value, basis, sale, interest, dividends in self.grid():
            ratio = basis / value if value > 0 else 0
            sold = pooled_sale(value, basis, ratio, sale, interest, dividends)
            deposit, rate = rng.choice([0.0, 0, 5000.0, rng.uniform(0, 1e5)]), rng.choice([-1.0, 0.0, 0.06, rng.uniform(-0.5, 0.5)])
            closing_value, closing_basis, added = pooled_closing(
                sold.retained, basis, sold.basis_sold, deposit, sold.interest, sold.dividends, rate)
            self.assertEqual(closing_value, (sold.retained + deposit) * (1 + rate))
            if closing_value == 0:
                self.assertEqual((closing_basis, added), (0, 0))
            else:
                self.assertEqual(added, deposit + (sold.dividends + sold.interest))
                self.assertEqual(closing_basis, max(0, basis - sold.basis_sold) + added)
                self.assertGreaterEqual(closing_basis, 0)
            COUNTED['grid closings'] += 1


class QuoteEqualsPostTests(TestCase):
    """The income a candidate is taxed on is the income the year books for it, in every recorded year."""

    def test_every_candidate_the_search_prices_is_taxed_on_the_income_of_its_own_sale(self) -> None:
        """Each scored candidate: its cash is the full quote's, and its tax is the tax of ``pooled_sale``'s income."""
        for household in python_baseline.households():
            for year in check.plan(household.name)[1]:
                where = (household.name, year.row.year)
                with candidates() as priced:
                    again = solve_funding(year.tax, year.income, year.cash)
                self.assertEqual(again, year.result, where)
                self.assertTrue(priced, where)
                for facts, draw, convert, scored in priced:
                    full = quote(facts, draw, convert)
                    self.assertEqual(full.cash, scored, (*where, draw, convert))
                    income = expected_income(facts, full.taxable_draw)
                    self.assertEqual((full.interest, full.dividends),
                                     (income.investment_interest, income.qualified_dividends), (*where, draw))
                    taxed = facts.tax.evaluate(income, full.traditional_draw, full.conversion, full.realized_gain)
                    self.assertEqual(full.tax, taxed, (*where, draw, convert))
                    self.assertEqual(full.realized_gain, full.taxable_draw * (1.0 - facts.cash.basis_ratio))
                    COUNTED['candidates priced by the search'] += 1
                    COUNTED['candidates with a sale and a yield'] += (
                        full.taxable_draw > 0 and facts.income.investment_interest + facts.income.qualified_dividends > 0)
                COUNTED['years solved again'] += 1

    def test_a_yield_of_dividends_alone_is_taxed_on_the_dividends_kept(self) -> None:
        """No recorded year yields dividends alone, so each recorded year that sells with a yield is asked again
        with its whole yield as dividends: every candidate the search prices is taxed on the dividends kept."""
        for household in python_baseline.households():
            for year in check.plan(household.name)[1]:
                income, cash = year.income, year.cash
                if (cash.brokerage_ownership is not None or not year.result.taxable_draw
                        or not income.investment_interest + income.qualified_dividends):
                    continue
                where = (household.name, year.row.year)
                subset = {'federal_taxable_us_obligation_interest': 0.0} if isinstance(income, KansasTaxInputs) else {}
                dividends = replace(income, investment_interest=0.0,
                                    qualified_dividends=income.investment_interest + income.qualified_dividends, **subset)
                with candidates() as priced:
                    solve_funding(year.tax, dividends, cash)
                for facts, draw, convert, scored in priced:
                    full = quote(facts, draw, convert)
                    self.assertEqual(full.cash, scored, (*where, draw, convert))
                    expected = expected_income(facts, full.taxable_draw)
                    self.assertEqual((full.interest, full.dividends), (0.0, expected.qualified_dividends), (*where, draw))
                    self.assertEqual(full.tax, facts.tax.evaluate(expected, full.traditional_draw, full.conversion,
                                                                  full.realized_gain), (*where, draw, convert))
                    if 0 < full.taxable_draw < cash.taxable_available:
                        self.assertLess(full.dividends, dividends.qualified_dividends, (*where, draw))
                        COUNTED['dividend-only candidates taxed on the dividends kept after a partial sale'] += 1
                COUNTED['recorded sale years asked again with dividends alone'] += 1
        self.assertGreater(COUNTED['dividend-only candidates taxed on the dividends kept after a partial sale'], 1000)

    def test_the_ledger_books_the_winning_quote_and_computes_no_income_of_its_own(self) -> None:
        """Posted result, audited ledger row and the next year's opening account all carry the winner's amounts."""
        column = {name: getattr(fields, f'PROJECTION_{name}').column for name in (
            'TAXABLE_ACCOUNT_INTEREST', 'QUALIFIED_DIVIDENDS', 'REALIZED_GAIN_OR_LOSS', 'TAXABLE_BASIS_REMOVED',
            'BASIS_ADDED_TO_RETAINED_INVESTMENTS', 'TAXABLE_SAVINGS_DEPOSITED', 'TAXABLE_BALANCE', 'TAXABLE_COST_BASIS',
            'TAXABLE_WITHDRAWAL', 'TRADITIONAL_WITHDRAWAL', 'ROTH_CONVERSION', 'CURRENT_YEAR_TAX')}
        for household in python_baseline.households():
            years = check.plan(household.name)[1]
            for year, following in zip(years, (*years[1:], None)):
                where, result, booked = (household.name, year.row.year), year.result, year.row.audit['Projection']
                facts = quote_facts(year.tax, year.income, year.cash)
                winner = quote(facts, result.requested_draw, result.conversion > 0)
                if winner.conversion != result.conversion:
                    winner = quote(facts, result.requested_draw, not result.conversion > 0)
                self.assertEqual(post(winner, result.lower_draw, result.status), result, where)
                self.assertEqual(
                    (booked[column['TAXABLE_ACCOUNT_INTEREST']], booked[column['QUALIFIED_DIVIDENDS']],
                     booked[column['REALIZED_GAIN_OR_LOSS']], booked[column['TAXABLE_BASIS_REMOVED']],
                     booked[column['TAXABLE_WITHDRAWAL']]),
                    (winner.interest, winner.dividends, winner.realized_gain, winner.basis_sold, winner.taxable_draw), where)
                # The tax of the booked income is the tax that was due: nothing else was taxed.
                income = expected_income(facts, booked[column['TAXABLE_WITHDRAWAL']])
                self.assertEqual((income.investment_interest, income.qualified_dividends),
                                 (booked[column['TAXABLE_ACCOUNT_INTEREST']], booked[column['QUALIFIED_DIVIDENDS']]), where)
                taxed = year.tax.evaluate(income, booked[column['TRADITIONAL_WITHDRAWAL']],
                                          booked[column['ROTH_CONVERSION']], booked[column['REALIZED_GAIN_OR_LOSS']])
                self.assertEqual(taxed.total_tax, booked[column['CURRENT_YEAR_TAX']], where)
                closing = pooled_closing(
                    max(0.0, year.cash.taxable_available - winner.taxable_draw), year.cash.opening_brokerage_basis,
                    winner.basis_sold, booked[column['TAXABLE_SAVINGS_DEPOSITED']], winner.interest, winner.dividends,
                    year.rates[0])
                self.assertEqual(closing, (booked[column['TAXABLE_BALANCE']], booked[column['TAXABLE_COST_BASIS']],
                                           booked[column['BASIS_ADDED_TO_RETAINED_INVESTMENTS']]), where)
                if following is not None:
                    self.assertEqual((following.cash.taxable_available, following.cash.opening_brokerage_basis),
                                     closing[:2], where)
                COUNTED['ledger years booked from the winning quote'] += 1
                COUNTED['ledger years with a sale and a yield'] += winner.taxable_draw > 0 and (
                    year.income.investment_interest + year.income.qualified_dividends > 0)
        self.assertEqual(COUNTED['ledger years booked from the winning quote'], 2169)

    def test_a_draw_with_no_sale_or_no_yield_is_priced_from_the_years_own_inputs(self) -> None:
        """Such a candidate is taxed on the year's own interest and dividends, the same doubles, with a share of one."""
        for household in python_baseline.households():
            for year in check.plan(household.name)[1]:
                facts = quote_facts(year.tax, year.income, year.cash)
                a = facts.allocation
                unyielding = not (year.income.investment_interest or year.income.qualified_dividends)
                for draw in (0.0, a.mandatory, a.broker_low, (a.broker_low + a.broker_high) / 2, a.broker_high, a.capacity):
                    for convert in (False, True):
                        split = _split(facts, draw, convert)
                        if split.taxable == 0 or unyielding:
                            self.assertEqual((split.interest.hex(), split.dividends.hex(), split.share),
                                             (facts.income.investment_interest.hex(),
                                              facts.income.qualified_dividends.hex(), 1.0),
                                             (household.name, year.row.year, draw))
                            COUNTED['candidates priced from the year\'s own inputs'] += 1
                        else:
                            self.assertLess(split.interest + split.dividends,
                                            year.income.investment_interest + year.income.qualified_dividends)
                            COUNTED['candidates priced on a smaller income'] += 1

    def test_a_candidate_never_copies_the_years_tax_inputs(self) -> None:
        """The income kept is passed as three numbers: no candidate copies ``TaxInputs`` (VBA has no record copy).

        Copying the inputs for each candidate cost the engine about two fifths of its time per path.
        """
        year = next(year for household in python_baseline.households() for year in check.plan(household.name)[1]
                    if year.result.taxable_draw > 0 and year.income.investment_interest > 0
                    and year.cash.brokerage_ownership is None)
        copied: list[str] = []

        def watched(record: Any, **changes: Any) -> Any:
            """Note what is copied, then copy it."""
            copied.append(type(record).__name__)
            return replace(record, **changes)

        with patch('risk_engine.quote.replace', watched):
            solve_funding(year.tax, year.income, year.cash)
        self.assertNotIn('TaxInputs', copied)
        self.assertNotIn('KansasTaxInputs', copied)

    def test_a_planted_income_that_ignores_the_sale_is_caught(self) -> None:
        """With the sale's income put back to the sale-zero income, the quote no longer equals the expected tax."""
        year = next(year for household in python_baseline.households() for year in check.plan(household.name)[1]
                    if year.result.taxable_draw > 0 and year.income.investment_interest > 0
                    and year.result.tax.total_tax > 0 and year.cash.brokerage_ownership is None)
        facts = quote_facts(year.tax, year.income, year.cash)
        draw = year.result.requested_draw
        honest = quote(facts, draw, False)
        with patch('risk_engine.quote._kept_income',
                   lambda income, sold: (income.investment_interest, income.qualified_dividends, 1.0)):
            stale = quote(facts, draw, False)
        self.assertGreater(stale.tax.total_tax, honest.tax.total_tax)
        self.assertEqual(stale.interest, year.income.investment_interest)
        self.assertNotEqual(stale.tax, year.tax.evaluate(
            expected_income(facts, honest.taxable_draw), honest.traditional_draw, honest.conversion, honest.realized_gain))


class KansasSubsetTests(TestCase):
    """U.S. obligation interest is part of the interest and is scaled with it."""

    def year(self) -> tuple[YearTax, KansasTaxInputs, FundingInputs]:
        """Return a fictional Kansas year: 200,000 of brokerage at cost, all of its interest from U.S. obligations."""
        cells = check.plan('texas-example')[0].scenario.tax
        year_tax = TaxTables.from_cells(cells, state_policy=KANSAS_CANDIDATE_POLICY).for_year(2027, .02, 1.02, 'Single', 66, 0)
        income = KansasTaxInputs(
            ordinary_income=30000.0, investment_interest=3850.0, qualified_dividends=2170.0,
            full_year_kansas_resident=True, standard_deduction=True, matches_federal_capital_basis=True,
            unsupported_items=(), federal_taxable_kansas_exempt_retirement=0.0,
            federal_taxable_us_obligation_interest=3850.0, federal_exempt_non_kansas_municipal_interest=0.0,
            federal_excluded_kpers_contributions=0.0)
        cash = FundingInputs(
            cash_income=30000.0, required_spending=90000.0, hsa_paid=0.0, opening_tax_payable=0.0,
            taxable_available=200000.0, traditional_available=0.0, roth_available=0.0, mandatory=0.0, headroom=0.0,
            opening_traditional=0.0, basis_ratio=1.0, requested_conversion=0.0, order=1, conversion_allowed=False,
            opening_brokerage_basis=200000.0)
        return year_tax, income, cash

    def test_the_subset_is_scaled_by_the_share_kept_and_never_exceeds_the_interest(self) -> None:
        """Every sale from nothing to everything is priced: the subset stays within the interest, and is zero at a full sale."""
        year_tax, income, cash = self.year()
        facts = quote_facts(year_tax, income, cash)
        rng = random.Random(SEED + 3)
        for sale in (0.0, 0.01, 1.0, 66666.67, 199999.99, 200000.0, *(rng.uniform(0, 200000) for _ in range(2000))):
            split = _split(facts, sale, False)
            share = pooled_sale(200000.0, 200000.0, 1.0, sale, 0.0, 0.0).share
            taxed = expected_income(facts, sale)
            assert isinstance(taxed, KansasTaxInputs)
            self.assertEqual((split.share, split.interest), (share, taxed.investment_interest))
            self.assertEqual(taxed.federal_taxable_us_obligation_interest, 3850.0 * share)
            self.assertLessEqual(taxed.federal_taxable_us_obligation_interest, split.interest)
            full = quote(facts, sale, False)
            self.assertEqual(full.cash, quote_cash(facts, sale, False))
            self.assertEqual(full.tax, year_tax.evaluate(expected_income(facts, sale), 0.0, 0.0, 0.0))
            COUNTED['Kansas sales priced'] += 1
        sold_out = quote(facts, 200000.0, False).tax.kansas
        assert sold_out is not None
        self.assertEqual((_split(facts, 200000.0, False).share, quote(facts, 200000.0, False).interest), (0.0, 0.0))

    def test_the_search_funds_a_kansas_year_whose_interest_is_all_exempt(self) -> None:
        """The search prices every candidate without a refused subset, and the state taxes none of the interest kept."""
        year_tax, income, cash = self.year()
        result = solve_funding(year_tax, income, cash)
        self.assertEqual(result.status, 'Funded')
        self.assertTrue(0 < result.taxable_draw < 200000)
        assert result.tax.kansas is not None
        self.assertAlmostEqual(result.interest, 3850.0 * (200000 - result.taxable_draw) / 200000, places=9)
        # Kansas income leaves out the exempt interest that is still taxed federally.
        self.assertAlmostEqual(result.tax.kansas.kansas_agi, result.tax.agi - result.interest, places=9)


class RoomProxyTests(TestCase):
    """Bracket room is measured before any sale (the planning proxy), so the conversion cap does not follow the sale."""

    def test_the_conversion_cap_is_the_same_with_and_without_the_sale(self) -> None:
        """Design row 8: 500,000 of brokerage, 100,000 sold in the second order: the cap as at no sale, interest 7,700."""
        source = next(year for year in check.plan('x-or-joint-o2-conv')[1] if year.cash.order == 2)
        interest = 500000.0 * 0.01925
        cash = replace(source.cash, taxable_available=500000.0, basis_ratio=1.0, opening_brokerage_basis=500000.0,
                       traditional_available=20000.0, mandatory=0.0, headroom=20000.0, opening_traditional=300000.0,
                       requested_conversion=50000.0, conversion_allowed=True, roth_available=0.0)
        income = replace(source.income, investment_interest=interest, qualified_dividends=500000.0 * 0.01085)
        facts = quote_facts(source.tax, income, cash)
        a = facts.allocation
        unsold, sold = quote(facts, a.broker_low, True), quote(facts, a.broker_low + 100000.0, True)
        self.assertEqual((unsold.taxable_draw, sold.taxable_draw), (0.0, 100000.0))
        self.assertEqual(sold.conversion, unsold.conversion)
        self.assertEqual(sold.conversion, plain_draws(a, a.broker_low + 100000.0, True)[3])
        self.assertEqual((unsold.interest, round(sold.interest, 9)), (9625.0, 7700.0))
        self.assertLess(sold.tax.ordinary_before_ss, unsold.tax.ordinary_before_ss)


def sweep(facts: QuoteFacts) -> tuple[float, bool]:
    """Price every whole cent from nothing to capacity and return the first that pays, or the best failure."""
    capacity = facts.allocation.capacity
    last = int(Decimal(str(capacity)) * 100)
    best: tuple[float, float] | None = None
    for cent in range(last + 1):
        margin = quote_cash(facts, cent / 100, False).margin
        assert isinstance(margin, float)
        if margin >= 0:
            return cent / 100, True
        if best is None or margin > best[1]:
            best = (cent / 100, margin)
    assert best is not None
    return best[0], False


class CentSearchTests(TestCase):
    """The certified cent search against a sweep of every cent, where the fix changes the shape of tax and income.

    Since P-5 the certified cent search is the stage S3 copy (``funding_s3``); the walk is held
    to the whole-dollar legal set on these years in ``test_risk_funding_direct``.
    """

    def year(self, ordinary: float, interest: float, ratio: float, **cash: float) -> tuple[YearTax, TaxInputs, FundingInputs]:
        """Return a fictional year on the certified search: 2,000 of brokerage beside a fixed income."""
        year_tax, _, base = certified_cases()[0]
        return year_tax, TaxInputs(ordinary, investment_interest=interest), replace(
            base, cash_income=ordinary, taxable_available=2000.0, basis_ratio=ratio, opening_brokerage_basis=2000.0 * ratio,
            traditional_available=0.0, roth_available=0.0, mandatory=0.0, headroom=0.0, opening_traditional=0.0,
            requested_conversion=0.0, **cash)

    def compared(self, year_tax: YearTax, income: TaxInputs, cash: FundingInputs, targets: tuple[float, ...]) -> list[bool]:
        """Solve the year at spending levels that put the answer near each target draw; compare each with the sweep."""
        facts = quote_facts(year_tax, income, cash)
        funded = []
        for target in targets:
            at = quote_cash(facts, target, False)
            need = float(cash.required_spending) + float(at.margin)
            for nudge in (-0.004, 0.0, 0.004):
                asked = replace(cash, required_spending=need + nudge)
                result = funding_s3.solve_funding(year_tax, income, asked)
                draw, pays = sweep(quote_facts(year_tax, income, asked))
                self.assertEqual((result.requested_draw, result.status), (draw, 'Funded' if pays else 'Unfunded'),
                                 (target, nudge))
                funded.append(pays)
                COUNTED['cent searches equal to a sweep of every cent'] += 1
        return funded

    def test_tax_that_falls_and_then_rises_with_the_sale(self) -> None:
        """Sold at no basis with a large yield: the lost interest lowers tax until the gain reaches the 15% band."""
        year_tax, _, _ = certified_cases()[0]
        # At no sale the ordinary taxable income, interest included, is 300 below the 15% gains band.
        ordinary = year_tax.federal_deduction + year_tax._gains.floors[1] - 1300.0
        year_tax, income, cash = self.year(ordinary, 1000.0, 0.0, required_spending=ordinary)
        facts = quote_facts(year_tax, income, cash)
        taxes = [quote(facts, float(sale), False).tax.total_tax for sale in range(0, 2001, 100)]
        lowest = taxes.index(min(taxes))
        self.assertTrue(0 < lowest < len(taxes) - 1, 'the tax is lowest inside the range, not at either end')
        self.assertLess(taxes[lowest], min(taxes[0], taxes[-1]))
        funded = self.compared(year_tax, income, cash, (0.01, 150.0, lowest * 100.0, 900.0, 1500.0, 1999.99, 2000.0))
        self.assertIn(True, funded)
        unfunded = replace(cash, required_spending=ordinary + 5000.0)
        self.assertEqual((funding_s3.solve_funding(year_tax, income, unfunded).status, sweep(quote_facts(year_tax, income, unfunded))[1]),
                         ('Unfunded', False))

    def test_income_that_falls_through_a_state_cutoff(self) -> None:
        """Sold at cost: income only falls with the sale and crosses a California exemption step downward."""
        year_tax, base_income, _ = certified_cases()[0]
        cutoff = funding_requirements(year_tax, base_income, marketplace=False)[0].value
        year_tax, income, cash = self.year(cutoff - 100.0, 300.0, 1.0, required_spending=cutoff)
        facts = quote_facts(year_tax, income, cash)
        before, after = quote(facts, 0.0, False), quote(facts, 2000.0, False)
        self.assertTrue(before.tax.agi >= cutoff > after.tax.agi)
        crossing = next(cent / 100 for cent in range(200001) if quote_cash(facts, cent / 100, False).federal_agi < cutoff)
        self.compared(year_tax, income, cash, (0.01, crossing - 0.01, crossing, crossing + 0.01, 1500.0, 2000.0))

    def test_income_that_falls_below_the_marketplace_limit(self) -> None:
        """Sold at cost beside Marketplace cover: the sale takes income under four times the poverty line and the credit appears."""
        year_tax, base_income, base = certified_cases()[-1]
        limit = 4 * base.aca_fpl
        year_tax, income, cash = self.year(limit - 100.0, 300.0, 1.0, required_spending=limit, aca_fpl=base.aca_fpl,
                                           aca_actual=base.aca_actual, aca_benchmark=base.aca_benchmark)
        facts = quote_facts(year_tax, income, cash)
        self.assertEqual((quote(facts, 0.0, False).premium_credit > 0, quote(facts, 2000.0, False).premium_credit > 0),
                         (False, True))
        crossing = next(cent / 100 for cent in range(200001) if quote(facts, cent / 100, False).premium_credit > 0)
        funded = self.compared(year_tax, income, cash, (0.01, crossing - 0.01, crossing, crossing + 0.01, 2000.0))
        self.assertIn(True, funded)
        # A year only the credit can fund: the answer is the first cent that earns it.
        only_credit = replace(cash, required_spending=float(cash.required_spending) + float(
            quote_cash(facts, crossing, False).margin) - 1000.0)
        result = solve_funding(year_tax, income, only_credit)
        self.assertEqual((result.requested_draw, result.status), sweep(quote_facts(year_tax, income, only_credit))[:1] + ('Funded',))
        self.assertEqual(result.requested_draw, crossing)

    def test_an_oregon_marketplace_year_with_a_yielding_sale(self) -> None:
        """Oregon subtracts federal tax less the premium credit, so its tax rises as the credit falls.

        A fictional Oregon Joint year with Marketplace cover, 70,000 of other income and 5,000
        of brokerage paying 4% interest and 3% dividends. Federal tax exceeds the credit at
        every draw and the credit stays positive, so Oregon's subtraction (federal tax less
        the credit, up to its cap) is live: the year's Oregon tax exceeds the same year's with
        no credit by the credit times Oregon's 8.75% top rate. The floor (``workbook_cent_requests.tax_floor``)
        is at most the tax of every cent of each 100-cent interval inside each region the
        certified search would split the cents into (its structural draws and Marketplace
        cutoffs). The search stops within a cent below the sweep's first paying cent, with the
        same status. Oregon's shared rows take the released grid, not the certified search,
        so the solver asks the floor nothing here; that is asserted, so a change is seen.
        """
        cells = dict(check.plan('texas-example')[0].scenario.tax)
        cells['B219'] = 1
        year_tax = TaxTables.from_cells(cells, state_policy=OREGON_SHARED_POLICY).for_year(
            2028, .025, 1.025 ** 2, 'MFJ', 63, 63)

        def year(market: tuple[float, float, float]) -> tuple[TaxInputs, FundingInputs]:
            """Return the year's income and cash with one Marketplace record."""
            household = SharedHousehold(wages=0.0, primary_wages=0.0, deferral=0.0, hsa_contribution=0.0,
                                        other_income=70_000.0, account_owner=1, marketplace=market)
            return (TaxInputs(70_000.0, qualified_dividends=150.0, investment_interest=200.0, household=household),
                    FundingInputs(
                        cash_income=70_000.0, required_spending=64_000.0, hsa_paid=0.0, opening_tax_payable=0.0,
                        taxable_available=5000.0, traditional_available=0.0, roth_available=0.0, mandatory=0.0,
                        headroom=0.0, opening_traditional=0.0, basis_ratio=0.25, requested_conversion=0.0, order=1,
                        conversion_allowed=False, opening_brokerage_basis=1250.0, aca_actual=market[0],
                        aca_benchmark=market[1], aca_fpl=market[2]))

        income, cash = year((9_000.0, 9_000.0, 21_000.0))
        facts = quote_facts(year_tax, income, cash)
        no_credit = quote_facts(year_tax, *year((9_000.0, 0.0, 21_000.0)))
        for draw in (0.0, 2500.0, 5000.0):
            priced, unpriced = quote(facts, draw, False), quote(no_credit, draw, False)
            federal = priced.tax.total_tax - priced.tax.state_income_tax
            self.assertTrue(federal > priced.premium_credit > 0 == unpriced.premium_credit, draw)
            self.assertAlmostEqual(priced.tax.state_income_tax - unpriced.tax.state_income_tax,
                                   .0875 * priced.premium_credit, delta=.01, msg=draw)
        search = funding_s3._FundingSearch(year_tax, income, cash)
        self.assertIsInstance(funding_requirements(year_tax, income, marketplace=search.aca), LegacyGrid)
        cash_quotes = [quote_cash(facts, cent / 100, False) for cent in range(500001)]
        taxes = [priced.tax for priced in cash_quotes]
        regions = list(_regions(cash_quotes.__getitem__, 500000, (*search._structural_nodes(), cash.mandatory),
                                search._credit_cutoffs()))
        self.assertEqual(regions[-1][1], 500000)
        for left, right in regions:
            for low in range(left, right, 100):
                high = min(right, low + 100)
                self.assertLessEqual(tax_floor(facts, low / 100, high / 100, False), min(taxes[low:high + 1]), low)
                COUNTED['Oregon Marketplace floor intervals checked cent by cent'] += 1
        asked_floor: list[tuple[float, float]] = []

        def counted_floor(given: QuoteFacts, low: float, high: float, convert: bool) -> float:
            """Count the solver's floor requests."""
            asked_floor.append((low, high))
            return tax_floor(given, low, high, convert)

        for spending in (63_000.0, 63_900.0, 64_500.0, 65_500.0, 66_500.0, 67_000.0, 68_500.0):
            asked = replace(cash, required_spending=spending)
            with patch.object(workbook_cent_requests, 'tax_floor', counted_floor):
                result = funding_s3.solve_funding(year_tax, income, asked)
            draw, pays = sweep(quote_facts(year_tax, income, asked))
            self.assertEqual(result.status, 'Funded' if pays else 'Unfunded', spending)
            self.assertTrue(draw - 0.01 < result.requested_draw <= draw, (spending, result.requested_draw, draw))
            COUNTED['Oregon Marketplace searches within a cent of the sweep'] += 1
        self.assertEqual(asked_floor, [])
