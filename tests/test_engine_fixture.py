"""Check the exact transport and the fixture text files. Needs no LibreOffice.

Every number here is fictional. The one workbook read is the published example.
"""

from __future__ import annotations

import math
import random
import shutil
import struct
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase

import engine_fixture as fixture
import parity_fields
from engine_parity import sample_values

ROOT = Path(__file__).resolve().parents[1]
WORKBOOK = ROOT / 'workbook' / 'retirement-model.xlsm'
TINY = math.ldexp(1.0, -1074)
LARGEST = math.ldexp(float((1 << 53) - 1), 971)


def from_bits(raw: int) -> float:
    """The double with these 64 bits."""
    return struct.unpack('<d', struct.pack('<Q', raw))[0]


class Transport(TestCase):
    """Invariants 1 and 2: one text per finite double, and nothing else is accepted."""

    def test_every_sample_double_round_trips_bit_for_bit(self) -> None:
        draw = random.Random(1975)
        values = sample_values(2001) + [from_bits(draw.getrandbits(64)) for _ in range(20_000)]
        finite = [value for value in values if math.isfinite(value)]
        self.assertGreater(len(finite), 21_900)
        self.assertEqual(fixture.refused(values), {'inf': 0, '-inf': 0, 'nan': len(values) - len(finite)})
        for value in finite:
            text = fixture.encode(value)
            back = fixture.decode(text.split(' '))
            self.assertEqual(fixture.bits(back), fixture.bits(value), value.hex())
            self.assertEqual(fixture.encode(back), text)

    def test_the_edges_of_the_format_have_their_one_text(self) -> None:
        cases = (
            (0.0, '0 0 0 0'), (-0.0, '1 0 0 0'), (1.0, '0 67108864 0 -52'), (-1.0, '1 67108864 0 -52'),
            (TINY, '0 0 1 -1074'), (-TINY, '1 0 1 -1074'),
            (math.ldexp(1.0, -1022) - TINY, '0 67108863 67108863 -1074'),
            (math.ldexp(1.0, -1022), '0 67108864 0 -1074'),
            (LARGEST, '0 134217727 67108863 971'), (-LARGEST, '1 134217727 67108863 971'),
            (float(1 << 53), '0 67108864 0 1'), (0.1, '0 107374182 26843546 -56'),
        )
        for value, text in cases:
            with self.subTest(value.hex()):
                self.assertEqual(fixture.encode(value), text)
                self.assertEqual(fixture.bits(fixture.decode(text.split(' '))), fixture.bits(value))

    def test_the_four_integers_mean_what_the_record_says(self) -> None:
        for value in sample_values(300):
            sign, high, low, exponent = (int(token) for token in fixture.encode(value).split(' '))
            exact = (-1) ** sign * (high * 2 ** 26 + low) * Fraction(2) ** exponent
            self.assertEqual(exact, Fraction(value))

    def test_negative_zero_keeps_its_sign(self) -> None:
        back = fixture.decode(fixture.encode(-0.0).split(' '))
        self.assertEqual(math.copysign(1.0, back), -1.0)
        self.assertNotEqual(fixture.encode(-0.0), fixture.encode(0.0))

    def test_infinity_and_nan_are_refused_and_counted(self) -> None:
        for value in (math.inf, -math.inf, math.nan):
            with self.subTest(value), self.assertRaises(fixture.TransportError):
                fixture.encode(value)
        self.assertEqual(fixture.refused([1.0, math.inf, math.inf, -math.inf, math.nan, 0.0]),
                         {'inf': 2, '-inf': 1, 'nan': 1})

    def test_a_text_that_is_not_the_one_text_of_a_double_is_refused(self) -> None:
        refused = (
            '0 0 1 0',                 # a small mantissa needs exponent -1074
            '0 0 0 5', '1 0 0 -1074',  # zero has exponent 0
            '0 33554432 0 -51',        # 1.0 written with a mantissa below 2^52
            '0 67108864 0 972', '0 67108864 0 -1075',
            '2 67108864 0 0', '-1 67108864 0 0', '0 134217728 0 0', '0 67108864 67108864 0', '0 -1 0 0',
            '0 67108864 0', '0 67108864 0 0 0', '',
            '+0 67108864 0 0', '00 67108864 0 0', '0 067108864 0 0', '0 67108864 0 -0', '0 6.7e7 0 0',
            '0 0x4000000 0 0', '0 67108864 0 0.0', '0 67108864  0', '0 67108864 \u0660 0',
        )
        for text in refused:
            with self.subTest(text), self.assertRaises(fixture.TransportError):
                fixture.decode(text.split(' '))


class Cells(TestCase):
    """The cell tokens of the input blocks."""

    def test_each_kind_of_cell_round_trips(self) -> None:
        cells: list[fixture.CellValue] = [None, True, False, '', 'Joint', 'two words', '100%', 'line\nbreak',
                                          'café', 0.0, -0.0, 0.1, 65, -1e300, TINY]
        for cell in cells:
            with self.subTest(repr(cell)):
                token = fixture.encode_cell(cell)
                self.assertTrue(token.isascii() and '\n' not in token)
                back = fixture.decode_cell(token)
                self.assertEqual(type(back), float if isinstance(cell, int) and not isinstance(cell, bool) else type(cell))
                if isinstance(cell, float):
                    assert isinstance(back, float)
                    self.assertEqual(fixture.bits(back), fixture.bits(cell))
                else:
                    self.assertEqual(back, cell)

    def test_a_true_cell_is_not_the_number_one(self) -> None:
        self.assertEqual(fixture.encode_cell(True), 'l 1')
        self.assertEqual(fixture.encode_cell(1), 'n 0 67108864 0 -52')

    def test_other_tokens_are_refused(self) -> None:
        for token in ('', 'x', 'b 1', 'l 2', 'l', 't two words', 't two%20words again', 't café', 't %zz', 't a%2fb',
                      't %FF', 'n 0 0 0', 'n'):
            with self.subTest(token), self.assertRaises(fixture.TransportError):
                fixture.decode_cell(token)

    def test_blocks_round_trip_with_their_shape(self) -> None:
        blocks: dict[str, list[list[fixture.CellValue]]] = {
            'household': [['Joint', 65.0, None], ['TX', -0.0, True]], 'empty': [], 'one': [[0.1]]}
        with TemporaryDirectory() as scratch:
            path = Path(scratch) / 'inputs.txt'
            fixture.write_blocks(path, blocks)
            self.assertEqual(path.read_text().splitlines()[0], 'block household 2 3')
            back = fixture.read_blocks(path)
            self.assertEqual(back, blocks)
            negative = back['household'][1][1]
            assert isinstance(negative, float)
            self.assertEqual(math.copysign(1.0, negative), -1.0)
            path.write_text(path.read_text().rsplit('\n', 2)[0] + '\n')
            with self.assertRaises(fixture.TransportError):
                fixture.read_blocks(path)

    def test_a_ragged_block_and_a_bad_block_name_are_not_written(self) -> None:
        with TemporaryDirectory() as scratch:
            path = Path(scratch) / 'inputs.txt'
            for name, rows in (('ragged', [[1.0, 2.0], [3.0]]), ('ragged', [[1.0], [2.0, 3.0]]), ('two words', [[1.0]]),
                               ('caf\u00e9', [[1.0]])):
                with self.subTest(name=name, rows=rows), self.assertRaisesRegex(ValueError, 'rows of equal length'):
                    fixture.write_blocks(path, {'first': [[0.5]], name: rows})
            self.assertFalse(path.exists())

    def test_a_block_name_written_twice_is_refused(self) -> None:
        with TemporaryDirectory() as scratch:
            path = Path(scratch) / 'inputs.txt'
            fixture.write_blocks(path, {'household': [[1.0]], 'other': [[2.0]]})
            self.assertEqual(list(fixture.read_blocks(path)), ['household', 'other'])
            path.write_text(path.read_text().replace('block other', 'block household'))
            with self.assertRaisesRegex(fixture.TransportError, 'inputs.txt line 3: not a new block header'):
                fixture.read_blocks(path)

    def test_a_workbook_block_holds_the_saved_cells(self) -> None:
        from xlsx_read import Workbook

        with Workbook(WORKBOOK) as book:
            want = [[book['Risk_Settings'][f'{column}{row}'].value for column in 'AB'] for row in (29, 30)]
        self.assertEqual(fixture.workbook_block(WORKBOOK, 'Risk_Settings', 'A29', 'B30'), want)


class Files(TestCase):
    """Invariants 3 and 4: fixture files stay out of the repository, and a stale field list fails."""

    def test_a_folder_inside_the_repository_is_refused_and_nothing_is_written(self) -> None:
        inside = ROOT / 'tests' / 'not-a-fixture-folder'
        self.addCleanup(shutil.rmtree, inside, ignore_errors=True)  # only there when a refusal is broken
        writers = (
            lambda: fixture.write_values(inside / 'values.txt', [1.0]),
            lambda: fixture.write_ledger(inside / 'expected.txt', {(0, 0, 1, 1): 1.0}),
            lambda: fixture.write_blocks(inside / 'inputs.txt', {'a': [[1.0]]}),
            lambda: fixture.write_manifest(inside, fixture.Manifest('codec', 'x')),
            lambda: fixture.export_values(inside, [1.0], mode='codec', fields=('a',)),
            lambda: fixture.export_fixture(WORKBOOK, inside, trials=()),
            lambda: fixture.fixture_folder(ROOT),
        )
        for number, writer in enumerate(writers):
            with self.subTest(number), self.assertRaises(ValueError):
                writer()
        self.assertFalse(inside.exists())

    def test_the_repository_is_refused_through_a_link_to_it(self) -> None:
        with TemporaryDirectory() as scratch:
            link = Path(scratch) / 'elsewhere'
            link.symlink_to(ROOT / 'tests', target_is_directory=True)
            self.assertTrue(fixture.in_repository(link / 'not-a-fixture-folder'))
            with self.assertRaisesRegex(ValueError, 'is in the repository'):
                fixture.fixture_folder(link / 'not-a-fixture-folder' / 'deeper')
            self.assertFalse((ROOT / 'tests' / 'not-a-fixture-folder').exists())
            self.assertFalse(fixture.in_repository(Path(scratch) / 'fixture'))
            self.assertFalse(fixture.in_repository(ROOT.parent / 'not-the-repository'))

    def test_the_repository_is_refused_under_another_casing_of_its_path(self) -> None:
        respelled = Path(str(ROOT).swapcase())
        if str(respelled) == str(ROOT) or not respelled.exists():
            self.skipTest('this file system tells casings apart, so another casing of the path is another folder')
        inside = respelled / 'tests' / 'not-a-fixture-folder'
        self.addCleanup(shutil.rmtree, ROOT / 'tests' / 'not-a-fixture-folder', ignore_errors=True)
        self.assertTrue(fixture.in_repository(inside))
        self.assertTrue(fixture.in_repository(respelled))
        for writer in (lambda: fixture.fixture_folder(inside), lambda: fixture.fixture_folder(respelled),
                       lambda: fixture.write_values(inside / 'values.txt', [1.0]),
                       lambda: fixture.write_manifest(inside, fixture.Manifest('codec', 'x'))):
            with self.assertRaisesRegex(ValueError, 'is in the repository'):
                writer()
        self.assertFalse((ROOT / 'tests' / 'not-a-fixture-folder').exists())

    def test_a_manifest_round_trips_and_a_stale_field_list_is_refused(self) -> None:
        fields = ('Stub!a', 'Stub!b')
        with TemporaryDirectory() as scratch:
            out = Path(scratch) / 'fixture'
            written = fixture.export_values(out, [1.0, 2.0, 3.0], mode='codec', fields=fields)
            self.assertEqual((out / 'manifest.txt').read_text(), 'schema 1\nmode codec\n'
                             f'fields_digest {parity_fields.fields_digest(fields)}\ncount_values 3\n')
            self.assertEqual(fixture.read_manifest(out, fields), written)
            self.assertEqual(fixture.read_values(out / 'values.txt'), [1.0, 2.0, 3.0])
            for stale in (('Stub!b', 'Stub!a'), ('Stub!a',), ('Stub!a', 'Stub!b', 'Stub!c')):
                with self.subTest(stale), self.assertRaisesRegex(ValueError, 'another field list'):
                    fixture.read_manifest(out, stale)
            (out / 'manifest.txt').write_text((out / 'manifest.txt').read_text().replace('schema 1', 'schema 2'))
            with self.assertRaisesRegex(ValueError, 'schema 2'):
                fixture.read_manifest(out, fields)
            with self.assertRaisesRegex(ValueError, 'Unknown parity mode'):
                fixture.write_manifest(out, fixture.Manifest('everything', 'x'))

    def test_a_values_file_with_a_wrong_count_is_refused(self) -> None:
        with TemporaryDirectory() as scratch:
            path = Path(scratch) / 'values.txt'
            fixture.write_values(path, [1.0, 2.0])
            path.write_text(path.read_text().replace('count 2', 'count 3'))
            with self.assertRaises(fixture.TransportError):
                fixture.read_values(path)

    def test_a_ledger_file_keeps_order_and_names_repeats_and_unknown_fields(self) -> None:
        fields = ('Stub!a', 'Stub!b')
        rows = {(3, 1, 2040, 2): -0.0, (0, 0, 2027, 1): 0.1}
        with TemporaryDirectory() as scratch:
            path = Path(scratch) / 'ledger.txt'
            fixture.write_ledger(path, rows)
            self.assertEqual(path.read_text(), '3 1 2040 2 1 0 0 0\n0 0 2027 1 0 107374182 26843546 -56\n')
            back, repeated = fixture.read_ledger(path, fields)
            self.assertEqual((list(back), repeated), (list(rows), []))
            self.assertEqual([fixture.bits(value) for value in back.values()],
                             [fixture.bits(value) for value in rows.values()])
            path.write_text(path.read_text() + '3 1 2040 2 0 0 0 0\n')
            back, repeated = fixture.read_ledger(path, fields)
            self.assertEqual(repeated, [(3, 1, 2040, 2)])
            self.assertEqual(fixture.bits(back[(3, 1, 2040, 2)]), fixture.bits(-0.0))
            for bad in ('0 0 2027 3 0 0 0 0\n', '0 0 2027 0 0 0 0 0\n', '0 0 2027 1 0 0 0\n', '0 0 x 1 0 0 0 0\n'):
                path.write_text(bad)
                with self.subTest(bad), self.assertRaises(fixture.TransportError):
                    fixture.read_ledger(path, fields)


class Fields(TestCase):
    """The provisional field list and the one adapter to the Python engine."""

    def test_the_list_is_the_audited_fields_then_the_two_results(self) -> None:
        fields = parity_fields.FIELDS
        self.assertEqual((len(fields), len(set(fields))), (98, 98))
        self.assertEqual(fields[-2:], ('Result!real_balance', 'Result!nominal_shortfall'))
        self.assertEqual([sum(name.startswith(f'{sheet}!') for name in fields) for sheet in parity_fields.SHEETS],
                         [37, 27, 6, 26])

    def test_the_digest_follows_the_order(self) -> None:
        fields = parity_fields.FIELDS
        self.assertEqual(len(parity_fields.fields_digest()), 64)
        self.assertNotEqual(parity_fields.fields_digest((fields[1], fields[0], *fields[2:])),
                            parity_fields.fields_digest())
        self.assertNotEqual(parity_fields.fields_digest(('ab', 'c')), parity_fields.fields_digest(('a', 'bc')))

    def test_a_year_becomes_values_by_name_and_an_unlisted_field_is_refused(self) -> None:
        audit = {'Projection': {'M': 1, 'P': 0.1}, 'Cash_Flow': {'C': -0.0}, 'Healthcare': {}, 'Roth_Access': {}}
        year = SimpleNamespace(audit=audit, real_balance=2.5, nominal_shortfall=0)
        values = fixture.ledger_by_name(year)
        self.assertEqual(values, {'Projection!M': 1.0, 'Projection!P': 0.1, 'Cash_Flow!C': 0.0,
                                  'Result!real_balance': 2.5, 'Result!nominal_shortfall': 0.0})
        self.assertTrue(all(isinstance(value, float) for value in values.values()))
        self.assertEqual(math.copysign(1.0, values['Cash_Flow!C']), -1.0)
        audit['Projection']['ZZ'] = 3.0
        with self.assertRaisesRegex(ValueError, '1 ledger fields are not in the parity field list: Projection!ZZ'):
            fixture.ledger_by_name(year)
        del audit['Projection']['ZZ']
        audit['Summary'] = {'B': 1.0}
        with self.assertRaisesRegex(ValueError, 'Summary'):
            fixture.ledger_by_name(year)


class Export(TestCase):
    """The base-plan fixture of the published example, written outside the repository."""

    def test_the_expected_base_ledger_is_the_python_engine_bit_for_bit(self) -> None:
        from risk_engine.native_annual import NativeAnnualModel
        from risk_engine.scenario import load_state_runtime_scenario

        plan = NativeAnnualModel(load_state_runtime_scenario(WORKBOOK))
        base = plan.run(plan.baseline_returns, audit=True)
        with TemporaryDirectory() as scratch:
            out = Path(scratch) / 'fixture'
            manifest = fixture.export_fixture(WORKBOOK, out, trials=())
            self.assertEqual(sorted(path.name for path in out.iterdir()), ['expected_base.txt', 'manifest.txt'])
            self.assertEqual(fixture.read_manifest(out, parity_fields.FIELDS), manifest)
            rows, repeated = fixture.read_ledger(out / 'expected_base.txt', parity_fields.FIELDS)
        self.assertEqual((manifest.mode, dict(manifest.counts)), ('base', {'years': 60, 'expected_base': 5880}))
        self.assertEqual((len(rows), repeated), (5880, []))
        compared = 0
        for year in base.years:
            values = fixture.ledger_by_name(year)
            self.assertEqual(set(values), set(parity_fields.FIELDS))
            for index, name in enumerate(parity_fields.FIELDS, start=1):
                self.assertEqual(fixture.bits(rows[(0, 0, year.year, index)]), fixture.bits(values[name]))
                compared += 1
        self.assertEqual(compared, 5880)

    def test_market_trials_are_refused_until_their_paths_exist(self) -> None:
        with TemporaryDirectory() as scratch:
            out = Path(scratch) / 'fixture'
            with self.assertRaisesRegex(ValueError, 'P-7'):
                fixture.export_fixture(WORKBOOK, out, trials=(1, 2))
            self.assertFalse(out.exists())


def sample_inputs(**changes: object) -> fixture.PlanInputs:
    """Small fictional plan inputs that hold the edges of the format; they are not a plan the engine can run."""
    from dataclasses import replace
    from types import MappingProxyType

    from risk_engine.plan_inputs import Conventions, PlanInputs, RiskSettings
    from risk_engine.scenario import Allocation
    from state_policy import CALIFORNIA_POLICY

    # The largest double sits in a rate row (13): the money-input cap refuses it in a money row.
    values = {7: 'Fictional plan', 8: 60, 13: LARGEST, 14: 0.025, 46: -0.0, 52: TINY, 53: 64, 137: 'Joint',
              138: None, 139: 'MFJ', 140: None, 141: 2026}
    law = {'A1': 'Fictional table · Joint', 'B6': 0.1, 'C7': -0.0, 'D8': TINY, 'B219': 1, 'H265': -LARGEST}
    mix = Allocation(('Shares', 'Bonds'), (0.07, 0.04), (0.16, 0.06), (0.0, 0.04), (0.02, 0.0),
                     ((1.0, 0.2), (0.2, 1.0)), ((0.6, 0.4),) * 4, ((0.4, 0.6), (0.4, 0.6), (-0.0, 1.0), (0.5, 0.5)))
    risk = RiskSettings(5, (0.8, 0.15, 0.3), 1, (-0.2, -0.0, 0.06), 1000, 2026, 1.0, False, 0.015, 0.5, -0.02, 0.1)
    inputs = PlanInputs(MappingProxyType(values), MappingProxyType({2031: 25000.0, 2029: -0.0}), mix,
                        MappingProxyType(law), risk, CALIFORNIA_POLICY, Conventions(False, True, True), 'ab12')
    return replace(inputs, **changes)


def cell_bits(blocks: dict[str, fixture.Block]) -> dict[str, list[list[object]]]:
    """Every cell with a number replaced by its type and bits, so that -0.0 and 62 against 62.0 show."""
    return {name: [[(type(cell).__name__, fixture.bits(cell)) if isinstance(cell, float) else cell for cell in row]
                   for row in rows] for name, rows in blocks.items()}


def sample_year(**changes: object) -> object:
    """One fictional year of facts with a value of every kind."""
    from dataclasses import replace

    from risk_engine.facts import YearFacts

    year = YearFacts(
        year=2031, step=3, household='Survivor', age=67, spouse_age=0, owner_age=67, working=False,
        filing_status='Single', survivor=True, has_spouse=False, cpi=1.1, tax_index=1.2, medical_index=1.3,
        baseline=(0.05, 0.04, 0.06, 0.03), wages=0, primary_wages=-0.0, spouse_wages=TINY, deferral=LARGEST,
        hsa_contribution=0.0, match=1.5, social_security=30000.25, other_income=0, exempt=0, cash_income=-12.5,
        core_spending=60000.0, fixed_spending=10000.0, flexible_base=50000.0, one_off=0.0, medical=9000.0,
        qualified_medical=8000.0, long_term_care=0.0, medicare_count=1, surcharge_qualifies=True,
        legacy_irmaa_count=0, irmaa_single=True, aca=(0.0, -0.0, 15000.0), roth_target=0,
        savings_capacity=(8000.0, 0), roth_phaseout=(150000.0, 165000.0), savings_share=1, rmd_divisor=27.4,
        sepp_window=False, dating_rate=0.025)
    return replace(year, **changes)


class FactsBlocks(TestCase):
    """Invariants 6 and 7 of the facts fixture, and the block layout, on small fictional inputs."""

    def test_the_eight_blocks_have_the_registry_order_and_sizes(self) -> None:
        inputs = sample_inputs()
        blocks = fixture.plan_blocks(inputs, (0.03, 0.02, 0.025, 0.01))
        self.assertEqual({name: (len(rows), len(rows[0])) for name, rows in blocks.items()},
                         {'Plan': (141, 1), 'Law': (265, 8), 'Mix': (15, 2), 'OneOffs': (2, 2), 'Rules': (4, 1),
                          'Market': (16, 1), 'View': (1, 1), 'Samples': (4, 1)})
        self.assertEqual(tuple(blocks), fixture.fact_fields.BLOCKS)
        self.assertEqual(blocks['Plan'][6:8], [['Fictional plan'], [60.0]])
        self.assertEqual(blocks['Plan'][136:141], [['Joint'], [None], ['MFJ'], [None], [2026.0]])
        # The law block holds numbers only: a label is blank there and travels in the identity file.
        self.assertEqual(blocks['Law'][0], [None] * 8)
        self.assertEqual(blocks['Law'][5][1], 0.1)
        self.assertEqual(fixture.identity_blocks(inputs)['LawText'][0][0], 'Fictional table · Joint')
        self.assertEqual(blocks['Mix'][0], ['Shares', 'Bonds'])
        self.assertEqual([row[0] for row in blocks['Mix'][1:5]], [0.07, 0.16, 0.0, 0.02])
        self.assertEqual(blocks['Mix'][5:7], [[1.0, 0.2], [0.2, 1.0]])
        self.assertEqual(blocks['Mix'][7:11], [[0.6, 0.4]] * 4)
        self.assertEqual(blocks['OneOffs'], [[2029.0, -0.0], [2031.0, 25000.0]])
        self.assertEqual(blocks['Rules'], [[False], [True], [True], [True]])
        self.assertEqual([row[0] for row in blocks['Market']],
                         [5.0, 0.8, 0.15, 0.3, 1.0, 1000.0, 2026.0, 1.0, False, 0.015, 0.5, -0.02, 0.1, -0.2, -0.0, 0.06])
        self.assertEqual((blocks['View'], blocks['Samples'][0]), ([[1.0]], [0.03]))
        self.assertEqual(fixture.HISTORY_ENTRY_ROWS, __import__('irmaa_history').HISTORY_ENTRY_ROWS)

    def test_blocks_written_and_read_back_give_the_same_inputs_bit_for_bit(self) -> None:
        inputs, path = sample_inputs(), (0.03, -0.0, TINY, LARGEST)
        blocks, identity = fixture.plan_blocks(inputs, path), fixture.identity_blocks(inputs)
        with TemporaryDirectory() as scratch:
            fixture.write_blocks(Path(scratch) / 'inputs.txt', blocks)
            fixture.write_blocks(Path(scratch) / 'identity.txt', identity)
            back, rates = fixture.load_household(Path(scratch))
            alone, _ = fixture.load_household(Path(scratch), identity=False)
            sent = fixture.read_blocks(Path(scratch) / 'inputs.txt')
        self.assertEqual(cell_bits(sent), cell_bits(blocks))
        self.assertEqual(back, inputs)
        self.assertEqual([fixture.bits(rate) for rate in rates], [fixture.bits(rate) for rate in path])
        # Negative zero and the smallest and largest magnitudes come back with their bits.
        self.assertEqual(cell_bits(fixture.plan_blocks(back, rates)), cell_bits(blocks))
        for row, value in ((46, -0.0), (52, TINY), (13, LARGEST)):
            self.assertEqual(fixture.bits(back.values[row]), fixture.bits(value))
        self.assertEqual((fixture.bits(back.law['C7']), fixture.bits(back.law['H265']), fixture.bits(back.one_offs[2029])),
                         (fixture.bits(-0.0), fixture.bits(-LARGEST), fixture.bits(-0.0)))
        # A whole number is a double in a block (invariant 6); the settings that are whole in Python stay whole.
        self.assertEqual((type(inputs.values[8]), type(back.values[8]), back.values[8]), (int, float, 60.0))
        self.assertEqual([type(value) for value in (back.risk.stress_years, back.risk.pairs, back.risk.seed,
                                                    back.state_policy.published_income_year)], [int] * 4)
        # Without the identity file the facts' inputs are the same; the digest, the policy and the labels are not carried.
        self.assertEqual((alone.values, alone.one_offs, alone.allocation, alone.risk, alone.conventions),
                         (inputs.values, inputs.one_offs, inputs.allocation, inputs.risk, inputs.conventions))
        self.assertEqual(alone.law, {place: value for place, value in inputs.law.items() if not isinstance(value, str)})
        self.assertEqual((alone.digest, alone.state_policy.jurisdiction), ('', 'FL'))
        # The checker fails for one unit in the last place of one cell.
        blocks['Plan'][13][0] = math.nextafter(0.025, 1.0)
        self.assertNotEqual(fixture.load_blocks(blocks, identity)[0], inputs)

    def test_an_absent_row_and_a_none_row_are_both_blank_and_only_the_history_rule_tells(self) -> None:
        from types import MappingProxyType

        inputs = sample_inputs()
        present = fixture.plan_blocks(inputs, (0.03,))
        without = {row: value for row, value in inputs.values.items() if row not in fixture.HISTORY_ENTRY_ROWS}
        entered = {139: 'MFJ', 141: 2026}
        # No history rows at all, with the two entered values gone too: the rule is the only difference left.
        absent = fixture.plan_blocks(sample_inputs(values=MappingProxyType(without)), (0.03,))
        blanked = fixture.plan_blocks(sample_inputs(values=MappingProxyType({**without, **dict.fromkeys(
            fixture.HISTORY_ENTRY_ROWS)})), (0.03,))
        self.assertEqual(cell_bits(absent)['Plan'], cell_bits(blanked)['Plan'])
        self.assertEqual((absent['Rules'][3], blanked['Rules'][3], present['Rules'][3]), ([False], [True], [True]))
        self.assertEqual([name for name in absent if cell_bits(absent)[name] != cell_bits(blanked)[name]], ['Rules'])
        self.assertEqual(fixture.load_blocks(absent)[0].values, without)
        self.assertEqual(fixture.load_blocks(blanked)[0].values, {**without, **dict.fromkeys(fixture.HISTORY_ENTRY_ROWS)})
        # What the blocks could not give back is refused when it is written, never guessed when it is read.
        for label, values in (('a None outside the history rows', {**inputs.values, 46: None}),
                              ('only some history rows', {**without, **entered}),
                              ('a row past the block', {**inputs.values, 142: 1}),
                              ('a row before the block', {**inputs.values, 0: 1})):
            with self.subTest(label), self.assertRaisesRegex(ValueError, 'The Plan block cannot hold these inputs'):
                fixture.plan_blocks(sample_inputs(values=MappingProxyType(values)), (0.03,))
        absent['Plan'][138][0] = 'MFJ'
        with self.assertRaisesRegex(fixture.TransportError, 'without the dated return history'):
            fixture.load_blocks(absent)

    def test_a_value_the_blocks_cannot_carry_is_refused(self) -> None:
        from dataclasses import replace
        from types import MappingProxyType

        inputs = sample_inputs()
        cases = (
            ('a law cell past column H', {'law': MappingProxyType({**inputs.law, 'I1': 1.0})}, 'Law block cannot hold'),
            ('a law cell past row 265', {'law': MappingProxyType({**inputs.law, 'A266': 1.0})}, 'Law block cannot hold'),
            ('an empty law text', {'law': MappingProxyType({**inputs.law, 'A2': ''})}, 'Law block cannot hold'),
            ('a logical law value', {'law': MappingProxyType({**inputs.law, 'A2': True})}, 'logical value'),
            # In a rate row: in a money row the money-input cap refuses these first, as InputAboveCap.
            ('an infinite input', {'values': MappingProxyType({**inputs.values, 14: math.inf})}, 'finite number'),
            ('a NaN law value', {'law': MappingProxyType({**inputs.law, 'B7': math.nan})}, 'finite number'),
            ('a whole number past 2^53', {'values': MappingProxyType({**inputs.values, 14: (1 << 53) + 1})}, 'exactly'),
            ('an infinite money input', {'values': MappingProxyType({**inputs.values, 46: math.inf})}, 'InputAboveCap'),
            ('a name that is not ASCII', {'values': MappingProxyType({**inputs.values, 7: 'Café'})}, 'ASCII'),
            ('an asset row too short', {'allocation': replace(inputs.allocation, means=(0.07,))}, 'Mix block'),
            ('a switch that is a number', {'risk': replace(inputs.risk, vary_inflation=0)}, 'logical values'),
        )
        for label, change, reason in cases:
            with self.subTest(label), self.assertRaisesRegex(ValueError, reason):
                fixture.plan_blocks(sample_inputs(**change), (0.03,))
        with self.assertRaisesRegex(ValueError, 'at least one year'):
            fixture.plan_blocks(inputs, ())

    def test_one_time_expenses_are_sorted_and_a_year_given_twice_is_refused(self) -> None:
        self.assertEqual(fixture.one_off_rows([(2031, 1.5), (2028, 2), (2029, -0.0)]),
                         [[2028.0, 2.0], [2029.0, -0.0], [2031.0, 1.5]])
        self.assertEqual(fixture.one_off_rows([]), [[None, None]])
        for label, entries in (('a year twice', [(2030, 1.0), (2031, 2.0), (2030, 3.0)]),
                               ('a year that is not whole', [(2030.5, 1.0)]), ('a logical year', [(True, 1.0)])):
            with self.subTest(label), self.assertRaisesRegex(ValueError, 'one whole year each'):
                fixture.one_off_rows(entries)
        with self.assertRaisesRegex(fixture.TransportError, 'finite number'):
            fixture.one_off_rows([(2030, 'much')])
        blocks = fixture.plan_blocks(sample_inputs(), (0.03,))
        for label, rows in (('out of order', [[2031.0, 1.0], [2029.0, 2.0]]), ('a year twice', [[2030.0, 1.0], [2030.0, 2.0]]),
                            ('a blank row among others', [[2030.0, 1.0], [None, None]]),
                            ('a year that is not whole', [[2030.5, 1.0]]), ('an amount missing', [[2030.0, None]])):
            with self.subTest(label), self.assertRaises(fixture.TransportError):
                fixture.load_blocks({**blocks, 'OneOffs': rows})
        self.assertEqual(fixture.load_blocks({**blocks, 'OneOffs': [[None, None]]})[0].one_offs, {})

    def test_blocks_of_another_shape_are_refused_when_read(self) -> None:
        blocks = fixture.plan_blocks(sample_inputs(), (0.03,))
        swapped = {name: blocks[name] for name in ('Law', 'Plan', *list(blocks)[2:])}
        cases = (
            ('blocks out of order', swapped), ('a block missing', {name: blocks[name] for name in list(blocks)[:-1]}),
            ('a rule that is a number', {**blocks, 'Rules': [[0.0], [True], [True], [True]]}),
            ('three rules', {**blocks, 'Rules': blocks['Rules'][:3]}),
            ('a plan of 140 rows', {**blocks, 'Plan': blocks['Plan'][:140]}),
            ('a law label', {**blocks, 'Law': [['Label', *row[1:]] for row in blocks['Law']]}),
            ('a law of seven columns', {**blocks, 'Law': [row[:7] for row in blocks['Law']]}),
            ('a mix row missing', {**blocks, 'Mix': blocks['Mix'][:-1]}),
            ('a switch that is a number', {**blocks, 'Market': [*blocks['Market'][:8], [0.0], *blocks['Market'][9:]]}),
            ('pairs that are not whole', {**blocks, 'Market': [*blocks['Market'][:5], [10.5], *blocks['Market'][6:]]}),
            ('another path viewed', {**blocks, 'View': [[0.0]]}), ('a rate that is text', {**blocks, 'Samples': [['3%']]}),
        )
        for label, changed in cases:
            with self.subTest(label), self.assertRaises(fixture.TransportError):
                fixture.load_blocks(changed)


class FactsValues(TestCase):
    """Invariant 8 of the facts fixture: every kind has one exported form and reads back as itself."""

    def test_each_kind_round_trips_and_refuses_a_value_of_another_type(self) -> None:
        codes = fixture.fact_fields.CODES
        self.assertEqual({table: sorted(names.values()) for table, names in codes.items()},
                         {'household': [1, 2, 3], 'filing_status': [1, 2], 'phase': [1, 2, 3, 4, 5],
                          'coverage': [1, 2, 3, 4, 5, 6, 7, 8]})
        for table, names in codes.items():
            for text, code in names.items():
                number = fixture.fact_number('code', table, text, 'a code')
                self.assertEqual((type(number), number), (float, float(code)))
                self.assertEqual(fixture.fact_value('code', table, number, 'a code'), text)
        for kind, value in (('flag', True), ('flag', False), ('whole', 0), ('whole', -3), ('whole', 2031),
                            ('number', 1.5), ('number', -0.0), ('number', TINY), ('number', LARGEST)):
            number = fixture.fact_number(kind, '', value, 'a value')
            back = fixture.fact_value(kind, '', number, 'a value')
            self.assertEqual((type(back), back, fixture.bits(float(back))), (type(value), value, fixture.bits(float(value))))
        # A number that is whole in Python is a double here; that is the only change of type.
        self.assertEqual((type(fixture.fact_number('number', '', 0, 'a value')), fixture.fact_number('number', '', 0, 'x')),
                         (float, 0.0))
        for kind, table, value in (('flag', '', 1), ('flag', '', 0.0), ('whole', '', True), ('whole', '', 62.0),
                                   ('number', '', True), ('number', '', '5'), ('number', '', None), ('number', '', math.inf),
                                   ('code', 'household', 'Couple'), ('code', 'household', 1), ('code', 'filing_status', 'Joint')):
            with self.subTest(kind=kind, value=value), self.assertRaises(fixture.TransportError):
                fixture.fact_number(kind, table, value, 'a value')
        for kind, table, number in (('flag', '', 2.0), ('flag', '', -0.0), ('flag', '', 0.5), ('whole', '', 1.5),
                                    ('whole', '', -0.0), ('code', 'household', 0.0), ('code', 'household', 4.0),
                                    ('code', 'filing_status', 1.5)):
            with self.subTest(kind=kind, number=number), self.assertRaises(fixture.TransportError):
                fixture.fact_value(kind, table, number, 'a value')

    def test_a_year_of_facts_round_trips_with_negative_zero_and_the_extreme_magnitudes(self) -> None:
        year = sample_year()
        numbers = fixture.group_values('year', year)
        names = fixture.fact_fields.VALUES['year']
        self.assertEqual((len(numbers), len(names), {type(number) for number in numbers}), (51, 51, {float}))
        held = dict(zip(names, numbers, strict=True))
        self.assertEqual((held['household'], held['filing_status'], held['working'], held['survivor'], held['step']),
                         (3.0, 1.0, 0.0, 1.0, 3.0))
        self.assertEqual([fixture.bits(held[name]) for name in ('primary_wages', 'spouse_wages', 'deferral', 'aca_benchmark')],
                         [fixture.bits(value) for value in (-0.0, TINY, LARGEST, -0.0)])
        self.assertEqual((held['roth_phaseout_present'], held['roth_phaseout_low'], held['roth_phaseout_high']),
                         (1.0, 150000.0, 165000.0))
        with TemporaryDirectory() as scratch:
            path = Path(scratch) / 'facts.txt'
            fixture.write_ledger(path, {(0, 0, 2031, place): number for place, number in enumerate(numbers, start=1)})
            rows, repeated = fixture.read_ledger(path, parity_fields.FACT_FIELDS)
        self.assertEqual(repeated, [])
        back = fixture.group_record('year', [rows[(0, 0, 2031, place)] for place in range(1, 52)])
        self.assertEqual(back, year)
        self.assertEqual([fixture.bits(number) for number in fixture.group_values('year', back)],
                         [fixture.bits(number) for number in numbers])
        self.assertEqual([type(getattr(back, name)) for name in ('year', 'working', 'household', 'cpi', 'baseline')],
                         [int, bool, str, float, tuple])
        # The checker fails for one unit in the last place and for the sign of a zero.
        for name, other in (('cpi', math.nextafter(1.1, 2.0)), ('one_off', -0.0)):
            changed = fixture.group_values('year', sample_year(**{name: other}))
            self.assertEqual([one for one, a, b in zip(names, numbers, changed) if fixture.bits(a) != fixture.bits(b)], [name])

    def test_an_absent_optional_tuple_is_a_zero_flag_and_zero_parts(self) -> None:
        absent = sample_year(roth_phaseout=None)
        held = dict(zip(fixture.fact_fields.VALUES['year'], fixture.group_values('year', absent), strict=True))
        self.assertEqual([fixture.bits(held[f'roth_phaseout_{part}']) for part in ('present', 'low', 'high')], [0, 0, 0])
        self.assertIsNone(fixture.group_record('year', list(held.values())).roth_phaseout)
        self.assertEqual(fixture.group_record('year', list(held.values())), absent)
        for label, change in (('a part without the flag', {'roth_phaseout_low': 1.0}),
                              ('a negative zero part without the flag', {'roth_phaseout_high': -0.0}),
                              ('a flag of two', {'roth_phaseout_present': 2.0})):
            with self.subTest(label), self.assertRaises(fixture.TransportError):
                fixture.group_record('year', list({**held, **change}.values()))
        for label, change in (('a tuple of another length', {'aca': (1.0, 2.0)}), ('a tuple that is a number', {'baseline': 0.05}),
                              ('text in a tuple', {'savings_capacity': (1.0, 'none')})):
            with self.subTest(label), self.assertRaises(fixture.TransportError):
                fixture.group_values('year', sample_year(**change))
        with self.assertRaisesRegex(fixture.TransportError, 'has 51 values, not 50'):
            fixture.group_record('year', [0.0] * 50)
