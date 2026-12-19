"""Check the recorded six-state baseline (CA, FL, TX, KS, OR, MO) and the rules that protect it."""

from __future__ import annotations

import gzip
import json
import math
import os
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from risk_engine.annual import reconcile, reconciled_line
from risk_engine.native_annual import NativeAnnualModel
from risk_engine.scenario import load_state_runtime_scenario
import baseline_diff
import shared_state_baseline as baseline

# TRANSITIONAL until unit K-5: per baseline, the audited values of the results shown (whole-dollar requests)
# that differ by more than a cent from the engine run under the workbook's own cent requests.
WALK_MOVES = {'ca-single': 348, 'ca-joint': 288, 'fl-single': 384, 'fl-joint': 372, 'tx-single': 384, 'tx-joint': 372,
              'ks-single': 41, 'ks-joint': 41, 'or-single': 90, 'or-joint': 180, 'mo-single': 360, 'mo-joint': 307}


# Pinned so that any change to a recorded file shows in review. Recording a new baseline
# means deleting the old file and changing this value in the same reviewed change.
MANIFEST = '793e833c38f073ae6485e16f98b2a6d6aea66eca3c57167a853bac78feb09fb6'


class BaselineRecordTests(TestCase):
    """Keep the stored figures complete, pinned and impossible to overwrite by accident."""

    def test_every_case_is_recorded_and_the_manifest_is_pinned(self) -> None:
        """All twelve cases exist and their bytes match the reviewed manifest."""
        for case in baseline.CASES:
            self.assertTrue(baseline.path(case).is_file(), case.name)
        self.assertEqual(baseline.manifest(), MANIFEST)

    def test_each_record_names_its_case_and_build(self) -> None:
        """A stored file says which case and which release build produced it."""
        for case in baseline.CASES:
            with gzip.open(baseline.path(case), 'rt', encoding='utf-8') as stream:
                record = json.load(stream)
            self.assertEqual(record['case'], case.name)
            self.assertEqual(record['build_option'], baseline.OPTION)
            self.assertEqual(len(record['source_commit']), 40)
            self.assertEqual(set(record['sheets']), set(baseline.SHEETS))

    def test_released_full_horizon_cases_cover_every_year(self) -> None:
        """Each case records its plan's years: 40 or more, Oregon's 36 (ages 63 to 98), Kansas's short horizon."""
        for case in baseline.CASES:
            years = [address for address in baseline.read(case)['Projection']
                     if address.startswith('A') and address[1:].isdigit() and int(address[1:]) >= 6]
            if case.state == 'KS':
                self.assertLess(len(years), 10, case.name)
            elif case.state == 'OR':
                self.assertEqual(len(years), 36, case.name)
            else:
                self.assertGreaterEqual(len(years), 40, case.name)

    def test_florida_and_texas_ledgers_are_identical(self) -> None:
        """Neither state taxes income, so the recorded annual sheets must match exactly."""
        for profile in ('Single', 'Joint'):
            florida = baseline.read(baseline.Case('FL', profile))
            texas = baseline.read(baseline.Case('TX', profile))
            self.assertEqual(baseline.differences(florida, texas), [], profile)

    def test_an_existing_record_is_never_overwritten(self) -> None:
        """Writing a case that exists fails and leaves the file unchanged."""
        with TemporaryDirectory() as directory, patch.object(baseline, 'BASELINE', Path(directory)):
            case = baseline.Case('TX', 'Single')
            sheets = {name: {'A6': (1.0).hex()} for name in baseline.SHEETS}
            first = baseline.write(case, sheets, commit='0' * 40)
            before = first.read_bytes()
            with self.assertRaises(FileExistsError):
                baseline.write(case, {name: {} for name in baseline.SHEETS}, commit='1' * 40)
            self.assertEqual(first.read_bytes(), before)


class DifferenceTests(TestCase):
    """Name every moved figure and accept only floating-point noise."""

    @staticmethod
    def _sheets(**cells: float | str) -> dict[str, dict[str, str]]:
        """Put cells on Projection and leave the other sheets empty."""
        values = {address: value.hex() if isinstance(value, float) else value for address, value in cells.items()}
        return {name: (values if name == 'Projection' else {}) for name in baseline.SHEETS}

    def test_noise_within_tolerance_is_accepted(self) -> None:
        """A change of a few units in the last place, or below 1e-7 dollars, is not a difference."""
        value = 9771190.56626902
        self.assertEqual(baseline.differences(self._sheets(BH65=value), self._sheets(BH65=value + 4e-9)), [])
        self.assertEqual(baseline.differences(self._sheets(T7=0.0), self._sheets(T7=5e-8)), [])

    def test_large_values_accept_eight_ulps_and_reject_nine(self) -> None:
        """Above the absolute floor the allowance is exactly eight units in the last place."""
        value = 2.0 ** 30
        step = math.ulp(value)
        self.assertGreater(step, baseline.ABSOLUTE)
        self.assertEqual(baseline.differences(self._sheets(BH65=value), self._sheets(BH65=value + 8 * step)), [])
        self.assertEqual(len(baseline.differences(self._sheets(BH65=value), self._sheets(BH65=value + 9 * step))), 1)

    def test_a_cent_or_a_ten_millionth_is_reported_with_its_cell(self) -> None:
        """Any larger change is listed with the sheet, cell and both values."""
        found = baseline.differences(self._sheets(T7=100.0), self._sheets(T7=100.01))
        self.assertEqual(found, ['Projection!T7: 100.0 -> 100.01'])
        self.assertEqual(len(baseline.differences(self._sheets(T7=0.0), self._sheets(T7=2e-7))), 1)

    def test_added_removed_and_text_changes_are_reported(self) -> None:
        """A cell that appears, disappears or changes text is never treated as equal."""
        self.assertEqual(len(baseline.differences(self._sheets(T7=1.0), self._sheets())), 1)
        self.assertEqual(len(baseline.differences(self._sheets(), self._sheets(T7=1.0))), 1)
        self.assertEqual(len(baseline.differences(self._sheets(B5='Funded'), self._sheets(B5='Shortfall'))), 1)
        self.assertEqual(len(baseline.differences(self._sheets(T7=1.0), self._sheets(T7='#N/A'))), 1)

    def test_a_missing_sheet_is_named(self) -> None:
        """A recalculation without one of the annual sheets is reported, not a KeyError."""
        recalculated = {name: {} for name in baseline.SHEETS if name != 'Roth_Access'}
        found = baseline.differences({name: {} for name in baseline.SHEETS}, recalculated)
        self.assertEqual(found, ['Roth_Access: missing from the recalculated figures'])


class WorkerCountTests(TestCase):
    """Calc recalculations run one at a time unless the environment asks for more."""

    def test_one_recalculation_at_a_time_by_default(self) -> None:
        """A hosted runner runs one Calc process; a local run may ask for more."""
        self.assertEqual(baseline.worker_count({}), 1)
        self.assertEqual(baseline.worker_count({baseline.WORKERS_VARIABLE: '4'}), 4)
        with self.assertRaisesRegex(ValueError, 'at least 1'):
            baseline.worker_count({baseline.WORKERS_VARIABLE: '0'})

    def test_capture_all_uses_the_default_worker_count(self) -> None:
        """Recalculating every case without a count starts a pool of one Calc process."""
        pools: list[int] = []

        class Pool:
            """Record the pool size and run each case in turn."""

            def __init__(self, max_workers: int) -> None:
                """Record the requested size."""
                pools.append(max_workers)

            def __enter__(self) -> 'Pool':
                """Enter the pool."""
                return self

            def __exit__(self, *exc: object) -> None:
                """Leave the pool."""

            def map(self, function: Callable[[baseline.Case], object], items: Iterable[baseline.Case]) -> Iterator[object]:
                """Run serially."""
                return map(function, items)

        with patch.dict(os.environ), \
                patch.object(baseline, 'build_source', return_value=Path('source.xlsm')), \
                patch.object(baseline, 'capture', return_value={}), \
                patch.object(baseline, 'ThreadPoolExecutor', Pool):
            os.environ.pop(baseline.WORKERS_VARIABLE, None)
            baseline.capture_all(baseline.CASES)
        self.assertEqual(pools, [1])


@skipUnless(baseline.SOFFICE, 'LibreOffice Calc is required to recalculate the release source')
class RecalculatedBaselineTests(TestCase):
    """Rebuild the release source from this checkout and compare every recorded figure."""

    def test_this_checkout_reproduces_every_recorded_figure(self) -> None:
        """Every annual figure of the six states matches the recorded baseline, apart from listed moves."""
        problems = baseline_diff.state_problems(baseline.capture_all(baseline.CASES))
        self.assertEqual(problems, [], '\n'.join(problems))


@skipUnless(baseline.SOFFICE, 'LibreOffice Calc is required to recalculate the release source')
class PythonEngineTests(TestCase):
    """The Python annual model prices all six states as the recorded release does.

    TRANSITIONAL until unit K-5: each recalculated workbook is held to the engine under the
    workbook's own cent requests, and the values the whole-dollar walk moves are pinned per
    case (``WALK_MOVES``; the same counts ``test_risk_reconcile_walk_undone`` reads from the
    v1.7.0 records).
    """

    def test_python_reconciles_every_recorded_year_of_the_twelve_baselines(self) -> None:
        """Each recalculated case shows the recorded figures, and the Python model matches every field."""
        cases = baseline.CASES
        moved: dict[str, int] = {}
        with TemporaryDirectory(prefix='shared-state-engine-') as temporary:
            directory = Path(temporary)
            source = baseline.build_source(directory / 'build')
            with ThreadPoolExecutor(max_workers=baseline.worker_count()) as pool:
                calculated = dict(zip(cases, pool.map(
                    lambda case: baseline.recalculate_case(source, case, directory), cases), strict=True))
            for case, path in calculated.items():
                with self.subTest(case=case.name):
                    found = baseline_diff.unlisted({case.name: baseline.read(case)},
                                                   {case.name: baseline.read_sheets(path)})
                    self.assertEqual(found[:20], [], f'{len(found)} figures moved without a listed move')
                    scenario = load_state_runtime_scenario(path)
                    self.assertEqual(scenario.state_policy.jurisdiction, case.state)
                    model = NativeAnnualModel(scenario)
                    plan = model.run(model.baseline_returns, audit=True)
                    receipt = reconcile(model, plan)
                    self.assertEqual(receipt['years'], len(scenario.years))
                    # Every audited field of every year, including state AGI, taxable income, tax and credit.
                    # Those from the first brokerage sale with a yield are counted as known H2 differences.
                    audited = sum(len(cells) for year in plan.years for cells in year.audit.values())
                    self.assertEqual(receipt['values_compared'] + receipt['known_h2_values'], audited)
                    if case.state in ('KS', 'OR', 'MO'):
                        self.assertEqual(audited, 100 * len(scenario.years))
                    self.assertIsNone(receipt['request_rule_ended_year'])
                    moved[case.name] = receipt['known_walk_values_differing']
                    print(f'\nshared-state baseline {case.name}: {reconciled_line(receipt)}')
        print(f'\nshared-state baselines: {len(moved)} of {len(cases)} reconcile; values the whole-dollar walk moves by '
              f'more than a cent: {moved}')
        self.assertEqual(moved, WALK_MOVES)
