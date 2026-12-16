"""The run-state cases of the engine skeleton, for any host that can run its macros.

States of a result (``docs/decisions/engine-architecture.md``, "Run states and invariants"):
``none`` (no stored context), ``current`` (stored context equals the live context),
``stale`` (they differ). The base result and the market batch each have their own state.

Invariants. Each case below names the one it tests, and is an end-state test: it reads
whole saved workbooks and compares every cell of every sheet.

1. A run that fails or is cancelled before the write begins changes no cell: no ledger
   cell, no status cell and no stored context. Each sheet keeps its protection.
2. The write is never left half done and shown as current: after a failed write the prior
   values and the prior context are back, or the stored context is empty.
3. ``current`` needs a stored context equal to the live inputs, and only a completed run
   sets it. An edited input turns the result ``stale`` and shows the banner.
4. The market batch is ``current`` only while the base result is ``current`` with the same
   context.
6. A batch with a path that needs review is incomplete: it does not replace the prior
   batch and nothing shows it as current.
7. Viewing a path writes only to ``Path_Ledger``.

A case is a list of steps on a fresh copy of the fixture workbook, then a check of what
the steps left behind. A host driver performs the steps (``tests/engine_state_calc.py`` in
headless LibreOffice, ``tests/engine_state_mac.py`` in Excel for Mac) and hands back the
outcome of every run and the cells of every saved copy. All data is fictional.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from engine_fixture_workbook import (
    BANNER_NONE, BANNER_STALE, ENTRY_SHEET, LEDGERS, PLAN, RUN_BASE, RUN_MARKET, RUN_VIEW, STATE_CELLS, STATE_SHEET,
    Cells, differing, state_of, stub_expected, stub_seed,
)

READ, COMPUTE, CANCEL, REVIEW, WRITE, RESTORE = 1, 2, 3, 4, 5, 6
MARKET, VIEW = 100, 200
SPENDING_CELL, SEED_CELL, VIEW_CELL = 'B3', 'B13', 'B16'
NEW_SPENDING, NEW_MARKET_SEED = 51000.5, 7.0
BASE_SHEETS = sum(ledger.run == RUN_BASE for ledger in LEDGERS)
MARKET_SHEETS = sum(ledger.run == RUN_MARKET for ledger in LEDGERS)
OLD_SEED = stub_seed()
NEW_SEED = stub_seed([NEW_SPENDING if label == 'Annual spending' else value for label, value in PLAN])

Step = tuple[object, ...]


def run(stage: int = 0, count: int = 0) -> Step:
    """Call the test entry point with a fault stage and its count."""
    return ('run', stage, count)


def call(macro: str) -> Step:
    """Call a button macro that takes no argument."""
    return ('call', macro)


def edit(cell: str, value: float) -> Step:
    """Type a number into an input cell, as a user would."""
    return ('set', ENTRY_SHEET, cell, value)


def save(label: str) -> Step:
    """Save a copy of the workbook for the check to read."""
    return ('save', label)


@dataclass
class Evidence:
    """What a host driver observed for one case."""

    outcomes: list[str]
    cells: Mapping[str, Cells]
    protection: Mapping[str, Mapping[str, Mapping[str, str]]]


@dataclass
class Check:
    """Collects the failures of one case and counts the cells it compared."""

    evidence: Evidence
    compared: int = 0
    differing: int = 0
    failures: list[str] = field(default_factory=list)

    def outcome(self, index: int, status: str, message: str = '') -> None:
        """Require one run's outcome and a phrase of its message."""
        found = self.evidence.outcomes[index]
        if not found.startswith(f'{status}|') or message not in found:
            self.failures.append(f'run {index + 1} ended {found!r}, expected {status} with {message!r}')

    def same(self, before: str, after: str, *, except_for: frozenset[tuple[str, str]] = frozenset()) -> None:
        """Require every cell of every sheet, and each sheet's protection, to be equal in two copies."""
        first, second = self.evidence.cells[before], self.evidence.cells[after]
        moved = [key for key in differing(first, second) if key not in except_for]
        self.compared += len(first.keys() | second.keys()) - len(except_for)
        self.differing += len(moved)
        if moved:
            shown = ', '.join(f'{sheet}!{cell}' for sheet, cell in moved[:5])
            self.failures.append(f'{len(moved)} cells differ between {before} and {after}: {shown}')
        if self.evidence.protection[before] != self.evidence.protection[after]:
            self.failures.append(f'sheet protection differs between {before} and {after}')

    def holds(self, label: str, expected: Mapping[tuple[str, str], float | None]) -> None:
        """Require the named cells of one copy to hold exactly the expected values."""
        cells = self.evidence.cells[label]
        # A cell with no value and a cell with an empty text both show no figure.
        held = {key: None if cells.get(key, (None, None))[0] == '' else cells.get(key, (None, None))[0]
                for key in expected}
        wrong = [key for key, value in expected.items() if held[key] != value]
        self.compared += len(expected)
        self.differing += len(wrong)
        if wrong:
            shown = ', '.join(f'{sheet}!{cell}={cells.get((sheet, cell), (None,))[0]!r}' for sheet, cell in wrong[:5])
            self.failures.append(f'{len(wrong)} of {len(expected)} cells of {label} are not the stub values: {shown}')

    def state(self, label: str, base: str, market: str, banner: str | None = None) -> None:
        """Require the two statuses, the banner that follows the base status, and a context for each."""
        found = state_of(self.evidence.cells[label])
        want_banner = {'none': BANNER_NONE, 'stale': BANNER_STALE, 'current': None}[base] if banner is None else banner
        shown = (found['Engine_BaseStatus'], found['Engine_MarketStatus'], found['Engine_Banner'] or None)
        if shown != (base, market, want_banner):
            self.failures.append(f'{label} shows {shown}, expected {(base, market, want_banner)}')
        for status, stored in ((base, 'Engine_BaseContext'), (market, 'Engine_MarketContext')):
            if (status == 'none') != (found[stored] in (None, '')):
                self.failures.append(f'{label}: status {status} with stored context {found[stored]!r}')
        if base == 'current' and found['Engine_BaseContext'] != found['Engine_LiveContext']:
            self.failures.append(f'{label}: current without a stored context equal to the live context')


def _state_cells(*names: str) -> frozenset[tuple[str, str]]:
    """The state cells with these range names, plus the report total that follows the ledgers."""
    return frozenset({(STATE_SHEET, STATE_CELLS[name]) for name in names} | {(STATE_SHEET, 'B8')})


BASE_STATE = _state_cells('Engine_BaseContext', 'Engine_BaseStatus', 'Engine_MarketStatus', 'Engine_Banner')
MARKET_STATE = _state_cells('Engine_MarketContext', 'Engine_MarketStatus')


@dataclass(frozen=True)
class Case:
    """One end-state test: steps on a fresh fixture, and the check of what they leave."""

    id: str
    invariant: str
    steps: tuple[Step, ...]
    check: Callable[[Check], None]


def _base_success(check: Check) -> None:
    check.outcome(0, 'done')
    check.state('before', 'none', 'none')
    expected = stub_expected(RUN_BASE)
    check.holds('after', expected)
    check.same('before', 'after', except_for=frozenset(expected) | BASE_STATE)
    check.state('after', 'current', 'none')


def _stale_then_current(check: Check) -> None:
    check.outcome(0, 'done')
    check.outcome(1, 'done')
    check.state('edited', 'stale', 'none')
    check.holds('edited', stub_expected(RUN_BASE))
    check.state('again', 'current', 'none')
    check.holds('again', stub_expected(RUN_BASE, seed=NEW_SEED))


def _market_success(check: Check) -> None:
    check.outcome(1, 'done')
    expected = stub_expected(RUN_MARKET)
    check.holds('after', expected)
    check.same('base', 'after', except_for=frozenset(expected) | MARKET_STATE)
    check.state('base', 'current', 'none')
    check.state('after', 'current', 'current')


def _market_needs_base(check: Check) -> None:
    check.outcome(0, 'failed', 'Calculate the plan before the market results.')
    check.same('before', 'after')
    check.state('after', 'none', 'none')


def _base_rerun_stales_market(check: Check) -> None:
    for index in range(3):
        check.outcome(index, 'done')
    check.state('edited', 'stale', 'stale')
    check.state('after', 'current', 'stale')
    check.holds('after', stub_expected(RUN_MARKET))
    check.holds('after', stub_expected(RUN_BASE, seed=NEW_SEED))


def _base_stops_before_write(check: Check) -> None:
    check.state('prior', 'stale', 'none')
    for index, (label, status) in enumerate((('read', 'failed'), ('compute', 'failed'), ('cancel', 'cancelled')), 1):
        check.outcome(index, status)
        check.same('prior', label)
    check.holds('cancel', stub_expected(RUN_BASE))


def _market_stops_before_write(check: Check) -> None:
    check.outcome(2, 'failed', 'Calculate the plan before the market results.')
    check.outcome(3, 'done')
    check.state('prior', 'current', 'stale')
    for index, (label, status) in enumerate((('read', 'failed'), ('compute', 'failed'), ('cancel', 'cancelled'),
                                             ('review', 'incomplete')), 4):
        check.outcome(index, status)
        check.same('prior', label)
    check.outcome(7, 'incomplete', '1 market paths need review')
    check.holds('review', stub_expected(RUN_MARKET))


def _review_from_none(check: Check) -> None:
    check.outcome(1, 'incomplete', '1 market paths need review')
    check.same('base', 'after')
    check.state('after', 'current', 'none')


def _write_fails(check: Check) -> None:
    check.state('prior', 'stale', 'stale')
    for index, count in enumerate((0, 1, BASE_SHEETS // 2, BASE_SHEETS - 1, BASE_SHEETS), 2):
        check.outcome(index, 'failed', f'the write stopped after {count} sheets')
        check.outcome(index, 'failed', 'the prior results were restored')
        check.same('prior', f'base-{count}')
    check.outcome(7, 'done')
    for index, count in enumerate(range(MARKET_SHEETS + 1), 8):
        check.outcome(index, 'failed', f'the write stopped after {count} sheets')
        check.same('rebased', f'market-{count}')
    check.state(f'market-{MARKET_SHEETS}', 'current', 'stale')
    check.holds(f'market-{MARKET_SHEETS}', stub_expected(RUN_MARKET))


def _restore_fails(check: Check) -> None:
    check.outcome(2, 'failed', 'could not be restored')
    check.state('prior', 'stale', 'stale')
    first = {key: value for key, value in stub_expected(RUN_BASE, seed=NEW_SEED).items() if key[0] == LEDGERS[0].sheet}
    check.holds('after', first)
    check.same('prior', 'after', except_for=frozenset(first) | BASE_STATE)
    check.state('after', 'none', 'stale')


def _view(check: Check) -> None:
    check.outcome(0, 'failed', 'Calculate the market results before viewing a path.')
    check.same('before', 'refused')
    check.outcome(3, 'done')
    expected = stub_expected(RUN_VIEW)
    check.holds('viewed', expected)
    check.same('batch', 'viewed', except_for=frozenset(expected))
    check.outcome(4, 'done')
    other = stub_expected(RUN_VIEW, view=4)
    check.holds('other', other)
    check.same('batch', 'other', except_for=frozenset(other) | {(ENTRY_SHEET, VIEW_CELL)})
    check.state('other', 'current', 'current')
    check.outcome(5, 'failed', 'the prior results were restored')
    check.same('other', 'failed')


CASES: tuple[Case, ...] = (
    Case('base-success', '3', (save('before'), run(), save('after')), _base_success),
    Case('edit-turns-stale', '3', (run(), edit(SPENDING_CELL, NEW_SPENDING), save('edited'), run(), save('again')),
         _stale_then_current),
    Case('market-success', '3 and 4', (run(), save('base'), run(MARKET), save('after')), _market_success),
    Case('market-needs-current-base', '4', (save('before'), run(MARKET), save('after')), _market_needs_base),
    Case('base-rerun-leaves-market-stale', '4',
         (run(), run(MARKET), edit(SPENDING_CELL, NEW_SPENDING), save('edited'), run(), save('after')),
         _base_rerun_stales_market),
    Case('base-stops-before-write', '1',
         (run(), edit(SPENDING_CELL, NEW_SPENDING), save('prior'), run(READ), save('read'), run(COMPUTE),
          save('compute'), run(CANCEL), save('cancel')), _base_stops_before_write),
    Case('market-stops-before-write', '1 and 6',
         (run(), run(MARKET), edit(SEED_CELL, NEW_MARKET_SEED), run(MARKET), save('refused'), run(), save('prior'),
          run(MARKET + READ), save('read'), run(MARKET + COMPUTE, 3), save('compute'), run(MARKET + CANCEL, 2),
          save('cancel'), run(MARKET + REVIEW, 4), save('review')), _market_stops_before_write),
    Case('review-from-none', '6', (run(), save('base'), run(MARKET + REVIEW, 2), save('after')), _review_from_none),
    Case('write-fails-and-restores', '2',
         (run(), run(MARKET), edit(SPENDING_CELL, NEW_SPENDING), save('prior'),
          *(step for count in (0, 1, BASE_SHEETS // 2, BASE_SHEETS - 1, BASE_SHEETS)
            for step in (run(WRITE, count), save(f'base-{count}'))),
          run(), save('rebased'),
          *(step for count in range(MARKET_SHEETS + 1)
            for step in (run(MARKET + WRITE, count), save(f'market-{count}')))), _write_fails),
    Case('restore-fails-too', '2',
         (run(), run(MARKET), edit(SPENDING_CELL, NEW_SPENDING), save('prior'), run(RESTORE, 1), save('after')),
         _restore_fails),
    Case('view-writes-only-the-path-ledger', '7',
         (save('before'), run(VIEW), save('refused'), run(), run(MARKET), save('batch'), call('ViewPath'),
          save('viewed'), edit(VIEW_CELL, 4.0), run(VIEW), save('other'), run(VIEW + WRITE, 0), save('failed')), _view),
)


@dataclass(frozen=True)
class CaseResult:
    """One line of the receipt: the case, its invariant, and what the check counted."""

    id: str
    invariant: str
    result: str
    cells_compared: int
    cells_differing: int
    failures: tuple[str, ...]


def judge(case: Case, evidence: Evidence) -> CaseResult:
    """Check one case's evidence and return its receipt line."""
    check = Check(evidence)
    case.check(check)
    return CaseResult(case.id, case.invariant, 'failed' if check.failures else 'passed', check.compared,
                      check.differing, tuple(check.failures))
