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
