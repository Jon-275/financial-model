"""Verify the annual risk runner against a freshly built workbook."""

from dataclasses import replace
from math import sqrt
from types import SimpleNamespace
import unittest

from fresh_risk_fixture import fresh_risk_workbook
from risk_engine.annual import AnnualModel, PathResult, YearResult, reconcile
from risk_engine.facts import plan_facts, scenario_inputs
from risk_engine.market import PathSpec, path_model
from risk_engine.native_annual import NativeAnnualModel
from risk_engine.paths import Guardrail, ReturnModel, RiskInputs, TrialOutcome
from risk_engine.report import _allocations, _representative_trials, _result, run_analysis
from risk_engine.scenario import HSA_RETURN_ROWS, load_scenario
from risk_engine.tax import TaxInputs, TaxTables


class AnnualRiskTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scenario = load_scenario(fresh_risk_workbook())
        cls.model = AnnualModel(cls.scenario)

    def test_baseline_reconciles_and_guardrail_does_not_cut_it(self):
        model = self.model
        base = model.run(model.baseline_returns, audit=True)
        parity = reconcile(model, base)
        self.assertEqual(parity['years'], len(self.scenario.years))
        # The years from the first brokerage sale with a yield are counted, not compared (H2).
        self.assertEqual(parity['years_reconciled'] + parity['known_h2_years'], parity['years'])
        # The fresh example first sells with a yield in 2051: 24 years of 96 values each are compared.
        self.assertEqual((parity['first_yielding_sale_year'], parity['years_reconciled'], parity['values_compared'],
                          parity['known_h2_values']), (2051, 24, 96 * 24, 96 * (parity['years'] - 24)))
        guarded = model.run(model.baseline_returns, guardrail=Guardrail(1, 1, 1),
                            planned_openings=model.planned_openings(base))
        self.assertEqual(tuple(row.nominal_balance for row in base.years),
                         tuple(row.nominal_balance for row in guarded.years))
        self.assertTrue(all(row.real_cut == 0 for row in guarded.years))

    def test_report_repeats_and_preserves_the_timeline(self):
        def run():
            return run_analysis(self.scenario, trials=3, seed=2**64 - 1, volatility=1,
                                source_sha256=self.scenario.workbook_sha256,
                                workbook_calculation='Test')

        first, second = run(), run()
        self.assertEqual(first, second)
        self.assertEqual(first['provenance']['seed'], str(2**64 - 1))
        self.assertEqual(first['provenance']['state_jurisdiction'], self.scenario.state_policy.jurisdiction)
        self.assertEqual(first['provenance']['state_policy_version'], self.scenario.state_policy.version)
        self.assertEqual(first['provenance']['state_quote'], 'state-quote-v1')
        self.assertEqual(first['provenance']['inputs_sha256'], self.scenario.digest)
        self.assertEqual(first['annual'][-1]['age'], self.scenario.inputs[53])
        self.assertAlmostEqual(first['baseline']['opening_balance_real'],
                               self.scenario.opening_projection['BH'], places=2)
        for policy in ('fixed', 'flexible'):
            result = first[policy]
            self.assertEqual(result['trials'], 3)
            self.assertEqual(sum(result['failure_age_counts'].values()), result['failed_trials'])

        representatives = first['representative_paths']
        self.assertEqual([(row['label'], row['percentile']) for row in representatives],
                         [('Low', 10), ('Median', 50), ('High', 90)])
        fixed_ends = [row['fixed']['ending_balance_real'] for row in representatives]
        self.assertEqual(fixed_ends, sorted(fixed_ends))
        allocation = self.scenario.allocation
        returns = ReturnModel(RiskInputs(allocation.means, allocation.volatilities, allocation.correlation,
                                        allocation.working, allocation.retirement))
        baseline = self.model.run(self.model.baseline_returns)
        guardrail = Guardrail(*(self.scenario.sequence[key] for key in (6, 7, 8)))
        for row in representatives:
            path = returns.random_path(self.model.ages, self.model.retirement_age, 2**64 - 1,
                                       row['trial'], 1, self.scenario.return_basis, self.model.baseline_returns)
            fixed = self.model.run(path)
            flexible = self.model.run(path, guardrail=guardrail,
                                      planned_openings=self.model.planned_openings(baseline))
            for policy, expected in [('fixed', fixed), ('flexible', flexible)]:
                self.assertEqual(row[policy]['ending_balance_real'], expected.ending_balance_real)
                self.assertEqual(row[policy]['first_shortfall_age'], expected.first_failure_age)

    def test_zero_volatility_preserves_base_results_for_both_policies(self):
        result = run_analysis(self.scenario, trials=3, seed=1234, volatility=0,
                              source_sha256=self.scenario.workbook_sha256,
                              workbook_calculation='Test')
        self.assertEqual(result['fixed'], result['flexible'])
        self.assertEqual(result['spending_cuts']['trials_with_cuts'], 0)
        self.assertIsNone(result['spending_cuts']['median_years_when_cut'])
        for row in result['annual']:
            self.assertEqual(row['fixed_p10_p50_p90'], [row['base']] * 3)
            self.assertEqual(row['flexible_p10_p50_p90'], [row['base']] * 3)
        for row in result['representative_paths']:
            self.assertEqual(row['fixed'], result['baseline'])
            self.assertEqual(row['flexible'], result['baseline'])

    def test_native_no_shock_retains_state_policy_and_reconciles(self) -> None:
        """Pricing a native path at the entered rate must preserve the effective state policy."""
        # Native pricing requires the published planning-input layout.
        scenario = load_scenario(fresh_risk_workbook())
        calendar = NativeAnnualModel(scenario)
        path = path_model(calendar.plan_inputs, PathSpec(0, (), (scenario.inputs[14],) * len(calendar.periods),
                                                         calendar.ages[-1], 0.0, False))
        self.assertEqual(path.tables.state_policy, scenario.state_policy)
        # One fact source: the path at the entered rate is the plan, so its run reconciles with the saved rows.
        self.assertEqual(path.periods, calendar.periods)
        result = path.run(path.baseline_returns, audit=True)
        self.assertEqual(reconcile(calendar, result)['years'], len(scenario.years))

    def test_filing_status_selects_the_published_tax_schedule(self) -> None:
        """Reconcile ordinary federal and California tax for the same 2026 wages."""
        tables = TaxTables.from_cells({**self.scenario.tax, 'B219': 1})
        # IRS Rev. Proc. 2025-32 and FTB Schedules X/Y, after standard deductions and personal credits.
        for status, federal, california in (('Single', 24734, 9560.859), ('MFJ', 15340, 5330.24)):
            with self.subTest(status=status):
                year = tables.for_year(2026, 0, 1, status, 55, 55)
                taxes = year.evaluate(TaxInputs(150000), 0, 0, 0)
                self.assertAlmostEqual(taxes.federal_ordinary, federal, places=2)
                self.assertAlmostEqual(taxes.california_tax, california, places=2)
                self.assertEqual(year.payroll_taxes(150000, 0), (11475, 1950))

    def test_unsupported_filing_status_cannot_fall_back_to_joint(self) -> None:
        """A separate return or malformed status has no supported pricing regime."""
        for status in ('MFS', 'HOH', 'QSS', 'single', '', True, None):
            with self.subTest(status=status):
                # A plan's own facts always hold Single or MFJ, so the status is put in the first year's facts.
                plan = plan_facts(scenario_inputs(self.scenario))
                first, *rest = plan.years
                with self.assertRaisesRegex(ValueError, 'Filing status'):
                    AnnualModel(self.scenario, facts=replace(plan, years=(replace(first, filing_status=status), *rest)))

    def test_hsa_export_uses_the_simulated_rate_in_both_stages(self):
        working_rate, retirement_rate = HSA_RETURN_ROWS
        scenario = replace(self.scenario, inputs={**self.scenario.inputs, working_rate: .03, retirement_rate: .02})
        allocation = scenario.allocation
        returns = ReturnModel(RiskInputs(allocation.means, allocation.volatilities, allocation.correlation,
                                        allocation.working, allocation.retirement))
        hsa = [row for row in _allocations(scenario, returns, 1) if row['account'] == 'HSA']
        self.assertEqual([row['base_return'] for row in hsa], [.03, .02])
        for retired, row in enumerate(hsa):
            variance = returns.account_covariance(bool(retired), 1, scenario.return_basis)[3][3]
            gross_return = 1 + sum(w * r for w, r in zip(row['weights'], allocation.means)) / sum(row['weights'])
            self.assertAlmostEqual(row['return_volatility'], sqrt(variance) * (1 + row['base_return']) / gross_return)

        old_inputs = {row: value for row, value in scenario.inputs.items() if row not in HSA_RETURN_ROWS}
        old_report = _allocations(replace(scenario, inputs=old_inputs), returns, 1)
        self.assertEqual([row['base_return'] for row in old_report if row['account'] == 'HSA'],
                         [old_inputs[21], old_inputs[22]])


class FundingDetailTests(unittest.TestCase):
    def test_ranks_observed_paths_and_orders_balance_ties_by_funding(self):
        tied = [
            TrialOutcome(8, None, 100, 0),
            TrialOutcome(4, 70, 100, 8),
            TrialOutcome(6, 55, 100, 10),
            TrialOutcome(0, 55, 100, 12),
            TrialOutcome(5, 55, 100, 12),
        ]
        self.assertEqual(_representative_trials(tied), [('Low', 10, 0), ('Median', 50, 6), ('High', 90, 8)])
        self.assertEqual(_representative_trials(reversed(tied)), _representative_trials(tied))
        self.assertEqual(_representative_trials(tied[:1]), [('Low', 10, 8), ('Median', 50, 8), ('High', 90, 8)])

    def test_first_shortfall_reports_its_own_funding_and_uses_workbook_threshold(self):
        report = _result(PathResult((
            YearResult(2027, 54, 100, 100, 0.009, 0.009, 0),
            YearResult(2028, 55, 70, 140, 2.5, 5, 0, {
                'Cash_Flow': {'C': 50, 'D': 13, 'E': 10, 'F': 10, 'H': 20, 'I': 10, 'J': 8, 'M': 80,
                              'N': 88, 'O': 2, 'P': 0, 'Q': 3},
                'Projection': {'V': 20, 'W': 10, 'Y': 8},
                'Healthcare': {'Q': 10},
            }),
            YearResult(2029, 56, 60, 120, 15, 30, 20),
        ), opening_balance=100), [SimpleNamespace(cpi=2)] * 3)
        self.assertEqual(report['first_shortfall_age'], 55)
        self.assertEqual(report['max_cash_shortfall_real'], 15)
        self.assertEqual(report['first_shortfall'], {
            'year': 2028, 'age': 55, 'total_real': 2.5, 'unpaid_spending_real': 1.5, 'unpaid_tax_real': 1.0,
            'required_spending_real': 6.5, 'tax_due_real': 45.0, 'income_available_real': 25.0,
            'income_used_real': 25.0, 'hsa_used_real': 5.0, 'hsa_eligible_expense_real': 5.0,
            'brokerage_available_real': 10.0, 'brokerage_draw_real': 10.0, 'traditional_available_real': 5.0,
            'traditional_draw_real': 5.0, 'roth_available_real': 4.0, 'roth_draw_real': 4.0,
        })
        self.assertEqual(report['years_with_cuts'], 1)
        self.assertEqual(report['total_cuts_real'], 20)


if __name__ == '__main__':
    unittest.main()
