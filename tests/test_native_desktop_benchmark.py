"""Test fixture provenance and fail-closed desktop evidence."""

from __future__ import annotations

import contextlib
from io import BytesIO, StringIO
from pathlib import Path
from shutil import copyfile, copytree
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from openpyxl import Workbook as Spreadsheet
from pyopenvba import ExcelFile

import input_order
import desktop_benchmark as benchmark
import desktop_evidence as evidence
from fresh_risk_fixture import FRESH_COMMIT, fresh_risk_workbook, git_with_fresh_workbook
from xlsx_read import Workbook


class EditedReferenceTests(unittest.TestCase):
    def test_authoring_options_follow_the_pinned_release_schema(self) -> None:
        """Rebuild the edited reference with the same state policy as the desktop input."""
        self.assertEqual(benchmark.reference_authoring_options('retirement-risk-native-v1'), ())
        self.assertEqual(benchmark.reference_authoring_options('retirement-risk-native-v2'),
                         ('--test-california-policy',))
        with self.assertRaisesRegex(ValueError, 'unsupported native schema'):
            benchmark.reference_authoring_options('retirement-risk-native-v3')
        self.assertEqual(benchmark.reference_authoring_options('retirement-risk-native-v4'),
                         ('--test-multi-state-runtime',))
        self.assertEqual(benchmark.reference_authoring_options('retirement-risk-native-v5'),
                         ('--test-state-filing-runtime',))
        self.assertEqual(benchmark.reference_authoring_options('retirement-risk-native-v6'),
                         ('--test-state-catalog-runtime',))
        with self.assertRaisesRegex(ValueError, 'unsupported native schema'):
            benchmark.reference_authoring_options('retirement-risk-native-v7')

    def test_edited_reference_keeps_the_pinned_state_and_profile(self) -> None:
        """Keep the saved state and applicable profile when editing the horizon."""
        archive = BytesIO()
        with ZipFile(archive, 'w'):
            pass
        single = {'household_filing_profile': 'Single'}
        for version, mode, state, profile, ordered in (
            ('v4', '--test-multi-state-runtime', 'FL', {}, False),
            ('v5', '--test-state-filing-runtime', 'FL', single, False),
            ('v6', '--test-state-catalog-runtime', 'TX', single, False),
            ('v5', '--test-ordered-inputs-runtime', 'FL', single, True),
            ('v6', '--test-ordered-state-catalog-runtime', 'TX', single, True),
        ):
            fixture = {'fixture': 'extended-125', 'risk_schema': f'retirement-risk-native-{version}',
                       'state_jurisdiction': state, 'pairs': 100, 'commit': 'a' * 40,
                       'overrides': benchmark.overrides('extended-125', 100), **profile}
            with (self.subTest(version=version, ordered=ordered), TemporaryDirectory() as folder,
                  patch.object(benchmark, 'load_fixture', return_value=fixture),
                  patch.object(benchmark, 'git', return_value=archive.getvalue()),
                  patch.object(benchmark, 'Workbook') as book,
                  patch.object(benchmark, 'write_values') as write,
                  patch.object(benchmark, 'check_workbook'),
                  patch.object(benchmark, 'digest', return_value='b' * 64),
                  patch.object(benchmark.subprocess, 'run') as run):
                desktop_input = book.return_value.__enter__.return_value
                desktop_input.parts = {input_order.SHEET} if ordered else set()
                benchmark.make_reference(Path(folder), 'soffice')
                calls = [call.args[0] for call in run.call_args_list]
                self.assertIn(mode, calls[0])
                (bootstrap_mode,) = benchmark.reference_authoring_options(fixture['risk_schema'])
                self.assertIn(bootstrap_mode, calls[-1])
                inputs = {'D53': 125, 'D136': state}
                if profile:
                    inputs['D137'] = 'Single'
                self.assertEqual(write.call_args.args[2]['Plan Inputs' if ordered else 'Inputs'],
                                 input_order.fixture_entries(inputs) if ordered else inputs)
                self.assertEqual(fixture['overrides']['Inputs'], {'D53': 125})

    def test_fixture_cannot_differ_from_its_pinned_scope(self) -> None:
        """Verify the pinned format, state and applicable profile before replay."""
        for schema, state in (('v4', 'FL'), ('v6', 'TX')):
            with self.subTest(schema=schema), TemporaryDirectory() as directory:
                self.check_fixture_scope(directory, schema, state)

    def check_fixture_scope(self, directory: str, schema: str, state: str) -> None:
        """Exercise a synthetic source and edited manifest for one native schema."""
        folder = Path(directory)
        source = folder / 'source.xlsm'
        book = Spreadsheet()
        book.active.title = 'Inputs'
        for cell, value in {'B4': 1, 'D8': 35, 'D53': 95, 'B136': state, 'D136': state,
                            'B137': 'Single', 'D137': 'Single'}.items():
            book.active[cell] = value
        settings, data = (book.create_sheet(name) for name in ('Risk_Settings', 'Risk_Data'))
        settings['B29'], settings['B30'] = 100, 2026
        data['Z2'], data['Z4'] = f'retirement-risk-native-{schema}', 'Excel 1.0'
        book.save(source)
        with ZipFile(source, 'a') as package:
            package.writestr('xl/vbaProject.bin', b'test-only runner pin')
        def git(*args: str) -> bytes:
            """Provide the same synthetic Git snapshot for each fixture replay."""
            return (b'a' * 40 + b'\n') if args[0] == 'rev-parse' else source.read_bytes()

        output = folder / 'fixture'
        with patch.object(benchmark, 'git', side_effect=git):
            benchmark.prepare(source, 'HEAD', benchmark.digest(source), output, 'example-95', 100)
            manifest = output / 'fixture.json'
            snapshot = benchmark.load_fixture(output)
            self.assertEqual(snapshot['state_jurisdiction'], state)
            rejected = [({'state_jurisdiction': 'CA'}, 'state differs'),
                        ({'state_jurisdiction': 'OR'}, 'state differs'),
                        ({'risk_schema': 'retirement-risk-native-v1'}, 'risk format differs')]
            if schema == 'v6':
                self.assertEqual(snapshot['household_filing_profile'], 'Single')
                rejected.append(({'household_filing_profile': 'Joint'}, 'profile differs'))
            for changes, error in rejected:
                with self.subTest(changes=changes):
                    manifest.unlink()
                    benchmark.write_json(manifest, {**snapshot, **changes})
                    with self.assertRaisesRegex(ValueError, error):
                        benchmark.load_fixture(output)
        rejected_source = folder / 'unsupported.xlsm'
        unsupported_state = 'NV' if schema == 'v6' else 'TX'
        benchmark.write_values(source, rejected_source, {'Inputs': {'D136': unsupported_state}})
        with (patch.object(benchmark, 'check_source', return_value=rejected_source.read_bytes()),
              self.assertRaisesRegex(ValueError, 'must contain a supported literal state')):
            benchmark.prepare(rejected_source, 'HEAD', benchmark.digest(rejected_source), folder / 'rejected',
                              'example-95', 100)
        self.assertFalse((folder / 'rejected').exists())


class DesktopBenchmarkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Build a real 100-pair input from a freshly built workbook pinned as a tracked commit."""
        cls.source = fresh_risk_workbook()
        git = patch.object(benchmark, 'git', side_effect=git_with_fresh_workbook)
        git.start()
        cls.addClassCleanup(git.stop)
        cls.temporary = TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.directory = Path(cls.temporary.name) / 'case'
        cls.source_hash = benchmark.digest(cls.source)
        benchmark.prepare(cls.source, FRESH_COMMIT, cls.source_hash, cls.directory, 'example-95', 100)
        benchmark.make_reference(cls.directory, 'unused-for-published-reference')
        cls.capture = cls.directory / 'capture.xlsm'
        copyfile(cls.directory / benchmark.INPUT, cls.capture)
        cls.run_metadata = {
            'platform': 'mac', 'phase': 'cold', 'repeat': 1, 'seconds': 60,
            'excel_build': 'test-build', 'excel_channel': 'test-channel', 'excel_bitness': 64,
            'os_build': 'test-os', 'architecture': 'arm64', 'machine': 'synthetic test host',
            'distribution': 'fictional release', 'macro_policy': 'test policy',
            'timing_method': 'test observation',
        }

    def test_pins_source_and_preserves_embedded_runner(self) -> None:
        fixture = benchmark.load_fixture(self.directory)
        self.assertEqual((fixture['pairs'], fixture['seed'], fixture['outcomes']), (100, 2026, 233))
        self.assertEqual(benchmark.digest(self.directory / 'reference.xlsm'), self.source_hash)
        self.assertEqual(benchmark.digest(self.source), self.source_hash)
        with Workbook(self.directory / benchmark.INPUT) as book:
            self.assertEqual(book['Risk_Settings']['B29'].value, 100)
        with ZipFile(self.source) as source, ZipFile(self.directory / benchmark.INPUT) as fixture_book:
            self.assertEqual(source.read('xl/vbaProject.bin'), fixture_book.read('xl/vbaProject.bin'))

    def test_wrong_release_hash_does_not_create_fixture(self) -> None:
        output = self.directory / 'rejected'
        with self.assertRaisesRegex(ValueError, 'pinned source'):
            benchmark.prepare(self.source, FRESH_COMMIT, '0' * 64, output, 'example-95', 100)
        self.assertFalse(output.exists())

    def test_fixture_replays_after_the_source_ref_moves(self) -> None:
        pinned = benchmark.read_json(self.directory / 'fixture.json')['commit']
        git = benchmark.git

        def moved_ref(*args: str) -> bytes:
            """Simulate a changed symbolic revision while keeping Git objects available."""
            if args[0] == 'rev-parse':
                return b'0000000000000000000000000000000000000000\n'
            return git(*args)

        with patch.object(benchmark, 'git', side_effect=moved_ref):
            self.assertEqual(benchmark.load_fixture(self.directory)['commit'], pinned)

    def test_prior_batch_cannot_be_recorded_as_a_native_run(self) -> None:
        """An unrun capture, or one no newer than a stamped input, is not a native run."""
        with self.assertRaisesRegex(ValueError, 'newly completed'):
            evidence.evidence(self.directory, self.capture.name, self.run_metadata)
        with TemporaryDirectory() as folder:
            stamped = Path(folder) / 'case'
            copytree(self.directory, stamped)
            (stamped / benchmark.INPUT).unlink()
            benchmark.write_values(self.directory / benchmark.INPUT, stamped / benchmark.INPUT,
                                   {'Risk_Data': {'Z7': 50000.0}})
            for name, stamp in (('same.xlsm', 50000.0), ('older.xlsm', 40000.0)):
                benchmark.write_values(self.capture, stamped / name, {'Risk_Data': {'Z7': stamp}})
                with self.subTest(capture=name), self.assertRaisesRegex(ValueError, 'newly completed'):
                    evidence.compare_capture(stamped, benchmark.load_fixture(self.directory),
                                             stamped / 'reference.xlsm', stamped / name)

    def test_replays_complete_evidence_and_rejects_wrong_or_missing_data(self) -> None:
        with patch.object(evidence, 'compare_capture', return_value=('233 outcomes.', 50000.0)) as compare:
            record = evidence.evidence(self.directory, self.capture.name, self.run_metadata)
            cases = (
                ('valid', {}, None),
                ('partial', {'checks': {'fresh_capture': 'pass'}}, 'all passing checks'),
                ('wrong-fixture', {'fixture': 'extended-125'}, 'artifact hashes'),
                ('wrong-candidate', {'source_sha256': '0' * 64}, 'artifact hashes'),
                ('wrong-capture', {'capture_sha256': '0' * 64}, 'artifact hashes'),
                ('wrong-reference', {'reference_sha256': '0' * 64}, 'artifact hashes'),
                ('unbound-copy', {'capture': '../capture.xlsm'}, 'inside the fixture directory'),
                ('false-summary', {'comparison': '2,033 outcomes.'}, 'differs from the replay'),
                ('false-batch', {'batch_serial': 51000.0}, 'timestamp differs from the workbook'),
                ('unknown-time', {'run': {**self.run_metadata, 'seconds': -1}}, 'positive, finite'),
            )
            for name, changes, message in cases:
                with self.subTest(name=name):
                    path = self.directory / f'{name}.json'
                    benchmark.write_json(path, {**record, **changes})
                    if message:
                        with self.assertRaisesRegex(ValueError, message):
                            evidence.check(path)
                    else:
                        with contextlib.redirect_stdout(StringIO()):
                            _, _, capture_hash = evidence.check(path)
                        self.assertEqual(capture_hash, benchmark.digest(self.capture))
            self.assertEqual(compare.call_count, 4)

    def test_reused_capture_does_not_count_as_another_repeat(self) -> None:
        with patch.object(evidence, 'compare_capture', return_value=('233 outcomes.', 50000.0)):
            record = evidence.evidence(self.directory, self.capture.name, self.run_metadata)
            first, second = (self.directory / f'evidence-repeat-{number}.json' for number in (1, 2))
            benchmark.write_json(first, record)
            benchmark.write_json(second, {**record, 'run': {**self.run_metadata, 'phase': 'warm'}})
            with patch.object(sys, 'argv', ['desktop_evidence.py', 'check', str(first), str(second)]):
                with contextlib.redirect_stdout(StringIO()), contextlib.redirect_stderr(StringIO()) as error:
                    with self.assertRaises(SystemExit) as failed:
                        evidence.main()
            self.assertEqual(failed.exception.code, 1)
            self.assertIn('reused capture', error.getvalue())

    def test_byte_different_saves_cannot_double_count_one_batch(self) -> None:
        first = self.directory / 'fresh-capture.xlsm'
        second = self.directory / 'resaved-capture.xlsm'
        benchmark.write_values(self.capture, first, {'Risk_Data': {'Z7': 50000.0}})
        copyfile(first, second)
        with ZipFile(second, 'a') as archive:
            archive.comment = b'Changed package metadata without rerunning Excel.'
        self.assertNotEqual(benchmark.digest(first), benchmark.digest(second))
        records = [self.directory / f'evidence-resave-{number}.json' for number in (1, 2)]
        with patch.object(evidence, 'compare', return_value=True):
            for number, (path, capture) in enumerate(zip(records, (first, second), strict=True), 1):
                run = {**self.run_metadata, 'phase': 'warm', 'repeat': number}
                benchmark.write_json(path, evidence.evidence(self.directory, capture.name, run))
            with patch.object(sys, 'argv', ['desktop_evidence.py', 'check', *map(str, records)]):
                with contextlib.redirect_stdout(StringIO()), contextlib.redirect_stderr(StringIO()) as error:
                    with self.assertRaises(SystemExit) as failed:
                        evidence.main()
        self.assertEqual(failed.exception.code, 1)
        self.assertIn('saved batch timestamp', error.getvalue())

    def test_changed_vba_cannot_claim_a_pinned_timing(self) -> None:
        capture = self.directory / 'altered-runner.xlsm'
        benchmark.write_values(self.capture, capture, {'Risk_Data': {'Z7': 50000.0}})
        with ExcelFile(capture) as book:
            source = book.vba_modules()['MarketRiskRunner']
            changed = source.replace('The trial result area is too small', 'the trial result area is too small', 1)
            self.assertNotEqual(changed, source)
            book.set_module('MarketRiskRunner', changed)
            book.save()
        with patch.object(evidence, 'compare', return_value=True) as compare:
            with self.assertRaisesRegex(ValueError, 'VBA source or libraries differ'):
                evidence.evidence(self.directory, capture.name, self.run_metadata)
        compare.assert_not_called()


if __name__ == '__main__':
    unittest.main()
