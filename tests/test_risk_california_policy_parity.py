"""Check the California v2 parity matrix without running a spreadsheet engine."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import Workbook

from california_policy_parity import HISTORICAL_CASES, plan_cases, select_cases, verify_candidate


class CaliforniaParityTests(unittest.TestCase):
    def test_existing_cases_retain_independent_expectations(self) -> None:
        """Include the historical tax fixtures and an inspected no-shock trial."""
        shared, cases = plan_cases()
        self.assertEqual(shared['Tax_Tables']['B219'], 0)
        for name in HISTORICAL_CASES:
            with self.subTest(case=name):
                fixture = cases[name]
                self.assertEqual(fixture['overrides']['Risk_Trials']['B3'], 1)
                self.assertEqual(fixture['overrides']['Risk_Settings']['B31'], 0)
                self.assertTrue(any(check.get('sheet', 'Projection') == 'Projection' and 'age' in check
                                    for check in fixture['expects']))

    def test_new_threshold_cases_isolate_credit_and_surcharge(self) -> None:
        """Lock the hand-calculated deltas on both sides of the modeled boundaries."""
        _, cases = plan_cases()
        for index, offset in enumerate(('below', 'at', 'above')):
            with self.subTest(offset=offset):
                credit = cases[f'california_published_credit_{offset}_threshold']
                surtax = cases[f'california_published_surtax_{offset}_threshold']
                credit_check = next(check for check in credit['expects'] if check.get('column') == 'CD')
                surtax_check = next(check for check in surtax['expects'] if check.get('column') == 'AT')
                # Form 540: $6 per exemption for each $2,500 over the threshold, or part of one;
                # three exemptions, $25 over, so one step: 474 - 3 x 6 = 456.
                self.assertEqual(credit_check['equals'], (474, 474, 456)[index])
                self.assertEqual(surtax_check['equals'], (0, 0, 1)[index])
                self.assertEqual(surtax['overrides']['Risk_Trials']['B3'], 2201 if offset == 'at' else 1)

    def test_surtax_cases_zero_every_ordinary_california_rate(self) -> None:
        """The surtax cases leave the 1% surtax alone: the joint rates (B30:B38) and the single rates are zero.

        The California workbook prices a joint return from ``Tax_Tables!B30:B38``; the common
        setup stopped zeroing them when the shared state table took over in other workbooks, so
        California's ordinary tax (88,723.10 at $999,900) was added to the 1% surtax checked here.
        """
        shared, cases = plan_cases()
        for offset in ('below', 'at', 'above'):
            with self.subTest(offset=offset):
                tables = {**shared['Tax_Tables'], **cases[f'california_published_surtax_{offset}_threshold']['overrides']['Tax_Tables']}
                self.assertEqual({row: tables.get(f'B{row}') for row in (*range(30, 39), *range(160, 169))},
                                 dict.fromkeys((*range(30, 39), *range(160, 169)), 0))
                self.assertEqual((tables['B44'], tables['B45']), (.01, 1000000))

    def test_credit_expectations_follow_the_form_540_steps(self) -> None:
        """Each credit case expects the published credit less $6 per exemption for each $2,500 step or part of one."""
        _, cases = plan_cases()
        for offset, over in (('below', -25), ('at', 0), ('above', 25)):
            with self.subTest(offset=offset):
                check = next(check for check in cases[f'california_published_credit_{offset}_threshold']['expects']
                             if check.get('column') == 'CD')
                steps = -(-max(0, over) // 2500)
                self.assertEqual(check['equals'], 474 - 3 * 6 * steps)

    def test_requested_cases_fail_closed_on_unknown_or_duplicate_name(self) -> None:
        """Never silently run a different case than the one specified."""
        _, cases = plan_cases()
        case = HISTORICAL_CASES[0]
        self.assertEqual(select_cases(cases, [case]), [cases[case]])
        self.assertEqual(select_cases(cases, []), list(cases.values()))
        with self.assertRaisesRegex(ValueError, 'Unknown California parity case'):
            select_cases(cases, [case, 'missing'])
        with self.assertRaisesRegex(ValueError, 'repeated'):
            select_cases(cases, [case, case])

    def test_legacy_workbook_cannot_count_as_v2_parity(self) -> None:
        """Require explicit authoring before starting expensive workbook fixtures."""
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'legacy.xlsx'
            workbook = Workbook()
            results = workbook.create_sheet('Risk_Data')
            results['Z1'], results['Z2'], results['Z6'] = 'current', 'retirement-risk-native-v1', 'complete'
            workbook.save(path)
            workbook.close()
            with self.assertRaisesRegex(ValueError, 'explicit California v2'):
                verify_candidate(path)
