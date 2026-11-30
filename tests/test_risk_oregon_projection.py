"""Reconcile dated Oregon cash, withdrawals and post-price payroll."""

from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from unittest import TestCase

from filing_profile import PROFILE_ROW
from risk_engine.native_annual import price_path
from risk_engine.oregon_calendar import OregonCalendarYear, OregonPolicyCalendar
from risk_engine.oregon_marketplace import OregonMarketplaceCoverage
from risk_engine.oregon_projection import OregonProjectionModel, OregonProjectionYear
from risk_engine.oregon_tax import OregonFederalTaxInputs, OregonIncomeInputs, estimate_oregon_income_tax
from risk_engine.scenario import Scenario, load_scenario
from risk_engine.tax import TaxInputs, TaxTables
from state_policy import FLORIDA_POLICY
from state_catalog import OREGON_POLICY


class OregonProjectionTests(TestCase):
    """Use the published federal schedule with explicit fictional Oregon forecasts."""

    @classmethod
    def setUpClass(cls) -> None:
        """Start with the released example's workbook shape and federal tables."""
        root = Path(__file__).resolve().parents[1]
        cls.base = load_scenario(root / 'workbook/retirement-model.xlsm')
        cls.calendar = OregonPolicyCalendar(years=(
            OregonCalendarYear(year=2027),
            OregonCalendarYear(
                year=2028, cpi_u_average=Decimal('330'), cpi_observed_through_year=2026,
                cpi_source='Fictional CPI-U average for the September to August window',
                paid_leave_total_rate=.01, statewide_hours_rate=.024,
                payroll_source='Fictional forecast keeps the 2027 Oregon employee rates',
                payroll_source_year=2027,
            ),
        ))

    def fixture(self, *, joint: bool = False) -> tuple[Scenario, tuple[OregonProjectionYear, ...]]:
        """Use two years with known calendar, worker and retirement facts."""
        inputs = {**self.base.inputs, PROFILE_ROW: 'Joint' if joint else 'Single',
                  8: 62, 9: 61 if joint else 0, 10: 65 if joint else 64,
                  11: 2 if joint else 1, 14: 0, 32: 0, 33: 0, 34: 0, 35: 0,
                  38: 0, 47: 0, 48: 1, 53: 64, 54: 999, 63: 0, 64: 0, 65: 0, 66: 0,
                  68: 0, 70: 3, 97: 1, 98: 0, 101: 1, 121: 1, 132: 0}
        rows = []
        facts = []
        for position, year in enumerate((2027, 2028), 1):
            template = self.base.years[position - 1]
            primary = 200_000 if joint else (60_000 if position == 1 else 0)
            spouse = 100_000 if joint else 0
            working = bool(primary)
            projection = {**template.projection, 'A': position, 'B': year, 'C': 62 + position,
                          'D': 61 + position if joint else 0, 'E': 'Working' if working else 'Pre-Medicare',
                          'F': 'MFJ' if joint else 'Single', 'G': 1, 'H': 1, 'I': primary + spouse,
                          'J': 0, 'K': 0, 'L': 0, 'N': 0, 'O': 0, 'AG': 0,
                          'AW': 250_000 if joint else (46_100 if position == 1 else 50_000),
                          'AX': 0, 'BT': primary, 'BU': spouse}
            health = {**template.health, **dict.fromkeys('FGHIJKLMNOWX', 0),
                      'Z': 'MFJ' if joint else 'Single'}
            rows.append(replace(template, year=year, projection=projection, health=health))
            facts.append(OregonProjectionYear(
                year=year, primary_hours=2000 if working else 0, spouse_hours=2000 if joint else 0,
                aca_eligible=False,
            ))
        initial = {**self.base.opening_projection, 'B': 2026, 'BC': 0, 'BD': 0,
                   'BE': 60_000, 'BG': 0, 'BW': 0, 'BY': 0}
        roth = {**self.base.opening_roth,
                **dict.fromkeys(('AC', 'AD', 'AE', 'AF', 'AG', 'AH', 'AI', 'AJ', 'AK', 'AL'), 0)}
        scenario = replace(self.base, state_policy=OREGON_POLICY, inputs=inputs,
                           opening_projection=initial, opening_roth=roth, years=tuple(rows),
                           retained_investment_basis=True)
        return scenario, tuple(facts)

    def test_single_payroll_and_unpaid_spending_roll_into_retirement(self) -> None:
        """Settle the dated state quote and repay the preceding year's unpaid spending."""
        scenario, facts = self.fixture()
        annual = OregonProjectionModel(scenario, self.calendar, facts)
        returns = ((0., 0., 0., 0.), (0., 0., 0., 0.))
        working, retired = annual.run(returns, audit=True).years
        wages, settlement = working.audit['Cash_Flow'], retired.audit['Cash_Flow']
        self.assertAlmostEqual(wages['AB'], 59_556)
        self.assertAlmostEqual(working.audit['Projection']['AT'], 3_980.575)
        self.assertAlmostEqual(wages['Q'], 66.575)
        self.assertAlmostEqual(settlement['AR'], 66.575)
        self.assertAlmostEqual(settlement['AS'], 66.575)
        self.assertAlmostEqual(settlement['AW'], 0.)
        self.assertAlmostEqual(retired.audit['Projection']['W'], 58_718.36, places=5)
        self.assertAlmostEqual(retired.audit['Projection']['BE'], 60_000 - 58_718.36, places=5)
        self.assertAlmostEqual(retired.nominal_shortfall, 0.)

    def test_joint_market_payroll_uses_same_year_federal_cap_after_repricing(self) -> None:
        """A change in path inflation reprices payroll limits before state wage cash."""
        scenario, facts = self.fixture(joint=True)
        model = OregonProjectionModel(scenario, self.calendar, facts)
        changed = price_path(model, (0., .02))
        for engine in (model, changed):
            self.assertAlmostEqual(engine.periods[0].cash_income, 300_000 - 2_101.8)
        self.assertAlmostEqual(model.periods[1].cash_income, 300_000 - 2_101.8)
        self.assertAlmostEqual(changed.periods[1].cash_income, 300_000 - 2_124.876)
        self.assertEqual(changed.periods[1].year_tax._payroll_wage_cap, 196_146)

    def test_joint_marketplace_guideline_counts_the_uncovered_spouse(self) -> None:
        """Use the tax household size when only one adult has Marketplace coverage."""
        tables = TaxTables.from_cells(self.base.tax, state_policy=FLORIDA_POLICY)
        federal = tables.for_year(2027, .02, 1.02, 'MFJ', 63, 66)
        coverage = OregonMarketplaceCoverage(year=2027, primary_full_year=True, spouse_full_year=False)
        facts = dict(primary_age=63, spouse_age=66, cached_guideline=21_640, first_year_inflation=.02)
        self.assertEqual(coverage.bind_guideline(federal, **facts), 21_640)
        with self.assertRaisesRegex(ValueError, 'poverty guideline'):
            coverage.bind_guideline(federal, **{**facts, 'cached_guideline': 15_960})
        with self.assertRaisesRegex(ValueError, 'under age 65'):
            replace(coverage, spouse_full_year=True).bind_guideline(federal, **facts)

    def test_marketplace_requires_year_profile_and_published_rates(self) -> None:
        """Reject stale pricing inputs and spouse eligibility on a Single return."""
        tables = TaxTables.from_cells(self.base.tax, state_policy=FLORIDA_POLICY)
        federal = tables.for_year(2027, 0., 1., 'Single', 63, 0)
        coverage = OregonMarketplaceCoverage(year=2027, primary_full_year=True, spouse_full_year=False)
        facts = dict(primary_age=63, spouse_age=None, cached_guideline=15_960, first_year_inflation=0.)
        for tax, message in (
            (replace(federal, tax_year=2028), 'year and household'),
            (replace(federal, _aca_bands=()), 'contribution table'),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                coverage.bind_guideline(tax, **facts)
        with self.assertRaisesRegex(ValueError, 'household members'):
            replace(coverage, spouse_full_year=True).bind_guideline(federal, **facts)
        with self.assertRaisesRegex(ValueError, 'at least one adult'):
            replace(coverage, primary_full_year=False)
        _, annual_facts = self.fixture()
        with self.assertRaisesRegex(ValueError, 'requires confirmed'):
            replace(annual_facts[0], aca_eligible=True)
        with self.assertRaisesRegex(ValueError, 'eligible projection year'):
            replace(annual_facts[0], marketplace_coverage=coverage)
        with self.assertRaisesRegex(ValueError, 'eligible projection year'):
            replace(annual_facts[1], marketplace_coverage=coverage, aca_eligible=True)

    def test_market_aca_uses_repriced_premiums_and_prior_year_poverty_index(self) -> None:
        """Retain the inclusive 400% cutoff, then settle the stressed draw above it."""
        scenario, facts = self.fixture()
        first, second = scenario.years
        first = replace(first, projection={**first.projection, 'E': 'Pre-Medicare', 'I': 0, 'BT': 0, 'AW': 0})
        poverty, paid_premium, benchmark = 15_960, 10_000, 12_000
        core_spending, opening_traditional = 49_181.185, 78_000
        second = replace(second, projection={**second.projection, 'AW': core_spending},
                         health={**second.health, 'D': 'Marketplace', 'F': paid_premium, 'M': paid_premium,
                                 'N': benchmark, 'O': poverty, 'U': 1, 'V': 0})
        scenario = replace(scenario, years=(first, second),
                           inputs={**scenario.inputs, 10: 63, 44: 0, 102: 1, 106: paid_premium, 119: benchmark},
                           opening_projection={**scenario.opening_projection, 'BE': opening_traditional})
        coverage = OregonMarketplaceCoverage(year=2028, primary_full_year=True, spouse_full_year=False)
        facts = replace(facts[0], primary_hours=0), replace(facts[1], aca_eligible=True, marketplace_coverage=coverage)
        model = OregonProjectionModel(scenario, self.calendar, facts)
        with self.assertRaisesRegex(ValueError, 'poverty guideline'):
            stale = replace(second, health={**second.health, 'O': 15_650})
            OregonProjectionModel(replace(scenario, years=(first, stale)), self.calendar, facts)
        with self.assertRaisesRegex(ValueError, 'eligible adults'):
            stale = replace(second, health={**second.health, 'U': 0, 'V': 1})
            OregonProjectionModel(replace(scenario, years=(first, stale)), self.calendar, facts)
        missing = replace(second, health={**second.health, 'M': 0})
        with self.assertRaisesRegex(ValueError, 'eligible adults'):
            OregonProjectionModel(replace(scenario, years=(first, missing)), self.calendar,
                                  (facts[0], replace(facts[1], aca_eligible=False, marketplace_coverage=None)))
        for health in ({'D': 'Legacy budget'}, {'F': 0}, {'M': paid_premium + 1}, {'W': 1},
                       {'F': paid_premium + 1, 'M': paid_premium + 1}):
            with self.subTest(health=health), self.assertRaisesRegex(ValueError, 'enrollment premium'):
                stale = replace(second, health={**second.health, **health})
                OregonProjectionModel(replace(scenario, years=(first, stale)), self.calendar, facts)
        with self.assertRaisesRegex(ValueError, 'enrollment premium'):
            OregonProjectionModel(replace(scenario, inputs={**scenario.inputs, 102: 2}), self.calendar, facts)
        with self.assertRaisesRegex(ValueError, 'benchmark premium'):
            stale = replace(second, health={**second.health, 'N': benchmark + 1})
            OregonProjectionModel(replace(scenario, years=(first, stale)), self.calendar, facts)
        federal_tables = TaxTables.from_cells(scenario.tax, state_policy=FLORIDA_POLICY)
        forecast = self.calendar.years[-1].income_forecast

        for rates, prior_index, current_index, expected_draw in (
            ((0., 0.), 1., 1., 63_840.),
            ((.02, .20), 1.02, 1.224, 78_000.),
        ):
            with self.subTest(rates=rates):
                path = price_path(model, rates)
                first_year, selected = path.run(((0., 0., 0., 0.),) * 2, audit=True).years
                expected_premiums = paid_premium * current_index, benchmark * current_index
                fpl = poverty * prior_index
                for actual, expected in zip(path.periods[-1].aca, (*expected_premiums, fpl), strict=True):
                    self.assertAlmostEqual(actual, expected)
                self.assertAlmostEqual(first_year.audit['Projection']['BE'], opening_traditional)
                self.assertEqual(first_year.nominal_shortfall, 0)

                federal = federal_tables.for_year(2028, rates[0], current_index, 'Single', 64, 0)
                cutoff = 4 * fpl

                def quote(draw: float) -> tuple[float, float, float]:
                    """Price the witnessed upper-band draws without invoking the funding search."""
                    self.assertGreaterEqual(draw, 3 * fpl)
                    federal_quote = federal.evaluate(TaxInputs(0), draw, 0, 0)
                    actual, benchmark_premium = expected_premiums
                    credit = min(actual, max(0, benchmark_premium - .1022 * draw)) if draw <= cutoff else 0
                    state = estimate_oregon_income_tax(2028, 'Single', OregonIncomeInputs(
                        federal_agi=federal_quote.agi, federally_taxable_social_security=0,
                        federal_tax=OregonFederalTaxInputs(
                            federal_form_1040_line_22=federal_quote.total_tax, allowable_aca_premium_credit=credit),
                        primary_age=64,
                    ), forecast=forecast)
                    return credit, state.income_tax, draw + credit - federal_quote.total_tax - state.income_tax

                required = (core_spending + paid_premium) * current_index
                before, at, after = (quote(draw) for draw in (cutoff - .01, cutoff, cutoff + .01))
                self.assertGreater(at[0], 0.)
                self.assertEqual(after[0], 0.)
                self.assertGreater(at[2], after[2])
                credit, state_tax, spendable = quote(expected_draw)
                if expected_draw == cutoff:
                    self.assertLess(before[2], required)
                    self.assertGreaterEqual(at[2], required)
                else:
                    self.assertGreater(expected_draw, cutoff)
                    self.assertLess(at[2], spendable)
                    self.assertLess(spendable, required)

                self.assertAlmostEqual(selected.audit['Projection']['W'], expected_draw)
                self.assertAlmostEqual(selected.audit['Projection']['AT'], state_tax)
                self.assertAlmostEqual(selected.audit['Healthcare']['R'], credit)
                self.assertAlmostEqual(selected.audit['Cash_Flow']['AC'], credit)
                self.assertAlmostEqual(selected.audit['Cash_Flow']['Q'], max(0., required - spendable))

    def test_market_created_brokerage_keeps_its_basis_through_gain_and_loss(self) -> None:
        """Reprice a new deposit and use the selected sale's basis in cash and tax."""
        scenario, facts = self.fixture()
        working, retired = scenario.years
        working = replace(working, projection={**working.projection, 'AW': 45_000})
        scenario = replace(scenario, years=(working, retired), retained_investment_basis=True)
        model = OregonProjectionModel(scenario, self.calendar, facts)
        state_taxes = []
        for rate in (.10, -.50):
            with self.subTest(rate=rate):
                annual = model.run(((rate, 0., 0., 0.), (0., 0., 0., 0.)), audit=True).years
                deposit, sale = (year.audit['Projection'] for year in annual)
                basis = 1_033.425
                self.assertAlmostEqual(deposit['BD'], basis)
                self.assertAlmostEqual(deposit['BC'], basis * (1 + rate))
                self.assertAlmostEqual(sale['V'], basis * (1 + rate))
                self.assertAlmostEqual(sale['AE'], basis * rate)
                self.assertAlmostEqual(sale['CE'], basis)
                self.assertLess(annual[-1].nominal_shortfall, .000001)
                state_taxes.append(sale['AT'])
        self.assertGreater(state_taxes[0], state_taxes[1])

    def test_cash_brokerage_uses_the_explicit_zero_return_policy(self) -> None:
        """Keep the declared cash sleeve at par while traditional accounts vary."""
        scenario, facts = self.fixture()
        scenario = replace(scenario, opening_projection={
            **scenario.opening_projection, 'BC': 10_000, 'BD': 10_000,
        })
        model = OregonProjectionModel(scenario, self.calendar, facts, cash_brokerage=True)
        result = model.run(((.4, .1, 0., 0.), (-.5, -.1, 0., 0.)), audit=True)
        first, second = (year.audit['Projection'] for year in result.years)
        self.assertEqual(first['BC'], first['BD'])
        self.assertEqual(second['BC'], second['BD'])
        self.assertEqual(second['AE'], 0.)
        self.assertGreater(first['BE'], 60_000.)
        wrong = replace(scenario, opening_projection={**scenario.opening_projection, 'BD': 9_000})
        with self.assertRaisesRegex(ValueError, 'balance must match its basis'):
            OregonProjectionModel(wrong, self.calendar, facts, cash_brokerage=True)

    def test_retirement_years_keep_exact_required_distributions(self) -> None:
        """Take the exact mandatory amount before looking for discretionary funds."""
        scenario, facts = self.fixture()
        inputs = {**scenario.inputs, 8: 71, 10: 71, 53: 73, 67: 72}
        rows = tuple(replace(row, projection={
            **row.projection, 'C': age, 'E': 'Medicare', 'I': 0, 'BT': 0, 'AW': 10_000,
        }) for row, age in zip(scenario.years, (72, 73), strict=True))
        scenario = replace(scenario, inputs=inputs, years=rows,
                           opening_projection={**scenario.opening_projection, 'BE': 2_000_000})
        facts = tuple(replace(year, primary_hours=0) for year in facts)
        annual = OregonProjectionModel(scenario, self.calendar, facts, stress_through_age=73)
        years = annual.run(((0., 0., 0., 0.), (0., 0., 0., 0.)), audit=True).years
        remaining = 2_000_000
        for year, divisor in zip(years, (27.4, 26.5), strict=True):
            required = remaining / divisor
            remaining -= required
            projection = year.audit['Projection']
            self.assertAlmostEqual(projection['S'], required)
            self.assertAlmostEqual(projection['W'], required)
            self.assertAlmostEqual(projection['BE'], remaining)
            self.assertGreater(projection['AT'], 0.)

    def test_calendar_and_employee_facts_must_cover_required_stress_years(self) -> None:
        """Keep the saved scenario from entering the runner with a short calendar."""
        scenario, facts = self.fixture()
        with self.assertRaisesRegex(ValueError, 'required stress years'):
            OregonProjectionModel(scenario, self.calendar, facts, stress_through_age=65)
        with self.assertRaisesRegex(ValueError, 'employee and ACA facts'):
            OregonProjectionModel(scenario, self.calendar, facts[:1])
        short = OregonPolicyCalendar(years=(OregonCalendarYear(year=2027),))
        with self.assertRaises(ValueError):
            OregonProjectionModel(scenario, short, facts)

    def test_work_phase_wage_slots_and_snapshot_ages_are_checked_before_pricing(self) -> None:
        """Reject stale workbook annual caches and hours without an employee wage."""
        scenario, facts = self.fixture()
        row, retired = scenario.years
        for updates, message in (({'C': 63.9}, 'ages'), ({'E': 'Pre-Medicare', 'I': 0, 'BT': 0}, 'work phase')):
            with self.subTest(updates=updates), self.assertRaisesRegex(ValueError, message):
                bad_row = replace(row, projection={**row.projection, **updates})
                OregonProjectionModel(replace(scenario, years=(bad_row, retired)), self.calendar, facts)
        with self.assertRaisesRegex(ValueError, 'retained brokerage'):
            OregonProjectionModel(replace(scenario, retained_investment_basis=False), self.calendar, facts)
        joint, joint_facts = self.fixture(joint=True)
        wrong, other = joint.years
        wrong = replace(wrong, projection={**wrong.projection, 'I': 200_000, 'BU': 0})
        joint = replace(joint, inputs={**joint.inputs, 11: 1}, years=(wrong, other))
        with self.assertRaisesRegex(ValueError, 'covered employee wages'):
            OregonProjectionModel(joint, self.calendar, joint_facts)

    def test_default_market_pricing_excludes_catalogued_stress_rows(self) -> None:
        """Allow the same calendar to price the selected plan and a longer stress."""
        scenario, facts = self.fixture()
        forecast = self.calendar.years[-1]
        calendar = OregonPolicyCalendar(years=(*self.calendar.years, replace(forecast, year=2029)))
        retired = scenario.years[-1]
        extra = replace(retired, year=2029, projection={**retired.projection, 'A': 3, 'B': 2029, 'C': 65, 'E': 'Medicare'})
        scenario = replace(scenario, years=(*scenario.years, extra))
        annual = OregonProjectionModel(
            scenario, calendar, (*facts, replace(facts[-1], year=2029)), stress_through_age=65,
        )
        self.assertEqual(tuple(year.age for year in annual.run(annual.baseline_returns).years), (63, 64))
        self.assertEqual(price_path(annual, (0., 0.)).ages, (63, 64))
        self.assertEqual(price_path(annual, (0., 0., 0.), end_age=65).ages, (63, 64, 65))

    def test_spouse_hsa_reprices_and_deferrals_keep_the_traditional_owner(self) -> None:
        """Apply spouse payroll HSA before both caps and keep retirement access with its owner."""
        scenario, facts = self.fixture(joint=True)
        rows = tuple(replace(row, projection={**row.projection, 'J': 2_000, 'K': 1_000})
                     for row in scenario.years)
        scenario = replace(scenario, years=rows, inputs={**scenario.inputs, 32: 2_000, 34: 1_000, 121: 2, 105: 65})
        annual = OregonProjectionModel(scenario, self.calendar, facts)
        priced = price_path(annual, (0., .02))
        for year, cap, deferral, hsa in ((0, 192_300, 2_000, 1_000), (1, 196_146, 2_040, 1_020)):
            period = priced.periods[year]
            self.assertAlmostEqual(period.hsa_contribution, hsa)
            federal_payroll = .062 * (cap + 100_000 - hsa) + .0145 * (300_000 - hsa)
            federal_payroll += .009 * (50_000 - hsa)
            self.assertAlmostEqual(period.payroll, federal_payroll)
            net_wages = 300_000 - deferral - hsa
            state_payroll = .001 * net_wages + .006 * (cap + 100_000 - hsa) + .012 * 4_000
            self.assertAlmostEqual(period.cash_income, net_wages - state_payroll)
        wrong_owner = (replace(facts[0], primary_deferral_share=0.), facts[1])
        with self.assertRaisesRegex(ValueError, 'modeled account owner'):
            OregonProjectionModel(scenario, self.calendar, wrong_owner)
        with self.assertRaisesRegex(ValueError, 'HSA account owner'):
            OregonProjectionModel(replace(scenario, inputs={**scenario.inputs, 121: 3}), self.calendar, facts)

    def test_employer_contributions_belong_to_a_paid_worker(self) -> None:
        """An inactive spouse's retirement account cannot receive the primary worker's match."""
        scenario, facts = self.fixture(joint=True)
        first, second = scenario.years
        first = replace(first, projection={**first.projection, 'BT': 300_000, 'BU': 0, 'L': 1_000})
        scenario = replace(scenario, years=(first, second), inputs={**scenario.inputs, 11: 1, 97: 2})
        facts = (replace(facts[0], spouse_hours=0), facts[1])
        with self.assertRaisesRegex(ValueError, 'employer contributions require wages'):
            OregonProjectionModel(scenario, self.calendar, facts)
