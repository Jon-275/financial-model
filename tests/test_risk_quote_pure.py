"""Hold the quote to its four rules on every recorded year.

Q1: a quote depends only on its arguments and leaves the facts as they were.
Q2: the cash a selection scores is exactly the cash of the full quote.
Q3: every figure of a posted funding result is the winning quote's own figure.
Q4: the premium credit has one source; a second copy that differs is refused.
"""

from __future__ import annotations

from collections import Counter
from copy import deepcopy
from dataclasses import FrozenInstanceError, fields, replace
from decimal import Decimal
from math import copysign
from unittest import TestCase

import schedule_cases
from risk_engine.california_exemption import CaliforniaExemptionPolicy
import funding_s3
from funding_s3 import _FundingSearch
from risk_engine.funding import FundingInputs, FundingResult, solve_funding
from risk_engine.quote import Quote, QuoteFacts, post, quote, quote_cash, quote_facts
from risk_engine.workbook_cent_requests import LegacyGrid, funding_requirements
from risk_engine.tax import TaxInputs, YearTax
from test_risk_tax_funding import joint_2027

COUNTED: Counter[str] = Counter()


def tearDownModule() -> None:
    """Say how much was compared, so a run that compared nothing cannot pass unnoticed."""
    print('\nquote rules: ' + ', '.join(f'{count} {name}' for name, count in sorted(COUNTED.items())))


def certified_cases() -> list[tuple[YearTax, TaxInputs, FundingInputs]]:
    """Return fictional years that take the certified cent search: none of the recorded years does."""
    joint = joint_2027()
    year = replace(joint, tax_year=2026,
                   state=replace(joint.state, exemption=CaliforniaExemptionPolicy(2026, 'MFJ', personal=2)))
    cash = FundingInputs(
        cash_income=521551, required_spending=374172.59, hsa_paid=0, opening_tax_payable=0,
        taxable_available=0, traditional_available=11, roth_available=0, mandatory=0,
        headroom=100, opening_traditional=100, basis_ratio=0, requested_conversion=25,
        order=1, conversion_allowed=False)
    cases = [(year, TaxInputs(521551), replace(cash, order=order, conversion_allowed=allowed, required_spending=need))
             for order in (1, 2) for allowed in (False, True) for need in (374172.59, 374173.0)]
    cases.append((year, TaxInputs(521560, opening_ca_loss=2),
                  replace(cash, taxable_available=10, roth_available=2, mandatory=2, headroom=5, order=2,
                          basis_ratio=.75)))
    cases.append((year, TaxInputs(521551), replace(cash, aca_fpl=130390.375, aca_actual=65000,
                                                   aca_benchmark=100000, required_spending=420869.15)))
    return cases


def winner_of(facts: QuoteFacts, result: FundingResult) -> Quote:
    """Return the quote a result was posted from: its draw, in the pass whose conversion it shows."""
    passes = (True, False) if facts.conversion else (False,)
    for convert in passes:
        candidate = quote(facts, result.requested_draw, convert)
        if candidate.conversion == result.conversion:
            return candidate
    raise AssertionError('No conversion pass gives the posted conversion.')


class RepeatedCallTests(TestCase):
    """Q1 and Q2 on every recorded year, both conversion passes."""

    def test_a_quote_repeats_and_leaves_its_facts_unchanged(self) -> None:
        """Mandatory, middle and capacity draws, twice each with other draws between, equal with ``==``."""
        for year in schedule_cases.all_years():
            facts = year.facts
            before = deepcopy(facts)
            a = facts.allocation
            draws = (0.0, a.mandatory, (a.mandatory + a.capacity) / 2, a.capacity)
            for convert in (False, True):
                first = [(quote(facts, draw, convert), quote_cash(facts, draw, convert)) for draw in draws]
                again = [(quote(facts, draw, convert), quote_cash(facts, draw, convert)) for draw in reversed(draws)]
                self.assertEqual(first, again[::-1], (year.household, year.year))
                for full, cash in first:
                    self.assertEqual(cash, full.cash, (year.household, year.year, full.draw))
                    self.assertEqual(type(cash.margin), type(full.cash.margin))
                    COUNTED['quotes repeated and equal to their cash quote'] += 1
            self.assertEqual(facts, before, (year.household, year.year))
            self.assertEqual(facts, year.facts)
            COUNTED['years'] += 1

    def test_the_facts_and_the_search_cannot_be_written_to(self) -> None:
        """The facts are frozen and the search holds nothing else."""
        year = schedule_cases.years('texas-example')[0]
        facts = year.facts
        for field in fields(facts):
            with self.assertRaises(FrozenInstanceError):
                setattr(facts, field.name, None)
        search = _FundingSearch(year.tax, year.income, year.cash)
        self.assertEqual(_FundingSearch.__slots__, ('facts', 'allocation'))
        self.assertIs(search.allocation, search.facts.allocation)
        for name in ('capacity', 'broker_low', 'broker_high', 'traditional_high', 'missouri_quote', 'ownership',
                     'cash', 'income', 'tax', 'aca', 'conversion', 'gain_share', 'extra'):
            with self.assertRaises(AttributeError):
                setattr(search, name, 0.0)

    def test_a_search_that_is_written_to_still_prices_the_facts(self) -> None:
        """Replacing the search's named draw split changes no quote: the quote reads the facts only."""
        year = next(year for year in schedule_cases.years('texas-example') if year.result.requested_draw > 0)
        search = _FundingSearch(year.tax, year.income, year.cash)
        before = search._score(year.result.requested_draw, False)
        search.allocation = replace(search.allocation, taxable=0.0, traditional=0.0, roth=0.0, capacity=0.0)
        self.assertEqual(search._score(year.result.requested_draw, False), before)
        self.assertEqual(search.solve(False), funding_s3.solve_funding(year.tax, year.income, year.cash))

    def test_the_quote_prices_the_facts_it_is_given(self) -> None:
        """Exact-decimal money without owners is turned to floats once, in the facts, and the caller's record is kept."""
        year = next(year for year in schedule_cases.years('texas-example') if year.result.requested_draw > 0)
        exact = replace(year.cash, cash_income=Decimal(str(year.cash.cash_income)),
                        required_spending=Decimal(str(year.cash.required_spending)))
        facts = quote_facts(year.tax, year.income, exact)
        self.assertIsInstance(exact.cash_income, Decimal)
        self.assertEqual((type(facts.cash.cash_income), type(facts.cash.required_spending)), (float, float))
        self.assertEqual(facts, year.facts)
        draw = year.result.requested_draw
        self.assertEqual(quote(facts, draw, False), quote(year.facts, draw, False))
        self.assertEqual(solve_funding(year.tax, year.income, exact), year.result)
        dearer = quote_facts(year.tax, year.income, replace(year.cash, required_spending=year.cash.required_spending + 100))
        self.assertEqual(quote_cash(dearer, draw, False).margin, quote_cash(year.facts, draw, False).margin - 100)

    def test_a_margin_of_nothing_is_a_positive_zero(self) -> None:
        """Every cash amount a negative zero: the released arithmetic posts a plain zero, and so does the quote."""
        year = schedule_cases.years('audit-age-all')[0]
        nothing = replace(year.cash, cash_income=-0.0, required_spending=0.0, hsa_paid=-0.0, opening_tax_payable=0.0,
                          taxable_available=-0.0, traditional_available=-0.0, roth_available=-0.0, mandatory=-0.0,
                          opening_traditional=0.0)
        margin = quote_cash(quote_facts(year.tax, TaxInputs(0.0), nothing), 0.0, False).pre_tax_margin
        self.assertEqual((margin, copysign(1.0, margin)), (0.0, 1.0))

    def test_a_pooled_sale_realizes_the_share_of_proceeds_above_basis(self) -> None:
        """Brokerage sold 1,000 at a basis ratio of 0.75: the realized gain is 250."""
        year = schedule_cases.years('audit-age-all')[0]
        cash = replace(year.cash, taxable_available=1000.0, traditional_available=0.0, roth_available=0.0,
                       mandatory=0.0, basis_ratio=0.75)
        priced = quote(quote_facts(year.tax, year.income, cash), 1000.0, False)
        self.assertEqual((priced.taxable_draw, priced.realized_gain, priced.sales), (1000.0, 250.0, ()))


class QuoteEqualsPostTests(TestCase):
    """Q3: the posted result carries the winning quote's figures, compared with ``==``."""

    def check(self, tax: YearTax, income: TaxInputs, cash: FundingInputs, exact: bool, where: object) -> FundingResult:
        """Solve a year twice and compare every posted figure with the winning quote."""
        result = solve_funding(tax, income, cash, exact=exact)
        self.assertEqual(solve_funding(tax, income, cash, exact=exact), result, where)
        facts = quote_facts(tax, income, cash)
        winner = winner_of(facts, result)
        self.assertEqual(post(winner, result.lower_draw, result.status), result, where)
        self.assertEqual(
            (result.requested_draw, result.taxable_draw, result.traditional_draw, result.roth_draw, result.conversion,
             result.realized_gain, result.premium_credit, result.margin, result.tax, result.brokerage_sales,
             result.state_income, result.exact_tax_due),
            (winner.draw, winner.taxable_draw, winner.traditional_draw, winner.roth_draw, winner.conversion,
             winner.realized_gain, winner.premium_credit, winner.cash.margin, winner.tax, winner.sales,
             winner.state_income, winner.exact_tax_due), where)
        self.assertEqual(result.margin, quote_cash(facts, winner.draw, winner.convert).margin, where)
        self.assertEqual(result.total_tax, winner.cash.tax, where)
        return result

    def test_every_recorded_year_posts_its_winning_quote(self) -> None:
        """All recorded years, as the engine asked them and with the conversion kept (``exact=True``)."""
        for year in schedule_cases.all_years():
            where = (year.household, year.year)
            facts = year.facts
            requirements = funding_requirements(year.tax, year.income, marketplace=facts.marketplace)
            COUNTED['recorded years on the legacy search' if isinstance(requirements, LegacyGrid)
                    else 'recorded years on the certified search'] += 1
            self.assertEqual(self.check(year.tax, year.income, year.cash, year.exact, where), year.result, where)
            kept = self.check(year.tax, year.income, year.cash, True, where)
            COUNTED['results posted from their quote'] += 2
            COUNTED['years with a conversion kept by exact=True'] += kept.conversion > 0
            COUNTED['years with a premium credit'] += year.result.premium_credit > 0

    def test_certified_years_post_their_winning_quote(self) -> None:
        """Constructed California years on the cent search, regular and with the conversion kept."""
        for tax, income, cash in certified_cases():
            facts = quote_facts(tax, income, cash)
            self.assertNotIsInstance(funding_requirements(tax, income, marketplace=facts.marketplace), LegacyGrid)
            for exact in (False, True):
                result = self.check(tax, income, cash, exact, (cash, exact))
                self.assertIn(result.status, ('Funded', 'Unfunded'))
                COUNTED['certified results posted from their quote'] += 1

    def test_the_released_grid_search_stays_callable_and_unchanged(self) -> None:
        """The grid and bisection give the stage S3 draw and lower bound on every recorded year.

        Since P-5 the recorded years are solved by the walk, so the S3 answer is the test-side
        copy's own ``solve_funding`` (the grid and bisection, then the certified cent search).
        """
        for year in schedule_cases.all_years():
            search = _FundingSearch(year.tax, year.income, year.cash)
            convert = search.conversion
            selected = search._legacy_selection(convert)
            if not selected.funded and convert:
                selected = search._legacy_selection(False)
            released = funding_s3.solve_funding(year.tax, year.income, year.cash, exact=year.exact)
            self.assertEqual((selected.draw, selected.lower), (released.requested_draw, released.lower_draw),
                             (year.household, year.year))
            COUNTED['grid selections equal to the record'] += 1
        for tax, income, cash in certified_cases():
            search = _FundingSearch(tax, income, cash)
            self.assertIsInstance(search._legacy_selection(False).funded, bool)
            COUNTED['grid selections callable on certified years'] += 1


class OneCreditSourceTests(TestCase):
    """Q4: the credit in the state tax and the credit in the cash are one number."""

    def test_the_state_quote_and_the_cash_price_the_same_credit(self) -> None:
        """Wherever a shared state quote holds Marketplace amounts, its credit equals the posted one."""
        for year in schedule_cases.all_years():
            household = year.income.household
            if household is None:
                COUNTED['years with no second copy of the Marketplace amounts'] += 1
                continue
            winner = winner_of(year.facts, year.result)
            self.assertEqual(year.tax.premium_credit(winner.tax.aca_magi, *household.marketplace),
                             winner.premium_credit, (year.household, year.year))
            COUNTED['years where both credit sources agree'] += 1
            COUNTED['of which with a credit above zero'] += winner.premium_credit > 0

    def test_a_second_copy_that_differs_is_refused(self) -> None:
        """Changing either copy of the benchmark premium by a dollar raises before any quote."""
        year = next(year for year in schedule_cases.all_years()
                    if year.income.household is not None and year.result.premium_credit > 0)
        household = year.income.household
        assert household is not None
        actual, benchmark, poverty = household.marketplace
        with self.assertRaisesRegex(ValueError, 'Marketplace amounts'):
            quote_facts(year.tax, year.income, replace(year.cash, aca_benchmark=benchmark + 1))
        other = replace(year.income, household=replace(household, marketplace=(actual, benchmark + 1, poverty)))
        with self.assertRaisesRegex(ValueError, 'Marketplace amounts'):
            solve_funding(year.tax, other, year.cash)
        self.assertEqual(solve_funding(year.tax, year.income, year.cash), year.result)

    def test_cash_facts_without_marketplace_amounts_are_not_compared(self) -> None:
        """The one exemption, named: all three cash amounts zero. The cash then carries no credit."""
        year = next(year for year in schedule_cases.all_years()
                    if year.income.household is not None and year.result.premium_credit > 0)
        bare = replace(year.cash, aca_actual=0.0, aca_benchmark=0.0, aca_fpl=0.0)
        facts = quote_facts(year.tax, year.income, bare)
        self.assertFalse(facts.marketplace)
        self.assertEqual(quote(facts, year.result.requested_draw, False).premium_credit, 0.0)
        COUNTED['exemptions from the one-source check (cash amounts all zero)'] += 1
