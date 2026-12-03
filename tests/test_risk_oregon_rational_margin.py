"""Independently reprice the three Oregon Joint cash edges."""

from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from unittest import TestCase

from risk_engine.oregon_actual_paths import DatedCash, MarketYear, settle_oregon_path
from risk_engine.oregon_funding import OregonCandidatePricer
from risk_engine.oregon_rational_margin import OregonExactMarginTax, bind_sampled_margin_tax
from risk_engine.tax import TaxInputs, TaxTables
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

    def test_exact_medicare_quote_includes_either_senior_standard_deduction(self) -> None:
        """Match either senior's deduction in the broader proof and guard Marketplace entry."""
        tables = self.fixture.fixture.tables
        under_65 = tables.for_year(2027, 0, 1, 'MFJ', 64, 64)
        for primary, spouse in ((65, 64), (64, 65)):
            with self.subTest(primary=primary, spouse=spouse):
                pricer = OregonCandidatePricer(
                    year=2027, filing_status='MFJ', federal_tax=tables.for_year(2027, 0, 1, 'MFJ', primary, spouse),
                    income=TaxInputs(40_000), primary_age=primary, spouse_age=spouse,
                    aca_actual=680, aca_benchmark=12_000, aca_fpl=21_640,
                )
                displayed = pricer.price(traditional_draw=0, conversion=0, realized_gain=0)
                self.assertEqual(displayed.oregon.standard_deduction, 6820)
                bind = bind_sampled_margin_tax(pricer, Fraction(1), owner_eligible=True)
                self.assertIsNotNone(bind)
                exact = bind(Fraction(40_000), Fraction(0), Fraction(680), displayed)
                self.assertEqual(exact.taxable_income, 40_000 - 6820)
                self.assertAlmostEqual(float(exact.liability), displayed.tax_due, places=8)
                with self.assertRaisesRegex(ValueError, 'matching the household age deductions'):
                    replace(pricer, federal_tax=under_65)

        outside = replace(self.plan, spouse_opening_age=63)
        with self.assertRaisesRegex(ValueError, 'before Medicare'):
            self.fixture.settle(outside, self.fixture.observe(outside))

    def test_exact_aca_offset_survives_binary64_subtraction_noise(self) -> None:
        """The admitted sampled cash route can prove zero Oregon subtraction."""
        dated = replace(self.plan.dated_cash[0], ordinary=Decimal('40000.01'), required_spending=Decimal(37000),
                        actual_covered_premium=Decimal('680.001'), benchmark_premium=Decimal(12000))
        plan = replace(self.plan, opening_brokerage=Decimal(0), opening_ira=Decimal(0),
                       dated_cash=(dated, self.plan.dated_cash[1]))
        cpi = -(2. ** -60)
        price = 1 + Fraction(cpi)
        magi = Fraction(dated.ordinary) * price
        aca = Fraction(dated.actual_covered_premium) * price
        federal = (magi - 33200) / 10
        state = 1357 + (magi - 5820 - 22800) * Fraction('.0875') - 526
        self.assertGreater(aca, federal)
        market = (MarketYear(2027, cpi, (0., 0., 0., 0.)), MarketYear(2028, .01, (0., 0., 0., 0.)))
        first, _ = self.fixture.settle(plan, market)
        self.assertGreater(first.funding.tax.oregon.federal_tax_subtraction, 0)
        self.assertEqual(first.quote.exact_premium_credit, aca)
        self.assertEqual(first.quote.exact_tax_due, federal + state)
        self.assertTrue(first.funding.funded)
        self.assertEqual(first.closing_brokerage, magi + aca - Fraction(dated.required_spending) * price - federal - state)

        tables = self.fixture.fixture.tables
        pricer = OregonCandidatePricer(
            year=2027, filing_status='MFJ', federal_tax=tables.for_year(2027, 0, 1, 'MFJ', 61, 62),
            income=TaxInputs(float(magi)), primary_age=61, spouse_age=62,
            aca_actual=float(aca), aca_benchmark=12_000, aca_fpl=21_640,
        )
        bind = bind_sampled_margin_tax(pricer, Fraction(1), owner_eligible=True)
        self.assertIsNotNone(bind)
        displayed = first.funding.tax
        # The broader proof distinguishes a genuinely positive subtraction
        # from equality even when the displayed quote is the same.
        taxable = magi - 5820
        self.assertEqual(bind(magi, Fraction(0), federal, displayed), OregonExactMarginTax(federal + state, taxable))
        difference = aca - federal
        self.assertEqual(bind(magi, Fraction(0), federal - difference, displayed),
                         OregonExactMarginTax(federal + state - difference * Fraction('.0875'), taxable - difference))
        unreviewed = replace(displayed, oregon=replace(displayed.oregon, federal_tax_subtraction=.01,
                                                      income_tax=displayed.oregon.income_tax - .000875))
        with self.assertRaisesRegex(ValueError, 'differs from the reviewed quote'):
            bind(magi, Fraction(0), aca, unreviewed)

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
