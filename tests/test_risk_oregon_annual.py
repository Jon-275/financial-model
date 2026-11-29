"""Reconcile Oregon ordinary-income draws and state charges through annual settlement."""

from dataclasses import replace
from pathlib import Path
import unittest

from filing_profile import PROFILE_ROW
from risk_engine.annual import AnnualModel
from risk_engine.oregon_annual import OregonAnnualModel, OregonAnnualYear
from risk_engine.oregon_funding import OregonWageInputs, quote_oregon_candidate
from risk_engine.scenario import Scenario, load_scenario
from risk_engine.tax import TaxInputs
from state_catalog import OREGON_POLICY


class OregonAnnualTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Load the published fictional reference shape and federal tables."""
        path = Path(__file__).resolve().parents[1] / 'workbook' / 'retirement-model.xlsm'
        cls.base = load_scenario(path)

    def fixture(self, wages: bool = False) -> Scenario:
        """Build a one-year Oregon reference with zero price and market changes."""
        row = self.base.years[0]
        projection = {
            **row.projection, 'C': 62, 'D': 0, 'E': 'Working' if wages else 'Retired', 'F': 'Single',
            'G': 1, 'H': 1, 'I': 80_000 if wages else 0, 'J': 4000 if wages else 0,
            'K': 2000 if wages else 0, 'L': 0, 'N': 0, 'O': 0 if wages else 95_000,
            'AG': 0, 'AW': 42_000 if wages else 79_957.25, 'AX': 0,
            'BT': 80_000 if wages else 0, 'BU': 0,
        }
        health = {**row.health, **dict.fromkeys('FGHIJKLMNOWX', 0), 'Z': 'Single'}
        initial = {**self.base.opening_projection, 'BC': 0, 'BD': 0, 'BE': 12_000.0073, 'BG': 0,
                   'BW': 0, 'BY': 0}
        roth = {**self.base.opening_roth, **dict.fromkeys(
            ('AC', 'AD', 'AE', 'AF', 'AG', 'AH', 'AI', 'AJ', 'AK', 'AL'), 0,
        )}
        return replace(
            self.base, state_policy=OREGON_POLICY, years=(replace(row, year=2027, projection=projection, health=health),),
            opening_projection=initial, opening_roth=roth,
            inputs={**self.base.inputs, PROFILE_ROW: 'Single', 8: 61, 9: 0, 14: 0, 47: 0, 48: 1, 50: 75,
                    63: 0, 64: 0, 65: 0, 66: 0, 68: 0, 97: 1, 98: 0, 101: 1},
        )

    def test_oregon_first_feasible_draw_reaches_annual_accounts_and_current_tax(self) -> None:
        """The Oregon-inclusive liability must reach cash and retained assets."""
        scenario = self.fixture()
        model = OregonAnnualModel(scenario, OregonAnnualYear(jobs=(), aca_eligible=False))
        result = model.run(((0, 0, 0, 0),), audit=True).years[0]
        flow, projection = result.audit['Cash_Flow'], result.audit['Projection']
        self.assertAlmostEqual(projection['W'], 4992.7798, places=4)
        self.assertLess(result.nominal_shortfall, .000001)
        self.assertAlmostEqual(projection['BE'], scenario.opening_projection['BE'] - projection['W'], places=8)
        self.assertAlmostEqual(projection['AV'], 95_000 + projection['W'] - 79_957.25, places=7)
        self.assertEqual((flow['M'], flow['N'], flow['O']), (projection['AV'], projection['AV'], 0))

    def test_state_payroll_reduces_take_home_once_and_remains_separate_from_current_tax(self) -> None:
        """Match published statewide charges and federal wage bases for one job."""
        job = OregonWageInputs(
            gross_wages=80_000, elective_retirement_deferral=4000, payroll_hsa_contribution=2000,
            assessable_hours=2000, employee_paid_leave_share=.6, employee_hours_assessment_share=.5,
        )
        model = OregonAnnualModel(self.fixture(wages=True), OregonAnnualYear(jobs=(job,), aca_eligible=False))
        result = model.run(((0, 0, 0, 0),), audit=True).years[0]
        flow, projection = result.audit['Cash_Flow'], result.audit['Projection']
        self.assertAlmostEqual(flow['AB'], 74_000 - (74 + 468 + 24), places=8)
        self.assertEqual(projection['AR'], 5967)
        self.assertEqual(projection['AU'], 0)
        self.assertAlmostEqual(projection['AK'], 74_000)
        self.assertEqual(projection['W'], 0)
        self.assertAlmostEqual(flow['N'], flow['M'])
        self.assertAlmostEqual(flow['Y'] - flow['N'] - flow['P'], flow['T'])

    def test_joint_payroll_caps_use_spouse_hsa_and_settle_state_employee_cost_once(self) -> None:
        """Use the federal and Oregon wage caps once per worker around the threshold."""
        primary = OregonWageInputs(
            gross_wages=200_000, elective_retirement_deferral=10_000, payroll_hsa_contribution=0,
            assessable_hours=2000, employee_paid_leave_share=.6, employee_hours_assessment_share=.5,
        )
        scenario = self.fixture(wages=True)
        for spouse_gross in (196_000, 200_000):
            with self.subTest(spouse_gross=spouse_gross):
                spouse = replace(
                    primary, gross_wages=spouse_gross, elective_retirement_deferral=0,
                    payroll_hsa_contribution=4000, assessable_hours=1700,
                )
                gross = primary.gross_wages + spouse_gross
                snapshot = scenario.years[0]
                row = replace(snapshot, projection={
                    **snapshot.projection, 'D': 60, 'F': 'MFJ', 'I': gross, 'J': 10_000, 'K': 4000,
                    'BT': primary.gross_wages, 'BU': spouse_gross,
                })
                joint = replace(scenario, years=(row,), inputs={
                    **scenario.inputs, PROFILE_ROW: 'Joint', 9: 59, 11: 2, 54: 999, 121: 2,
                })
                model = OregonAnnualModel(joint, OregonAnnualYear(jobs=(primary, spouse), aca_eligible=False))
                audit = model.run(((0, 0, 0, 0),), audit=True).years[0].audit
                flow, projection = audit['Cash_Flow'], audit['Projection']

                income_wages = gross - 14_000
                payroll_wages = gross - 4000
                capped = 192_300 + min(192_300, spouse_gross - 4000)
                federal_payroll = .062 * capped + .0145 * payroll_wages + .009 * (payroll_wages - 250_000)
                oregon_payroll = .001 * income_wages + .006 * capped + .012 * 3700
                federal = model.periods[0].year_tax.evaluate(
                    TaxInputs(income_wages, hsa_contribution=4000, payroll_tax=federal_payroll), 0, 0, 0,
                )
                current_tax = quote_oregon_candidate(
                    2027, 'MFJ', federal, allowable_aca_credit=0, primary_age=62,
                    spouse_age=60, federal_payroll_tax=federal_payroll,
                ).tax_due
                self.assertAlmostEqual(projection['AR'], federal_payroll, places=8)
                self.assertAlmostEqual(flow['AB'], income_wages - oregon_payroll, places=8)
                self.assertAlmostEqual(flow['M'], current_tax, places=8)
                self.assertAlmostEqual(flow['N'], current_tax, places=8)
                self.assertAlmostEqual(flow['T'], income_wages - oregon_payroll - current_tax - flow['P'], places=8)

    def test_admission_rejects_oversized_hours_and_payroll_in_retirement(self) -> None:
        """Keep Oregon employee facts within the workbook's per-worker and work-phase limits."""
        working = self.fixture(wages=True)
        job = OregonWageInputs(
            gross_wages=80_000, elective_retirement_deferral=4000, payroll_hsa_contribution=2000,
            assessable_hours=8784, employee_paid_leave_share=.6, employee_hours_assessment_share=.5,
        )
        OregonAnnualModel(working, OregonAnnualYear(jobs=(job,), aca_eligible=False))
        with self.assertRaisesRegex(ValueError, '8,784'):
            OregonAnnualModel(working, OregonAnnualYear(jobs=(replace(job, assessable_hours=8785),), aca_eligible=False))
        retired_job = replace(job, gross_wages=0, elective_retirement_deferral=0, payroll_hsa_contribution=0)
        zeros = replace(retired_job, assessable_hours=0)
        OregonAnnualModel(self.fixture(), OregonAnnualYear(jobs=(zeros,), aca_eligible=False))
        with self.assertRaisesRegex(ValueError, 'retired'):
            OregonAnnualModel(self.fixture(), OregonAnnualYear(jobs=(retired_job,), aca_eligible=False))

    def test_admission_rejects_household_outside_preview_scope(self) -> None:
        """Match the preview's opening ages, SEPP switch, and survivor control."""
        scenario = self.fixture()
        row = scenario.years[0]
        facts = OregonAnnualYear(jobs=(), aca_eligible=False)
        OregonAnnualModel(replace(
            scenario, inputs={**scenario.inputs, PROFILE_ROW: 'Joint', 8: 70, 9: 70, 54: 71},
            years=(replace(row, projection={**row.projection, 'C': 71, 'D': 71, 'F': 'MFJ'}),),
        ), facts)
        for inputs, projection, message in (
            ({8: 71}, {'C': 72}, 'opening age'),
            ({PROFILE_ROW: 'Joint', 9: 71, 54: 999}, {'D': 72, 'F': 'MFJ'}, 'opening age'),
            ({}, {'C': 63}, 'projection ages'),
            ({68: 1}, {}, 'SEPP'),
            ({PROFILE_ROW: 'Joint', 9: 59, 54: 61}, {'D': 60}, 'survivor'),
            ({PROFILE_ROW: 'Joint', 9: 59, 54: 999}, {'D': 60}, 'filing status'),
        ):
            with self.subTest(inputs=inputs), self.assertRaisesRegex(ValueError, message):
                OregonAnnualModel(replace(
                    scenario, inputs={**scenario.inputs, **inputs},
                    years=(replace(row, projection={**row.projection, **projection}),),
                ), facts)

    def test_aca_cliff_settles_the_same_credit_and_oregon_liability_once(self) -> None:
        """A best but unfunded draw keeps the credit and records the actual shortfall."""
        scenario = self.fixture()
        snapshot = scenario.years[0]
        row = replace(
            snapshot, projection={**snapshot.projection, 'O': 55_000, 'AW': 47_509.485},
            health={**snapshot.health, 'D': 'ACA', 'F': 8000, 'M': 8000, 'N': 11_000, 'O': 15_000},
        )
        scenario = replace(scenario, years=(row,),
                           opening_projection={**scenario.opening_projection, 'BE': 6_000.0073})
        model = OregonAnnualModel(scenario, OregonAnnualYear(jobs=(), aca_eligible=True))
        result = model.run(((0, 0, 0, 0),), audit=True).years[0]
        flow, projection = result.audit['Cash_Flow'], result.audit['Projection']
        self.assertAlmostEqual(projection['W'], 5000, places=8)
        self.assertEqual(projection['BL'], 60_000)
        self.assertEqual(flow['AC'], 4868)
        self.assertAlmostEqual(flow['M'], 4952 + 4406.525, places=8)
        self.assertAlmostEqual(flow['Y'], 55_000 + 5000 + 4868, places=8)
        self.assertAlmostEqual(result.nominal_shortfall, .01, places=8)

    def test_non_oregon_admission_wrong_period_and_missing_job_facts_fail_closed(self) -> None:
        """The adapter needs the Oregon identity and one dated supported snapshot."""
        assumptions = OregonAnnualYear(jobs=(), aca_eligible=False)
        with self.assertRaisesRegex(ValueError, 'Oregon'):
            OregonAnnualModel(self.base, assumptions)
        scenario = self.fixture()
        with self.assertRaisesRegex(ValueError, '2027'):
            OregonAnnualModel(replace(scenario, years=(replace(scenario.years[0], year=2028),)), assumptions)
        with self.assertRaisesRegex(ValueError, 'wage'):
            OregonAnnualModel(self.fixture(wages=True), assumptions)
        with self.assertRaisesRegex(ValueError, '[Uu]nsupported'):
            AnnualModel(scenario)
