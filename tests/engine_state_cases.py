"""The run-state cases of the engine skeleton, for any host that can run its macros.

States of a result (``docs/decisions/engine-architecture.md``, "Run states and invariants"):
``none`` (no stored context), ``current`` (stored context equals the live context),
``stale`` (they differ). The base result and the market batch each have their own state.

Invariants. Each case below names the one it tests, and is an end-state test: it reads
whole saved workbooks and compares every cell of every sheet.

Every case saves a copy before its first run, and compares each later copy whole with an
earlier one (``Check.same``): every cell of every sheet but the cells the steps between
them were meant to change, which the case lists, and each sheet's protection. What a
listed cell must hold is checked beside it: a ledger cell by ``Check.holds``, a state cell
and the report total by ``Check.state``, a typed input and its context segment by
``Check.input``. So a write to any other cell, on any sheet, fails the case. ``judge``
fails a case that saves a copy no ``same`` compares.

1. A run that fails or is cancelled before the write begins changes no cell: no ledger
   cell, no status cell and no stored context. Each sheet keeps its protection. This
   holds for an input that changes while the run computes, and for a result range that
   holds a formula.
2. The write is never left half done and shown as current: after a failed write the prior
   values and the prior context are back, or the stored context is empty. The stored
   context is emptied before the first ledger is written, so a write that stops with
   nothing put back is not current either. A written result that the workbook's own
   status formula does not show as current is a failed write.
3. ``current`` needs a stored context equal to the live inputs, and only a completed run
   sets it. An edited input turns the result ``stale`` and shows the banner. The inputs
   are what the sheet reader loads, so a cell that keeps its look and changes its kind (a
   logical value replaced by the text that reads the same) is an edited input: each kind
   has its own marker in the context (``engine_fixture_workbook.SEGMENT_BRANCHES``).
4. The market batch is ``current`` only while the base result is ``current`` with the same
   context.
6. A batch with a path that needs review is incomplete: it does not replace the prior
   batch and nothing shows it as current.
7. Viewing a path writes only to ``Path_Ledger``.
8. One run at a time: a request made while a run is in progress is refused as busy, and
   the running run finishes as it was requested. (Invariant 8 is this module's own; the
   design record names the ``running`` state and not yet this rule.)

A case is a list of steps on a fresh copy of a fixture workbook, then a check of what the
steps left behind. A host driver performs the steps (``tests/engine_state_calc.py`` in
headless LibreOffice, ``tests/engine_state_mac.py`` in Excel for Mac) and hands back the
outcome of every run and the cells of every saved copy. ``judge`` requires an outcome for
every run, each one read by the case's check, every copy compared whole, and every sheet
of every copy protected.

A run that ends ``done`` must say nothing more in Excel. In LibreOffice it must carry
exactly the Writer's note that the detailed protection settings could not be read
(``undetailed_note``): LibreOffice has no ``Protection`` object, and the Writer reports
that path rather than taking it silently.

``UNTESTED`` names what no case shows. It is counted in the Mac receipt and listed in the
maintainer guide. All data is fictional.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from engine_fixture_workbook import (
    BANNER_NONE, BANNER_STALE, ENTRY_SHEET, FORMULA_IN_LEDGER, LEDGERS, NEVER_CURRENT, PLAN, RUN_BASE, RUN_MARKET,
    RUN_VIEW, STANDARD, STATE_CELLS, STATE_SHEET, Cells, Input, differing, segment, state_of, stub_expected,
    stub_seed,
)

READ, COMPUTE, CANCEL, REVIEW, WRITE, RESTORE, BUSY, ABANDON = 1, 2, 3, 4, 5, 6, 7, 8
MARKET, VIEW = 100, 200
EXCEL, LIBREOFFICE = 'excel', 'libreoffice'
BUTTONS = {'CalculatePlan': RUN_BASE, 'CalculateMarket': RUN_MARKET, 'ViewPath': RUN_VIEW}
SPENDING_CELL, FLAG_CELL, PATHS_CELL, SEED_CELL, VIEW_CELL = 'B3', 'B8', 'B12', 'B13', 'B16'
NEW_SPENDING, NEW_MARKET_SEED, MORE_PATHS = 51000.5, 7.0, 8
# The text that reads the same as the logical value in FLAG_CELL.
FLAG_TEXT = 'TRUE'
VOLATILE = '=RAND()'
# What recalculates when the spending input holds VOLATILE: the input, its context segment, the live context.
VOLATILE_CELLS = frozenset({(ENTRY_SHEET, SPENDING_CELL), (ENTRY_SHEET, 'C3'), (STATE_SHEET, STATE_CELLS['Engine_LiveContext'])})
BASE_SHEETS = sum(ledger.run == RUN_BASE for ledger in LEDGERS)
MARKET_SHEETS = sum(ledger.run == RUN_MARKET for ledger in LEDGERS)
OLD_SEED = stub_seed()
NEW_SEED = stub_seed([NEW_SPENDING if label == 'Annual spending' else value for label, value in PLAN])
# The stub adds one for a true flag and nothing for a text, so the text in its place moves every result.
TEXT_SEED = stub_seed([FLAG_TEXT if label == 'Roth conversions' else value for label, value in PLAN])

# What no case shows, by name. Each is a statement the receipt and the maintainer guide repeat.
UNTESTED: dict[str, str] = {
    'cancel-by-a-click': 'Cancel and a second request reach the Runner only through the fault seam (CancelCalculate '
                         'and a second claim made by the Runner itself); a real click during a run is not driven.',
    'excel-stops-mid-write': 'A write that Excel itself abandons is simulated by the ABANDON fault; Excel is not '
                             'killed. The clear-first order is also held by a scan of the Writer.',
    'only-the-writer-sets-current': 'Held by a scan (only the Writer names a stored context or changes a sheet) and '
                                    'by the cases that stop before the write; no case can run code that is not there.',
    'fault-only-from-the-test-entry': 'Scan only: the lint and the skeleton test read the sources.',
    'stub-holds-no-rule': 'Scan only: the kernel is marked as a stub and its public names are pinned.',
    'a-clear-that-fails': 'No case makes ClearContents fail, so the message for a failed restore whose clear also '
                          'failed is never produced.',
    'a-restore-that-silently-fails': 'The Writer reads the restored cells back before it says they were restored; '
                                     'no case makes a host leave a cell unrestored without an error.',
    'protection-or-settings-not-restored': 'No case makes Protect or an Excel setting fail to restore, so those '
                                           'counts in the message are never produced.',
    'detail-unreadable-in-excel': 'No case makes Excel fail to read a sheet\'s detailed protection settings; the '
                                  'note is produced in LibreOffice only, where it is expected.',
    'write-to-a-protected-sheet': 'LibreOffice lets a macro write to a protected sheet, so only the Excel run shows '
                                  'that the Writer must unprotect; there the settings snapshot compares protection.',
    'excel-settings-in-libreoffice': 'Calculation, events, screen updating, the status bar and the cancel key are '
                                     'compared before and after every run in Excel only; the cursor is not read at all.',
    'path-ledger-has-no-state': 'Path_Ledger has no status: after a new batch it shows the old path unmarked. An '
                                'open design point for the cutover unit, not a tested behaviour.',
    'two-runners-in-one-workbook': 'The old runner has its own running flag, so it and the engine can nest; no case '
                                   'runs both.',
    'numbers-past-fifteen-digits': 'The context holds 15 significant digits of a number, so two numbers that differ '
                                   'only past them share a context and a result for one shows current for the other '
                                   '(measured in LibreOffice: 62 and 61.99999999999999). A typed number has at most '
                                   '15 digits; a formula in an input can hold more. Open for the cutover unit.',
    'cell-kinds-in-excel': 'Only the logical value replaced by its text runs in Excel. That a blank and an empty '
                           'text, a number and its text, and a date each get the marker of the kind the reader '
                           'loads is compared in LibreOffice only.',
    'negative-zero': 'LibreOffice shows negative zero in the context and its reader loads it as zero, so the context '
                     'tells apart two inputs the reader does not; what Excel shows and reads for it is not measured.',
}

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


def text(cell: str, content: str) -> Step:
    """Type a text into an input cell, as a user does with an apostrophe first: the cell holds the text itself."""
    return ('text', ENTRY_SHEET, cell, content)


def formula(cell: str, text: str) -> Step:
    """Type a formula into an input cell, as a user would."""
    return ('formula', ENTRY_SHEET, cell, text)


def save(label: str) -> Step:
    """Save a copy of the workbook for the check to read."""
    return ('save', label)


def run_kind(step: Step) -> int | None:
    """What a step asks the engine to calculate; none for a step that starts no run."""
    if step[0] == 'run':
        return RUN_BASE + int(str(step[1])) // MARKET
    if step[0] == 'call':
        return BUTTONS[str(step[1])]
    return None


def undetailed_note(kind: int) -> str:
    """The Writer's note in a host with no detailed protection settings: every sheet the run opened."""
    sheets = sum(ledger.run == kind for ledger in LEDGERS) + (kind != RUN_VIEW)
    return f'The detailed protection settings of {sheets} sheets could not be read, so they were protected again without them.'


@dataclass
class Evidence:
    """What a host driver observed for one case."""

    outcomes: list[str]
    cells: Mapping[str, Cells]
    protection: Mapping[str, Mapping[str, Mapping[str, str]]]
    host: str = EXCEL


@dataclass
class Check:
    """Collects the failures of one case and counts the cells it compared."""

    evidence: Evidence
    kinds: tuple[int, ...] = ()
    compared: int = 0
    differing: int = 0
    failures: list[str] = field(default_factory=list)
    read: set[int] = field(default_factory=set)
    earlier: set[str] = field(default_factory=set)
    later: set[str] = field(default_factory=set)

    def outcome(self, index: int, status: str, *phrases: str, absent: str = '') -> None:
        """Require how one run ended. ``done`` is exact; any other status needs each phrase in its message."""
        self.read.add(index)
        if index >= len(self.evidence.outcomes):
            self.failures.append(f'run {index + 1} has no outcome, expected {status}')
            return
        found = self.evidence.outcomes[index]
        if status == 'done':
            note = undetailed_note(self.kinds[index]) if self.evidence.host == LIBREOFFICE else ''
            if found != f'done|{note}':
                self.failures.append(f'run {index + 1} ended {found!r}, expected exactly {f"done|{note}"!r}')
        elif (not found.startswith(f'{status}|') or any(phrase not in found for phrase in phrases)
              or (absent and absent in found)):
            self.failures.append(f'run {index + 1} ended {found!r}, expected {status} with {phrases!r}'
                                 + (f' and without {absent!r}' if absent else ''))

    def same(self, before: str, after: str, *, except_for: frozenset[tuple[str, str]] = frozenset()) -> None:
        """Require every cell of every sheet, and each sheet's protection, to be equal in two copies.

        ``except_for`` lists the cells the steps between the two copies were meant to change.
        """
        self.earlier.add(before)
        self.later.add(after)
        first, second = self.evidence.cells[before], self.evidence.cells[after]
        moved = [key for key in differing(first, second) if key not in except_for]
        self.compared += len((first.keys() | second.keys()) - except_for)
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

    def input(self, label: str, cell: str, value: Input) -> None:
        """Require a typed input to hold exactly this value, as this kind of cell, and its context segment to say so."""
        cells = self.evidence.cells[label]
        found = cells.get((ENTRY_SHEET, cell), (None, None))[0]
        shown = cells.get((ENTRY_SHEET, f'C{cell[1:]}'), (None, None))[0]
        self.compared += 2
        if cell_kind(found) != cell_kind(value) or found != value:
            self.differing += 1
            self.failures.append(f'{label}: the input {cell} holds the {cell_kind(found)} {found!r}, expected the '
                                 f'{cell_kind(value)} {value!r}')
        if shown != segment(value):
            self.differing += 1
            self.failures.append(f'{label}: the context segment of {cell} is {shown!r}, expected {segment(value)!r}')

    def state(self, label: str, base: str, market: str, banner: str | None = None) -> None:
        """Require the two statuses, the banner that follows the base status, a context for each, and the total."""
        found = state_of(self.evidence.cells[label])
        cells = self.evidence.cells[label]
        ledger = [cells.get(key, (None, None))[0] for key in PROJECTION]
        total = sum(value for value in ledger if isinstance(value, (int, float)) and not isinstance(value, bool))
        if (cells.get(TOTAL, (None, None))[0] or 0) != total:
            self.failures.append(f'{label} shows the report total {cells.get(TOTAL, (None, None))[0]!r}, expected {total!r}')
        want_banner = {'none': BANNER_NONE, 'stale': BANNER_STALE, 'current': None}[base] if banner is None else banner
        if (found['Engine_BaseStatus'], found['Engine_MarketStatus']) != (base, market):
            self.failures.append(f'{label} shows the statuses {found["Engine_BaseStatus"]!r} and '
                                 f'{found["Engine_MarketStatus"]!r}, expected {base!r} and {market!r}')
        if (found['Engine_Banner'] or None) != want_banner:
            self.failures.append(f'{label} shows the banner {found["Engine_Banner"]!r}, expected {want_banner!r}')
        for status, stored in ((base, 'Engine_BaseContext'), (market, 'Engine_MarketContext')):
            if (status == 'none') != (found[stored] in (None, '')):
                self.failures.append(f'{label}: status {status} with stored context {found[stored]!r}')
        if base == 'current' and found['Engine_BaseContext'] != found['Engine_LiveContext']:
            self.failures.append(f'{label}: current without a stored context equal to the live context')
        if market == 'current' and found['Engine_MarketContext'] != found['Engine_BaseContext']:
            self.failures.append(f'{label}: a current batch without the stored context of the base result')


def cell_kind(value: object) -> str:
    """The kind of cell a saved value came from, as the sheet reader tells them apart."""
    if value is None:
        return 'blank'
    if isinstance(value, bool):
        return 'logical value'
    return 'text' if isinstance(value, str) else 'number'


def _state_cells(*names: str) -> frozenset[tuple[str, str]]:
    """The state cells with these range names."""
    return frozenset((STATE_SHEET, STATE_CELLS[name]) for name in names)


# The expected changes, named. A check lists the ones the steps between two copies make.
# The report total follows the first base ledger; a view has no state cell.
TOTAL = (STATE_SHEET, 'B8')
PROJECTION = frozenset(key for key in stub_expected(RUN_BASE) if key[0] == LEDGERS[0].sheet)
BASE_STATE = _state_cells('Engine_BaseContext', 'Engine_BaseStatus', 'Engine_MarketStatus', 'Engine_Banner') | {TOTAL}
MARKET_STATE = _state_cells('Engine_MarketContext', 'Engine_MarketStatus')
BASE_WRITE = frozenset(stub_expected(RUN_BASE)) | BASE_STATE
MARKET_WRITE = frozenset(stub_expected(RUN_MARKET)) | MARKET_STATE
VIEW_INPUT = frozenset({(ENTRY_SHEET, VIEW_CELL)})


def typed(cell: str) -> frozenset[tuple[str, str]]:
    """What an edit of one driving input changes: the cell, its segment, the live context, and what they show."""
    return frozenset({(ENTRY_SHEET, cell), (ENTRY_SHEET, f'C{cell[1:]}'), (STATE_SHEET, STATE_CELLS['Engine_LiveContext'])}
                     ) | _state_cells('Engine_BaseStatus', 'Engine_MarketStatus', 'Engine_Banner')


@dataclass(frozen=True)
class Case:
    """One end-state test: steps on a fresh fixture, and the check of what they leave."""

    id: str
    invariant: str
    steps: tuple[Step, ...]
    check: Callable[[Check], None]
    variant: str = STANDARD


def _base_success(check: Check) -> None:
    check.outcome(0, 'done')
    check.state('before', 'none', 'none')
    check.holds('after', stub_expected(RUN_BASE))
    check.same('before', 'after', except_for=BASE_WRITE)
    check.state('after', 'current', 'none')


def _stale_then_current(check: Check) -> None:
    check.outcome(0, 'done')
    check.outcome(1, 'done')
    check.state('start', 'none', 'none')
    check.same('start', 'edited', except_for=BASE_WRITE | typed(SPENDING_CELL))
    check.input('edited', SPENDING_CELL, NEW_SPENDING)
    check.state('edited', 'stale', 'none')
    check.holds('edited', stub_expected(RUN_BASE))
    check.same('edited', 'again', except_for=BASE_WRITE)
    check.state('again', 'current', 'none')
    check.holds('again', stub_expected(RUN_BASE, seed=NEW_SEED))


def _flag_replaced_by_text(check: Check) -> None:
    check.outcome(0, 'done')
    check.outcome(1, 'done')
    check.same('start', 'prior', except_for=BASE_WRITE)
    check.input('prior', FLAG_CELL, True)
    check.holds('prior', stub_expected(RUN_BASE))
    check.state('prior', 'current', 'none')
    # The cell reads TRUE before and after. Only its kind changed, and the reader loads the kind.
    check.same('prior', 'edited', except_for=typed(FLAG_CELL))
    check.input('edited', FLAG_CELL, FLAG_TEXT)
    check.state('edited', 'stale', 'none')
    check.same('edited', 'again', except_for=BASE_WRITE)
    check.holds('again', stub_expected(RUN_BASE, seed=TEXT_SEED))
    check.state('again', 'current', 'none')


def _market_success(check: Check) -> None:
    check.outcome(0, 'done')
    check.outcome(1, 'done')
    check.state('start', 'none', 'none')
    check.holds('base', stub_expected(RUN_BASE))
    check.same('start', 'base', except_for=BASE_WRITE)
    check.holds('after', stub_expected(RUN_MARKET))
    check.same('base', 'after', except_for=MARKET_WRITE)
    check.state('base', 'current', 'none')
    check.state('after', 'current', 'current')


def _market_needs_base(check: Check) -> None:
    check.outcome(0, 'failed', 'Calculate the plan before the market results.')
    check.same('before', 'after')
    check.state('after', 'none', 'none')


def _base_rerun_stales_market(check: Check) -> None:
    for index in range(3):
        check.outcome(index, 'done')
    check.same('start', 'edited', except_for=BASE_WRITE | MARKET_WRITE | typed(SPENDING_CELL))
    check.input('edited', SPENDING_CELL, NEW_SPENDING)
    check.holds('edited', stub_expected(RUN_BASE))
    check.holds('edited', stub_expected(RUN_MARKET))
    check.state('edited', 'stale', 'stale')
    check.same('edited', 'after', except_for=BASE_WRITE)
    check.state('after', 'current', 'stale')
    check.holds('after', stub_expected(RUN_MARKET))
    check.holds('after', stub_expected(RUN_BASE, seed=NEW_SEED))


def _base_stops_before_write(check: Check) -> None:
    check.outcome(0, 'done')
    check.same('start', 'prior', except_for=BASE_WRITE | typed(SPENDING_CELL))
    check.input('prior', SPENDING_CELL, NEW_SPENDING)
    check.holds('prior', stub_expected(RUN_BASE))
    check.state('prior', 'stale', 'none')
    for index, (label, status, phrase) in enumerate((
            ('read', 'failed', 'the run stopped after reading the inputs'),
            ('compute', 'failed', 'the base plan stopped'),
            ('cancel', 'cancelled', 'The prior results are unchanged.')), 1):
        check.outcome(index, status, phrase)
        check.same('prior', label)
    check.holds('cancel', stub_expected(RUN_BASE))


def _market_stops_before_write(check: Check) -> None:
    check.outcome(0, 'done')
    check.outcome(1, 'done')
    # The market seed is a driving input: after the edit the base is stale, so the market run is refused.
    check.outcome(2, 'failed', 'Calculate the plan before the market results.')
    check.same('start', 'refused', except_for=BASE_WRITE | MARKET_WRITE | typed(SEED_CELL))
    check.input('refused', SEED_CELL, NEW_MARKET_SEED)
    check.holds('refused', stub_expected(RUN_BASE))
    check.holds('refused', stub_expected(RUN_MARKET))
    check.state('refused', 'stale', 'stale')
    check.outcome(3, 'done')
    check.same('refused', 'prior', except_for=BASE_WRITE)
    check.holds('prior', stub_expected(RUN_BASE))
    check.state('prior', 'current', 'stale')
    for index, (label, status, phrase) in enumerate((
            ('read', 'failed', 'the run stopped after reading the inputs'),
            ('compute', 'failed', 'market path 3 stopped'),
            ('cancel', 'cancelled', 'The prior results are unchanged.'),
            ('review', 'incomplete', '1 market paths need review')), 4):
        check.outcome(index, status, phrase)
        check.same('prior', label)
    check.holds('review', stub_expected(RUN_MARKET))


def _review_from_none(check: Check) -> None:
    check.outcome(0, 'done')
    check.same('start', 'base', except_for=BASE_WRITE)
    check.holds('base', stub_expected(RUN_BASE))
    check.outcome(1, 'incomplete', '1 market paths need review')
    check.same('base', 'after')
    check.state('after', 'current', 'none')


def _input_changes_during_run(check: Check) -> None:
    check.outcome(0, 'done')
    check.outcome(1, 'done')
    check.same('start', 'prior', except_for=BASE_WRITE | MARKET_WRITE | typed(SPENDING_CELL))
    check.holds('prior', stub_expected(RUN_BASE))
    check.holds('prior', stub_expected(RUN_MARKET))
    # The run stopped at its own freshness check, before the Writer began: nothing was written or restored.
    check.outcome(2, 'failed', 'The inputs changed during the run. Calculate again.', absent='could not be written')
    check.state('prior', 'stale', 'stale')
    check.same('prior', 'after', except_for=VOLATILE_CELLS)
    if not set(differing(check.evidence.cells['prior'], check.evidence.cells['after'])) & VOLATILE_CELLS:
        check.failures.append('the volatile input did not change between the two copies, so the case shows nothing')
    check.holds('after', stub_expected(RUN_BASE))
    check.holds('after', stub_expected(RUN_MARKET))
    check.state('after', 'stale', 'stale')


def _status_check_refuses(check: Check) -> None:
    check.outcome(0, 'failed', "The written results did not pass the workbook's own check.",
                  'the prior results were restored')
    check.same('before', 'after')
    check.state('after', 'none', 'none')


def _formula_refused(check: Check) -> None:
    check.outcome(0, 'failed', 'The result area Engine_Out_Conversion_Detail overlaps a formula.',
                  absent='could not be written')
    check.same('before', 'after')
    check.state('after', 'none', 'none')


def _write_fails(check: Check) -> None:
    check.outcome(0, 'done')
    check.outcome(1, 'done')
    check.same('start', 'prior', except_for=BASE_WRITE | MARKET_WRITE | typed(SPENDING_CELL))
    check.input('prior', SPENDING_CELL, NEW_SPENDING)
    check.holds('prior', stub_expected(RUN_BASE))
    check.holds('prior', stub_expected(RUN_MARKET))
    check.state('prior', 'stale', 'stale')
    for index, count in enumerate((0, 1, BASE_SHEETS // 2, BASE_SHEETS - 1, BASE_SHEETS), 2):
        check.outcome(index, 'failed', f'the write stopped after {count} sheets', 'the prior results were restored')
        check.same('prior', f'base-{count}')
    check.outcome(7, 'done')
    check.same('prior', 'rebased', except_for=BASE_WRITE)
    check.holds('rebased', stub_expected(RUN_BASE, seed=NEW_SEED))
    check.state('rebased', 'current', 'stale')
    for index, count in enumerate(range(MARKET_SHEETS + 1), 8):
        check.outcome(index, 'failed', f'the write stopped after {count} sheets', 'the prior results were restored')
        check.same('rebased', f'market-{count}')
    check.state(f'market-{MARKET_SHEETS}', 'current', 'stale')
    check.holds(f'market-{MARKET_SHEETS}', stub_expected(RUN_MARKET))


def _restore_brings_back_blanks(check: Check) -> None:
    # From no result at all: every ledger cell and the stored context were blank and must be blank again.
    check.outcome(0, 'failed', f'the write stopped after {BASE_SHEETS} sheets', 'the prior results were restored')
    check.state('none', 'none', 'none')
    check.same('none', 'restored-none')
    check.state('restored-none', 'none', 'none')
    for index in (1, 2, 3):
        check.outcome(index, 'done')
    check.same('restored-none', 'prior', except_for=BASE_WRITE | MARKET_WRITE | typed(PATHS_CELL))
    check.input('prior', PATHS_CELL, float(MORE_PATHS))
    check.holds('prior', stub_expected(RUN_BASE))
    # A batch of five paths leaves three blank rows; a failed batch of eight must leave them blank again.
    check.outcome(4, 'failed', f'the write stopped after {MARKET_SHEETS} sheets', 'the prior results were restored')
    check.state('prior', 'current', 'stale')
    check.holds('prior', stub_expected(RUN_MARKET))
    check.same('prior', 'restored')


def _restore_fails(check: Check) -> None:
    check.outcome(0, 'done')
    check.outcome(1, 'done')
    check.same('start', 'prior', except_for=BASE_WRITE | MARKET_WRITE | typed(SPENDING_CELL))
    check.input('prior', SPENDING_CELL, NEW_SPENDING)
    check.holds('prior', stub_expected(RUN_BASE))
    check.holds('prior', stub_expected(RUN_MARKET))
    check.outcome(2, 'failed', 'could not be restored', 'The results are marked as not current.')
    check.state('prior', 'stale', 'stale')
    # The one sheet written before the stop holds new values; every other cell is as it was.
    first = {key: value for key, value in stub_expected(RUN_BASE, seed=NEW_SEED).items() if key in PROJECTION}
    check.holds('after', first)
    check.same('prior', 'after', except_for=PROJECTION | BASE_STATE)
    check.state('after', 'none', 'stale')


def _stopped_write_is_not_current(check: Check) -> None:
    check.outcome(0, 'done')
    check.outcome(1, 'done')
    check.same('start', 'prior', except_for=BASE_WRITE | MARKET_WRITE)
    check.holds('prior', stub_expected(RUN_BASE))
    check.holds('prior', stub_expected(RUN_MARKET))
    check.state('prior', 'current', 'current')
    # The inputs are unchanged, so each sheet written before the stop holds the values it held:
    # only the emptied context tells a half-written result from a current one.
    check.outcome(2, 'failed', 'nothing was put back', 'the write stopped after 1 sheets')
    check.same('prior', 'market', except_for=MARKET_STATE)
    check.state('market', 'current', 'none')
    check.outcome(3, 'failed', 'nothing was put back', 'the write stopped after 0 sheets')
    check.same('market', 'base-first', except_for=BASE_STATE)
    check.state('base-first', 'none', 'none')
    check.outcome(4, 'done')
    check.same('market', 'again')
    check.outcome(5, 'failed', 'nothing was put back', f'the write stopped after {BASE_SHEETS} sheets')
    check.same('again', 'base-last', except_for=BASE_STATE)
    check.state('base-last', 'none', 'none')


def _second_request(check: Check) -> None:
    check.outcome(0, 'done')
    check.outcome(1, 'done')
    check.holds('base', stub_expected(RUN_BASE))
    check.same('before', 'base', except_for=BASE_WRITE)
    check.state('base', 'current', 'none')
    check.holds('market', stub_expected(RUN_MARKET))
    check.same('base', 'market', except_for=MARKET_WRITE)
    check.state('market', 'current', 'current')


def _view(check: Check) -> None:
    check.outcome(0, 'failed', 'Calculate the market results before viewing a path.')
    check.same('before', 'refused')
    check.outcome(1, 'done')
    check.outcome(2, 'done')
    check.same('refused', 'batch', except_for=BASE_WRITE | MARKET_WRITE)
    check.holds('batch', stub_expected(RUN_BASE))
    check.holds('batch', stub_expected(RUN_MARKET))
    check.state('batch', 'current', 'current')
    check.outcome(3, 'done')
    expected = stub_expected(RUN_VIEW)
    check.holds('viewed', expected)
    check.same('batch', 'viewed', except_for=frozenset(expected))
    check.outcome(4, 'done')
    other = stub_expected(RUN_VIEW, view=4)
    check.holds('other', other)
    check.same('batch', 'other', except_for=frozenset(other) | VIEW_INPUT)
    check.state('other', 'current', 'current')
    check.outcome(5, 'failed', 'the prior results were restored')
    check.same('other', 'failed')
    # A path view has no stored context, so a view that is neither written nor restored cannot be
    # "marked as not current": the message says to view the path again, and the batch stays current.
    check.outcome(6, 'failed', 'The path ledger may hold part of each. View the path again.',
                  absent='marked as not current')
    third = stub_expected(RUN_VIEW, view=3)
    check.holds('unrestored', third)
    check.same('failed', 'unrestored', except_for=frozenset(third) | VIEW_INPUT)
    check.state('unrestored', 'current', 'current')


CASES: tuple[Case, ...] = (
    Case('base-success', '3', (save('before'), call('CalculatePlan'), save('after')), _base_success),
    Case('edit-turns-stale', '3',
         (save('start'), run(), edit(SPENDING_CELL, NEW_SPENDING), save('edited'), run(), save('again')),
         _stale_then_current),
    Case('logical-value-replaced-by-its-text-turns-stale', '3',
         (save('start'), run(), save('prior'), text(FLAG_CELL, FLAG_TEXT), save('edited'), run(), save('again')),
         _flag_replaced_by_text),
    Case('market-success', '3 and 4',
         (save('start'), call('CalculatePlan'), save('base'), call('CalculateMarket'), save('after')), _market_success),
    Case('market-needs-current-base', '4', (save('before'), run(MARKET), save('after')), _market_needs_base),
    Case('base-rerun-leaves-market-stale', '4',
         (save('start'), run(), run(MARKET), edit(SPENDING_CELL, NEW_SPENDING), save('edited'), run(), save('after')),
         _base_rerun_stales_market),
    Case('base-stops-before-write', '1',
         (save('start'), run(), edit(SPENDING_CELL, NEW_SPENDING), save('prior'), run(READ), save('read'),
          run(COMPUTE), save('compute'), run(CANCEL), save('cancel')), _base_stops_before_write),
    Case('market-stops-before-write', '1 and 6',
         (save('start'), run(), run(MARKET), edit(SEED_CELL, NEW_MARKET_SEED), run(MARKET), save('refused'), run(),
          save('prior'), run(MARKET + READ), save('read'), run(MARKET + COMPUTE, 3), save('compute'),
          run(MARKET + CANCEL, 2), save('cancel'), run(MARKET + REVIEW, 4), save('review')),
         _market_stops_before_write),
    Case('review-from-none', '6', (save('start'), run(), save('base'), run(MARKET + REVIEW, 2), save('after')),
         _review_from_none),
    Case('input-changes-during-run', '1 and 3',
         (save('start'), run(), run(MARKET), formula(SPENDING_CELL, VOLATILE), save('prior'), run(), save('after')),
         _input_changes_during_run),
    Case('formula-in-a-result-range-is-refused', '1', (save('before'), run(), save('after')), _formula_refused,
         FORMULA_IN_LEDGER),
    Case('written-result-must-show-current', '2 and 3', (save('before'), run(), save('after')), _status_check_refuses,
         NEVER_CURRENT),
    Case('write-fails-and-restores', '2',
         (save('start'), run(), run(MARKET), edit(SPENDING_CELL, NEW_SPENDING), save('prior'),
          *(step for count in (0, 1, BASE_SHEETS // 2, BASE_SHEETS - 1, BASE_SHEETS)
            for step in (run(WRITE, count), save(f'base-{count}'))),
          run(), save('rebased'),
          *(step for count in range(MARKET_SHEETS + 1)
            for step in (run(MARKET + WRITE, count), save(f'market-{count}')))), _write_fails),
    Case('restore-brings-back-blank-cells', '2',
         (save('none'), run(WRITE, BASE_SHEETS), save('restored-none'), run(), run(MARKET),
          edit(PATHS_CELL, float(MORE_PATHS)), run(), save('prior'), run(MARKET + WRITE, MARKET_SHEETS),
          save('restored')), _restore_brings_back_blanks),
    Case('restore-fails-too', '2',
         (save('start'), run(), run(MARKET), edit(SPENDING_CELL, NEW_SPENDING), save('prior'), run(RESTORE, 1),
          save('after')), _restore_fails),
    Case('stopped-write-is-not-current', '2',
         (save('start'), run(), run(MARKET), save('prior'), run(MARKET + ABANDON, 1), save('market'),
          run(ABANDON, 0), save('base-first'), run(), save('again'), run(ABANDON, BASE_SHEETS), save('base-last')),
         _stopped_write_is_not_current),
    Case('second-request-is-busy', '8',
         (save('before'), run(BUSY), save('base'), run(MARKET + BUSY, 2), save('market')), _second_request),
    Case('view-writes-only-the-path-ledger', '7',
         (save('before'), run(VIEW), save('refused'), run(), run(MARKET), save('batch'), call('ViewPath'),
          save('viewed'), edit(VIEW_CELL, 4.0), run(VIEW), save('other'), run(VIEW + WRITE, 0), save('failed'),
          edit(VIEW_CELL, 3.0), run(VIEW + RESTORE, 1), save('unrestored')), _view),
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
    """Check one case's evidence and return its receipt line.

    Beyond the case's own check: there is one outcome for every run, the check read each
    of them, there is one saved copy for every save, the check compared every copy but the
    first whole with another one (``Check.same``) and the first with a later one, and every
    sheet of every copy is protected.
    """
    kinds = tuple(kind for kind in map(run_kind, case.steps) if kind is not None)
    labels = [str(step[1]) for step in case.steps if step[0] == 'save']
    check = Check(evidence, kinds)
    if len(evidence.outcomes) != len(kinds):
        check.failures.append(f'{len(evidence.outcomes)} outcomes for {len(kinds)} runs')
    missing = [label for label in labels if label not in evidence.cells or label not in evidence.protection]
    if missing or len(evidence.cells) != len(labels):
        check.failures.append(f'{len(evidence.cells)} saved copies for {len(labels)} saves; missing: {missing}')
    else:
        case.check(check)
        unread = sorted(set(range(len(kinds))) - check.read)
        if unread:
            check.failures.append(f'the check read no outcome for runs {[index + 1 for index in unread]}')
        loose = [label for index, label in enumerate(labels)
                 if label not in (check.later if index else check.earlier)]
        if loose:
            check.failures.append(f'the check compared no other copy whole with: {", ".join(loose)}')
    for label, sheets in evidence.protection.items():
        bare = sorted(name for name, settings in sheets.items() if not settings)
        if bare or not sheets:
            check.failures.append(f'{label}: {len(bare)} of {len(sheets)} sheets are not protected: {", ".join(bare)}')
    return CaseResult(case.id, case.invariant, 'failed' if check.failures else 'passed', check.compared,
                      check.differing, tuple(check.failures))
