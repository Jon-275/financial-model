"""Independently reprice the three Oregon Joint cash edges."""

from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from unittest import TestCase

from risk_engine.oregon_actual_paths import DatedCash, settle_oregon_path
from risk_engine.tax import TaxTables
import test_risk_oregon_variable_cpi as fixtures


def direct_margin(
    request: Fraction, dated: DatedCash, brokerage: Fraction, ira: Fraction, price: Fraction,
    federal_index: Fraction, fpl: Fraction, year: int,
) -> tuple[Fraction, Fraction, Fraction, Fraction]:
    """Price the known Joint first federal and third state brackets directly."""
    broker_draw = min(request, brokerage)
    ira_draw = min(ira, request - broker_draw)
    ordinary = Fraction(dated.ordinary) * price
    magi = ordinary + ira_draw
    ratio = magi / fpl
    assert Fraction('1.33') < ratio < 2
    low, high, lower_rate, upper_rate = (
        ('1.33', '1.50', '.0323', '.043') if ratio < Fraction('1.5') else ('1.5', '2', '.043', '.0678')
    )
    band_low, band_high, rate_low, rate_high = map(Fraction, (low, high, lower_rate, upper_rate))
    contribution = magi * (rate_low + (rate_high - rate_low) * (ratio - band_low) / (band_high - band_low))
    aca = min(Fraction(dated.actual_covered_premium) * price, Fraction(dated.benchmark_premium) * price - contribution)
    federal_taxable = max(Fraction(0), magi - 33200 * federal_index)
    assert federal_taxable < 25600 * federal_index and magi < 144700 * federal_index
    federal = federal_taxable / 10
    assert aca > federal and magi < 200000
    deduction, lower, base, exemptions = (5820, 22800, 1357, 526) if year == 2027 else (6015, 23600, 1405, 544)
    taxable = magi - deduction
    assert lower < taxable < 250000
    after_exemptions = base + (taxable - lower) * Fraction('.0875') - exemptions
    retirement = ira_draw * Fraction('.09')
    assert retirement < after_exemptions and ira_draw < 15000 - max(Fraction(0), magi - 30000)
    tax = federal + after_exemptions - retirement
    margin = ordinary + broker_draw + ira_draw + aca - Fraction(dated.required_spending) * price - tax
    return margin, tax, broker_draw, ira_draw


class OregonRationalMarginTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Reuse the common generator with the approved Joint cash plan."""
        cls.fixture = fixtures.OregonVariableCpiTests()
        cls.fixture.setUpClass()
        cls.plan, _ = cls.fixture.fixture.plan('MFJ')

    def test_three_seeds_clear_at_the_independently_proved_cent(self) -> None:
        """Compare both years, both adjacent draws, exact tax and carried balances."""
        for trial_id, draws in ((388, ('2576.06', '837.05')), (687, ('2865.40', '841.66')),
                                (876, ('2869.98', '796.78'))):
            with self.subTest(trial_id=trial_id):
                market = self.fixture.observe(self.plan, trial_id - 1)
                rows = self.fixture.settle(self.plan, market)
                brokerage, ira = Fraction(self.plan.opening_brokerage), Fraction(self.plan.opening_ira)
                price = Fraction(1)
                for elapsed, (period, row, dated, dollars) in enumerate(
                    zip(market, rows, self.plan.dated_cash, draws, strict=True),
                ):
                    price *= 1 + Fraction(period.inflation)
                    fpl = 21640 * (1 + Fraction(market[0].inflation) if elapsed else Fraction(1))
                    fed_factor = 1 + Fraction(period.inflation) if elapsed else Fraction(1)
                    request = Fraction(dollars)
                    previous = direct_margin(request - Fraction('.01'), dated, brokerage, ira, price,
                                             fed_factor, fpl, row.year)
                    selected = direct_margin(request, dated, brokerage, ira, price, fed_factor, fpl, row.year)
                    margin, tax, broker_draw, ira_draw = selected
                    self.assertLess(previous[0], 0)
                    self.assertGreater(margin, 0)
                    self.assertEqual(row.funding.requested_draw, float(request))
                    self.assertEqual(row.quote.exact_tax_due, tax)
                    self.assertEqual(row.funding.margin, float(margin))
                    self.assertEqual(row.quote.exact_traditional_draw, ira_draw)
                    brokerage += margin - broker_draw
                    ira = (ira - ira_draw) * (1 + Fraction(period.returns[1]))
                    self.assertEqual(row.closing_brokerage, brokerage)
                    self.assertEqual(row.closing_ira, ira)

    def test_unverified_federal_amount_does_not_unlock_near_zero_margin(self) -> None:
        """Alter the unused AMT exemption and require the past uncertainty refusal."""
        tables = self.fixture.fixture.tables
        old = tables._cells['B235']
        modified = TaxTables.from_cells(tables._cells | {'B235': old + 1}, state_policy=tables.state_policy)
        market = self.fixture.observe(self.plan, 387)
        with self.assertRaisesRegex(ValueError, '2027 sampled inflation cannot certify the funding margin'):
            settle_oregon_path(self.plan, market, tables=modified, calendar=self.fixture.fixture.calendar,
                               sampled_cpi=True, sampled_ira=True)

    def test_prior_year_outside_the_oracle_keeps_its_carry_unproved(self) -> None:
        """Keep a later tax calculation from certifying unsupported opening cash."""
        first, second = self.plan.dated_cash
        # Income above the AMT exemption is outside the exact ordinary-tax
        # comparison even when the following year is inside its supported range.
        first = replace(first, ordinary=Decimal(160000), required_spending=Decimal(128000))
        changed = replace(self.plan, dated_cash=(first, second))
        market = self.fixture.observe(changed, 387)
        first_row, second_row = self.fixture.settle(changed, market)
        self.assertGreater(first_row.closing_brokerage, 1000)
        self.assertGreater(second_row.funding.tax.oregon.taxable_income, 23600)
        self.assertIsNone(first_row.quote.exact_tax_due)
        self.assertIsNone(second_row.quote.exact_tax_due)
