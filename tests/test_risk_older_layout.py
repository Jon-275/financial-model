"""Hold older-layout plans with detailed healthcare to the v1.7.0 engine, bit for bit, without LibreOffice.

An older workbook has no dated Medicare return history. The v1.7.0 engine read the filing
status of each lookback return from a saved cell; the engine now computes it from entered
inputs. ``tests/older_layout_baseline.py`` says how the three plans were recorded.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import replace
from hashlib import sha256
from types import MappingProxyType
from unittest import TestCase

import ledger_fields
import older_layout_baseline as older
import python_baseline as baseline
import saved_ledger
from irmaa_history import HISTORY, older_return_status
from risk_engine.annual import AnnualModel
from risk_engine.facts import plan_facts, scenario_inputs
from risk_engine.native_annual import NativeAnnualModel
from test_python_baseline import differences

# Pinned so that any change to the record shows in review; the manifest names each file's hash.
MANIFEST = 'e4808ad1f230e504757c9a971c103ba504d7d2ac72389b18e4d59d42535e0967'
STATUS = next(field for field in ledger_fields.load() if field.name == 'healthcare.irmaa_lookback_filing_status')
COMPARED: Counter[str] = Counter()


def tearDownModule() -> None:
    """Say how much was compared, so a run that compared nothing cannot pass unnoticed."""
    print(f'\nolder_layout_v170: {COMPARED["plans"]} plans, {COMPARED["ledger"]} ledger numbers and '
          f'{COMPARED["funding"]} funding numbers compared by hex; {COMPARED["differences"]} differ; '
          f'{COMPARED["statuses"]} lookback statuses compared with the saved cell')


class OlderLayoutTests(TestCase):
    """A workbook without the dated return history runs, and reproduces v1.7.0 exactly."""

    def test_the_record_is_pinned_and_written_by_the_v170_engine(self) -> None:
        """The manifest's hash is the reviewed one, each file matches it, and no plan has the dated history."""
        self.assertEqual(older.manifest_digest(), MANIFEST)
        manifest = json.loads((older.GOLDEN / older.MANIFEST_FILE).read_text())
        self.assertEqual(manifest['tools_tree'], baseline.ENGINE_TREE)
        self.assertEqual([entry['plan'] for entry in manifest['plans']], list(older.PLANS))
        self.assertEqual({path.name for path in older.GOLDEN.iterdir()},
                         {f'{name}.json.gz' for name in older.PLANS} | {older.MANIFEST_FILE})
        for entry in manifest['plans']:
            record = baseline.read(entry['plan'], older.GOLDEN)
            self.assertEqual(sha256((older.GOLDEN / f'{entry["plan"]}.json.gz').read_bytes()).hexdigest(), entry['sha256'])
            self.assertEqual({name: entry[name] for name in baseline.counts(record)}, baseline.counts(record))
            self.assertEqual((record['kind'], record['entered']), (older.KIND, json.loads(json.dumps(
                older.made(older.PLANS[entry['plan']])))))
            inputs = record['scenario']['inputs']
            self.assertEqual(baseline.uncell(inputs['101']), 1)
            self.assertFalse({str(row) for entry in HISTORY for row in (entry.status, entry.year)} & inputs.keys())

    def test_the_ledger_and_every_funding_result_are_bit_identical_to_v170(self) -> None:
        """Each audited field of each year and each funding number equals the record's hex value."""
        for name in older.PLANS:
            with self.subTest(plan=name):
                record = baseline.read(name, older.GOLDEN)
                scenario = saved_ledger.scenario(record)
                ledger, funding = baseline.computed(NativeAnnualModel(scenario))
                found = differences(record['ledger'], ledger, 'ledger') + differences(record['funding'], funding, 'funding')
                COMPARED.update(plans=1, ledger=baseline.count_numbers(record['ledger']),
                                funding=baseline.count_numbers(record['funding']), differences=len(found))
                self.assertEqual(found[:12], [], f'{len(found)} figures moved in {name}')
                plain = AnnualModel(scenario)
                self.assertEqual(differences(record['ledger'], baseline.ledger(plain.run(plain.baseline_returns, audit=True))), [])

    def test_the_computed_status_is_the_saved_cell_of_every_year(self) -> None:
        """The rule gives what the v1.7.0 workbook saved: blank without Medicare cover, else the lookback return's status."""
        seen: Counter[str] = Counter()
        for name in older.PLANS:
            record = baseline.read(name, older.GOLDEN)
            inputs = scenario_inputs(saved_ledger.scenario(record))
            saved = [baseline.uncell(value) for value in record['facts']['years'][STATUS.sheet][STATUS.v170_column]]
            years = plan_facts(inputs).years
            self.assertEqual([older_return_status(inputs.values, year.step, covered=True) for year in years], saved, name)
            self.assertEqual([year.irmaa_single for year in years], [status == 'Single' for status in saved], name)
            self.assertTrue(all(year.medicare_count for year in years), name)
            seen.update(saved)
            seen.update(differs=sum((status == 'Single') != (year.filing_status == 'Single')
                                    for status, year in zip(saved, years)))
            COMPARED.update(statuses=len(saved))
        # Two survivor years still use a joint return; both statuses occur.
        self.assertEqual(seen, {'MFJ': 14, 'Single': 12, 'differs': 2})

    def test_the_status_decides_recorded_figures(self) -> None:
        """Reversing one year's status moves that plan's ledger, so the record tests the rule and not a constant."""
        moved = 0
        for name in older.PLANS:
            record = baseline.read(name, older.GOLDEN)
            scenario = saved_ledger.scenario(record)
            facts = plan_facts(scenario_inputs(scenario))
            for position, year in enumerate(facts.years):
                years = (*facts.years[:position], replace(year, irmaa_single=not year.irmaa_single),
                         *facts.years[position + 1:])
                model = AnnualModel(scenario, facts=replace(facts, years=years))
                moved += bool(differences(record['ledger'], baseline.ledger(model.run(model.baseline_returns, audit=True))))
        self.assertEqual(moved, 26)

    def test_a_year_without_medicare_cover_has_no_status(self) -> None:
        """The older cell was blank until someone had Medicare; the one-person layout is Single from the first year."""
        inputs = scenario_inputs(saved_ledger.scenario(baseline.read('older-joint-survivor', older.GOLDEN)))
        later = replace(inputs, values=MappingProxyType({**inputs.values, 104: 66}))
        years = plan_facts(later).years
        self.assertEqual([year.medicare_count for year in years], [0, 0, 0, 1, 1, 1, 1, 1, 1, 1])
        self.assertEqual([older_return_status(later.values, year.step, covered=year.medicare_count > 0) for year in years],
                         [None, None, None, 'MFJ', 'MFJ', 'MFJ', 'Single', 'Single', 'Single', 'Single'])
        self.assertEqual([year.irmaa_single for year in years], [False] * 6 + [True] * 4)
        alone = scenario_inputs(saved_ledger.scenario(baseline.read('older-single-profile', older.GOLDEN))).values
        self.assertEqual({older_return_status(alone, step, covered=True) for step in range(1, 9)}, {'Single'})
        self.assertIsNone(older_return_status(alone, 1, covered=False))
