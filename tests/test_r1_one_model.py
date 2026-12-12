"""R1 guard tests: one model for every state, through age 105, with no state- or year-specific shortcut.

These are added before the work that makes them pass. A check that the current workbook does not
meet yet is an expected failure, so the suite stays green while each one is a named gap; when a
state is admitted its expected failure becomes an unexpected success, which fails the run until
the marker is removed.
"""

from __future__ import annotations

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, expectedFailure, skipUnless

from pyopenvba import ExcelFile

from fresh_risk_fixture import fresh_risk_workbook
import input_order
from r1_one_model import (
    CASES, LAST_AGE, SOFFICE, Outcome, assess_all, release_sheets, runner_routines, state_sheets,
)


ROOT = Path(__file__).resolve().parents[1]
RECALCULATE = os.environ.get('R1_RECALCULATE') == '1'


class ReleaseStructureTests(TestCase):
    """The release has one shared sheet set and one state-neutral runner."""

    def test_release_source_has_no_state_or_year_sheets(self) -> None:
        """No Oregon, Kansas or Missouri sheet, and no sheet named for one year."""
        self.assertEqual(state_sheets(release_sheets()), [])

    def test_the_routine_scan_names_every_declared_state_routine(self) -> None:
        """Declared routines with a state in the name are found; calls and other routines are not."""
        source = ('Private Sub RebuildMissouriTrial(ByVal book As Workbook)\n'
                  'Private Function RefreshMissouriUnpaidCapture() As Boolean\n'
                  'Sub RequireMissouriDebtFormulas()\n'
                  'Public Function ReadOrderedKansasFacts() As Variant\n'
                  'Private Sub BeginOregonReceipt()\n'
                  '    RebuildMissouriTrial book\n'
                  'Private Sub CaptureTrial()\n')
        self.assertEqual(runner_routines(source), [
            'BeginOregonReceipt', 'ReadOrderedKansasFacts', 'RebuildMissouriTrial', 'RefreshMissouriUnpaidCapture',
            'RequireMissouriDebtFormulas'])

    def test_release_runner_calls_no_state_routine(self) -> None:
        """The built runner declares no routine named for one state."""
        with ExcelFile(fresh_risk_workbook()) as workbook:
            source = '\n'.join(workbook.vba_modules().values())
        self.assertEqual(runner_routines(source), [])


class CaseSelectionTests(TestCase):
    """Each case selects the scenario slot it edits."""

    def test_every_case_selects_scenario_3(self) -> None:
        """The release opens on scenario 1, so each case selects scenario 3 before its edits apply."""
        sheet, field = input_order.literal_location('B4', ordered=True)
        for case in CASES:
            with self.subTest(case=case.name):
                self.assertEqual(case.overrides()[sheet][field], 3)


@skipUnless(SOFFICE and RECALCULATE, 'Set R1_RECALCULATE=1 with LibreOffice installed to recalculate every case')
class OrdinaryHouseholdTests(TestCase):
    """Each state accepts the ordinary household at opening ages 40, 62 and 70 and prices every year to 105."""

    outcomes: dict[str, Outcome]

    @classmethod
    def setUpClass(cls) -> None:
        """Build the release source once and recalculate every case."""
        cls.folder = TemporaryDirectory(prefix='r1-cases-')
        cls.outcomes = assess_all(Path(cls.folder.name))

    @classmethod
    def tearDownClass(cls) -> None:
        """Remove the recalculated copies."""
        cls.folder.cleanup()

    def check_state(self, state: str) -> None:
        """Every case of one state is admitted and priced each year through 105."""
        for case in (case for case in CASES if case.state == state):
            outcome = self.outcomes[case.name]
            with self.subTest(case=case.name):
                self.assertEqual(outcome.admitted_years, LAST_AGE - case.age + 1)
                self.assertEqual(outcome.last_age, LAST_AGE)
                self.assertEqual(outcome.years, LAST_AGE - case.age)
                self.assertEqual(outcome.unpriced, ())

    def test_california(self) -> None:
        """California."""
        self.check_state('CA')

    def test_florida(self) -> None:
        """Florida."""
        self.check_state('FL')

    def test_texas(self) -> None:
        """Texas."""
        self.check_state('TX')

    @expectedFailure
    def test_kansas(self) -> None:
        """Kansas: the input checks refuse the ordinary plan until Phase 2 routes its state facts."""
        self.check_state('KS')

    @expectedFailure
    def test_oregon(self) -> None:
        """Oregon: the input checks refuse the ordinary plan until Phase 2 routes its state facts."""
        self.check_state('OR')

    def test_missouri(self) -> None:
        """Missouri."""
        self.check_state('MO')

