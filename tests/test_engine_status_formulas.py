"""Check the fixture's status formulas in Calc, and what a LibreOffice save does to exact numbers.

Status formulas (invariants 3 and 4 of the run states, formula side). The base status is
``none`` when the stored context is empty, ``current`` when it equals the live context
exactly, else ``stale``. The market status is ``current`` only when the base status is
``current`` and the batch's stored context equals the base's. The banner follows the base
status. No macro runs here: stored contexts are put into the cells by
``xlsx_values.write_values`` and LibreOffice recalculates the copy.

Exact numbers (parity rule 8 of ``docs/decisions/engine-architecture.md``):
(a) a workbook written by ``write_values`` holds every double exactly until it is re-saved;
(b) a LibreOffice save keeps every number that needs at most 15 significant digits and
    may move the others, which are counted here; a second save changes nothing.
Part (c), a macro reading before any save, is in ``tests/test_engine_state_calc.py``.

Without ``soffice`` the tests are skipped by name. With ``ENGINE_PARITY_REQUIRE_CALC=1``
a missing ``soffice`` is a failure.
"""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, main

from openpyxl import Workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import engine_parity as parity
from engine_fixture import bits
from engine_fixture_workbook import (
    BANNER_NONE, BANNER_STALE, CONTEXT_PREFIX, ENTRY_SHEET, STATE_CELLS, STATE_SHEET, build_calculation_workbook,
    engine_version, protect, read_cells, state_of,
)
from workbook_recalc import recalculate
from cell_numbers import SubnormalValue, is_subnormal
from xlsx_values import write_values

TIMEOUT = 120


class CalcTestCase(TestCase):
    """A scratch folder and one LibreOffice profile; a missing ``soffice`` skips or fails by the rule."""

    def setUp(self) -> None:
        if parity.SOFFICE is None:
            verdict, reason = parity.settle(parity.Outcome('missing', 0.0, 'soffice was not found (set SOFFICE_BIN).'),
                                            required=parity.calc_required())
            if verdict == 'fail':
                self.fail(reason)
            self.skipTest(reason)
        scratch = TemporaryDirectory(prefix='engine-status-')
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name).resolve()
        self.runs = 0

    def recalculated(self, source: Path) -> Path:
        """Let LibreOffice load, recalculate and save a copy; return the copy."""
        assert parity.SOFFICE is not None
        self.runs += 1
        target = self.scratch / f'out-{self.runs}'
        target.mkdir()
        return recalculate(source, target, self.scratch / 'profile', parity.SOFFICE, TIMEOUT)


class StatusFormulas(CalcTestCase):
    """The status and banner formulas for each pair of stored contexts."""

    def shown(self, source: Path, base: str | None, market: str | None, **inputs: float) -> dict[str, object]:
        """The state cells after the stored contexts and any typed inputs are put in and recalculated."""
        self.runs += 1
        edited = self.scratch / f'in-{self.runs}.xlsx'
        write_values(source, edited, {
            STATE_SHEET: {STATE_CELLS['Engine_BaseContext']: base, STATE_CELLS['Engine_MarketContext']: market},
            ENTRY_SHEET: dict(inputs)})
        return state_of(read_cells(self.recalculated(edited)))

    def test_none_current_and_stale_and_the_market_follows_the_base(self) -> None:
        plain = build_calculation_workbook(self.scratch / 'plain.xlsx')
        source = protect(plain, self.scratch / 'fixture.xlsx')
        empty = self.shown(source, None, None)
        live = empty['Engine_LiveContext']
        assert isinstance(live, str)
        self.assertTrue(live.startswith(f'{CONTEXT_PREFIX}{engine_version()}|'), live)
        self.assertEqual(live.count('|'), 12)
        other = live.replace('Fictional', 'fictional')
        self.assertNotEqual(other, live)
        cases = (
            ('nothing stored', None, None, {}, ('none', 'none', BANNER_NONE)),
            ('base stored for these inputs', live, None, {}, ('current', 'none', None)),
            ('both stored for these inputs', live, live, {}, ('current', 'current', None)),
            ('batch stored for another base', live, other, {}, ('current', 'stale', None)),
            ('base stored for other inputs', other, other, {}, ('stale', 'stale', BANNER_STALE)),
            ('a context that differs only in case', other, None, {}, ('stale', 'none', BANNER_STALE)),
            ('a batch without a base', None, live, {}, ('none', 'stale', BANNER_NONE)),
            ('an input edited after both were stored', live, live, {'B3': 51000.5}, ('stale', 'stale', BANNER_STALE)),
            ('the path to view edited after both were stored', live, live, {'B16': 4}, ('current', 'current', None)),
        )
        for label, base, market, inputs, expected in cases:
            with self.subTest(label):
                found = empty if label == 'nothing stored' else self.shown(source, base, market, **inputs)
                self.assertEqual((found['Engine_BaseStatus'], found['Engine_MarketStatus'],
                                  found['Engine_Banner'] or None), expected)

    def test_the_engine_version_is_part_of_the_live_context(self) -> None:
        plain = build_calculation_workbook(self.scratch / 'plain.xlsx', version='0.0.0-other')
        found = state_of(read_cells(self.recalculated(plain)))
        self.assertEqual(found['Engine_Version'], '0.0.0-other')
        self.assertTrue(str(found['Engine_LiveContext']).startswith(f'{CONTEXT_PREFIX}0.0.0-other|'))


class ExactNumbers(CalcTestCase):
    """Parity rule 8, parts (a) and (b)."""

    def numbers(self, workbook: Path, count: int) -> list[float]:
        """The numbers in column A of the first sheet, a missing cell as zero."""
        cells = read_cells(workbook)
        return [float(str(cells.get(('Sheet', f'A{row}'), (0.0, None))[0])) for row in range(1, count + 1)]

    def test_write_values_is_exact_and_a_save_keeps_fifteen_digit_numbers(self) -> None:
        # Parity rule 12: a cell never holds a subnormal number, and -0 is written as 0. The writer
        # refuses the first and turns the second into 0, so the sample keeps only what a cell may hold.
        sample = parity.sample_values(2001)
        values = [value for value in sample if not is_subnormal(value)]
        print(f'\nwrite_values sample: {len(sample) - len(values)} of {len(sample)} subnormal numbers left out')
        blank = self.scratch / 'blank.xlsx'
        book = Workbook()
        book.save(blank)
        book.close()
        written = self.scratch / 'written.xlsx'
        write_values(blank, written, {'Sheet': {f'A{row}': value for row, value in enumerate(values, start=1)}})
        self.assertEqual([bits(value) for value in self.numbers(written, len(values))],
                         [bits(value + 0.0) for value in values])
        tiny = next(value for value in sample if is_subnormal(value))
        with self.assertRaises(SubnormalValue):
            write_values(blank, self.scratch / 'refused.xlsx', {'Sheet': {'A1': tiny}})
        self.assertFalse((self.scratch / 'refused.xlsx').exists())
        values = [value + 0.0 for value in values]
        saved = self.recalculated(written)
        after = self.numbers(saved, len(values))
        short = [float(f'{value:.15g}') == value and bits(value) != bits(-0.0) for value in values]
        moved = [bits(one) != bits(other) for one, other in zip(values, after, strict=True)]
        kept_short = sum(fits and not changed for fits, changed in zip(short, moved))
        print(f'\nLibreOffice save: {sum(short)} of {len(values)} numbers need at most 15 digits and {kept_short} '
              f'of them are unchanged; of the other {len(values) - sum(short)}, {sum(moved) - (sum(short) - kept_short)} '
              f'moved, by at most {max(abs(a / b - 1) for a, b in zip(after, values) if b):.3g} of their size')
        self.assertEqual(kept_short, sum(short))
        again = self.recalculated(saved)
        self.assertEqual([bits(value) for value in self.numbers(again, len(values))], [bits(value) for value in after])


if __name__ == '__main__':
    main()
