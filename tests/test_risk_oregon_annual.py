"""Reconcile Oregon ordinary-income draws and state charges through annual settlement."""

from dataclasses import replace
from pathlib import Path
import unittest

from filing_profile import PROFILE_ROW
from risk_engine.annual import AnnualModel
from risk_engine.oregon_annual import OregonAnnualModel, OregonAnnualYear
from risk_engine.oregon_funding import OregonWageInputs
from risk_engine.scenario import Scenario, load_scenario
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
            'BT': 78_000 if wages else 0, 'BU': 0,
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
