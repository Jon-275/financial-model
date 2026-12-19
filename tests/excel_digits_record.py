"""Write the record of the Excel for Mac 17-digit measurement from its evidence.

    python tests/excel_digits_record.py EVIDENCE.json    # the output of excel_digits_mac.py --summary

copies the evidence to ``docs/development/excel-digits-evidence.json`` and writes
``docs/development/excel-digits.md`` from it. Every figure of the record is printed from
the evidence by ``render``; ``tests/test_excel_digits_record.py`` holds the two equal (D8).

The record has three states. ``not measured``: the evidence says so and the record holds no
figure. ``measured``: the evidence is the summary of a receipt that verified, and the
record gives every count by channel and class, each edge by itself, and the consequence
each finding has for the engine work (one branch chosen for every measured channel).
``measured, stale here``: as ``measured``, and ``STALE`` says why the kept receipt
(``RECEIPT``) no longer verifies at this commit; the record says so until Excel runs again.
``tests/test_excel_digits_record.py`` runs ``--verify`` on the kept receipt and requires the
state to match what it finds.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))

import excel_digits as digits

FOLDER = ROOT / 'docs' / 'development'
EVIDENCE = FOLDER / 'excel-digits-evidence.json'
RECORD = FOLDER / 'excel-digits.md'
NOT_MEASURED = {'state': 'not measured',
                'reason': 'The driver is built and tested up to Excel itself. It has not been run in Excel for Mac.'}
COUNTED = ('M1', 'M7', 'M2', 'M3', 'M10', 'M11', 'M4-written', 'M4-scratch', 'M5-written', 'M5-scratch')
CELLS = ('M2', 'M3', 'M4-written', 'M4-scratch', 'M5-written', 'M5-scratch')
# The findings a consequence line may choose from, by the row it answers.
CELL_BRANCHES = ('R-cells-exact', 'R-cells-exact-above-subnormal', 'R-cells-move')
BRANCHES = {'M2': CELL_BRANCHES, 'M3': CELL_BRANCHES,
            'M4': ('R-save-exact', 'R-save-exact-above-subnormal', 'R-save-moves'), 'M5': CELL_BRANCHES,
            'M4b': ('R-second-save-same', 'R-second-save-differs', 'R-second-save-not-rewritten'),
            'M10': ('R-parse-exact', 'R-parse'), 'M11': ('R-parse-exact', 'R-parse'),
            'A10': ('R-a10-exact-if-excel-saves-first', 'R-a10-exact-above-subnormal-if-excel-saves-first',
                    'R-a10-not-exact')}
NAMED_AT_MOST = 50
# The run's receipt, kept in the repository's ignored private/ folder (in the main checkout), and its SHA-256.
RECEIPT = 'private/v18-evidence/excel-digits-mac-20261217-222445/receipt.json'
RECEIPT_SHA256 = '8b52868ad670e26a213767eacad9724a1f19236d732f4ff7bd37f2666efa9bff'
# None while the kept receipt verifies at this commit; otherwise the change after which it does not, and the
# problem `--verify` prints for it.
STALE: Mapping[str, str] | None = {
    'since': 'the correction of the comment above `ParityCodec_ReadLines` (the K-3 follow-up, the commit after '
             '`6ad0b0d1`); it verified at `db54ab19`, `0ced6e2b`, `f58d306c`, `f6beb9eb` and `6ad0b0d1`',
    'problem': 'The workbook does not hold the module ParityCodec as this commit writes it.'}
# What the first run did to the designed M6 gate, and why the gate is narrower now (lead ruling, 2026-12-17 23:30).
GATE_HISTORY = (
    'The run failed the designed M6 gate (all five files) at its own commit, `51981fa4`: `ReadLines` did not return '
    'the eight lines of `ends-cr.txt` and `ends-mixed.txt` (2 of 5 files), and the run ended with exit 1. The gate '
    'was narrowed afterwards, at `db54ab19`, to the three files whose lines end with LF or CRLF and to `Print #`. '
    'The lead ruling of 2026-12-17 23:30 accepted the narrowing as a named limit, because no product module reads a '
    'text file and Python never writes a line ended by CR alone. The receipt verifies only under the narrowed gate.')
# The design (r3/design-digits.md) has two outcomes for a cell channel; the lead ruling of 2026-12-17 23:30 amends it.
AMENDMENT = (
    'Design amendment. The design gives a cell channel two outcomes: R-cells-exact, or R-cells-move when any class or '
    'named edge moved. This record adds a third, R-cells-exact-above-subnormal (with R-save-exact-above-subnormal and '
    'R-a10-exact-above-subnormal-if-excel-saves-first), for a run whose only moved values are negative zero and the '
    'subnormal numbers, each to 0, with no cent or dollar flip. Under the design\'s letter this run is R-cells-move. '
    'The lead ruling of 2026-12-17 23:30 takes the figures as they are: it drops R-cells-move and R-save15 for this '
    'run (shipped money cells are not rounded) and replaces R-sub with two rules that code enforces.')
CELL_RULES = (
    '- **R-sub, now the subnormal rule.** No shipped or compared value may be subnormal (0 < |x| < '
    f'{sys.float_info.min!r}): `tools/cell_numbers.py` refuses one, naming its cell, in the Python writers '
    '(`xlsx_values.write_values`, the risk snapshot, `cache_model.py`, and the authoring writers: '
    '`workbook_plan.write_plan` for the `model_plan.py` template constants, `author_model.py` and '
    '`package_model.py`, and the separate-returns diagnostic `mfs_workbook.py`, whose amounts are `Decimal` and '
    'are compared exactly); `annual.reconcile` refuses one on each side it compares (the workbook\'s saved rows, the '
    'run under the workbook\'s own requests and the results shown), naming the side and the cell; and '
    '`engine_parity.compare_values` fails a comparison of the two engines that holds one on either side '
    '(`tests/test_cell_numbers.py`). The one exception, '
    'by the lead ruling of 2026-12-18 (option (a)), is K-3\'s constructed edge household `constructed-signed-zero`, '
    'which feeds the smallest double into the facts on purpose to probe signed zero and tiny values: its subnormal '
    'facts are counted and named in every report, never refused silently, and they are 84 of the 656,842 compared '
    'facts (`Year!exempt` 72, `Year!cash_income` 8, `Year!one_off` 2, `Opening!basis` 2), held in '
    '`engine_parity.SUBNORMAL_HOUSEHOLDS` and `SUBNORMAL_FACTS` and recounted from the fixture by '
    '`test_engine_facts_export`. A subnormal fact in any other household fails the comparison. One writer does '
    'not yet assert that no shipped value is subnormal, and it is an open item: the VBA engine\'s writer '
    '(`EngineWriter_Commit`, units K-5 and K-6).\n'
    '- **Negative zero.** The same Python writers write -0 as 0 and count and name each such cell in their output; '
    'the exact transport keeps -0. Not yet enforced in the VBA engine\'s writer (`EngineWriter_Commit`): there Excel '
    'itself writes -0 as 0 and a subnormal number as 0 (M2), uncounted. That is a rule still to be built with the '
    'VBA engine\'s writer, not a fact.')

HEAD = """# Excel for Mac and 17-digit numbers

This record answers four things the [engine decision record](../decisions/engine-architecture.md)
leaves unmeasured, and confirms what the exact transport of the parity harness relies on:

1. How Excel for Mac writes a double into the saved workbook: 15 digits, 17 digits or the shortest exact text.
2. How Excel reads 16- and 17-digit cell text when it opens a file.
3. What `Range.Value2` returns for a double written by `Range.Value2`, and for negative zero, the
   subnormal numbers, 1 + 2^-52 and the largest double.
4. What `Val` and `CDbl` do to decimal text (port rule 16 forbids both in the kernel).

## The route

`tests/excel_digits_mac.py` runs one fixed set of 136,001 fictional test doubles through twelve channels.
`tests/ExcelDigits.bas` is the VBA it runs in a throwaway test workbook, beside the exact codec `ParityCodec`.
The module is never packaged into the product. Every number leaves Excel as four integers, so no channel
depends on how Excel prints a number.

| Class | Values | What it holds |
| --- | ---: | --- |
| `edge` | 29 | Zero, negative zero, the smallest and largest subnormal, the smallest normal, the largest double, 1 + 2^-52 and the other format edges of parity rule 8 |
| `sample` | 1,972 | The rest of the 2,001 doubles parity rule 8 measured in LibreOffice |
| `dollars` | 25,000 | Whole dollars up to the $8e12 yearly total of one-time expenses |
| `cents` | 25,000 | Amounts in cents up to $1e10 |
| `engine17` | 25,000 | Random doubles below $1e12 that need 16 or 17 digits |
| `grown` | 25,000 | From $1e12 to 2^53: half random doubles that need 16 or 17 digits, half amounts in cents. The input cap bounds inputs only, and above 2^53 no whole-dollar figure is exact in any engine |
| `unit` | 25,000 | Random doubles from -2 to 2, half of them needing 17 digits: rates, shares and factors |
| `tie` | 9,000 | 1,000 amounts ending in half a cent, each with its four neighbours on either side |

| Channel | What runs | Gated |
| --- | --- | --- |
| M1 | Every value read and written by the exact codec | Yes |
| M7 | The top 32 bits of every value, by `Put` and `Get` | Yes |
| M6 | Five files with LF, CR, CRLF, mixed and no final line end, read by `ParityCodec_ReadLines`; one line written by `Print #` | Yes for the three files whose lines end with LF or CRLF, and for `Print #`. The two files that end a line with CR alone are measured and named |
| M2 | Every value written to a cell by `Range.Value2` and read back by `Range.Value2` | No |
| M3 | Every value as Excel read its shortest exact text when it opened the workbook | No |
| M10, M11 | `Val` and `CDbl` of the shortest exact decimal text | No |
| M4-written, M4-scratch | The text Excel's save left for the cells of M3 and of M2, read from the saved XML | No |
| M5-written, M5-scratch | The same cells after Excel reopened its own save | No |
| M4b | Whether a second save changes the text | No |

A value is exact when it comes back with the same 64 bits. Nothing is rounded and no tolerance exists:
negative zero and zero differ. A moved value is also counted as a cent flip or a dollar flip when its exact
binary value rounds half-even to another cent or another dollar.
"""

RERUN = """## How to run it again

Have at most one Excel process, no workbook open, Automatic calculation and "Set precision as displayed"
off. The driver never quits Excel and closes only the workbook it opened. It takes about one to three minutes.

```sh
PYTHONPATH=tools:tests python3 tests/excel_digits_mac.py OUT_DIR
PYTHONPATH=tools:tests python3 tests/excel_digits_mac.py --verify OUT_DIR/receipt.json
PYTHONPATH=tools:tests python3 tests/excel_digits_mac.py --summary OUT_DIR/receipt.json > evidence.json
PYTHONPATH=tools:tests python3 tests/excel_digits_record.py evidence.json
```

`OUT_DIR` must be new and outside the repository. If the driver reports `timed-out`, quit Excel, run
`--clear-stale OUT_DIR` and start again with a new folder. The same route runs in headless LibreOffice
with `--calc --classes edge,sample`; `EXCEL_DIGITS_CALC=1` adds that run to `test_excel_digits_mac`.

## What this does not show

- Windows, 32-bit Excel and any Excel build but the one named above. That includes what `Line Input` and
  `Print #` do with line ends on Windows.
- Whether an engine can compute a subnormal number. The sample holds them as format edges; no test here
  bounds the products of rates and factors an engine forms.
- Text cells and empty cells: only numeric cells are measured.
- `Print #` and `CStr` of a double: port rule 16 forbids both in the kernel, so neither is measured.
- A typed entry. The largest admitted money input, $999,999,999,999.99, has 15 significant digits, so every
  admitted money input can be typed exactly.
- The largest amount the engine can write. The `grown` class stops at 2^53.
- Whether Excel's list of recent files gains the session files: the driver asks Excel not to list them.
"""


def total(channel: Mapping[str, Any], kind: str) -> int:
    """One count of a channel over its classes."""
    return sum(count[kind] for count in channel['classes'].values())


def all_exact(evidence: Mapping[str, Any], names: Sequence[str]) -> bool:
    """True when every value of every named channel came back exact."""
    return all(total(evidence['channels'][name], 'exact') == evidence['channels'][name]['n'] for name in names)


def moved_classes(evidence: Mapping[str, Any], names: Sequence[str]) -> str:
    """Each class with a moved or refused value in the named channels, with its counts and flips."""
    parts = []
    for name in names:
        for label, count in evidence['channels'][name]['classes'].items():
            if count['moved'] or count['refused']:
                parts.append(f'{name} `{label}`: {count["moved"]:,} of {count["n"]:,} moved ({count["cent_flips"]:,} '
                             f'cent flips, {count["dollar_flips"]:,} dollar flips), {count["refused"]:,} refused')
    return '; '.join(parts)


def tiny_only(evidence: Mapping[str, Any], names: Sequence[str]) -> bool:
    """True when the named channels moved only negative zero and subnormal numbers, to zero, with no flip."""
    found = [evidence['channels'][name] for name in names]
    return all(total(channel, 'refused') == 0 and channel['moved_kinds']['other'] == 0
               and total(channel, 'cent_flips') == 0 and total(channel, 'dollar_flips') == 0 for channel in found)


def tiny_counts(evidence: Mapping[str, Any], names: Sequence[str]) -> str:
    """For each named channel, how many negative zeros and subnormal numbers became zero."""
    return '; '.join(f'{name}: {kinds["negative zero to zero"]:,} negative zero and {kinds["subnormal to zero"]:,} '
                     f'subnormal numbers of {evidence["channels"][name]["n"]:,} values'
                     for name, kinds in ((name, evidence['channels'][name]['moved_kinds']) for name in names))


def decision(evidence: Mapping[str, Any]) -> list[str]:
    """What the figures decide under the two lead rulings: rounding of shipped money cells, and the 15-digit rule."""
    channels = evidence['channels']
    flips = {kind: sum(total(channels[name], kind) for name in CELLS) for kind in ('cent_flips', 'dollar_flips')}
    rows = digits.chosen(evidence['classes'])
    long = [value for _, value in rows if digits.needs_more_than(value, 15)]
    lines = ['### The decision the figures support', '',
             f'- **Rounding of shipped money cells.** The lead ruling rounds them only if a save flips a cent or a '
             f'dollar. Over {", ".join(CELLS)} the run counted {flips["cent_flips"]:,} cent flips and '
             f'{flips["dollar_flips"]:,} dollar flips, so shipped money cells '
             + ('are rounded to cents (requests to whole dollars).' if any(flips.values())
                else 'keep full precision and are not rounded.')]
    still = [label for label in evidence['classes']
             if not any(channels[name]['classes'][label][kind] for name in CELLS for kind in ('moved', 'refused'))]
    lines.append(f'- **Where the moved values are.** No value of {len(still)} of the {len(evidence["classes"])} classes '
                 f'moved or was refused on any of these channels: {", ".join(f"`{label}`" for label in still)} '
                 f'({sum(digits.COUNTS[label] for label in still):,} values).')
    if all(channels[name]['moved_is_every_tiny'] or not total(channels[name], 'moved') for name in CELLS) \
            and tiny_only(evidence, CELLS):
        tiny = sum(digits.is_tiny(value) for value in long)
        lines.append(
            f'- **Inputs of more than 15 digits (K-6).** {len(long):,} of the {len(rows):,} sampled values need 16 or '
            f'17 digits. Excel kept {len(long) - tiny:,} of them bit for bit on each of {", ".join(CELLS)}; the other '
            f'{tiny:,} are subnormal numbers. Excel for Mac itself therefore gives no reason to refuse such an '
            'input. The K-6 rule (an input that needs more than 15 digits is refused, naming the cell) stays for '
            'two reasons this run does not remove: a typed entry holds 15 digits, and a LibreOffice save cuts a cell '
            'to 15 digits (parity rule 8).')
    else:
        lines.append(f'- **Inputs of more than 15 digits (K-6).** {len(long):,} of the {len(rows):,} sampled values '
                     'need 16 or 17 digits and not every one of them stayed exact, so the K-6 rule (such an input '
                     'is refused, naming the cell) is needed in Excel too.')
    return [*lines, '']


def consequences(evidence: Mapping[str, Any]) -> list[str]:
    """One line for each measured row, choosing its finding from ``BRANCHES``."""
    channels = evidence['channels']
    lines = []
    for row, names, what in (('M2', ('M2',), 'in memory'), ('M3', ('M3',), 'opened from exact text'),
                             ('M5', ('M5-written', 'M5-scratch'), 'after a save and a reopening')):
        if all_exact(evidence, names):
            lines.append(f'- **{row}** (R-cells-exact): every sampled numeric cell kept its bits {what}. On this '
                         'measure a reader may take such a cell bit for bit.')
        elif tiny_only(evidence, names):
            lines.append(f'- **{row}** (R-cells-exact-above-subnormal): every sampled numeric cell kept its bits '
                         f'{what}, except negative zero and the subnormal numbers (magnitude below '
                         f'{sys.float_info.min!r}), which Excel holds as 0. {tiny_counts(evidence, names)}. Each '
                         'subnormal number is a value other than zero that became zero (a zero crossing), and the '
                         'negative zero lost its sign; none is a cent flip or a dollar flip. A reader may take a cell '
                         'of any other sampled value bit for bit.')
        else:
            lines.append(f'- **{row}** (R-cells-move): cells moved {what}. A comparison across this step uses the '
                         'saved cell text (parity rule 8b), never the double in memory. '
                         f'{moved_classes(evidence, names)}.')
    saved = ('M4-written', 'M4-scratch')
    flips = sum(total(channels[name], kind) for name in saved for kind in ('cent_flips', 'dollar_flips'))
    if all_exact(evidence, saved):
        lines.append("- **M4** (R-save-exact): Excel's save kept every sampled value. Shipped money cells keep full "
                     'precision.')
    elif tiny_only(evidence, saved):
        lines.append("- **M4** (R-save-exact-above-subnormal): Excel's save kept every sampled value except negative "
                     f'zero and the subnormal numbers, which it saved as 0. {tiny_counts(evidence, saved)}. No cent '
                     'and no dollar flipped, so shipped money cells keep full precision.')
    else:
        lines.append(f"- **M4** (R-save-moves): Excel's save moved values, with {flips:,} cent or dollar flips. Parity "
                     'rule 8b applies to Excel too: both engines read a built workbook from its saved text. Shipped '
                     'money cells are rounded to cents (requests to whole dollars) only if a save flips a cent or a '
                     f'dollar: here it {"does" if flips else "does not"}. {moved_classes(evidence, saved)}.')
    second = channels['M4b']
    if not second['rewritten']:
        lines.append(f'- **M4b** (R-second-save-not-rewritten): {second["reason"]}, so a second save shows nothing.')
    elif second['written_changed'] or second['scratch_changed']:
        lines.append(f'- **M4b** (R-second-save-differs): a second save changed the text of '
                     f'{second["written_changed"]:,} cells Excel opened and {second["scratch_changed"]:,} cells it '
                     'wrote. A built workbook is compared after its last save only.')
    else:
        lines.append('- **M4b** (R-second-save-same): a second save changed no cell text.')
    for row, function in (('M10', 'Val'), ('M11', 'CDbl')):
        if all_exact(evidence, (row,)):
            lines.append(f'- **{row}** (R-parse-exact): `{function}` read every sampled text exactly. Port rule 16 '
                         'stays: no transport parses decimal text.')
        else:
            lines.append(f'- **{row}** (R-parse): `{function}` did not return {total(channels[row], "moved"):,} values '
                         f'exactly and raised an error for {total(channels[row], "refused"):,}. Port rule 16 is '
                         'confirmed with Excel figures: no transport parses decimal text.')
    shipped = ('M3', 'M4-written', 'M5-written')
    if all_exact(evidence, shipped):
        lines.append('- **A10** (R-a10-exact-if-excel-saves-first): values written as exact text stayed exact '
                     'through opening, saving and reopening in Excel. Shipped values are exact only if Excel is the '
                     'first program to save the shipped file: a LibreOffice save cuts them to 15 digits first.')
    elif tiny_only(evidence, shipped):
        lines.append('- **A10** (R-a10-exact-above-subnormal-if-excel-saves-first): values written as exact text '
                     'stayed exact through opening, saving and reopening in Excel, except negative zero and the '
                     f'subnormal numbers, which became 0. {tiny_counts(evidence, shipped)}. Shipped values are exact '
                     'only if Excel is the first program to save the shipped file (a LibreOffice save cuts them to '
                     '15 digits first), and no shipped value may be a subnormal number or rest on the sign of a zero.')
    else:
        lines.append('- **A10** (R-a10-not-exact): values written as exact text did not all stay exact through '
                     f'opening, saving and reopening in Excel. {moved_classes(evidence, shipped)}.')
    return lines


def edge_lines(evidence: Mapping[str, Any]) -> list[str]:
    """The table of every edge double by cell channel."""
    channels = evidence['channels']
    rows = ['| Edge | ' + ' | '.join(CELLS) + ' |', '| --- |' + ' --- |' * len(CELLS)]
    rows.extend(f'| `{edge.split(" ", 1)[1]}` | ' + ' | '.join(channels[name]['edges'].get(edge, 'not run')
                                                               for name in CELLS) + ' |'
                for edge in channels['M2']['edges'])
    return rows


def listed(evidence: Mapping[str, Any]) -> list[str]:
    """Every moved and refused value by name, or its count and where the list is when there are many."""
    rows = []
    for name in COUNTED:
        channel = evidence['channels'][name]
        for kind in ('moved', 'refused'):
            count = channel[f'{kind}_total']
            if count > NAMED_AT_MOST:
                kinds = channel['moved_kinds']
                rows.append(f'- {name}: {count:,} {kind}, listed in the evidence (the first {len(channel[kind]):,}; '
                            'the receipt lists every one).'
                            + (f' By kind: {kinds["negative zero to zero"]:,} negative zero to zero, '
                               f'{kinds["subnormal to zero"]:,} subnormal numbers to zero, {kinds["other"]:,} other.'
                               + (' They are exactly the negative zero and the subnormal numbers of the sample '
                                  f'({evidence["tiny_values"]:,} values).' if channel['moved_is_every_tiny'] else '')
                               + ('' if channel['moved_like'] == name else
                                  f' The same values, moved to the same bits, as {channel["moved_like"]}.')
                               if kind == 'moved' else ''))
            else:
                rows.extend(f'- {name} {kind}: `{row}`' for row in channel[kind])
    return rows or ['- None: no value moved and none was refused.']


def question_one(evidence: Mapping[str, Any]) -> str:
    """The answer to question 1 from the saved text: how many digits Excel writes, and whether it reads them back."""
    saved = [evidence['channels'][name] for name in ('M4-written', 'M4-scratch')]
    reopened = [evidence['channels'][name]['own_text'] for name in ('M5-written', 'M5-scratch')]
    most = max(int(shown) for channel in saved for shown in channel['digits'])
    shortest = all(channel['shortest'] == channel['n'] for channel in saved)
    back = all(own['read_as_float_of_text'] == own['cells'] for own in reopened)
    return (f'Question 1: Excel wrote at most {most} significant digits, '
            + ('always the shortest exact text' if shortest else 'not always the shortest exact text')
            + (', and read every saved text back as the double it names.' if back else
               ', and did not read every saved text back as the double it names.'))


def receipt_lines() -> str:
    """Where the run's receipt is kept, its SHA-256, and whether it verifies at this commit."""
    line = (f'The receipt is kept at `{RECEIPT}` (in the main checkout; `private/` is not tracked), SHA-256 '
            f'`{RECEIPT_SHA256}`.')
    if STALE is None:
        return line + ' It verifies at this commit.'
    return (line + f' It does not verify after {STALE["since"]}: `--verify` says "{STALE["problem"]}" The figures '
            'are those of the run and are not in doubt, but the workbook Excel ran holds the old text, so the record '
            'is stale here until Excel runs again (see "How to run it again").')


def render(evidence: Mapping[str, Any]) -> str:
    """The whole record for the evidence."""
    if evidence.get('state') != 'measured':
        return (HEAD + '\n## Result\n\nNot measured. ' + str(evidence.get('reason', '')) + ' This record holds no '
                'figure until the run below has been made and its receipt verifies.\n\n' + RERUN)
    channels = evidence['channels']
    rows = ['', '## Result', '',
            f'Measured in {evidence["host"]} {evidence["host_build"]} on macOS {evidence["macos_build"]} '
            f'({evidence["architecture"]}), user locale `{evidence["locale"]}`, at commit `{evidence["commit"]}`. '
            f'The figures hold for this build. The probe of the edge doubles: {evidence["probe"]}. '
            f'Set precision as displayed: {evidence["macros"]["measure_start"]}. Block writes Excel refused and that '
            f'were then written cell by cell: {len(evidence["fallbacks"])}. The receipt was verified at commit '
            f'`{evidence["verified_at"]}`, where of the files the receipt pins only the scoring may differ from the '
            f'run\'s ({", ".join(f"`{path}` {sha[:12]}" for path, sha in evidence["scoring"].items())}): every figure '
            'here is recomputed by it from the files the run saved.', '', receipt_lines(), '',
            '| Channel | Class | Values | Exact | Moved | Refused | Cent flips | Dollar flips | Largest move (ulp) |',
            '| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |']
    for name in COUNTED:
        rows.extend(f'| {name} | `{label}` | {count["n"]} | {count["exact"]} | {count["moved"]} | {count["refused"]} | '
                    f'{count["cent_flips"]} | {count["dollar_flips"]} | {count["max_ulp"]} |'
                    for label, count in channels[name]['classes'].items())
    rows.extend(['', 'Every channel returned one line for each value: '
                 + ', '.join(f'{name} {channels[name]["missing"]} missing, {channels[name]["extra"]} extra, '
                             f'{channels[name]["repeated"]} repeated' for name in COUNTED) + '.', '',
                 '### Each edge', '', *edge_lines(evidence), '', '### Saved text', '',
                 '| Sheet | Digits shown | Cells |', '| --- | ---: | ---: |'])
    for name in ('M4-written', 'M4-scratch'):
        rows.extend(f'| {name} | {shown} | {count} |' for shown, count in channels[name]['digits'].items())
    rows.extend(['', *(f'{name}: {channels[name]["shortest"]:,} of {channels[name]["n"]:,} cells hold the shortest '
                       'exact text of their value.' for name in ('M4-written', 'M4-scratch')),
                 *(f'{name}: of {channels[name]["own_text"]["cells"]:,} numeric cells, '
                   f'{channels[name]["own_text"]["read_as_float_of_text"]:,} came back as the double their saved text '
                   'names.' for name in ('M5-written', 'M5-scratch')),
                 question_one(evidence),
                 f'M11: `CDbl` and `Val` gave different results for {channels["M11"]["differs_from_val"]:,} values.',
                 '', '### Line ends', '', '| File | `ReadLines` returned the eight lines | Raw `Line Input` pieces | '
                 'Pieces expected |', '| --- | --- | ---: | ---: |'])
    lines = channels['M6']
    rows.extend(f'| `ends-{name}.txt` | {"yes" if entry["lines_exact"] else "no"} | {len(entry["pieces"])} | '
                f'{entry["pieces_expected"]} |' for name, entry in lines['files'].items())
    differing = [name for name, entry in lines['files'].items() if not entry['pieces_as_expected']]
    gated = [name for name in lines['files'] if name not in digits.LONE_CR]
    held = sum(lines['files'][name]['lines_exact'] for name in gated)
    pieces = {name: len(entry['pieces']) for name, entry in lines['files'].items()}
    rows.extend(['', f'Gated: `ReadLines` returned the eight lines of {held} of the {len(gated)} files whose lines '
                 f'end with LF or CRLF ({", ".join(f"`ends-{name}.txt`" for name in gated)}). '
                 + (' '.join(digits.line_limits(lines)).replace('ParityCodec_ReadLines', '`ReadLines`')
                    or 'The files that end a line with CR alone were read as their eight lines too.'),
                 '', f'Here `Line Input` {"ended" if pieces["lf"] == len(digits.LINES) else "did not end"} a piece at '
                 f'LF and {"ended" if pieces["cr"] == len(digits.LINES) else "did not end"} one at a CR alone. '
                 'The files the harness reads are written by Python with LF line ends (CRLF from a text-mode write on '
                 'Windows), never with CR alone, and the modules of the product read no text file, so no route reads '
                 'a file that ends a line with CR alone.',
                 '', GATE_HISTORY,
                 '', f'`Print #` ends a line with {lines["print_end"]}, and Python\'s ledger reader '
                 f'{"returned the line unchanged" if lines["print_line_read"] else "did not return the line"}. '
                 + ('The raw pieces are the expected ones (R-lines holds as stated).' if not differing else
                    f'The raw pieces differ for {", ".join(differing)} from the ones the design expected, which '
                    'took `Line Input` to end a piece at CR only (R-lines): the harness relies on `ReadLines` only, '
                    'so no figure changes. The comment in `ParityCodec.bas` and the decision record stated that '
                    'expectation; both were corrected after the run (the K-3 follow-up), and that correction changed '
                    'the module the run\'s workbook holds (see where the receipt is kept, above).'),
                 '', '### Time', '', '| Phase | Seconds | Budget |', '| --- | ---: | ---: |',
                 *(f'| {phase["name"]} | {phase["seconds"]} | {phase["budget"]} |' for phase in evidence['phases']),
                 '', '### Moved and refused values', '', *listed(evidence), '', '## What it means', '',
                 *consequences(evidence), '', AMENDMENT, '', *decision(evidence),
                 '### The two cell rules (lead ruling, 2026-12-17 23:30)', '', CELL_RULES, '',
                 'Subnormal numbers and the largest double: see their rows under "Each edge"; the input cap does not '
                 'bound a rate, a product of rates or a grown amount.', '',
                 'Sources at the run: ' + ', '.join(f'`{path}` {sha[:12]}' for path, sha in
                                                    {**evidence['sources'], **evidence['shown']}.items())
                 + '. `tools/xlsx_values.py` is shown, not compared: it wrote the workbook, whose cells `--verify` '
                 'checks. `tools/vba/harness/ParityCodec.bas` is compared, through the workbook: `--verify` requires '
                 'the module the run\'s workbook holds to be the one this commit writes, comments included.', ''])
    return HEAD + '\n'.join(rows) + '\n' + RERUN


def main(arguments: Sequence[str] | None = None) -> int:
    """Copy the evidence into the repository and write the record from it. Exit 0 when the evidence verifies."""
    names = sys.argv[1:] if arguments is None else list(arguments)
    if len(names) != 1:
        print((__doc__ or '').strip())
        return 2
    evidence = json.loads(Path(names[0]).read_text(encoding='utf-8'))
    problems = digits.verify_summary(evidence)
    for problem in problems:
        print(problem)
    if problems:
        return 1
    EVIDENCE.write_text(json.dumps(evidence, indent=1) + '\n', encoding='utf-8')
    RECORD.write_text(render(evidence), encoding='utf-8')
    print(f'Wrote {EVIDENCE.relative_to(ROOT)} and {RECORD.relative_to(ROOT)}.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
