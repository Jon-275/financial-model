"""Run the engine's state cases, and the sheet reader, in headless LibreOffice.

The cases and their invariants are in ``tests/engine_state_cases.py``. Each test here
builds on one packaged fixture workbook (never the product workbook), runs one case in
one LibreOffice process, and compares every cell of every saved copy.
One more test builds a workbook with a cell of every kind in its driving inputs and requires
each to show the context marker of the kind the sheet reader loads (run-state invariant 3).

These runs prove the control flow of the Runner and the Writer on every pull request.
Excel for Mac stays the authority for what only Excel shows; ``tests/engine_state_calc.py``
lists what that is, and ``tests/engine_state_mac.py`` runs the same cases there.

Without ``soffice`` the tests are skipped and each skip names the reason. With
``ENGINE_PARITY_REQUIRE_CALC=1`` a missing ``soffice`` or a timeout is a failure.
"""

from collections.abc import Callable
from datetime import date
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, main

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import engine_parity as parity
import engine_state_calc as calc
from engine_fixture import bits, encode_cell, read_blocks, read_values
from engine_fixture_workbook import (
    ENTRY_SHEET, LEDGERS, MARKET, PLAN, SAMPLE_ROW, SAMPLE_ROWS, SEGMENT_BRANCHES, VARIANTS, VIEW, Input,
    build_fixture, differing, read_cells, segment, state_of,
)
from engine_state_cases import CASES, Case, cell_kind, judge, run_kind
from exact_cells import ExactCells
from xlsx_values import write_values


class EngineStatesInCalc(TestCase):
    """The packaged engine modules on the fixture workbook, one LibreOffice process at a time."""

    created: parity.Outcome
    scratch: Path
    profile: Path
    workbook: Path
    variants: dict[str, Path]

    @classmethod
    def setUpClass(cls) -> None:
        scratch = TemporaryDirectory(prefix='engine-state-')
        cls.addClassCleanup(scratch.cleanup)
        cls.scratch = Path(scratch.name).resolve()
        cls.profile = cls.scratch / 'profile'
        cls.variants = {variant: build_fixture(cls.scratch / f'build-{variant or "standard"}', variant=variant)
                        for variant in VARIANTS}
        cls.workbook = cls.variants['']
        cls.created = parity.create_profile(cls.profile)
        if cls.created.status == 'done':
            calc.install(cls.profile)

    def setUp(self) -> None:
        self.settled(self.created)

    def settled(self, outcome: parity.Outcome) -> None:
        """Apply the fail-not-skip rule to an outcome that should have been ``done``."""
        verdict, reason = parity.settle(outcome, required=parity.calc_required())
        if verdict == 'fail':
            self.fail(reason)
        if verdict == 'skip':
            self.skipTest(reason)

    def check_case(self, case: Case) -> None:
        """Run one case and require its check to pass on every cell of every saved copy."""
        done, evidence = calc.run_case(self.profile, self.variants[case.variant], self.scratch / case.id, case)
        self.settled(done.outcome)
        assert evidence is not None
        result = judge(case, evidence)
        self.assertEqual(result.failures, (), '\n'.join(done.results))
        self.assertEqual((result.result, result.cells_differing), ('passed', 0))
        self.assertGreater(result.cells_compared, 0)
        saves = [row for row in done.results if row.startswith('save ')]
        self.assertEqual(len(saves), len(evidence.cells))
        for row in saves:
            self.assertTrue(row.endswith('automatic calculation True'), row)

    def test_the_sheet_reader_loads_every_cell_as_its_own_type_and_every_number_exactly(self) -> None:
        values = parity.sample_values(SAMPLE_ROWS)
        samples = self.scratch / 'engine-fixture-samples.xlsm'
        write_values(self.workbook, samples,
                     {ENTRY_SHEET: {f'E{SAMPLE_ROW + row}': value for row, value in enumerate(values)}},
                     numbers=ExactCells())
        done = calc.run_commands(self.profile, samples, self.scratch / 'reader',
                                 [f'cells {ENTRY_SHEET} 5 {SAMPLE_ROW} {SAMPLE_ROW + SAMPLE_ROWS - 1} cells.txt',
                                  'inputs inputs.txt'])
        self.settled(done.outcome)
        held = read_values(self.scratch / 'reader' / 'cells.txt')
        self.assertEqual([bits(value) for value in held], [bits(value) for value in values],
                         'LibreOffice does not hold the exact numbers write_values wrote (parity rule 8c)')
        back = read_blocks(self.scratch / 'reader' / 'inputs.txt')
        typed = {name: [[float(value) if isinstance(value, int) and not isinstance(value, bool) else value]
                        for _, value in block] for name, block in (('Plan', PLAN), ('Market', MARKET), ('View', VIEW))}
        self.assertEqual(list(back), ['Plan', 'Market', 'View', 'Samples'])
        for name, block in typed.items():
            self.assertEqual([[encode_cell(cell) for cell in row] for row in back[name]],
                             [[encode_cell(cell) for cell in row] for row in block], name)
        returned = [row[0] for row in back['Samples']]
        self.assertTrue(all(isinstance(value, float) for value in returned))
        changed = [(value.hex(), float(str(got)).hex()) for got, value in zip(returned, values, strict=True)
                   if bits(float(str(got))) != bits(value)]
        print(f'\nsheet reader: {len(values)} numbers written by write_values; LibreOffice holds {len(held)} of them '
              f'exactly; one Range.Value2 returned {len(changed)} changed (sent -> returned): '
              f'{", ".join(f"{sent} -> {got}" for sent, got in changed) or "none"}')
        self.assertEqual(changed, list(calc.VALUE2_CHANGES))

    def test_every_kind_of_cell_shows_the_marker_of_the_kind_the_reader_loads(self) -> None:
        """Invariant 3, for the kind of a cell: values that read the same and load as different kinds differ in the context."""
        day = date(2031, 1, 2)
        # Each driving input, what it is built with, and what the sheet reader must load from it.
        # B7 gets the formula ="" from the driver: an empty text, which reads the same as the blank B6.
        built: dict[str, Input | date] = {'B2': True, 'B3': 'TRUE', 'B4': 1.0, 'B5': '1', 'B6': None, 'B7': None,
                                          'B8': False, 'B9': 'FALSE', 'B12': 0.0, 'B13': day}
        loads: dict[str, Input] = {**{cell: value for cell, value in built.items() if not isinstance(value, date)},
                                   'B7': '', 'B13': float((day - date(1899, 12, 30)).days)}
        book = build_fixture(self.scratch / 'build-kinds', inputs=built)
        done = calc.run_commands(self.profile, book, self.scratch / 'kinds',
                                 [f'formula {ENTRY_SHEET} 2 7 =""', 'inputs inputs.txt', 'save kinds.xlsx'])
        self.settled(done.outcome)
        back = read_blocks(self.scratch / 'kinds' / 'inputs.txt')
        loaded = dict(zip(loads, [row[0] for name in ('Plan', 'Market') for row in back[name]], strict=True))
        shown = {cell: read_cells(self.scratch / 'kinds' / 'kinds.xlsx')[(ENTRY_SHEET, f'C{cell[1:]}')][0]
                 for cell in loads}
        for cell, value in loads.items():
            with self.subTest(cell, value=value):
                self.assertEqual(encode_cell(loaded[cell]), encode_cell(value))
                self.assertEqual(shown[cell], segment(loaded[cell]))
        marker = {kind: mark for _, kind, mark, _ in SEGMENT_BRANCHES}
        names = {'blank': 'ENGINE_CELL_BLANK', 'number': 'ENGINE_CELL_NUMBER', 'text': 'ENGINE_CELL_TEXT',
                 'logical value': 'ENGINE_CELL_FLAG'}
        self.assertEqual({cell_kind(value) for value in loaded.values()}, set(names))
        for cell, value in loaded.items():
            self.assertEqual(str(shown[cell])[0], marker[names[cell_kind(value)]], cell)
        # The same look, another kind: TRUE, FALSE, 1 and nothing at all, each as two kinds of cell.
        for one, other in (('B2', 'B3'), ('B8', 'B9'), ('B4', 'B5'), ('B6', 'B7'), ('B2', 'B4'), ('B8', 'B12')):
            self.assertNotEqual(shown[one], shown[other], (one, other))
        self.assertEqual(len(set(shown.values())), len(shown))

    def test_a_workbook_from_another_engine_version_is_refused_and_unchanged(self) -> None:
        other = build_fixture(self.scratch / 'other-version', version='0.0.0-other')
        done = calc.run_commands(self.profile, other, self.scratch / 'version',
                                 ['save before.xlsx', 'run 0 0', 'save after.xlsx'])
        self.settled(done.outcome)
        self.assertIn("failed|Calculation stopped. The workbook's engine version does not match its macros.",
                      done.results[1])
        before, after = (read_cells(self.scratch / 'version' / f'{label}.xlsx') for label in ('before', 'after'))
        self.assertEqual(differing(before, after), [])
        self.assertEqual(state_of(after)['Engine_BaseStatus'], 'none')

    def test_every_ledger_is_written_by_some_case(self) -> None:
        written = {ledger.run for ledger in LEDGERS}
        kinds = {run_kind(step) for case in CASES for step in case.steps} - {None}
        self.assertEqual(written, {1, 2, 3})
        self.assertEqual(kinds, {1, 2, 3})


def _case_test(case: Case) -> Callable[[EngineStatesInCalc], None]:
    """One test method for one case, named after it."""
    def test(self: EngineStatesInCalc) -> None:
        self.check_case(case)
    test.__doc__ = f'Invariant {case.invariant}: {case.id}.'
    return test


for _case in CASES:
    setattr(EngineStatesInCalc, f'test_case_{_case.id.replace("-", "_")}', _case_test(_case))


if __name__ == '__main__':
    main()
