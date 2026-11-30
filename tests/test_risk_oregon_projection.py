"""Reconcile dated Oregon cash, withdrawals and post-price payroll."""

from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from unittest import TestCase

from filing_profile import PROFILE_ROW
from risk_engine.native_annual import price_path
from risk_engine.oregon_calendar import OregonCalendarYear, OregonPolicyCalendar
from risk_engine.oregon_projection import OregonProjectionModel, OregonProjectionYear
from risk_engine.scenario import Scenario, load_scenario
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
