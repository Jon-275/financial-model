"""Hold the Python engine to the frozen v1.7.0 record, bit for bit, without LibreOffice.

What the gate runs: the base plan of each of the 52 recorded households (every audited
ledger field and every funding number, by hex), and the Example plan's 2,000 market endings
on the release route, where ``market.run_path`` prices every path as the v1.7.0 release run
did. The endings pass through the host's power function and exponential, so they are
compared on the recording machine only; elsewhere that test skips and says so, and
``test_baseline_diff`` still compares the same 2,000 endings to the cent.

What the gate does not run: ``quote_local``, ``schedule``, ``schedule_rules`` and
``state_schedules`` (no production code calls them yet) and the 33 stress codes; their own
tests hold those.
"""

from __future__ import annotations

import gzip
import json
from collections import Counter
from collections.abc import Iterator, Mapping
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
import sys
from unittest import TestCase
from unittest.mock import patch

import python_baseline as baseline
import python_baseline_model
import saved_ledger
from risk_engine.annual import PathResult
from risk_engine.facts import assumptions
from risk_engine.market import PathSpec, path_model, path_specs, plan_ages, run_path


# Pinned so that any change to the record shows in review. The manifest names the hash of every
# household file; recording again means deleting files and changing this value in one change.
MANIFEST = '0cfc3dd37484376355c0c8ff0504b52baae91eb09398e557bab65b8214ecedc8'
COMPARED: Counter[str] = Counter()
MARKET = ['not run']


def tearDownModule() -> None:
    """Say how much was compared, so a run that compared nothing cannot pass unnoticed."""
    print(f'\npython_v170: {COMPARED["households"]} households, {COMPARED["ledger"]} ledger numbers and '
          f'{COMPARED["funding"]} funding numbers compared by hex; {COMPARED["differences"]} differ; '
          f'market endings compared: {MARKET[0]}')


def differences(expected: Any, actual: Any, where: str = '') -> list[str]:
    """Name every place two stored structures differ; equal structures give an empty list."""
    if isinstance(expected, Mapping) and isinstance(actual, Mapping):
        return [found for key in sorted(expected.keys() | actual.keys())
                for found in differences(expected.get(key, '<absent>'), actual.get(key, '<absent>'), f'{where}.{key}')]
    if isinstance(expected, list) and isinstance(actual, list) and len(expected) == len(actual):
        return [found for position, pair in enumerate(zip(expected, actual))
                for found in differences(*pair, f'{where}[{position}]')]
    if expected == actual:
        return []

    def shown(value: Any) -> str:
        """Show a hex float with its decimal value beside it."""
        return f'{value} ({float.fromhex(value)!r})' if baseline.is_hex(value) else repr(value)

    return [f'{where.lstrip(".")}: {shown(expected)} -> {shown(actual)}']


class RecordTests(TestCase):
    """Keep the record complete, pinned and impossible to overwrite by accident."""

    def test_the_record_holds_the_52_households(self) -> None:
        """Twelve state cases, the shipped example, 23 audit cases and sixteen constructed cases, each with a file."""
        households = baseline.households()
        self.assertEqual(Counter(household.kind for household in households),
                         {'state': 12, 'example': 1, 'audit': 23, 'constructed': 16})
        self.assertEqual(len({household.name for household in households}), 52)
        for household in households:
            self.assertTrue(baseline.path(household.name).is_file(), household.name)
        stored = {path.name for path in baseline.GOLDEN.iterdir()}
        self.assertEqual(stored, {f'{household.name}.json.gz' for household in households} | {baseline.MANIFEST_FILE})

    def test_the_manifest_is_pinned_and_names_every_file_and_count(self) -> None:
        """The manifest's hash is the reviewed one, and each file matches its hash and counts."""
        self.assertEqual(baseline.manifest_digest(), MANIFEST)
        manifest = json.loads((baseline.GOLDEN / baseline.MANIFEST_FILE).read_text())
        self.assertEqual(len(manifest['engine_commit']), 40)
        self.assertEqual([entry['household'] for entry in manifest['households']],
                         [household.name for household in baseline.households()])
        totals: Counter[str] = Counter()
        for entry in manifest['households']:
            file = baseline.path(entry['household'])
            self.assertEqual(sha256(file.read_bytes()).hexdigest(), entry['sha256'], entry['household'])
            record = baseline.read(entry['household'])
            self.assertEqual((record['household'], record['kind'], record['key'], record['input_digest']),
                             (entry['household'], entry['kind'], entry['key'], entry['input_digest']))
            counts = baseline.counts(record)
            self.assertEqual({name: entry[name] for name in counts}, counts, entry['household'])
            self.assertEqual(counts['years'], len(record['ledger']['years']))
            self.assertEqual(counts['years'], len(record['funding']))
            totals.update(counts)
        self.assertEqual(manifest['totals'], {'households': 52, **totals})
        self.assertEqual(manifest['tools_tree'], baseline.ENGINE_TREE)

    def test_only_the_v170_engine_may_write_the_record(self) -> None:
        """The recorder refuses any tools tree but the recorded one, and one with an uncommitted change."""
        self.assertIsNone(baseline.refusal(baseline.ENGINE_TREE, ''))
        self.assertIn('v1.7.0 engine', baseline.refusal('0' * 40, '') or '')
        self.assertIn('uncommitted', baseline.refusal(baseline.ENGINE_TREE, ' M tools/risk_engine/annual.py') or '')
        here = baseline._git('rev-parse', 'HEAD:tools')
        if here != baseline.ENGINE_TREE:
            with patch.object(sys, 'argv', ['python_baseline.py', '--write']), self.assertRaises(SystemExit) as stopped:
                baseline.main()
            self.assertIn(baseline.ENGINE_TREE, str(stopped.exception))

    def test_the_new_shapes_are_in_the_record(self) -> None:
        """Survivor years, Medicare surcharge tiers, a later opening year, a one-time expense and a 72(t) window."""
        def column(record: Mapping[str, Any], sheet: str, name: str) -> list[float]:
            """Return one audited ledger column of a record by year."""
            return [float.fromhex(year['audit'][sheet][name]) for year in record['ledger']['years']]

        couple = baseline.read('x-ks-joint-survivor-health')
        saved = couple['facts']['years']
        self.assertEqual(saved['Projection']['F'].count('Single'), 15)
        self.assertEqual(saved['Healthcare']['E'].count('None'), 3)
        self.assertGreaterEqual(len({round(amount / index, 2) for amount, index in zip(
            column(couple, 'Healthcare', 'L'), (baseline.uncell(value) for value in saved['Projection']['H']))}), 3)
        late = baseline.read('x-tx-single-late-open')
        self.assertEqual(late['facts']['calendar'][0], 2029)
        self.assertEqual(sum(baseline.uncell(value) > 0 for value in late['facts']['years']['Projection']['AX']), 1)
        self.assertNotEqual(late['scenario']['inputs']['132'], late['scenario']['inputs']['14'])
        early = baseline.read('x-fl-joint-sepp-spouse-owner')
        self.assertEqual(sum(amount > 0 for amount in column(early, 'Projection', 'R')), 9)
        self.assertEqual((early['ledger']['years'][-1]['age'], early['scenario']['inputs']['97'],
                          early['scenario']['inputs']['121'], early['scenario']['inputs']['28']), (105, 2, 2, 2))
        self.assertIn('COBRA', early['facts']['years']['Healthcare']['E'])

    def test_the_brokerage_and_healthcare_shapes_are_in_the_record(self) -> None:
        """A sale with no basis, losses and carried losses, saving then selling, survivor sales, COBRA and more."""
        def column(name: str, sheet: str, field: str) -> list[float]:
            """Return one audited ledger column of a household by year."""
            return [float.fromhex(year['audit'][sheet][field]) for year in baseline.read(name)['ledger']['years']]

        def fact(name: str, sheet: str, field: str) -> list[Any]:
            """Return one saved fact column of a household by year."""
            return [baseline.uncell(value) for value in baseline.read(name)['facts']['years'][sheet][field]]

        def entered(name: str, row: int) -> Any:
            """Return one input of a household as the v1.7.0 loader read it."""
            return baseline.uncell(baseline.read(name)['scenario']['inputs'][str(row)])

        # No cost basis: the first year's sale is all gain, and tax-exempt interest is received in every sale year.
        name = 'x-tx-single-zero-basis-exempt'
        sales, gains = column(name, 'Projection', 'V'), column(name, 'Projection', 'AE')
        self.assertEqual((entered(name, 51), sales[0] > 0, gains[0]), (0, True, sales[0]))
        self.assertEqual(sum(sale > 0 and exempt > 0 for sale, exempt in zip(sales, fact(name, 'Projection', 'AG'))), 34)
        # A basis above the value: sales at a loss, a carried federal loss, and an opening year of 2030.
        name = 'x-or-single-loss-late-open'
        self.assertGreater(entered(name, 51), entered(name, 25))
        self.assertEqual((sum(gain < 0 for gain in column(name, 'Projection', 'AE')),
                          sum(carried > 0 for carried in column(name, 'Projection', 'BW')),
                          baseline.read(name)['facts']['calendar'][0], entered(name, 127)), (7, 32, 2031, 25000))
        # California: a federal and a California carried loss in every year, and sales at a loss.
        name = 'x-ca-single-loss-carry'
        self.assertEqual((sum(gain < 0 for gain in column(name, 'Projection', 'AE')),
                          sum(carried > 0 for carried in column(name, 'Projection', 'BW')),
                          sum(carried > 0 for carried in column(name, 'Projection', 'BY')), entered(name, 128)),
                         (9, 33, 33, 30000))
        # Saving years, then a sale year straight after a deposit year; both people have COBRA cover.
        name = 'x-ks-joint-save-cobra-sell'
        deposits, sales = column(name, 'Projection', 'BB'), column(name, 'Projection', 'V')
        self.assertEqual(([deposit > 1 for deposit in deposits[:5]], [sale > 0 for sale in sales[:6]]),
                         ([True] * 5, [False] * 5 + [True]))
        self.assertEqual((fact(name, 'Healthcare', 'D').count('COBRA'), fact(name, 'Healthcare', 'E').count('COBRA')), (7, 9))
        # A couple, then a survivor: sales in ten joint years and in 21 survivor years.
        name = 'x-mo-joint-survivor-sales'
        filing, sales = fact(name, 'Projection', 'F'), column(name, 'Projection', 'V')
        self.assertEqual((sum(status == 'MFJ' and sale > 0 for status, sale in zip(filing, sales)),
                          sum(status == 'Single' and sale > 0 for status, sale in zip(filing, sales))), (10, 21))
        # The account owner works past the Medicare age, so saving stops; the spouse alone has Marketplace cover.
        name = 'x-fl-joint-hsa-limit-aca'
        self.assertEqual(([amount > 0 for amount in fact(name, 'Projection', 'K')[:3]],
                          fact(name, 'Projection', 'E')[:3], fact(name, 'Healthcare', 'E').count('Marketplace'),
                          sum(amount > 0 for amount in fact(name, 'Healthcare', 'O'))),
                         ([True, True, False], ['Working'] * 3, 4, 4))

    def test_an_existing_household_file_is_never_overwritten(self) -> None:
        """Writing a household that exists fails and leaves the file unchanged."""
        with TemporaryDirectory() as directory:
            first = baseline.write({'household': 'tx-single', 'ledger': 1}, Path(directory))
            before = first.read_bytes()
            with self.assertRaises(FileExistsError):
                baseline.write({'household': 'tx-single', 'ledger': 2}, Path(directory))
            self.assertEqual(first.read_bytes(), before)
            self.assertEqual(json.loads(gzip.decompress(before)), {'household': 'tx-single', 'ledger': 1})

    def test_the_recorder_refuses_what_it_cannot_store_exactly(self) -> None:
        """A non-finite figure, text that looks like a hex float and an unknown type are refused."""
        for bad in (float('nan'), float('inf'), '0x1p+0', object()):
            with self.assertRaises((ValueError, TypeError)):
                baseline.number(bad)
        self.assertEqual(baseline.number(0), baseline.number(0.0))
        self.assertNotEqual(baseline.number(-0.0), baseline.number(0.0))
        self.assertEqual(baseline.uncell(baseline.cell(0.1)), 0.1)
        self.assertIs(type(baseline.uncell(baseline.cell(3))), int)

    def test_a_difference_is_named_with_its_place(self) -> None:
        """One changed number in a nested structure is reported once, with its path and both values."""
        old = {'years': [{'audit': {'Projection': {'BH': (1.5).hex()}}}], 'status': 'Funded'}
        new = {'years': [{'audit': {'Projection': {'BH': (1.5000000000000002).hex()}}}], 'status': 'Funded'}
        self.assertEqual(differences(old, old), [])
        self.assertEqual(differences(old, new), [
            'years[0].audit.Projection.BH: 0x1.8000000000000p+0 (1.5) -> 0x1.8000000000001p+0 (1.5000000000000002)'])
        self.assertEqual(len(differences(old, {'years': [], 'status': 'Funded'})), 1)
        self.assertEqual(len(differences({'a': 1}, {'b': 1})), 2)


class NoMovementTests(TestCase):
    """The engine reproduces every recorded figure of every household exactly."""

    def test_the_ledger_and_every_funding_result_are_bit_identical_to_v170(self) -> None:
        """Each audited field of each year and each funding number equals the record's hex value."""
        for household in baseline.households():
            with self.subTest(household=household.name):
                record = baseline.read(household.name)
                ledger, funding = baseline.computed(python_baseline_model.model(record))
                found = differences(record['ledger'], ledger, 'ledger') + differences(record['funding'], funding, 'funding')
                COMPARED.update(households=1, ledger=baseline.count_numbers(record['ledger']),
                                funding=baseline.count_numbers(record['funding']), differences=len(found))
                self.assertEqual(found[:12], [], f'{len(found)} figures moved in {household.name}')

    def test_market_endings_on_the_release_route_are_bit_identical_on_the_recording_machine(self) -> None:
        """The example's 2,000 endings and failure ages, priced as the release run prices them, hash as recorded."""
        record = baseline.read(baseline.EXAMPLE)
        expected = record['market']
        self.assertEqual(expected['route'], baseline.RELEASE_ROUTE)
        if baseline.machine() != expected['machine']:
            MARKET[0] = f'0 of {expected["endings"]} (recorded on {expected["machine"]})'
            self.skipTest(f'{expected["endings"]} market endings not compared by hex: they were recorded on '
                          f'{expected["machine"]} and depend on the host power function and exponential. '
                          f'test_baseline_diff compares them to the cent.')
        actual = baseline.endings_digest(release_endings(record), record['risk_settings']['pairs'])
        MARKET[0] = f'{actual["endings"]} of {expected["endings"]} on the release route'
        self.assertEqual({'machine': baseline.machine(), **actual}, expected)


def release_endings(record: Mapping[str, Any]) -> Iterator[tuple[str, int, PathResult]]:
    """Run the Example's paired paths through ``market.run_path``, the route the release run takes."""
    inputs = saved_ledger.plan_inputs(record)
    settings = record['risk_settings']
    if (inputs.risk.pairs, inputs.risk.seed, inputs.risk.volatility.hex()) != (
            settings['pairs'], settings['seed'], settings['volatility']) or inputs.risk.vary_inflation:
        raise ValueError('The Example\'s entered run settings are not the recorded ones.')
    ages = plan_ages(inputs)
    base = path_model(inputs, PathSpec(0, (), (float(inputs.values[14]),) * len(ages), ages[-1], 0.0, False))
    planned = base.planned_openings(base.run(base.baseline_returns))
    specs = tuple(path_specs(inputs, assumptions(inputs), pairs=inputs.risk.pairs))
    for trial in range(1, inputs.risk.pairs + 1):
        yield 'fixed', trial, run_path(inputs, specs[trial - 1], None)
        yield 'flexible', trial, run_path(inputs, specs[inputs.risk.pairs + trial - 1], planned)
