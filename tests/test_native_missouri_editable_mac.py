"""Test Missouri evidence admission without launching Excel."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from openpyxl import Workbook
from openpyxl.worksheet.datavalidation import DataValidation

from desktop_benchmark import read_json
import mac_funding_proof_driver as mac_driver
import missouri_editable_mac as mac


def specification() -> dict:
    """Define two different fictional assumption sets and a separate verifier."""
    command = ['python3', 'verify.py', '{base}', '{first}', '{stale}', '{saved}']
    return {'candidate_sha256': 'f' * 64, 'seed': 2026, 'cases': {
        'Single': {'overrides': {'Inputs': {'F37': 40_000}}, 'edited_budget': 42_000, 'verify': command},
        'Joint': {'overrides': {'Inputs': {'F37': 60_000}}, 'edited_budget': 63_000, 'verify': command},
    }}


class MissouriEditableMacTests(TestCase):
    def setUp(self) -> None:
        """Keep the working copies Excel opens in a disposable stand-in for Excel's container."""
        self.excel_documents = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(mac_driver, 'EXCEL_DOCUMENTS', self.excel_documents))

    def test_route_differs_from_prerun_and_changes_only_the_budget_between_runs(self) -> None:
        """Verify literal input overlays before opening Excel."""
        spec = specification()
        mac.validate_spec(spec)
        for profile, other in [('Single', 'Joint'), ('Joint', 'Single')]:
            with self.subTest(profile=profile):
                staged = mac.fixture_values(spec, profile, 'staged')
                base = mac.fixture_values(spec, profile, 'base')
                edited = mac.fixture_values(spec, profile, 'edited')
                self.assertEqual((staged['Plan Inputs']['F9'], staged['Plan Inputs']['F10']), ('FL', other))
                self.assertEqual((base['Plan Inputs']['F9'], base['Plan Inputs']['F10']), ('MO', profile))
                self.assertEqual(base['Plan Inputs']['B4'], 3)
                self.assertEqual(base['Risk_Settings'], {'B29': 1000, 'B30': 2026})
                expected = {**base, 'Plan Inputs': {**base['Plan Inputs'],
                            mac.BUDGET_CELL: spec['cases'][profile]['edited_budget']}}
                self.assertEqual(edited, expected)

    def test_requires_real_visible_missouri_and_filing_dropdowns(self) -> None:
        """Reject the prepared-only dropdown and a hidden dropdown despite valid values."""
        for states, hidden in [('CA,FL,TX,OR,KS', False), ('CA,FL,TX,OR,KS,MO', True),
                               ('CA,FL,TX,OR,KS,MO', False)]:
            with self.subTest(states=states, hidden=hidden), TemporaryDirectory() as folder:
                workbook = Workbook()
                editor = workbook.active
                editor.title = 'Plan Inputs'
                for address, values in [('F9', states), ('F10', 'Joint,Single')]:
                    rule = DataValidation(type='list', formula1=f'"{values}"', showDropDown=hidden)
                    editor.add_data_validation(rule)
                    rule.add(address)
                path = Path(folder) / 'editor.xlsx'
                workbook.save(path)
                if hidden or 'MO' not in states:
                    with self.assertRaisesRegex(ValueError, 'dropdown choices'):
                        mac.verify_dropdowns(path)
                else:
                    mac.verify_dropdowns(path)

    def test_require_distinct_budget_and_all_four_independent_inputs(self) -> None:
        """Disallow fixtures which cannot demonstrate meaningful independent comparisons."""
        for field, value in (
            ('edited_budget', 40_000), ('edited_budget', False), ('edited_budget', float('inf')),
            ('verify', ['python3', '{saved}']), ('verify', ['{base}', '{first}', '{stale}', '{saved}']),
        ):
            with self.subTest(field=field, value=value):
                spec = specification()
                spec['cases']['Single'][field] = value
                with self.assertRaises(ValueError):
                    mac.validate_spec(spec)

    def test_independent_verifier_must_compare_each_full_run_and_base_year(self) -> None:
        """Reject empty, partial, and falsely labeled comparator results."""
        candidate = {'base': {'years': 40, 'compared_fields': 400},
                     'edited_base': {'years': 40, 'compared_fields': 400},
                     'first_batch': {'outcomes': 2033, 'ranked_histories': 3, 'compared_fields': 2033},
                     'rerun': {'outcomes': 2033, 'ranked_histories': 3, 'compared_fields': 2033}}
        self.assertEqual(mac.verify_financial_counts(candidate, 40), candidate)
        for key, incomplete in [('base', {'years': 39, 'compared_fields': 400}),
                                ('edited_base', {'years': 40, 'compared_fields': 0}),
                                ('first_batch', {'outcomes': 2032, 'ranked_histories': 3, 'compared_fields': 2033}),
                                ('rerun', {'outcomes': 2033, 'ranked_histories': 2, 'compared_fields': 2033})]:
            with self.subTest(section=key), self.assertRaisesRegex(ValueError, key):
                mac.verify_financial_counts({**candidate, key: incomplete}, 40)

    def test_record_only_when_reopen_matches_and_copy_hashes_are_known(self) -> None:
        """Exercise the complete native dispatch with a file-only Excel stand-in."""
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            candidate = directory / 'input.xlsm'
            candidate.write_text('exact candidate')
            excel = FileExcel()
            with patch.object(mac, 'verified_fixture', return_value=(candidate, specification())):
                evidence = mac.run_case(directory, 'Single', excel)
            self.assertEqual(excel.calls, ['open', 'select', 'save', 'run', 'save',
                                           'edit', 'save', 'run', 'save', 'inspect',
                                           'close', 'open', 'inspect', 'close'])
            self.assertEqual(set(evidence['sha256']), set(mac.ARTIFACTS.values()))
            self.assertEqual(evidence, read_json(directory / 'native.json'))
            self.assertEqual((directory / 'before.txt').read_text(), (directory / 'reopened.txt').read_text())
            self.assertEqual(evidence['observation_sha256'],
                             {name: mac.digest(directory / name) for name in mac.OBSERVATIONS})
            with self.assertRaisesRegex(ValueError, 'fresh'):
                with patch.object(mac, 'verified_fixture', return_value=(candidate, specification())):
                    mac.run_case(directory, 'Single', excel)

    def test_live_observation_checks_route_seed_and_outcome_count(self) -> None:
        """Keep real native controls in the matrix format and reject altered receipts."""
        requested = ['3', 'MO', 'Single', '1.000E+3', '4.294967295E+9', 'current', 'complete',
                     '2.033E+3', '5', '6', '7', 'Visible base result', 'Risk results are current.']
        matrix, summary = mac.live_observation('\n'.join(requested), 'Single', 2**32 - 1)
        self.assertEqual(matrix.splitlines(), ['3', 'MO', 'Single', '1000', '4294967295',
                                               'current', 'complete', '2033', '5', '6', '7'])
        self.assertEqual(summary.splitlines(), requested[-2:])
        for index, value in ((1, 'FL'), (3, 'NaN'), (4, '4294967294'), (7, '2032'), (9, '1.2')):
            with self.subTest(index=index), self.assertRaises(ValueError):
                changed = requested.copy()
                changed[index] = value
                mac.live_observation('\n'.join(changed), 'Single', 2**32 - 1)

    def test_changed_reopen_leaves_raw_files_without_completion_receipt(self) -> None:
        """Keep failed native attempts available for diagnosis."""
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            candidate = directory / 'input.xlsm'
            candidate.write_text('candidate')
            with patch.object(mac, 'verified_fixture', return_value=(candidate, specification())):
                with self.assertRaisesRegex(ValueError, 'Reopening'):
                    mac.run_case(directory, 'Joint', FileExcel(changed_reopen=True))
            self.assertTrue((directory / 'reopened.xlsm').exists())
            self.assertFalse((directory / 'native.json').exists())


class FileExcel:
    """Track native calls without opening Excel or claiming desktop evidence."""

    def __init__(self, *, changed_reopen: bool = False) -> None:
        """Prepare an empty session with an optional incorrect reopen result."""
        self.calls: list[str] = []
        self.changed_reopen = changed_reopen
        self.profile = ''

    def pid(self) -> str:
        """Return one stable process identity."""
        return '42'

    def environment(self, bundle: Path, machine: str, channel: str) -> dict:
        """Return a fake installed build for only the orchestration test."""
        return {'excel_build': 'fixture-build'}

    def call(self, action: str, working: Path, *args: str) -> str:
        """Record the dispatch and emulate physical save and exact reopen."""
        self.calls.append(action)
        if action == 'open':
            self.assert_open(working, args)
            return 'policy-unchanged|/Applications/Microsoft Excel.app'
        if action == 'select':
            self.profile, = args
        if action == 'edit':
            return 'edited|stale'
        if action == 'save':
            working.write_text('captured ' + ' '.join(self.calls))
        if action == 'inspect':
            caption = ('Changed result' if self.changed_reopen and self.calls.count('open') == 2 else 'Original result')
            return f'3\nMO\n{self.profile}\n1.0E+3\n2026.0\ncurrent\ncomplete\n2033\n5\n6\n7\n{caption}\nRisk results are current.'
        return action

    def assert_open(self, working: Path, args: tuple[str, ...]) -> None:
        """Require each open to pass the fingerprint of the current physical file."""
        assert args == (mac.digest(working),)
