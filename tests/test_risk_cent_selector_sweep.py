"""Hold the certified cent search to a sweep of every cent, where a sale with a yield bends the tax.

``funding_s3.select_funding_cent`` (the stage S3 search, a test-side copy since P-5) returns the first cent whose margin pays, or the
earliest best margin, while discarding intervals by an upper bound on their margin. Since
brokerage income follows the sale (H2), the tax on an interval can fall and then rise, so the
smaller end tax bounds it only while the tax rises by no more than the cash drawn. The search
now asks ``workbook_cent_requests.tax_floor`` before it discards an interval of a year with a yield.

Invariants checked here:

C1. Every recorded year the certified search would run is swept cent by cent and the search
    returns the sweep's answer. None does today; the count is printed.
C2. The constructed certified years of ``test_risk_quote_pure`` (no yield) do the same.
C3. 240 constructed California and Marketplace years with a yielding sale near a tax jump
    or kink: 180 near an exemption step, the start of the 15% gains band or four times the
    poverty line, at spending that puts the answer near a seeded target cent; 60 on charts
    with a 250% band (nonnegative, so certified) whose margin peaks just before a halving
    point of the search, falls and climbs back to just below the peak. The search returns
    the first paying cent of a sweep of every cent, or the earliest best margin and Unfunded.
C4. With the floor taken away, the search misses the answer in some of the peaked years
    (it reports the full sale as the best, Unfunded, where an earlier cent pays): the floor
    is what makes C3 hold.
C5. ``workbook_cent_requests.tax_floor`` is at most the tax of every cent of 20 seeded intervals in each
    constructed year.
C6. 40 constructed years whose yield is dividends alone (no recorded year has one), near the
    same jumps and kinks: the search returns the sweep's answer, the search is given the
    floor, and the floor bounds every cent of seeded intervals. Dividends and the gain are
    taxed on the one stack, which moves one way with the sale, so on these charts the tax is
    monotone over the whole brokerage range; that is checked dollar by dollar and counted.

All data is fictional.
"""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import replace
from decimal import Decimal
from typing import Any
from unittest import TestCase
from unittest.mock import patch

import funding_s3
import schedule_cases
from funding_s3 import select_funding_cent, solve_funding
from risk_engine import funding
from risk_engine.funding import FundingInputs
from risk_engine.funding_domain import Money
from risk_engine import workbook_cent_requests
from risk_engine.quote import QuoteFacts, _split, quote_cash, quote_facts
from risk_engine.tax import TaxInputs, YearTax
from risk_engine.workbook_cent_requests import LegacyGrid, funding_requirements, tax_floor
from risk_engine.tax_charts import _Brackets
from test_risk_quote_pure import certified_cases

SEED = 20261217
YEARS = 240
STEEP = 60
COUNTED: Counter[str] = Counter()


def tearDownModule() -> None:
    """Say how many searches and cents were compared, so a run that compared nothing cannot pass unnoticed."""
    print('\ncent selector sweep: ' + ', '.join(f'{count} {name}' for name, count in sorted(COUNTED.items())))


def sweep(facts: QuoteFacts, convert: bool = False) -> tuple[float, bool]:
    """Price every whole cent from nothing to capacity; return the first that pays, or the earliest best."""
    last = int(Decimal(str(facts.allocation.capacity)) * 100)
    best: tuple[float, float] | None = None
    for cent in range(last + 1):
        margin = float(quote_cash(facts, cent / 100, convert).margin)
        COUNTED['cents swept'] += 1
        if margin >= 0:
            return cent / 100, True
        if best is None or margin > best[1]:
            best = (cent / 100, margin)
    assert best is not None
    return best[0], False


def certified(year_tax: YearTax, income: TaxInputs) -> bool:
    """Say whether a year takes the certified cent search."""
    return not isinstance(funding_requirements(year_tax, income, marketplace=False), LegacyGrid)


def peaked(year_tax: YearTax, floor: float, width: float) -> YearTax:
    """Return the year with charts at 30% below a taxable ``floor``, 250% for ``width`` above it, then 30% again.

    The gains chart is 0% below the floor and 250% above, and the ordinary chart caps it, so
    the gains rate follows the ordinary one above the band. Every rate is nonnegative and the
    gains rates ascend, so the certified search takes the year.
    """
    return replace(year_tax, _ordinary=_Brackets.from_slopes((0.0, floor, floor + width), (0.3, 2.2, -2.2)),
                   _gains=_Brackets.from_slopes((0.0, floor), (0.0, 2.5)))


def peak_year(rng: random.Random, number: int) -> tuple[str, YearTax, TaxInputs, FundingInputs]:
    """Return a year whose margin peaks just before a halving point of the search, falls, then climbs back.

    All proceeds are gain and the interest yield is high, so the lost interest lowers the tax
    until the income reaches the 250% band; there the margin falls, and above the band it
    climbs to a seeded amount just below the peak at full sale. Spending puts the peak at or
    just above zero, or just below it.
    """
    base_tax, _, base_cash = certified_cases()[0]
    value = float(rng.randrange(100, 301))
    yields = rng.uniform(0.2, 0.5)
    interest = round(value * yields, 2)
    ordinary = base_tax.federal_deduction + 20_000.0 - interest
    income = TaxInputs(ordinary, investment_interest=interest)
    cash = replace(base_cash, cash_income=ordinary, required_spending=ordinary, taxable_available=value,
                   basis_ratio=0.0, opening_brokerage_basis=0.0, traditional_available=0.0, roth_available=0.0,
                   mandatory=0.0, headroom=0.0, opening_traditional=0.0, requested_conversion=0.0,
                   conversion_allowed=False)
    halving = value * rng.choice((0.5, 0.25, 0.75, 0.375, 0.625)) - rng.uniform(0.005, 0.5)
    floor = 20_000.0 + (1.0 - interest / value) * halving
    below = rng.uniform(0.002, 0.03)
    near = range(max(0, round(halving * 100) - 100), round(halving * 100) + 100)

    def shaped(width: float) -> tuple[YearTax, float, float]:
        """Return the year with a band of ``width``, its peak margin and how far the full sale falls short of it."""
        year_tax = peaked(base_tax, floor, width)
        facts = quote_facts(year_tax, income, cash)
        peak = max(float(quote_cash(facts, cent / 100, False).margin) for cent in near)
        return year_tax, peak, float(quote_cash(facts, value, False).margin) - peak

    narrow, wide = 0.01, value
    for _ in range(50):
        middle = (narrow + wide) / 2
        if shaped(middle)[2] > -below:
            narrow = middle
        else:
            wide = middle
    year_tax, peak, _ = shaped(narrow)
    need = ordinary + peak + rng.choice((-0.003, -0.001, 0.0, 0.0005))
    return f'peak {number}', year_tax, income, replace(cash, required_spending=need)


def constructed() -> list[tuple[str, YearTax, TaxInputs, FundingInputs]]:
    """Return the seeded years of C3: brokerage only, a yield, income near a jump or kink, and a target."""
    rng = random.Random(SEED)
    plain_tax, plain_income, plain_cash = certified_cases()[0]
    credit_tax, _, credit_cash = certified_cases()[-1]
    exemption = funding_requirements(plain_tax, plain_income, marketplace=False)
    years = []
    for number in range(YEARS):
        value = round(rng.uniform(80.0, 300.0), 2)
        ratio = rng.choice((0.0, 0.2, 0.5, 0.9, 1.0, 1.4))
        interest = round(value * rng.uniform(0.005, 0.5), 2)
        dividends = round(value * rng.choice((0.0, rng.uniform(0.0, 0.3))), 2)
        if number < STEEP:
            years.append(peak_year(rng, number))
            continue
        kind = rng.choice(('exemption', 'gains band', 'marketplace'))
        year_tax, cash = plain_tax, plain_cash
        offset = rng.uniform(-value, value)
        if kind == 'exemption':
            ordinary = rng.choice(exemption).value + offset - interest - dividends
        elif kind == 'gains band':
            ordinary = year_tax.federal_deduction + year_tax._gains.floors[1] + offset - interest - dividends
        else:
            year_tax, cash = credit_tax, credit_cash
            ordinary = 4 * credit_cash.aca_fpl + offset - interest - dividends
        income = TaxInputs(ordinary, investment_interest=interest, qualified_dividends=dividends)
        cash = replace(cash, cash_income=ordinary, required_spending=ordinary, taxable_available=value,
                       basis_ratio=ratio, opening_brokerage_basis=value * ratio, traditional_available=0.0,
                       roth_available=0.0, mandatory=0.0, headroom=0.0, opening_traditional=0.0,
                       requested_conversion=0.0, conversion_allowed=False)
        facts = quote_facts(year_tax, income, cash)
        if rng.random() < 0.1:
            need = ordinary + value * 3      # more than any draw can pay
        else:
            target = round(rng.uniform(0.0, value), 2)
            need = ordinary + float(quote_cash(facts, target, False).margin) + rng.choice((-0.004, 0.0, 0.004))
        years.append((f'{kind} {number}', year_tax, income, replace(cash, required_spending=need)))
    return years


DIVIDEND_YEARS = 40


def dividend_only() -> list[tuple[str, YearTax, TaxInputs, FundingInputs]]:
    """Return the seeded years of C6: brokerage only, a yield of dividends alone, income near a jump or kink."""
    rng = random.Random(SEED + 2)
    plain_tax, plain_income, plain_cash = certified_cases()[0]
    credit_tax, _, credit_cash = certified_cases()[-1]
    exemption = funding_requirements(plain_tax, plain_income, marketplace=False)
    years = []
    for number in range(DIVIDEND_YEARS):
        value = round(rng.uniform(80.0, 300.0), 2)
        ratio = rng.choice((0.0, 0.2, 0.5, 0.9, 1.0, 1.4))
        dividends = round(value * rng.uniform(0.005, 0.5), 2)
        kind = rng.choice(('exemption', 'gains band', 'marketplace'))
        year_tax, cash = plain_tax, plain_cash
        offset = rng.uniform(-value, value)
        if kind == 'exemption':
            ordinary = rng.choice(exemption).value + offset - dividends
        elif kind == 'gains band':
            ordinary = year_tax.federal_deduction + year_tax._gains.floors[1] + offset - dividends
        else:
            year_tax, cash = credit_tax, credit_cash
            ordinary = 4 * credit_cash.aca_fpl + offset - dividends
        income = TaxInputs(ordinary, investment_interest=0.0, qualified_dividends=dividends)
        cash = replace(cash, cash_income=ordinary, required_spending=ordinary, taxable_available=value,
                       basis_ratio=ratio, opening_brokerage_basis=value * ratio, traditional_available=0.0,
                       roth_available=0.0, mandatory=0.0, headroom=0.0, opening_traditional=0.0,
                       requested_conversion=0.0, conversion_allowed=False)
        facts = quote_facts(year_tax, income, cash)
        target = round(rng.uniform(0.0, value), 2)
        need = ordinary + float(quote_cash(facts, target, False).margin) + rng.choice((-0.004, 0.0, 0.004))
        years.append((f'dividends {kind} {number}', year_tax, income, replace(cash, required_spending=need)))
    return years


def without_floor(*args: Any, **options: Any) -> tuple[Money, Money, bool]:
    """Run the cent search with the end bound alone, as before the floor."""
    return select_funding_cent(*args, **{**options, 'tax_floor': None})


class CentSelectorSweepTests(TestCase):
    """The certified search equals a sweep of every cent of its window."""

    def check(self, where: str, year_tax: YearTax, income: TaxInputs, cash: FundingInputs) -> bool:
        """Assert the search returns the sweep's answer and say whether the year pays."""
        result = solve_funding(year_tax, income, cash)
        facts = quote_facts(year_tax, income, cash)
        passes = (True, False) if facts.conversion else (False,)
        draw, pays = sweep(facts, passes[0])
        if not pays and len(passes) == 2:
            draw, pays = sweep(facts, False)
        self.assertEqual((result.requested_draw, result.status), (draw, 'Funded' if pays else 'Unfunded'), where)
        COUNTED['cent searches equal to a sweep of every cent'] += 1
        return pays

    def test_recorded_years_on_the_certified_search(self) -> None:
        """C1: every recorded year the certified search would take; none does today."""
        for year in schedule_cases.all_years():
            if year.facts.ownership is None and certified(year.tax, year.income):
                COUNTED['recorded years on the certified search'] += 1
                self.check(f'{year.household} {year.year}', year.tax, year.income, year.cash)
        COUNTED['recorded years on the certified search'] += 0   # printed even when none

    def test_constructed_certified_years_without_a_yield(self) -> None:
        """C2: the certified years ``test_risk_quote_pure`` builds."""
        for number, (year_tax, income, cash) in enumerate(certified_cases()):
            self.assertTrue(certified(year_tax, income))
            self.check(f'certified case {number}', year_tax, income, cash)
            COUNTED['certified cases without a yield'] += 1

    def test_yielding_sales_near_a_jump_or_kink(self) -> None:
        """C3 and C4: the search equals the sweep; without the floor it does not, in some years."""
        missed: list[str] = []
        kinds: Counter[str] = Counter()
        for where, year_tax, income, cash in constructed():
            self.assertTrue(certified(year_tax, income), where)
            facts = quote_facts(year_tax, income, cash)
            taxes = [draw_tax(facts, cent / 100)
                     for cent in range(0, int(cash.taxable_available * 100) + 1, 100)]
            if min(taxes) < min(taxes[0], taxes[-1]):
                COUNTED['constructed years whose tax is lowest inside the range'] += 1
            pays = self.check(where, year_tax, income, cash)
            kinds[f'{where.split()[0]} {"funded" if pays else "unfunded"}'] += 1
            with patch.object(workbook_cent_requests, 'select_funding_cent', without_floor):
                alone = solve_funding(year_tax, income, cash)
            if alone.requested_draw != solve_funding(year_tax, income, cash).requested_draw:
                missed.append(where)
        COUNTED['constructed years with a yielding sale'] += YEARS
        COUNTED.update({f'constructed years: {kind}': count for kind, count in kinds.items()})
        COUNTED['constructed years the end bound alone gets wrong'] += len(missed)
        self.assertTrue(missed, 'no constructed year shows the end bound alone missing the first paying cent')
        self.assertTrue(all(where.startswith('peak') for where in missed), missed)


    def test_a_yield_of_dividends_alone(self) -> None:
        """C6: the search equals the sweep, is given the floor, and the tax is monotone over the range."""
        given: list[bool] = []

        def watched(*args: Any, **options: Any) -> tuple[Money, Money, bool]:
            """Note whether the search was given the floor, then search."""
            given.append(options.get('tax_floor') is not None)
            return select_funding_cent(*args, **options)

        for where, year_tax, income, cash in dividend_only():
            self.assertTrue(certified(year_tax, income), where)
            pays = self.check(where, year_tax, income, cash)
            COUNTED[f'dividend-only years {"funded" if pays else "unfunded"}'] += 1
            given.clear()
            with patch.object(workbook_cent_requests, 'select_funding_cent', watched):
                solve_funding(year_tax, income, cash)
            self.assertTrue(given and all(given), where)
            facts = quote_facts(year_tax, income, cash)
            taxes = [draw_tax(facts, cent / 100)
                     for cent in range(0, int(cash.taxable_available * 100) + 1, 100)]
            steps = [later - earlier for earlier, later in zip(taxes, taxes[1:])]
            self.assertTrue(all(step >= 0 for step in steps) or all(step <= 0 for step in steps), where)
            COUNTED['dividend-only years whose tax is monotone over the range'] += 1


def draw_tax(facts: QuoteFacts, draw: float) -> float:
    """Return the tax of one draw: of the income of what is kept, the traditional draw, the conversion and the gain."""
    split = _split(facts, draw, False)
    return facts.tax.cash_tax_and_income(facts.income, split.traditional, split.conversion, split.realized,
                                         interest=split.interest, dividends=split.dividends, share=split.share)[0]


class TaxFloorTests(TestCase):
    """C5: the floor bounds the tax of every cent between its two draws."""

    def test_the_floor_is_at_most_the_tax_of_every_cent_between(self) -> None:
        """Twenty seeded intervals of up to 2,000 cents in each constructed year."""
        rng = random.Random(SEED + 1)
        for where, year_tax, income, cash in constructed():
            facts = quote_facts(year_tax, income, cash)
            last = int(Decimal(str(facts.allocation.capacity)) * 100)
            for _ in range(20):
                low = rng.randrange(0, last + 1)
                high = min(last, low + rng.randrange(0, 2001))
                floor = tax_floor(facts, low / 100, high / 100, False)
                lowest = min(float(quote_cash(facts, cent / 100, False).tax) for cent in range(low, high + 1))
                self.assertLessEqual(floor, lowest, (where, low, high))
                COUNTED['floor intervals checked cent by cent'] += 1

    def test_the_floor_bounds_a_yield_of_dividends_alone(self) -> None:
        """C6: twenty seeded intervals in each dividend-only year."""
        rng = random.Random(SEED + 3)
        for where, year_tax, income, cash in dividend_only():
            facts = quote_facts(year_tax, income, cash)
            last = int(Decimal(str(facts.allocation.capacity)) * 100)
            for _ in range(20):
                low = rng.randrange(0, last + 1)
                high = min(last, low + rng.randrange(0, 2001))
                floor = tax_floor(facts, low / 100, high / 100, False)
                lowest = min(float(quote_cash(facts, cent / 100, False).tax) for cent in range(low, high + 1))
                self.assertLessEqual(floor, lowest, (where, low, high))
                COUNTED['dividend-only floor intervals checked cent by cent'] += 1
