"""Hold the market generator to the frozen v1.7.0 draws: integer words exactly, normals reported.

The record ``tests/golden/market_draws_v170.json`` was written once from the unchanged
``native_random`` generator, before any v1.8.0 engine edit. The integer words depend on
nothing but integer arithmetic, so they must match on every machine. The normal shocks pass
through the host's logarithm, sine and cosine, so they are compared and the differences are
counted and printed, never hidden and never a failure.

Write the record (never overwrites): ``PYTHONPATH=tools:tests python tests/test_risk_market_draws.py --write``
"""

from __future__ import annotations

import json
import platform
import sys
from argparse import ArgumentParser
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from hashlib import sha256
from math import cos, log, pi, sin, sqrt
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
from typing import Any
from unittest import TestCase

import native_random
from native_random import MODULUS, next_word, normal_draws, seed_state


RECORD = Path(__file__).resolve().parent / 'golden' / 'market_draws_v170.json'
# Pinned so that any change to the record shows in review.
RECORD_SHA256 = '34c554ef6fff994d9cfffc25fc006e8bc25e74e92c17ec984548108c47a5c707'
# Seed 2026 is the shipped example's. The other six cover both ends of the seed range, the
# sign bit of a 32-bit integer and the seeds either side of the shipped one.
SEEDS = (2026, 0, 1, 2025, 2027, 2**31, 2**32 - 1)
FULL_SEED = 2026
TRIALS = (1, 2, 500, 1000)
ALL_TRIALS = 1000
YEARS = 125
WORDS_A_YEAR = 6
NORMALS: Counter[str] = Counter()
LARGEST = [0.0]


def tearDownModule() -> None:
    """Say how many normal shocks were compared and how many differ on this machine."""
    print(f'\nmarket_draws_v170: {NORMALS["words"]} integer words compared exactly; '
          f'{NORMALS["compared"]} normal shocks compared on {machine()}, {NORMALS["equal"]} bit-equal, '
          f'{NORMALS["compared"] - NORMALS["equal"]} differ (largest difference {LARGEST[0]!r}); '
          f'{NORMALS["digests"]} of 1 digest of all {ALL_TRIALS * YEARS * WORDS_A_YEAR} normal shocks equal')


def machine() -> str:
    """Name the kind of machine, since the normal shocks use its math library."""
    return f'{sys.platform}-{platform.machine()}'


def words(seed: int, trial: int, years: int = YEARS) -> Iterator[int]:
    """Yield a trial's integer words in draw order: six a year."""
    state = seed_state(seed, trial)
    for _ in range(years * WORDS_A_YEAR):
        word, state = next_word(state)
        yield word


def packed(values: Sequence[int]) -> str:
    """Write words as eight hex digits each, in order."""
    return ''.join(f'{value:08x}' for value in values)


def unpacked(text: str) -> list[int]:
    """Read words written by ``packed``."""
    return [int(text[start:start + 8], 16) for start in range(0, len(text), 8)]


def shocks(values: Sequence[int]) -> Iterator[float]:
    """Turn integer words into normal shocks by the documented Box-Muller step, two words a pair."""
    for first, second in zip(values[::2], values[1::2], strict=True):
        radius = sqrt(-2 * log((first + .5) / MODULUS))
        angle = 2 * pi * (second + .5) / MODULUS
        yield radius * cos(angle)
        yield radius * sin(angle)


def first_difference(actual: Sequence[object], expected: Sequence[object]) -> str:
    """Name the first place two draw sequences differ, or return an empty string when they are equal."""
    if len(actual) != len(expected):
        return f'{len(actual)} values, expected {len(expected)}'
    for position, (got, wanted) in enumerate(zip(actual, expected)):
        if got != wanted:
            return (f'year {position // WORDS_A_YEAR + 1} draw {position % WORDS_A_YEAR + 1}: {got!r}, expected {wanted!r}; '
                    f'{sum(a != e for a, e in zip(actual, expected))} of {len(expected)} differ')
    return ''


def all_words_sha256(seed: int) -> str:
    """Digest every word of trials 1 to 1,000, each as four big-endian bytes."""
    digest = sha256()
    for trial in range(1, ALL_TRIALS + 1):
        digest.update(pack(f'!{YEARS * WORDS_A_YEAR}I', *words(seed, trial)))
    return digest.hexdigest()


def all_normals_sha256(seed: int) -> str:
    """Digest every normal shock of trials 1 to 1,000, each as eight big-endian bytes."""
    digest = sha256()
    for trial in range(1, ALL_TRIALS + 1):
        for year in normal_draws(seed, trial, YEARS):
            digest.update(pack(f'!{WORDS_A_YEAR}d', *year))
    return digest.hexdigest()


def record() -> dict[str, Any]:
    """Build the record from the generator as it stands."""
    return {
        'schema': 1,
        'baseline': 'v1.7.0',
        'generator': 'tools/native_random.py: xoshiro128** 1.1 with MurmurHash3-mixed trial seeds',
        'years': YEARS,
        'words_a_year': WORDS_A_YEAR,
        'trials': list(TRIALS),
        'word_format': 'eight hex digits a 32-bit word, in draw order: year 1 words 1 to 6, year 2, and so on',
        'all_words_format': 'SHA-256 of each word as four big-endian bytes, trials 1 to 1000 in order, 750 words a trial',
        'seeds': {str(seed): {
            **({'all_words_sha256': all_words_sha256(seed), 'all_words': ALL_TRIALS * YEARS * WORDS_A_YEAR}
               if seed == FULL_SEED else {}),
            'words': {str(trial): packed(list(words(seed, trial))) for trial in TRIALS},
        } for seed in SEEDS},
        'normals': {
            'note': 'Reported, not required: these use the recording machine\'s logarithm, sine and cosine.',
            'machine': machine(),
            'python': platform.python_version(),
            'seed': FULL_SEED,
            'format': 'float.hex, six a year in draw order, separated by spaces',
            'all_normals_format': 'SHA-256 of each shock as eight big-endian bytes, trials 1 to 1000 in order',
            'all_normals_sha256': all_normals_sha256(FULL_SEED),
            'values': {str(trial): ' '.join(value.hex() for year in normal_draws(FULL_SEED, trial, YEARS) for value in year)
                       for trial in TRIALS},
        },
    }


def write(path: Path = RECORD) -> None:
    """Write the record once; an existing file is never replaced."""
    with path.open('x', encoding='utf-8') as stream:
        stream.write(json.dumps(record(), indent=1) + '\n')


def read() -> Mapping[str, Any]:
    """Read the frozen record."""
    stored: Mapping[str, Any] = json.loads(RECORD.read_text(encoding='utf-8'))
    return stored


class RecordTests(TestCase):
    """Keep the record pinned, complete and impossible to overwrite by accident."""

    def test_the_record_is_the_reviewed_file(self) -> None:
        """The file's hash is the pinned one."""
        self.assertEqual(sha256(RECORD.read_bytes()).hexdigest(), RECORD_SHA256)

    def test_the_record_covers_seven_seeds_and_four_trials_of_125_years(self) -> None:
        """Seed 2026 and six others, 3,000 words each, and the count behind the full digest."""
        stored = read()
        self.assertEqual(list(stored['seeds']), [str(seed) for seed in SEEDS])
        self.assertEqual((stored['years'], stored['words_a_year'], stored['trials']), (YEARS, WORDS_A_YEAR, list(TRIALS)))
        for seed, entry in stored['seeds'].items():
            self.assertEqual(list(entry['words']), [str(trial) for trial in TRIALS], seed)
            self.assertEqual(sum(len(unpacked(text)) for text in entry['words'].values()), 3000, seed)
            self.assertEqual('all_words_sha256' in entry, seed == str(FULL_SEED), seed)
        self.assertEqual(stored['seeds'][str(FULL_SEED)]['all_words'], 750_000)
        self.assertEqual(sum(len(text.split()) for text in stored['normals']['values'].values()), 3000)

    def test_writing_never_replaces_a_record(self) -> None:
        """A second write fails and leaves the first file as it was."""
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'draws.json'
            path.write_text('kept')
            with self.assertRaises(FileExistsError):
                write(path)
            self.assertEqual(path.read_text(), 'kept')


class WordTests(TestCase):
    """The integer stream is the v1.7.0 stream, word for word."""

    def test_each_stored_word_is_generated_exactly(self) -> None:
        """All 21,000 stored words, for seven seeds and four trials, equal the generator's."""
        for seed, entry in read()['seeds'].items():
            for trial, text in entry['words'].items():
                with self.subTest(seed=seed, trial=trial):
                    expected = unpacked(text)
                    self.assertEqual(first_difference(list(words(int(seed), int(trial))), expected), '')
                    NORMALS['words'] += len(expected)

    def test_all_750000_words_of_the_shipped_seed_have_the_stored_digest(self) -> None:
        """Every word of trials 1 to 1,000 for seed 2026 hashes to the frozen digest."""
        self.assertEqual(all_words_sha256(FULL_SEED), read()['seeds'][str(FULL_SEED)]['all_words_sha256'])
        NORMALS['words'] += ALL_TRIALS * YEARS * WORDS_A_YEAR

    def test_a_shorter_horizon_is_a_prefix_of_the_stored_words(self) -> None:
        """A plan of fewer years draws the first words of the same trial, so the horizon moves no draw."""
        text = read()['seeds'][str(FULL_SEED)]['words']['500']
        for years in (0, 1, 39, 60):
            self.assertEqual(first_difference(list(words(FULL_SEED, 500, years)), unpacked(text)[:years * WORDS_A_YEAR]), '')

    def test_the_normal_shocks_are_built_from_exactly_the_stored_words(self) -> None:
        """``normal_draws`` uses the stored words, two a pair and six a year, on any machine.

        Both sides use this machine's math library, so the comparison is exact everywhere.
        """
        for seed, entry in read()['seeds'].items():
            for trial, text in entry['words'].items():
                with self.subTest(seed=seed, trial=trial):
                    drawn = [value for year in normal_draws(int(seed), int(trial), YEARS) for value in year]
                    self.assertEqual(first_difference([value.hex() for value in drawn],
                                                      [value.hex() for value in shocks(unpacked(text))]), '')


class NormalTests(TestCase):
    """Compare the normal shocks with the recording machine's and report, without failing."""

    def test_the_stored_normal_shocks_are_compared_and_counted(self) -> None:
        """Count the stored shocks this machine reproduces bit for bit and the largest difference."""
        stored = read()['normals']
        for trial, text in stored['values'].items():
            expected = [float.fromhex(value) for value in text.split()]
            actual = [value for year in normal_draws(stored['seed'], int(trial), YEARS) for value in year]
            self.assertEqual(len(actual), len(expected))
            NORMALS['compared'] += len(expected)
            NORMALS['equal'] += sum(a.hex() == e.hex() for a, e in zip(actual, expected))
            LARGEST[0] = max(LARGEST[0], *(abs(a - e) for a, e in zip(actual, expected)))
        NORMALS['digests'] += all_normals_sha256(stored['seed']) == stored['all_normals_sha256']
        # A different math library may move a last bit; a different formula moves far more.
        self.assertLess(LARGEST[0], 1e-9)


def main() -> None:
    """Write the record once with ``--write``."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true', help='freeze the draws; never overwrites')
    if parser.parse_args().write:
        write()
        print(f'{RECORD.name}: {sha256(RECORD.read_bytes()).hexdigest()} from {native_random.__file__}')


if __name__ == '__main__':
    main()
