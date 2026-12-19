"""Count what each stage of the precision change moves, against the stage before it.

Stages of the engine's arithmetic, each measured against the one before:

- S0: the v1.7.0 engine, held by the frozen records ``golden/python_v170`` and
  ``golden/older_layout_v170``.
- S1a: the saved rounding removed. Every fact is computed at full precision.
- S1b: one rule for each operation. A price index is ``compound(base, n)`` and a total is
  added left to right.
- S1c: ``price_path`` deleted. Each market path is priced from facts computed at the path's
  own prices, so its price tape and its ledger read one price factor, made by ``compound``.
- S2: the brokerage income rule (H2). A year taxes the interest and dividends of what a sale
  leaves invested, not of the whole opening value. This is a declared rule change, not a
  precision stage: see "Stage S2" below.
- S3: one state form. The engine pays state income tax from the schedules
  (``state_schedules.price_state``), not from the plain state classes, which survive as the
  test-side oracle ``state_plain``. See "Stage S3" below.
- S4a, S4b, S4c: the funding switch (P-5 and A8), one movement in three sections, each
  measured against the one before so that they add up to S4 against S3. See "Stage S4" below.
- OR1: the Oregon basis (unit OR-1). Every indexed Oregon amount starts from the Department
  of Revenue's estimated 2026 figure. See "Stage OR1" below.
- OR2: the Oregon chart (unit OR-2). The chart's bases are whole dollars, each band's tax
  rounded to the dollar, as the Department prints them. See "Stage OR2" below.

``golden/precision_moves/`` holds one file a stage (``S1a.json.gz``, ``S1b.json.gz``,
``S1c.json.gz``, ``S2.json.gz``, ``S3.json.gz``, ``S4a.json.gz``, ``S4b.json.gz``, ``S4c.json.gz``,
``OR1.json.gz``, ``OR2.json.gz``), a market file for each stage before ``FILED_FROM`` (``S1a.market.json.gz``,
``S1b.market.json.gz``) and the summary ``MOVES.json``. A stage file names every moved number of every base plan: for each
household of ``python_baseline`` and each plan of ``older_layout_baseline``, the place of
the number in the plan's ledger or funding results and how far it moved, as a whole count of
representable doubles (``ordinal``). The previous stage's value moved by that count is the
new value exactly, so the v1.7.0 record with the stage files applied in order is the
engine's every figure by hex. The summary holds, for each stage and population, the counts a
reviewer reads. ``test_risk_precision_moves`` recomputes every count from the files and holds the
engine to them.

Populations: ``households`` and ``older_plans`` (every ledger and funding number of the base
plan), and three market populations: ``release_endings`` (the Example plan's 2,000 market
endings on the release route), ``price_paths`` (each household on the six price paths of
``price_routes``: 312 paths, every audited amount, ending and first shortfall age) and
``stress_codes`` (the Example plan's 33 stress codes on the release run: ending, first
shortfall age and years with a cut). The v1.7.0 records hold digests of the market, not
its numbers, so a market population's earlier stage is the engine with the later changes
put back (``ENGINE``); at S0 that must give the recorded digests. Market numbers pass
through the host's power function and exponential, so they are measured on the recording
machine only, and the summary says which machine that is. Every stage counts and files
every market population: from stage S1c (``FILED_FROM``), whose change is the market route
alone, in the stage file; before it, in the stage's market file, written after its stage file
(``--write-market``).

A price path's returns are an input of the path, not an outcome. From stage S1a they start
from the plan's account returns computed at full precision, so a path's return digest
(``path_sha256``) may move in its last digits. Each moved digest is counted and named in
``path_returns_moved``; it is not a defect.

What a stage of the precision change may move: the last digits of a number. What it may not:
a text value, a status, a first shortfall age, a failing trial or the cent-level outcome
digest. ``Counts.defects`` counts those, and a stage with any is refused. Each move must
also be within the bound ``BOUND * year * largest``, where ``year`` is the plan year counted
from one and ``largest`` is the plan's largest audited amount up to that year: fifteen
digits is at most five parts in 10**15 of a fact, and one fact of each kind enters a year.

Displayed values: a cent flip is a number whose value to two decimals changes, a dollar flip
one whose value to no decimals changes, both rounded half away from zero on the shortest
decimal text of the double, as a spreadsheet displays it. Every flip is named, and so is
every number that moves to or from zero or changes sign.

Stage S2. A rule change may move a status, a first shortfall age, a failing trial and an
outcome digest, and its moves are not held to the bound. Each one that moves is named: a
status or age by plan and place with both values, a failing trial by policy and trial with
both ages, a digest with both values. The stage file holds, beside the shifts, ``values``:
each place whose new value is not a number moved by a count of doubles (a text, an age, or a
number the earlier stage did not hold), with its new value, so the earlier stage's figures
with the file applied are the stage's figures exactly. The three funding fields H2 added
(``h2_undone.H2_FUNDING_FIELDS``) are counted as places added, not as moves. What may not move,
and refuses the stage (``RuleCounts.defects``):

- anything in a year before the plan's or path's first brokerage sale with a nonzero yield,
  read from the earlier stage (a year whose taxable withdrawal is above zero while its
  brokerage interest or dividends are not zero), and anything at all in a plan or path with
  no such year; a number that belongs to no year (an ending, a first shortfall age) counts
  as the last year;
- a first shortfall that comes at an earlier age, or appears where there was none.

The 2,000 endings and the 33 stress codes hold outcomes only, so for them the rule is checked
on the audited years of each path run at both stages (``sale_prefix``). Each base plan's
total nominal tax is named lower, same or higher, counting a move of half a cent or more
(``brokerage_movement``); a plan whose total moved by less, and each year whose tax rose by
less, is float dust, counted and named apart with no cause. Each household whose tax rose
carries its explained cause in ``CAUSES``, held by a test.

Stage S3. The schedules and the plain state classes agree within four units in the last place
of the request's largest operand (``state_gap``), but a half-cent tie, a funding search that
lands one cent apart or a shortfall at the edge can still move. Its file sets each moved value
that is not a number (``values``). Every move is counted and named: each displayed cent and
dollar flip, zero crossing and sign change, each status and first shortfall age with both
values, each failing trial that starts or stops failing, each outcome digest, each funding
request that moved (a base plan's ``requested_draw``, a price path's taxable, traditional or
Roth withdrawal) with its size, and each selection flip. A selection flip is a request that
moved by half a cent or more (``SELECTION_FLIP``), enough to show in its displayed cents: a
change of what the year chooses, not float dust. A request that moved by less is named in
``requests_moved`` and held to U3 like any other move. U3 bounds every move (``StateCounts.held``) in a year before its path's first
selection flip: at most ``U3_ULPS`` units in the last place of the path's largest audited
amount to date, times the years since the path's first moved year plus one. The largest
amount to date grows with the balances, so it carries the growth the design's
``(1 + r) ** n`` names (a scaled bound in place of the design's fixed 1.75e-10 factor,
following the lead's scaled U2 ruling of 2026-12-16; the lead rules on it with this stage's
review). A move in or after the year of a selection flip is a compounded effect of that
flip: counted (``moves_after_a_selection_flip``), not bounded. A number of no year (an
ending, a plan's ledger totals) counts as the path's last year. What refuses the stage
(``StateCounts.defects``): any move at all in a plan whose state has no income tax (Texas,
Florida), whose state tax is zero at both stages, and any move above the U3 bound.

Stage S4. The funding search is replaced by the interval walk over the legal requests
(``funding_direct``). Its three sections, each an engine of ``funding_stages`` (or the
checkout) against the one before:

- S4a, cents: the cent oracle against stage S3 (``funding_s3``, the released grid and
  bisection, which every recorded year took). Every former grid year may move.
- S4b, whole dollars: the whole-dollar enumerator against the cent oracle, with the -1e-9
  paying rule and the owner's shortfall age (an Unfunded year short by under a cent sets the
  age). A path's first moved request rises by at least 0 and less than a dollar, or it is
  named in ``first_moves_outside_a_dollar`` (a move to a later window, edge or exhaustion
  point); later years move by the compounded effect.
- S4c, the walk: the walk against the enumerator. Nothing may move: any move refuses it.

Each section counts and names every moved number and every displayed cent and dollar flip,
zero crossing and sign change, status and first shortfall age with both values, failing
trial, outcome digest, moved request (``selection_flips`` from half a cent, ``requests_moved``
below it), and each funded year posted with a margin in ``[-1e-9, 0)`` (``inside_the_allowance``)
and each conversion dropped to zero (``conversions_dropped``). No move is held to a bound.
A first move outside a dollar carries its cause from ``FIRST_MOVE_CAUSES``; one with no cause
is a defect. The allowance is measured where a record holds the posted margin (base plans);
a market population's figures hold no margin, so its section says ``not_measured`` and
``test_risk_funding_direct.MarketPathTests`` counts the allowance on the engine instead.
The sections are written in order from one process (``--write S4a``, then ``S4b``, then ``S4c``):
an earlier section's file must exist, and its engine runs again for the market.

Stage OR1. The Oregon pricers read every indexed amount (both standard deductions, the
exemption credit, the two indexed bracket floors and the six federal tax subtraction caps)
from ``oregon_shared_quote.amounts``: the Department of Revenue's estimated 2026 figure
times the year's tax index, rounded as the statute rounds after a guard of one billionth of
a dollar. Before it (``or1_undone``), the CPI-319.2 constants of v1.7.0 with no guard. A rule
change, so outcomes may move and no move is held to a bound; each section counts and names
what a funding section names (every flip, crossing, status, age, failing trial, digest,
moved request, funded year inside the allowance and dropped conversion). What refuses the
stage (``OregonCounts.defects``): any move at all in a plan or path whose state is not
Oregon, named in ``moved_outside_oregon``. The Example plan (Texas) holds the 2,000 endings
and the 33 stress codes, so neither may move.

Stage OR2. The Oregon chart's bases are whole dollars (``oregon_shared_quote.chart_bases``):
each band's tax on the year's floors rounded to the nearest dollar, a half up, so the tax
steps at a floor by that band's rounding (at most half a dollar a band). Before it
(``or2_undone``), the exact cumulative bases of stage OR1. Counted and refused as OR1 is.

Write a stage once, from the engine in this checkout, with no LibreOffice:

    PYTHONPATH=tools:tests python tests/precision_moves.py --write S3
    PYTHONPATH=tools:tests python tests/precision_moves.py --write-market S1a

A stage file or market file that exists is never overwritten.
"""

from __future__ import annotations

import gzip
import json
import os
import re
import struct
from argparse import ArgumentParser
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from math import inf, ulp
from functools import cache, lru_cache
from hashlib import sha256
from pathlib import Path
from typing import Any
from unittest import TestCase

import brokerage_movement
import funding_s3
import funding_stages
import h2_undone
import or1_undone
import or2_undone
import older_layout_baseline as older
import python_baseline as baseline
import python_baseline_model
import saved_ledger
import state_plain
import v170_precision
from risk_engine.annual import PathResult, first_yielding_sale
from risk_engine.facts import assumptions
import price_routes
from risk_engine.market import PathSpec, base_returns, path_model, path_specs, plan_ages, run_path
from risk_engine.native_paths import NativeReturnModel
from risk_engine.paths import Guardrail, RiskInputs
from risk_engine.plan_inputs import PlanInputs
from risk_engine.native_annual import NativeAnnualModel

FOLDER = Path(__file__).resolve().parent / 'golden' / 'precision_moves'
SUMMARY = FOLDER / 'MOVES.json'
SCHEMA = 1
STAGES = ('S1a', 'S1b', 'S1c', 'S2', 'S3', 'S4a', 'S4b', 'S4c', 'OR1', 'OR2')
# Stages that change a rule rather than the precision of a number: they may move outcomes, each one named.
RULE_STAGES = ('S2',)
# Stages that change which arithmetic prices state tax: they may move outcomes, each one named.
STATE_STAGES = ('S3',)
# The three sections of the funding switch, stage S4: the cent oracle, whole dollars, the walk.
FUNDING_STAGES = ('S4a', 'S4b', 'S4c')
# Stages that change the Oregon amounts alone: they may move outcomes, each one named, in Oregon plans only.
OREGON_STAGES = ('OR1', 'OR2')
# Stages whose file sets values that are not moved numbers (statuses, ages, added places).
VALUE_STAGES = RULE_STAGES + STATE_STAGES + FUNDING_STAGES + OREGON_STAGES
# The jurisdictions with no state income tax: no plan of theirs may move at stage S3.
UNTAXED = ('FL', 'TX')
# The selection a price path's year makes: its taxable, traditional and Roth withdrawals.
PATH_SELECTION = re.compile(r':Projection:(V|W|Y)$')
BASE_SELECTION = re.compile(r'^funding\[\d+\]\.requested_draw$')
RECORDED = ('households', 'older_plans')
ENDINGS = 'release_endings'
MARKET = (ENDINGS, 'price_paths', 'stress_codes')
# The first stage whose file holds market moves: the one that changed how a market path is priced.
FILED_FROM = 'S1c'
BOUND = 5e-15
# Set to 1 (release qualification, and the nightly run when it is built) to measure every stage
# again on the engine. Without it a run measures the last stage only, against the stage before
# it; the earlier stages stay held by the pinned hashes of their files and records, and each
# check left to the full run is counted and named where it is skipped.
ALL_STAGES = 'RISK_ALL_STAGES'
# The market runs kept for reuse: two stages of the 52 households' price paths, so a stage's
# runs serve the stage after it, and the Example's endings and stress codes.
MARKET_KEPT = 2 * 52 + 8
HALF_CENT = 0.005
DOLLAR = 1.0
# The moves a reviewer reads one by one: each is stored with its place and both values.
NAMED = ('cent_flips', 'dollar_flips', 'zero_to_nonzero', 'nonzero_to_zero', 'sign_changes')
# The defects of a rule stage, each stored with its count and every place named.
RULE_NAMED = ('moved_before_first_sale', 'earlier_shortfalls')
# What a state stage names beside the flips: each moved funding request, and each defect.
STATE_NAMED = ('selection_flips', 'requests_moved', 'moved_without_state_tax')
# What a funding stage names beside the flips: each moved request, each first move outside a dollar at S4b, each funded
# year inside the -1e-9 allowance, each conversion dropped to zero, and each move at S4c (a defect).
FUNDING_NAMED = ('selection_flips', 'requests_moved', 'first_moves_outside_a_dollar', 'inside_the_allowance',
                 'conversions_dropped', 'moved_in_the_walk')
# What an Oregon stage names beside a funding stage's lists: each move of a plan whose state is not Oregon (a defect).
OREGON_NAMED = ('moved_outside_oregon',)
OREGON = 'OR'
# The cause of each first move outside a dollar at S4b, by plan and place; a move with no cause here is a defect.
FIRST_MOVE_CAUSES = {
    'x-or-single-loss-late-open 5%.2033 draws': (
        'the -1e-9 paying rule: $74,088.00 pays at a margin of -1.4551915228366852e-11, which the cent oracle of '
        'S4a, paying only at 0 or above, refused, so it took $74,088.01 (test_risk_funding_direct.'
        'MarketPathTests reprices it)'),
}
# What a market section says of the allowance: its figures hold no posted margin.
ALLOWANCE_NOT_MEASURED = ('not measured: a market figure holds no posted margin; test_risk_funding_direct.'
                          'MarketPathTests counts the allowance on the engine')
# What an Oregon section says of the bound: a rule change, no move is held to the precision bound.
BOUND_NOT_APPLIED = 'not applied: a rule change; O6 holds the base plans in test_oregon_move_bound'
# A funding request that moves by this much or more is a selection flip; a smaller move is float dust, held to U3.
SELECTION_FLIP = 0.005
# The U3 bound, in units in the last place of the largest amount to date, a year since the first move.
U3_ULPS = 4
YEAR = re.compile(r'^(?:ledger\.years|funding)\[(\d+)\]')
WHAT = {
    'S1a': 'The saved rounding of v1.7.0 is removed: every fact is computed at full precision.',
    'S1b': 'One rule for each operation: a price index is compound(base, n) and a total is added left to right.',
    'S1c': ('price_path is deleted: each market path is priced from facts at its own prices, and its price tape '
            'reads the price factor its ledger runs on, made by the same compound rule.'),
    'S2': ('The brokerage income rule (H2): a year taxes the interest and dividends of what a sale leaves invested, '
           'and the basis grows by exactly that income.'),
    'S3': ('One state form: every pricing path pays state income tax from the schedules (state_schedules.price_state); '
           'the plain state classes are a test-side oracle.'),
    'S4a': ('Cents: the cent oracle (every inventory jump a cutoff, whole cents plus the exhaustion points) chooses '
            'each draw in place of the released grid and bisection.'),
    'S4b': ('Whole dollars: the whole-dollar enumerator of the round-3 legal set chooses each draw, paying at -1e-9, '
            'and an Unfunded year short by under a cent sets the shortfall age.'),
    'S4c': 'The walk: funding_direct.walk chooses each draw in place of the enumerator; nothing may move.',
    'OR1': ('The Oregon basis (OR-1): every indexed Oregon amount is the Department of Revenue estimated 2026 figure '
            'times the tax index, rounded after a guard of one billionth of a dollar; only Oregon plans may move.'),
    'OR2': ('The Oregon chart (OR-2): the chart bases are whole dollars, each band\'s tax on the year\'s floors rounded '
            'to the dollar, a half up, as the Department of Revenue prints them; only Oregon plans may move.'),
}
# Each household whose plan tax rose at stage S2, and why, read from its years (``brokerage_movement``).
CAUSES = {
    'audit-age-excess': ('larger traditional draws, and more brokerage income from what stays invested, in the years '
                         'whose tax rose; no premium credit is involved; both accounts last to 2086 at both stages: '
                         'larger accounts, not longer ones'),
    'x-fl-joint-sepp-spouse-owner': ('larger traditional draws and more brokerage income in the years whose tax rose; '
                                     'both accounts end in 2081 at both stages: larger accounts, not longer ones'),
    'x-tx-single-aca': ('lower brokerage income in 2027 to 2030 raised the premium credit (by 300.06 to 317.05 a year) '
                        'and cut the 2030 traditional draw by 1,633.71, so the traditional account opens 2031 1,729.64 '
                        'larger; in 2053, the year it ran out, it is drawn 2,923.13 more and tax rises 648.94, the only '
                        'year tax rises by half a cent or more; the account then lasts to 2054 (2053 to 2054); the '
                        'brokerage account ends in 2030 at both stages'),
}
Parts = dict[str, Any]
Shifts = dict[str, int]
Stage = Callable[[], AbstractContextManager[None]]
# The engine in this checkout is the last stage. An earlier stage is this engine with the later changes put back.


def _before_h2(stage: Stage) -> Stage:
    """Return a stage's engine with the brokerage income rule before H2 put back as well."""
    @contextmanager
    def run() -> Iterator[None]:
        """Run the engine with both changes put back, for the length of the block."""
        with stage(), h2_undone.undone():
            yield
    return run


def _before_or1(stage: Stage) -> Stage:
    """Return a stage's engine with the Oregon amounts before OR1 (``or1_undone``) put back as well."""
    @contextmanager
    def run() -> Iterator[None]:
        """Run the engine with both changes put back, for the length of the block."""
        with stage(), or1_undone.undone():
            yield
    return run


# h2_undone.undone is the whole engine of stage S1c: it puts back the plain state arithmetic too,
# and state_plain.undone (stage S2) the stage S3 funding search and shortfall age (funding_s3.undone).
# Every stage before OR1 also puts back the stage S4 Oregon amounts and chart (``_before_or1``,
# which puts back OR2 too); the contexts themselves leave them alone, since tests use them as
# oracles of one change each. Stage OR1 is the engine with the OR2 chart put back (``or2_undone``).
# UNDONE holds each earlier stage's own context; ENGINE is the engine of each stage.
UNDONE: dict[str, Stage] = {'S0': v170_precision.reapplied,
                            'S1a': _before_h2(v170_precision.one_rule_undone),
                            'S1b': _before_h2(v170_precision.old_route),
                            'S1c': h2_undone.undone, 'S2': state_plain.undone,
                            'S3': funding_s3.undone, 'S4a': funding_stages.cent_oracle_engine,
                            'S4b': funding_stages.legal_engine, 'S4c': nullcontext}
ENGINE: dict[str, Stage] = {**{name: _before_or1(stage) for name, stage in UNDONE.items()}, 'OR1': or2_undone.undone,
                            'OR2': nullcontext}


def ordinal(value: float) -> int:
    """Number the doubles in order: 0 for zero, -1 for minus zero, one apart for neighbours."""
    bits: int = struct.unpack('<Q', struct.pack('<d', value))[0]
    return bits if bits < 1 << 63 else -(bits - (1 << 63)) - 1


def from_ordinal(number: int) -> float:
    """Return the double an ordinal names."""
    bits = number if number >= 0 else (-number - 1) + (1 << 63)
    found: float = struct.unpack('<d', struct.pack('<Q', bits))[0]
    return found


def displayed(value: float, places: int) -> Decimal:
    """Round a double as a spreadsheet displays it: half away from zero on its shortest decimal text."""
    return Decimal(repr(value)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def flat(stored: Any, where: str = '') -> Iterator[tuple[str, Any]]:
    """Yield each leaf of a stored structure with its place, in the form the gate names a difference."""
    if isinstance(stored, Mapping):
        for key in sorted(stored):
            yield from flat(stored[key], f'{where}.{key}')
    elif isinstance(stored, list):
        for position, item in enumerate(stored):
            yield from flat(item, f'{where}[{position}]')
    else:
        yield where.lstrip('.'), stored


def shifted(stored: Any, shifts: Mapping[str, int], where: str = '') -> Any:
    """Return a stored structure with each named number moved by its count of doubles."""
    if isinstance(stored, Mapping):
        return {key: shifted(item, shifts, f'{where}.{key}') for key, item in stored.items()}
    if isinstance(stored, list):
        return [shifted(item, shifts, f'{where}[{position}]') for position, item in enumerate(stored)]
    place = where.lstrip('.')
    if place not in shifts:
        return stored
    if not baseline.is_hex(stored):
        raise ValueError(f'{place} is not a number and cannot be moved.')
    return from_ordinal(ordinal(float.fromhex(stored)) + shifts[place]).hex()


PLACE = re.compile(r'\.?([^.\[\]]+)|\[(\d+)\]')
ABSENT = '<absent>'


def placed(stored: Any, values: Mapping[str, Any]) -> Any:
    """Return a copy of a stored structure with each named place set to its value; ``ABSENT`` removes a place."""
    found = json.loads(json.dumps(stored))
    for place, value in values.items():
        steps = [int(index) if index else key for key, index in PLACE.findall(place)]
        holder = found
        for step in steps[:-1]:
            holder = holder[step]
        if value == ABSENT:
            del holder[steps[-1]]
        else:
            holder[steps[-1]] = value
    return found


def parts(record: Mapping[str, Any]) -> Parts:
    """Return the two compared parts of a plan's record: the ledger and the funding results."""
    return {'ledger': record['ledger'], 'funding': record['funding']}


@dataclass
class Counts:
    """What one population moved in one stage, as the summary holds it."""

    plans: int = 0
    plans_with_a_move: int = 0
    amounts: int = 0
    moved: int = 0
    largest_move: float = 0.0
    largest_move_at: str = ''
    largest_relative_move_of_a_dollar_or_more: float = 0.0
    largest_relative_move_at: str = ''
    moved_amounts_under_a_dollar: int = 0
    moves_of_half_a_cent_or_more: int = 0
    zero_to_nonzero: list[str] = field(default_factory=list)
    nonzero_to_zero: list[str] = field(default_factory=list)
    largest_amount_crossing_zero: float = 0.0
    sign_changes: list[str] = field(default_factory=list)
    cent_flips: list[str] = field(default_factory=list)
    dollar_flips: list[str] = field(default_factory=list)
    worst_share_of_the_bound: float = 0.0
    worst_share_of_the_bound_at: str = ''
    moves_outside_the_bound: int = 0
    statuses_moved: int = 0
    first_shortfall_ages_moved: int = 0
    other_values_moved: list[str] = field(default_factory=list)

    def stored(self) -> dict[str, Any]:
        """Return the counts in the summary's form: each number by its decimal text, each flip and crossing named."""
        found: dict[str, Any] = {}
        for name, value in vars(self).items():
            found[name] = repr(value) if isinstance(value, float) else value
        for name in NAMED:
            found[name] = {'count': len(getattr(self, name)), 'each': getattr(self, name)}
        for name in RULE_NAMED + STATE_NAMED + FUNDING_NAMED + OREGON_NAMED:
            if hasattr(self, name):
                found[name] = {'count': len(getattr(self, name)), 'each': getattr(self, name)}
        return found

    def defects(self) -> int:
        """Count what a precision stage may not move, and each move outside the bound."""
        return (self.statuses_moved + self.first_shortfall_ages_moved + len(self.other_values_moved)
                + self.moves_outside_the_bound)

    def move(self, place: str, old: float, new: float, bound: float) -> None:
        """Count one moved number."""
        size, larger = abs(new - old), max(abs(old), abs(new))
        self.moved += 1
        if size > self.largest_move:
            self.largest_move, self.largest_move_at = size, place
        if larger < DOLLAR:
            self.moved_amounts_under_a_dollar += 1
        elif size / larger > self.largest_relative_move_of_a_dollar_or_more:
            self.largest_relative_move_of_a_dollar_or_more, self.largest_relative_move_at = size / larger, place
        self.moves_of_half_a_cent_or_more += size >= HALF_CENT
        named = f'{place}: {old!r} -> {new!r}'
        if old == 0 or new == 0:
            (self.zero_to_nonzero if old == 0 else self.nonzero_to_zero).append(named)
            self.largest_amount_crossing_zero = max(self.largest_amount_crossing_zero, larger)
        elif (old < 0) != (new < 0):
            self.sign_changes.append(named)
        for places, flips in ((2, self.cent_flips), (0, self.dollar_flips)):
            if displayed(old, places) != displayed(new, places):
                flips.append(named)
        share = size / bound if bound else float('inf')
        if share > self.worst_share_of_the_bound:
            self.worst_share_of_the_bound, self.worst_share_of_the_bound_at = share, place
        self.moves_outside_the_bound += share > 1


@dataclass
class RuleCounts(Counts):
    """What one population moved in a rule stage: the precision counts, and what the rule may and may not move.

    ``places_added`` counts places the earlier stage did not hold (the funding fields H2
    added), each field named once in ``fields_added``. ``moved_before_first_sale`` names each
    move in a year before the first brokerage sale with a yield (or in a plan with none), and
    ``earlier_shortfalls`` each first shortfall that came earlier: these refuse the stage.
    """

    places_added: int = 0
    fields_added: list[str] = field(default_factory=list)
    plans_with_a_yielding_sale: int = 0
    years_before_the_first_sale: int = 0
    moved_before_first_sale: list[str] = field(default_factory=list)
    earlier_shortfalls: list[str] = field(default_factory=list)

    def defects(self) -> int:
        """Count what a rule stage may not move: anything before the first sale with a yield, and an earlier shortfall."""
        return len(self.moved_before_first_sale) + len(self.earlier_shortfalls)

    def add(self, place: str) -> None:
        """Count one place the earlier stage did not hold, and name its field once."""
        self.places_added += 1
        name = re.sub(r'\[\d+\]', '[]', place)
        if name not in self.fields_added:
            self.fields_added.append(name)
            self.fields_added.sort()


@dataclass
class StateCounts(Counts):
    """What one population moved in a state stage: the precision counts, each selection flip, and the defects.

    ``selection_flips`` names each funding request that moved by half a cent or more, with its size
    (design U3); ``requests_moved`` names each that moved by less. Every move is held to the U3
    bound (``held``) up to its path's first selection flip, and counted as a compounded effect
    from that year on.
    ``moved_without_state_tax`` names each move of a plan in ``untaxed`` (a state with no
    income tax). Both a move above the bound and a move in an untaxed plan refuse the stage.
    Statuses, first shortfall ages and other values are counted and named as ``Counts`` names
    them, and are not defects here.
    """

    untaxed: tuple[str, ...] = ()
    selection_flips: list[str] = field(default_factory=list)
    requests_moved: list[str] = field(default_factory=list)
    moved_without_state_tax: list[str] = field(default_factory=list)
    moves_held_to_u3: int = 0
    moves_after_a_selection_flip: int = 0

    def stored(self) -> dict[str, Any]:
        """Return the counts as ``Counts`` stores them, without the plans that frame them."""
        found = super().stored()
        del found['untaxed']
        return found

    def defects(self) -> int:
        """Count what a state stage may not move: anything in a plan with no state income tax, or above the U3 bound."""
        return len(self.moved_without_state_tax) + self.moves_outside_the_bound

    def seen(self, name: str, place: str, was: Any, now: Any, selection: bool) -> None:
        """Name a moved place: a defect in an untaxed plan, and a moved request with its size, a flip if half a cent or more."""
        if name in self.untaxed:
            self.moved_without_state_tax.append(f'{name} {place}: {was!r} -> {now!r}')
        if selection and baseline.is_hex(was) and baseline.is_hex(now):
            a, b = float.fromhex(was), float.fromhex(now)
            named = self.selection_flips if flipped(was, now) else self.requests_moved
            named.append(f'{name} {place}: {a!r} -> {b!r} ({b - a:+.3g})')

    def held(self, place: str, old: float, new: float, path: U3Path, position: int) -> None:
        """Count one moved number of a path under U3: bounded before the path's first selection flip, compounded after."""
        if position >= path.first_flip:
            self.moves_after_a_selection_flip += 1
            self.move(place, old, new, inf)
            return
        self.moves_held_to_u3 += 1
        self.move(place, old, new, u3_bound(path.largest[min(position, len(path.largest) - 1)],
                                            position - path.first_move))


@dataclass
class FundingCounts(Counts):
    """What one population moved in one section of the funding switch (stage S4), each move named, none bounded.

    ``selection_flips`` and ``requests_moved`` name each moved funding request as ``StateCounts``
    does. At S4b, ``first_moves_outside_a_dollar`` names each plan or path whose first moved
    request did not rise by at least 0 and less than a dollar (a move to a later window, edge
    or exhaustion point). ``inside_the_allowance`` names each funded year of the stage posted
    with a margin in ``[-1e-9, 0)``; ``conversions_dropped`` each conversion that fell to zero.
    At S4c every move is a defect, named in ``moved_in_the_walk``.
    """

    stage: str = ''
    selection_flips: list[str] = field(default_factory=list)
    requests_moved: list[str] = field(default_factory=list)
    first_moves_outside_a_dollar: list[str] = field(default_factory=list)
    inside_the_allowance: list[str] = field(default_factory=list)
    conversions_dropped: list[str] = field(default_factory=list)
    moved_in_the_walk: list[str] = field(default_factory=list)
    margins_measured: bool = False
    causes: Mapping[str, str] = field(default_factory=lambda: FIRST_MOVE_CAUSES)

    def stored(self) -> dict[str, Any]:
        """Return the counts as ``Counts`` stores them, without the stage, the causes or the measuring flag.

        A population whose figures hold no margin says the allowance was not measured.
        """
        found = super().stored()
        for name in ('stage', 'margins_measured', 'causes'):
            del found[name]
        if not self.margins_measured:
            found['inside_the_allowance'] = {'count': None, 'each': [], 'not_measured': ALLOWANCE_NOT_MEASURED}
        return found

    def defects(self) -> int:
        """Count what a funding section may not move: anything at all at S4c, and a first move with no named cause."""
        return len(self.moved_in_the_walk) + sum('; cause: ' not in entry for entry in self.first_moves_outside_a_dollar)

    def seen(self, name: str, place: str, was: Any, now: Any, selection: bool) -> None:
        """Name a moved place: a defect at S4c, and a moved request with its size, a flip if half a cent or more."""
        if self.stage == 'S4c':
            self.moved_in_the_walk.append(f'{name} {place}: {was!r} -> {now!r}')
        if selection and baseline.is_hex(was) and baseline.is_hex(now):
            a, b = float.fromhex(was), float.fromhex(now)
            named = self.selection_flips if flipped(was, now) else self.requests_moved
            named.append(f'{name} {place}: {a!r} -> {b!r} ({b - a:+.3g})')

    def first_move(self, name: str, where: str, old: float, new: float) -> None:
        """Hold a plan's or path's first moved request at S4b: it rises by at least 0 and less than a dollar, or is named."""
        if self.stage == 'S4b' and not 0 <= new - old < DOLLAR:
            cause = self.causes.get(f'{name} {where}')
            self.first_moves_outside_a_dollar.append(f'{name} {where}: {old!r} -> {new!r} ({new - old:+.6f})'
                                                     + (f'; cause: {cause}' if cause else '; no cause named'))

    def plan(self, name: str, old: Parts, new: Parts) -> None:
        """Name a base plan's first moved request, its funded years inside the allowance and its dropped conversions."""
        self.margins_measured = True
        first = None
        for position, (was, now) in enumerate(zip(old['funding'], new['funding'])):
            if first is None and was['requested_draw'] != now['requested_draw'] and baseline.is_hex(was['requested_draw']) \
                    and baseline.is_hex(now['requested_draw']):
                first = position
                self.first_move(name, f'funding[{position}].requested_draw', float.fromhex(was['requested_draw']),
                                float.fromhex(now['requested_draw']))
            conversion = (float.fromhex(was['conversion']), float.fromhex(now['conversion']))
            if conversion[0] > 0 and conversion[1] == 0:
                self.conversions_dropped.append(f'{name} funding[{position}].conversion: {conversion[0]!r} -> 0.0')
        for position, year in enumerate(new['funding']):
            margin = float.fromhex(year['margin']) if baseline.is_hex(year['margin']) else None
            if year['status'] == 'Funded' and margin is not None and -1e-9 <= margin < 0:
                self.inside_the_allowance.append(f'{name} funding[{position}].margin: {margin!r}')

    def paths(self, name: str, old: Mapping[str, Any], new: Mapping[str, Any]) -> None:
        """Name each price path's first moved request (its draws added up in the year) and its dropped conversions."""
        totals: dict[str, dict[int, list[float]]] = {}
        for side, figures in enumerate((old, new)):
            for place, value in figures.items():
                found = MARKET_PLACE.match(place)
                if found and found.group(3) == 'Projection' and found.group(4) in ('V', 'W', 'Y') and baseline.is_hex(value):
                    year = totals.setdefault(found.group(1), {}).setdefault(int(found.group(2)), [0.0, 0.0])
                    year[side] += float.fromhex(value)
                if found and found.group(3) == 'Projection' and found.group(4) == 'AA' and side == 0:
                    later = new.get(place, ABSENT)
                    if baseline.is_hex(value) and baseline.is_hex(later) and float.fromhex(value) > 0 == float.fromhex(later):
                        self.conversions_dropped.append(f'{name} {place}: {float.fromhex(value)!r} -> 0.0')
        for label, years in sorted(totals.items()):
            moved = [year for year in sorted(years) if years[year][0] != years[year][1]]
            if moved:
                self.first_move(name, f'{label}.{moved[0]} draws', *years[moved[0]])


@dataclass
class OregonCounts(FundingCounts):
    """What one population moved in an Oregon stage: everything a funding section names, and moves outside Oregon.

    ``moved_outside_oregon`` names each moved place of a plan or path whose state is not
    Oregon (the Example plan, which holds the endings and the stress codes, is Texas): each
    refuses the stage. No move is held to a bound here, so the section says so (``BOUND_NOT_APPLIED``)
    in place of a share of a bound; O6 holds the base plans' moved years in ``test_oregon_move_bound``.
    """

    oregon: tuple[str, ...] = ()
    moved_outside_oregon: list[str] = field(default_factory=list)

    def stored(self) -> dict[str, Any]:
        """Return the counts as ``FundingCounts`` stores them, without the plans that frame them or a bound's share."""
        found = super().stored()
        del found['oregon']
        for name in ('worst_share_of_the_bound', 'worst_share_of_the_bound_at', 'moves_outside_the_bound'):
            found[name] = BOUND_NOT_APPLIED
        return found

    def defects(self) -> int:
        """Count what an Oregon stage may not move: anything in a plan or path whose state is not Oregon."""
        return super().defects() + len(self.moved_outside_oregon)

    def seen(self, name: str, place: str, was: Any, now: Any, selection: bool) -> None:
        """Name a moved place as a funding section does, and as a defect when its plan's state is not Oregon."""
        super().seen(name, place, was, now, selection)
        if name not in self.oregon:
            self.moved_outside_oregon.append(f'{name} {place}: {was!r} -> {now!r}')


def flipped(was: Any, now: Any) -> bool:
    """Say whether a moved funding request is a selection flip: it moved by half a cent or more, or is not a number."""
    if not (baseline.is_hex(was) and baseline.is_hex(now)):
        return was != now
    return abs(float.fromhex(now) - float.fromhex(was)) >= SELECTION_FLIP


def u3_bound(largest: float, years_since_first_move: int) -> float:
    """Return the U3 bound: ``U3_ULPS`` units in the last place of the largest amount to date, times the years plus one."""
    return U3_ULPS * ulp(largest) * (years_since_first_move + 1)


@dataclass(frozen=True)
class U3Path:
    """One path's frame for U3: its largest amount to date by year, its first moved year and its first selection flip."""

    largest: Sequence[float]
    first_move: int
    first_flip: float


def u3_path(largest: Sequence[float], moved: Sequence[tuple[int, bool]]) -> U3Path:
    """Frame a path from its largest amounts to date and each moved place's year and whether it is a selection flip."""
    return U3Path(largest, min((position for position, _ in moved), default=0),
                  min((position for position, selection in moved if selection), default=inf))


def jurisdiction(population: str, name: str) -> str:
    """Return the state of one recorded plan, read from its entered inputs."""
    if population == 'households':
        return saved_ledger.plan_inputs(baseline.read(name)).state_policy.jurisdiction
    return saved_ledger.scenario(baseline.read(name, older.GOLDEN)).state_policy.jurisdiction


@cache
def oregon_plans() -> tuple[str, ...]:
    """Name every base plan whose state is Oregon, read from its entered inputs."""
    return tuple(sorted(name for population in RECORDED for name in names(population)
                        if jurisdiction(population, name) == OREGON))


@cache
def untaxed_plans() -> tuple[str, ...]:
    """Name every base plan whose state has no income tax, read from its entered inputs."""
    found = [household.name for household in baseline.households()
             if saved_ledger.plan_inputs(baseline.read(household.name)).state_policy.jurisdiction in UNTAXED]
    found += [name for name in older.PLANS
              if saved_ledger.scenario(baseline.read(name, older.GOLDEN)).state_policy.jurisdiction in UNTAXED]
    return tuple(sorted(found))


def first_sale(years: Sequence[Mapping[str, Mapping[str, Any]]]) -> int | None:
    """Return the position of the first year with a brokerage sale and a nonzero yield, from each year's audit.

    The one definition, ``annual.first_yielding_sale``, read with no tolerance: a year sells
    with a yield when its taxable withdrawal (``Projection!V``) is above zero and its brokerage
    interest (``AC``) or qualified dividends (``AF``) are not zero. The counter is exact, so any
    sale moves the income H2 taxes: with the reconciliation's cent tolerance, two price paths of
    audit-cohort-default75 (reserve 18,000 and reserve 25,000, which sell 4.4e-10 and 9.1e-10 in
    2028) would have no first sale, and their 34 and 44 H2 moves would count as defects.
    ``None`` when no year does.
    """
    def number(value: Any) -> float:
        """Read a stored amount, a hex float or a float."""
        return float.fromhex(value) if isinstance(value, str) else float(value)
    return first_yielding_sale([{column: number(audit['Projection'][column]) for column in ('V', 'AC', 'AF')}
                                for audit in years], 0.0)


def earlier(old: int | None, new: int | None) -> bool:
    """Say whether a first shortfall age came earlier: it appears where there was none, or falls."""
    return new is not None and (old is None or new < old)


def largest_to_date(ledger: Mapping[str, Any]) -> list[float]:
    """Return, for each plan year, the largest audited amount of the plan up to and including that year."""
    found, largest = [], 0.0
    for year in ledger['years']:
        for cells in year['audit'].values():
            for value in cells.values():
                if baseline.is_hex(value):
                    largest = max(largest, abs(float.fromhex(value)))
        found.append(largest)
    return found


def compare(name: str, old: Parts, new: Parts, counts: Counts, values: dict[str, Any] | None = None) -> Shifts:
    """Count every difference between two stages of one plan and return each moved number's shift.

    With ``RuleCounts`` the stage is a rule change: no move is held to the bound, each place
    whose new value is not a moved number is put in ``values`` with that value, and each move
    in a year before the first brokerage sale with a yield is named as a defect.
    """
    before, after = dict(flat(old)), dict(flat(new))
    largest = largest_to_date(old['ledger'])
    rule = isinstance(counts, RuleCounts)
    free = rule or isinstance(counts, (StateCounts, FundingCounts))
    first = first_sale([year['audit'] for year in old['ledger']['years']]) if rule else None
    shifts: Shifts = {}
    counts.plans += 1
    if isinstance(counts, RuleCounts):
        counts.plans_with_a_yielding_sale += first is not None
        counts.years_before_the_first_sale += len(largest) if first is None else first
        ages = old['ledger']['first_failure_age'], new['ledger']['first_failure_age']
        if earlier(*ages):
            counts.earlier_shortfalls.append(f'{name} ledger.first_failure_age: {ages[0]!r} -> {ages[1]!r}')
    path = u3_path(largest, [(_position(place, len(largest)),
                              bool(BASE_SELECTION.match(place)) and flipped(before.get(place, ABSENT), after.get(place, ABSENT)))
                             for place in before.keys() | after.keys() if before.get(place, ABSENT) != after.get(place, ABSENT)])
    for place in sorted(before.keys() | after.keys()):
        was, now = before.get(place, ABSENT), after.get(place, ABSENT)
        if baseline.is_hex(was):
            counts.amounts += 1
        if was == now:
            continue
        position = _position(place, len(largest))
        # A place the earlier stage did not hold is an added field, counted below, not a move.
        if isinstance(counts, RuleCounts) and was != ABSENT and (first is None or position < first):
            counts.moved_before_first_sale.append(f'{name} {place}: {was!r} -> {now!r}')
        if isinstance(counts, (StateCounts, FundingCounts)):
            counts.seen(name, place, was, now, bool(BASE_SELECTION.match(place)))
        if not (baseline.is_hex(was) and baseline.is_hex(now)):
            if values is not None and free:
                values[place] = now
            if isinstance(counts, RuleCounts) and was == ABSENT:
                counts.add(place)
                continue
            if place.endswith('.status'):
                counts.statuses_moved += 1
            elif place == 'ledger.first_failure_age':
                counts.first_shortfall_ages_moved += 1
            counts.other_values_moved.append(f'{name} {place}: {was!r} -> {now!r}')
            continue
        a, b = float.fromhex(was), float.fromhex(now)
        if isinstance(counts, StateCounts):
            counts.held(f'{name} {place}', a, b, path, position)
        else:
            counts.move(f'{name} {place}', a, b, inf if free else BOUND * (position + 1) * largest[position])
        shifts[place] = ordinal(b) - ordinal(a)
    counts.plans_with_a_move += bool(shifts)
    if isinstance(counts, FundingCounts):
        counts.plan(name, old, new)
    return shifts


def _position(place: str, years: int) -> int:
    """Return the plan year a base plan's place belongs to; a place of no year counts as the last year."""
    year = YEAR.match(place)
    return int(year.group(1)) if year else years - 1


def names(population: str) -> tuple[str, ...]:
    """Return the plans of a recorded population, in recording order."""
    if population == 'households':
        return tuple(household.name for household in baseline.households())
    return tuple(older.PLANS)


@cache
def recorded(population: str, name: str) -> Parts:
    """Read one plan's stage S0 figures from its frozen v1.7.0 record."""
    return parts(baseline.read(name) if population == 'households' else baseline.read(name, older.GOLDEN))


def stage_path(stage: str) -> Path:
    """Return the file of one stage's moves."""
    return FOLDER / f'{stage}.json.gz'


@cache
def stage_file(stage: str) -> dict[str, dict[str, Shifts]]:
    """Read one stage's moves: by population and plan, each moved place and its shift."""
    found = read_moves(stage_path(stage))
    return {population: moved for population, moved in found.items() if population != 'values'}


@cache
def stage_values(stage: str) -> dict[str, dict[str, dict[str, Any]]]:
    """Read the values a rule stage sets: by population and plan, each place and its new value (none for a precision stage)."""
    with gzip.open(stage_path(stage), 'rt', encoding='utf-8') as stream:
        found: dict[str, dict[str, dict[str, Any]]] = json.load(stream).get('values', {})
    return found


def read_moves(path: Path) -> dict[str, dict[str, Shifts]]:
    """Read a file of moves: by population and plan, each moved place and its shift."""
    with gzip.open(path, 'rt', encoding='utf-8') as stream:
        found: dict[str, dict[str, Shifts]] = json.load(stream)
    return found


# A rule stage's named list longer than this keeps its count in the summary; ``--name`` prints every entry.
LISTED = 100


def strip_named(sections: Mapping[str, Any]) -> dict[str, Any]:
    """Keep a rule stage's sections, each named list longer than ``LISTED`` by its count alone.

    Every entry of such a list follows from the stage file and the earlier stage, and
    ``precision_moves.py --name S2`` prints each one.
    """
    kept: dict[str, Any] = {}
    for population, counts in sections.items():
        if not isinstance(counts, Mapping) or 'cent_flips' not in counts:
            kept[population] = counts
            continue
        kept[population] = dict(counts)
        for name in NAMED + tuple(name for name in STATE_NAMED + FUNDING_NAMED + OREGON_NAMED if name in counts):
            if isinstance(counts[name]['count'], int) and counts[name]['count'] > LISTED:
                kept[population][name] = {'count': counts[name]['count'], 'each_by': 'precision_moves.py --name'}
    return kept


def market_path(stage: str) -> Path:
    """Return the market file of a stage before ``FILED_FROM``."""
    if STAGES.index(stage) >= STAGES.index(FILED_FROM):
        raise ValueError(f'{stage} files its market moves in its stage file.')
    return FOLDER / f'{stage}.market.json.gz'


@cache
def market_file(stage: str) -> dict[str, dict[str, Shifts]]:
    """Read one stage's market moves, from its stage file or, before ``FILED_FROM``, its market file."""
    if STAGES.index(stage) >= STAGES.index(FILED_FROM):
        found = stage_file(stage)
        return {population: found[population] for population in MARKET}
    return read_moves(market_path(stage))


@cache
def at_stage(population: str, name: str, stage: str) -> Parts:
    """Return one plan's figures at a stage: the v1.7.0 record with each stage's moves applied in order."""
    found = recorded(population, name)
    if stage == 'S0':
        return found
    for step in STAGES[:STAGES.index(stage) + 1]:
        moved: Parts = shifted(found, stage_file(step)[population].get(name, {}))
        found = placed(moved, stage_values(step).get(population, {}).get(name, {}))
    return found


def computed(population: str, name: str) -> Parts:
    """Run one plan's base plan on the engine as it is now and return its figures in stored form."""
    if population == 'households':
        model = python_baseline_model.model(baseline.read(name))
    else:
        model = NativeAnnualModel(saved_ledger.scenario(baseline.read(name, older.GOLDEN)))
    ledger, funding = baseline.computed(model)
    return {'ledger': ledger, 'funding': funding}


def all_stages() -> bool:
    """Say whether this run measures every stage again on the engine (``RISK_ALL_STAGES=1``)."""
    return os.environ.get(ALL_STAGES) == '1'


def engine_stages() -> tuple[str, ...]:
    """Return the stages whose market is measured again on the engine: all of them, or the last alone."""
    return STAGES if all_stages() else STAGES[-1:]


def unless_all_stages(case: TestCase, what: str) -> None:
    """Skip a check of an earlier stage's runs unless every stage is measured, naming what is left."""
    if not all_stages():
        case.skipTest(f'left to the all-stages run ({ALL_STAGES}=1): {what}')


def forget_runs() -> None:
    """Forget every file read and engine run kept, after a file is written."""
    for kept in (stage_file, stage_values, market_file, at_stage, endings_at, market_at):
        kept.cache_clear()


def previous(stage: str) -> str:
    """Name the stage a stage is measured against."""
    return ('S0', *STAGES)[STAGES.index(stage)]


def counts_for(stage: str) -> Counts:
    """Return empty counts of the kind a stage is held to: a rule change, a state stage or a precision stage."""
    if stage in STATE_STAGES:
        return StateCounts(untaxed=untaxed_plans())
    if stage in FUNDING_STAGES:
        return FundingCounts(stage=stage)
    if stage in OREGON_STAGES:
        return OregonCounts(stage=stage, oregon=oregon_plans())
    return RuleCounts() if stage in RULE_STAGES else Counts()


def counted(stage: str, population: str) -> tuple[Counts, dict[str, Shifts]]:
    """Recount one stage of one population from the files alone: no engine runs."""
    counts, moves = counts_for(stage), {}
    for name in names(population):
        shifts = compare(name, at_stage(population, name, previous(stage)), at_stage(population, name, stage), counts)
        if shifts:
            moves[name] = shifts
    return counts, moves


def plan_tax(stage: str, population: str) -> dict[str, Any]:
    """Name each plan's total nominal tax lower, the same or higher at a rule stage, and explain each that rose.

    A total or a year's tax counts as moved when it moved by half a cent or more
    (``brokerage_movement.HALF_CENT``). Plans whose total moved by less are named as dust, and
    years whose tax rose by less are counted by plan, with no cause. For each plan whose tax
    rose: the sum of its years' tax changes that fell and that rose, the last year of its
    brokerage and traditional accounts at both stages (a larger account against one kept
    longer), its contrary years by year and by cause, and its explained cause.
    """
    report = brokerage_movement.compare(
        {name: at_stage(population, name, previous(stage)) for name in names(population)},
        {name: at_stage(population, name, stage) for name in names(population)})
    found: dict[str, Any] = {direction: [] for direction in ('lower', 'same', 'higher')}
    higher: dict[str, Any] = {}
    for item in report.households:
        found[item.tax_direction].append(item.household)
        if item.tax_direction == 'higher':
            down = sum(change for change in item.tax_changes if change < 0)
            up = sum(change for change in item.tax_changes if change > 0)
            higher[item.household] = {
                'tax_lower_in_years': f'{down:.2f}', 'tax_higher_in_years': f'{up:.2f}',
                'last_brokerage_year': list(item.last_brokerage_year),
                'last_traditional_year': list(item.last_traditional_year),
                'contrary_years': {str(year.year): f'{year.after - year.before:+.2f}' for year in item.contrary
                                   if year.kind == 'tax'},
                'contrary_years_by_cause': dict(sorted(Counter(year.cause for year in item.contrary).items())),
                'cause': CAUSES.get(item.household, 'not explained')}
    totals = report.totals()
    return {**found, 'counts': {direction: len(found[direction]) for direction in ('lower', 'same', 'higher')},
            'same_by_less_than_half_a_cent': totals['tax_same_by_less_than_half_a_cent'],
            'shortfall_age': totals['shortfall_age'], 'contrary_tax_years': totals['contrary_tax_years'],
            'tax_rises_below_half_a_cent': {
                'count': totals['tax_rises_below_half_a_cent'],
                'by_plan': {item.household: len(item.tax_rises_below_half_a_cent) for item in report.households
                            if item.tax_rises_below_half_a_cent}},
            'higher_explained': higher}


@dataclass(frozen=True)
class Ending:
    """One market path's outcome, with what its bound needs."""

    policy: str
    trial: int
    first_shortfall_age: int | None
    real_end: float
    years: int
    largest: float


def endings() -> Iterator[tuple[str, int, PathResult]]:
    """Run the Example's 2,000 paired paths on the release route, on the engine as it is now."""
    inputs = example_inputs()
    ages = plan_ages(inputs)
    base = path_model(inputs, PathSpec(0, (), (float(inputs.values[14]),) * len(ages), ages[-1], 0.0, False))
    planned = base.planned_openings(base.run(base.baseline_returns))
    specs = tuple(path_specs(inputs, assumptions(inputs), pairs=inputs.risk.pairs))
    for trial in range(1, inputs.risk.pairs + 1):
        yield 'fixed', trial, run_path(inputs, specs[trial - 1], None)
        yield 'flexible', trial, run_path(inputs, specs[inputs.risk.pairs + trial - 1], planned)


@cache
def endings_at(stage: str) -> tuple[Ending, ...]:
    """Return the 2,000 endings at a stage: the engine with every later stage's change put back.

    Kept for the run: the engine does not change while the tests run, and a stage's endings
    serve every test that reads them.
    """
    with ENGINE[stage]():
        v170_precision.forget_priced_plans()
        found = tuple(Ending(policy, trial, path.first_failure_age, path.ending_balance_real, len(path.years),
                             max([abs(path.opening_balance), *(abs(year.nominal_balance) for year in path.years)]))
                      for policy, trial, path in endings())
    return found


def endings_digests(found: Sequence[Ending]) -> dict[str, Any]:
    """Digest endings by hex, as the v1.7.0 record does, and to the cent, as the outcome digest does."""
    by_hex, to_the_cent = sha256(), sha256()
    failed = {'fixed': 0, 'flexible': 0}
    for ending in found:
        by_hex.update(f'{ending.policy}:{ending.trial}:{ending.first_shortfall_age}:{ending.real_end.hex()}\n'.encode())
        to_the_cent.update(f'{ending.policy}:{ending.trial}:{ending.first_shortfall_age}:{ending.real_end:.2f}\n'.encode())
        failed[ending.policy] += ending.first_shortfall_age is not None
    return {'endings_sha256': by_hex.hexdigest(), 'outcomes_sha256': to_the_cent.hexdigest(),
            'fixed_failed': failed['fixed'], 'flexible_failed': failed['flexible']}


def endings_counted(old: Sequence[Ending], new: Sequence[Ending], rule: bool = False,
                    stage: str | None = None) -> dict[str, Any]:
    """Count what a stage moved in the 2,000 endings, and say whether any outcome moved.

    At a rule stage each moved first shortfall age is named with both ages, and one that came
    earlier is named again in ``earlier_shortfalls``; no move is held to the bound. At a state
    stage (``stage`` in ``STATE_STAGES``) each moved age is named, no move is held to the
    bound, and any move at all is a defect when the Example's state has no income tax.
    """
    state = stage in STATE_STAGES
    switch = stage in FUNDING_STAGES + OREGON_STAGES
    counts: Counts = (StateCounts(plans=1, untaxed=untaxed_plans()) if state
                      else OregonCounts(plans=1, stage=stage or '', oregon=oregon_plans()) if stage in OREGON_STAGES
                      else FundingCounts(plans=1, stage=stage or '') if switch
                      else RuleCounts(plans=1) if rule else Counts(plans=1))
    failing = 0
    for was, now in zip(old, new, strict=True):
        place = f'{was.policy}:{was.trial}'
        counts.amounts += 1
        if (was.policy, was.trial) != (now.policy, now.trial):
            raise ValueError('The endings of two stages are not the same paths.')
        if was.first_shortfall_age != now.first_shortfall_age:
            counts.first_shortfall_ages_moved += 1
            failing += (was.first_shortfall_age is None) != (now.first_shortfall_age is None)
            if isinstance(counts, (RuleCounts, StateCounts, FundingCounts)):
                named = f'{place}.first_shortfall_age: {was.first_shortfall_age!r} -> {now.first_shortfall_age!r}'
                counts.other_values_moved.append(named)
                if isinstance(counts, RuleCounts) and earlier(was.first_shortfall_age, now.first_shortfall_age):
                    counts.earlier_shortfalls.append(named)
            if isinstance(counts, (StateCounts, FundingCounts)):
                counts.seen(baseline.EXAMPLE, f'{place}.first_shortfall_age', was.first_shortfall_age,
                            now.first_shortfall_age, False)
        if was.real_end.hex() != now.real_end.hex():
            if isinstance(counts, (StateCounts, FundingCounts)):
                counts.seen(baseline.EXAMPLE, f'{place}.end', was.real_end.hex(), now.real_end.hex(), False)
            if isinstance(counts, StateCounts):
                ending = U3Path((max(abs(was.real_end), abs(now.real_end)),), 0, inf)
                counts.held(place, was.real_end, now.real_end, ending, 0)
            else:
                counts.move(place, was.real_end, now.real_end,
                            inf if rule or switch else BOUND * was.years * was.largest)
    counts.plans_with_a_move = int(counts.moved > 0)
    before, after = endings_digests(old), endings_digests(new)
    return {'machine': baseline.machine(), **counts.stored(), 'failing_trials_moved': failing,
            'outcome_digest_moved': before['outcomes_sha256'] != after['outcomes_sha256'],
            'before': before, 'after': after}


Figures = dict[str, Any]
Bounds = dict[str, float]
# An audited amount of a price path: ``<path>.<calendar year>:<sheet>:<column>``.
MARKET_PLACE = re.compile(r'^([^.]+)\.(\d{4}):([A-Za-z_]+):([A-Z]+)$')


def filed(stage: str) -> tuple[str, ...]:
    """Return the populations a stage's file holds moves for."""
    return RECORDED + (MARKET if STAGES.index(stage) >= STAGES.index(FILED_FROM) else ())


def _outcome(figures: Figures, bounds: Bounds, prefix: str, path: PathResult, cut_years: bool) -> None:
    """Add a path's first shortfall age, real ending balance and, if asked, its years with a cut."""
    largest = max([abs(path.opening_balance), *(abs(year.nominal_balance) for year in path.years)])
    figures[f'{prefix}.first_shortfall_age'] = path.first_failure_age
    figures[f'{prefix}.end'] = float(path.ending_balance_real).hex()
    bounds[f'{prefix}.end'] = BOUND * len(path.years) * largest
    if cut_years:
        figures[f'{prefix}.cut_years'] = sum(year.real_cut > 0 for year in path.years)


def example_inputs() -> PlanInputs:
    """Return the Example's entered inputs, checked against its recorded run settings."""
    record = baseline.read(baseline.EXAMPLE)
    inputs = saved_ledger.plan_inputs(record)
    settings = record['risk_settings']
    if (inputs.risk.pairs, inputs.risk.seed, inputs.risk.volatility.hex()) != (
            settings['pairs'], settings['seed'], settings['volatility']) or inputs.risk.vary_inflation:
        raise ValueError('The Example\'s entered run settings are not the recorded ones.')
    return inputs


def stress_paths() -> Iterator[tuple[int, PathResult]]:
    """Run the Example's 33 stress codes as the release run does, on the engine as it is now."""
    inputs = example_inputs()
    ages = plan_ages(inputs)
    base = path_model(inputs, PathSpec(0, (), (float(inputs.values[14]),) * len(ages), ages[-1], 0.0, False))
    planned = base.planned_openings(base.run(base.baseline_returns))
    for spec in tuple(path_specs(inputs, assumptions(inputs), pairs=inputs.risk.pairs))[2 * inputs.risk.pairs:]:
        yield spec.code, run_path(inputs, spec, planned if spec.flexible else None)


def household_paths(name: str) -> Iterator[tuple[str, PathResult, price_routes.Returns, tuple[float, ...]]]:
    """Run one household's six price paths through ``market.path_model``, audited, on the engine as it is now."""
    inputs = saved_ledger.plan_inputs(baseline.read(name))
    ages = plan_ages(inputs)
    mix = inputs.allocation
    generator = NativeReturnModel(RiskInputs(mix.means, mix.volatilities, mix.correlation, mix.working, mix.retirement))
    for label, returns, inflation, floor in price_routes.cases(
            ages, int(inputs.values[10]), base_returns(inputs, assumptions(inputs), ages), float(inputs.values[14]),
            generator, inputs.risk.return_basis):
        spec = PathSpec(0, tuple(returns), inflation, ages[-1], floor, False)
        yield label, path_model(inputs, spec).run(spec.returns, audit=True), returns, inflation


def market_names(population: str) -> tuple[str, ...]:
    """Return the plans of a market population: the households for the price paths, else the Example."""
    return tuple(household.name for household in baseline.households()) if population == 'price_paths' else (
        baseline.EXAMPLE,)


def market_figures(population: str, name: str) -> tuple[Figures, Bounds]:
    """Run one plan of a market population on the engine as it is now: its figures by place and each number's bound.

    A price path's audited amounts are in the order ``price_routes.entry`` digests them, and
    each is bounded by ``BOUND * year * largest`` as a base plan's are. A digest of the path
    itself is held as text: a stage that changed it would be counted as a defect.
    """
    figures: Figures = {}
    bounds: Bounds = {}
    if population == ENDINGS:
        raise ValueError('The endings are figured from their stage\'s endings: use ending_figures.')
    if population == 'stress_codes':
        for code, path in stress_paths():
            _outcome(figures, bounds, str(code), path, True)
    else:
        for label, path, returns, inflation in household_paths(name):
            figures[f'{label}.path_sha256'] = price_routes.path_digest(returns, inflation)
            largest = 0.0
            for position, year in enumerate(path.years):
                if year.audit is None:
                    raise ValueError('A price path must be audited.')
                cells = [(f'{label}.{year.year}:{sheet}:{column}', float(year.audit[sheet][column]))
                         for sheet in sorted(year.audit) for column in sorted(year.audit[sheet])]
                largest = max([largest, *(abs(value) for _, value in cells)])
                for place, value in cells:
                    figures[place], bounds[place] = value.hex(), BOUND * (position + 1) * largest
            _outcome(figures, bounds, label, path, False)
    return figures, bounds


def ending_figures(found: Sequence[Ending]) -> tuple[Figures, Bounds]:
    """Write the 2,000 endings as a market plan's figures, each ending bounded as ``endings_counted`` bounds it."""
    figures: Figures = {}
    bounds: Bounds = {}
    for ending in found:
        place = f'{ending.policy}:{ending.trial}'
        figures[f'{place}.first_shortfall_age'] = ending.first_shortfall_age
        figures[f'{place}.end'] = ending.real_end.hex()
        bounds[f'{place}.end'] = BOUND * ending.years * ending.largest
    return figures, bounds


@lru_cache(maxsize=MARKET_KEPT)
def market_at(stage: str, population: str, name: str) -> tuple[Figures, Bounds]:
    """Run one plan of a market population on the engine at a stage, kept for reuse; callers never change it."""
    if population == ENDINGS:
        return ending_figures(endings_at(stage))
    with ENGINE[stage]():
        v170_precision.forget_priced_plans()
        return market_figures(population, name)


def path_first_sales(figures: Figures) -> dict[str, tuple[int | None, int]]:
    """Return, for each path of a price-path plan, the calendar year of its first brokerage sale with a yield.

    Each path's entry is that year (``None`` when there is none) and the count of its years before it.
    """
    years: dict[str, dict[int, dict[str, Any]]] = {}
    for place, value in figures.items():
        found = MARKET_PLACE.match(place)
        if found and found.group(3) == 'Projection':
            years.setdefault(found.group(1), {}).setdefault(int(found.group(2)), {})[found.group(4)] = value
    firsts: dict[str, tuple[int | None, int]] = {}
    for label, by_year in years.items():
        ordered = sorted(by_year)
        position = first_sale([{'Projection': by_year[year]} for year in ordered])
        firsts[label] = (None, len(ordered)) if position is None else (ordered[position], position)
    return firsts


def market_compare(name: str, old: Figures, new: Figures, bounds: Bounds, counts: Counts,
                   returns_moved: list[str], values: dict[str, Any] | None = None) -> Shifts:
    """Count every difference between two stages of one market plan and return each moved number's shift.

    A moved return digest of a price path is an input that moved, named in ``returns_moved``;
    any other moved text or whole number is counted in ``counts.other_values_moved``. With
    ``RuleCounts`` no move is held to the bound, each place whose new value is not a moved
    number goes into ``values``, and a move of a price path in a year before its first sale
    with a yield (or anywhere in a path with none) is named as a defect, as is an earlier
    first shortfall. A number of no year (an ending) counts as the path's last year.
    """
    shifts: Shifts = {}
    rule = isinstance(counts, RuleCounts)
    free = rule or isinstance(counts, (StateCounts, FundingCounts))
    firsts = path_first_sales(old) if rule else {}
    frames = market_u3_paths(old, new) if isinstance(counts, StateCounts) else {}
    counts.plans += 1
    if isinstance(counts, RuleCounts):
        counts.plans_with_a_yielding_sale += sum(first is not None for first, _ in firsts.values())
        counts.years_before_the_first_sale += sum(before for _, before in firsts.values())
    for place in sorted(old.keys() | new.keys()):
        was, now = old.get(place, ABSENT), new.get(place, ABSENT)
        if baseline.is_hex(was):
            counts.amounts += 1
        if was == now:
            continue
        if isinstance(counts, RuleCounts):
            label, year = place.split('.')[0], MARKET_PLACE.match(place)
            first = firsts[label][0] if label in firsts else 0
            if label in firsts and (first is None or (year is not None and int(year.group(2)) < first)):
                counts.moved_before_first_sale.append(f'{name} {place}: {was!r} -> {now!r}')
            if place.endswith('.first_shortfall_age') and earlier(was, now):
                counts.earlier_shortfalls.append(f'{name} {place}: {was!r} -> {now!r}')
        if isinstance(counts, (StateCounts, FundingCounts)) and not place.endswith('.path_sha256'):
            counts.seen(name, place, was, now, bool(PATH_SELECTION.search(place)))
        if not (baseline.is_hex(was) and baseline.is_hex(now)):
            if place.endswith('.path_sha256') and was != ABSENT and now != ABSENT:
                returns_moved.append(f'{name} {place}: {was} -> {now}')
                continue
            if values is not None and free:
                values[place] = now
            if place.endswith('.first_shortfall_age'):
                counts.first_shortfall_ages_moved += 1
            counts.other_values_moved.append(f'{name} {place}: {was!r} -> {now!r}')
            continue
        a, b = float.fromhex(was), float.fromhex(now)
        if isinstance(counts, StateCounts):
            label = place.split('.')[0]
            counts.held(f'{name} {place}', a, b, frames[label][0], frames[label][1](place))
        else:
            counts.move(f'{name} {place}', a, b, inf if free else bounds[place])
        shifts[place] = ordinal(b) - ordinal(a)
    counts.plans_with_a_move += bool(shifts)
    if isinstance(counts, FundingCounts):
        counts.paths(name, old, new)
    return shifts


def market_u3_paths(old: Figures, new: Figures) -> dict[str, tuple[U3Path, Callable[[str], int]]]:
    """Frame each path of a market plan for U3, with a reader of a place's year on that path.

    A path is the label before the first dot. Its years are its audited calendar years in
    order, and its largest amount to date is read from the earlier stage; a place of no year
    (an ending, a first shortfall age) counts as the last year. A path with no audited year
    (an ending of the 2,000, a stress code) has one year, its largest amount the larger end.
    """
    by_label: dict[str, dict[int, float]] = {}
    for place, value in old.items():
        found = MARKET_PLACE.match(place)
        if found and baseline.is_hex(value):
            years = by_label.setdefault(found.group(1), {})
            year = int(found.group(2))
            years[year] = max(years.get(year, 0.0), abs(float.fromhex(value)))
    frames: dict[str, tuple[U3Path, Callable[[str], int]]] = {}
    moved: dict[str, list[tuple[str, bool]]] = {}
    for place in old.keys() | new.keys():
        if old.get(place, ABSENT) != new.get(place, ABSENT) and not place.endswith('.path_sha256'):
            moved.setdefault(place.split('.')[0], []).append(
                (place, bool(PATH_SELECTION.search(place)) and flipped(old.get(place, ABSENT), new.get(place, ABSENT))))
    for label, places in moved.items():
        calendar = sorted(by_label.get(label, {}))
        if calendar:
            largest, running = [], 0.0
            for year in calendar:
                running = max(running, by_label[label][year])
                largest.append(running)
        else:
            largest = [max((abs(float.fromhex(figures[place])) for figures in (old, new) for place, _ in places
                            if baseline.is_hex(figures.get(place, ABSENT))), default=0.0)]
        index = {year: position for position, year in enumerate(calendar)}

        def position_of(place: str, index: dict[int, int] = index, last: int = len(largest) - 1) -> int:
            """Return a place's year on its path; a place of no year counts as the last."""
            found = MARKET_PLACE.match(place)
            return index[int(found.group(2))] if found else last
        frames[label] = (u3_path(largest, [(position_of(place), selection) for place, selection in places]), position_of)
    return frames


def moved_figures(figures: Figures, shifts: Shifts, values: Mapping[str, Any] | None = None) -> Figures:
    """Return a market plan's figures with each named number moved by its count of doubles, and each set value set."""
    unknown = sorted(set(shifts) - set(figures))
    if unknown:
        raise ValueError(f'{len(unknown)} moves name no number, the first {unknown[0]}.')
    found = {place: from_ordinal(ordinal(float.fromhex(value)) + shifts[place]).hex() if place in shifts else value
             for place, value in figures.items()}
    for place, value in (values or {}).items():
        if value == ABSENT:
            del found[place]
        else:
            found[place] = value
    return found


def outcomes_of(figures: Figures) -> Figures:
    """Keep a market plan's outcomes: each path's ending, first shortfall age and years with a cut."""
    return {place: value for place, value in figures.items()
            if place.endswith(('.end', '.first_shortfall_age', '.cut_years'))}


def outcomes_digest(plans: Mapping[str, Figures]) -> str:
    """Digest each path's first shortfall age, ending to the cent and years with a cut: the outcomes a user reads."""
    digest = sha256()
    for name in sorted(plans):
        figures = plans[name]
        for place in sorted(place for place in figures if place.endswith('.end')):
            path = place[:-len('.end')]
            digest.update(f'{name}:{path}:{figures[path + ".first_shortfall_age"]}:{float.fromhex(figures[place]):.2f}:'
                          f'{figures.get(path + ".cut_years")}\n'.encode())
    return digest.hexdigest()


def failing_trials(found: Sequence[Ending]) -> dict[str, list[int]]:
    """Name the trials of each policy that run short."""
    failing: dict[str, list[int]] = {'fixed': [], 'flexible': []}
    for ending in found:
        if ending.first_shortfall_age is not None:
            failing[ending.policy].append(ending.trial)
    return failing


def failing_changed(old: Sequence[Ending], new: Sequence[Ending]) -> dict[str, list[str]]:
    """Name each trial that starts or stops running short, by policy and trial with both first shortfall ages."""
    found: dict[str, list[str]] = {'now_failing': [], 'no_longer_failing': []}
    for was, now in zip(old, new, strict=True):
        if (was.first_shortfall_age is None) != (now.first_shortfall_age is None):
            found['now_failing' if was.first_shortfall_age is None else 'no_longer_failing'].append(
                f'{was.policy}:{was.trial}: {was.first_shortfall_age!r} -> {now.first_shortfall_age!r}')
    return found


def audited_paths(population: str) -> Iterator[tuple[str, PathResult]]:
    """Run the Example's 2,000 release paths or its 33 stress codes, audited, on the engine as it is now."""
    inputs = example_inputs()
    ages = plan_ages(inputs)
    base = path_model(inputs, PathSpec(0, (), (float(inputs.values[14]),) * len(ages), ages[-1], 0.0, False))
    planned = base.planned_openings(base.run(base.baseline_returns))
    specs = tuple(path_specs(inputs, assumptions(inputs), pairs=inputs.risk.pairs))
    chosen = specs[:2 * inputs.risk.pairs] if population == ENDINGS else specs[2 * inputs.risk.pairs:]
    for index, spec in enumerate(chosen):
        name = (f'{"flexible" if spec.flexible else "fixed"}:{index % inputs.risk.pairs + 1}' if population == ENDINGS
                else str(spec.code))
        model = path_model(inputs, spec)
        if spec.flexible:
            yield name, model.run(spec.returns, guardrail=Guardrail(*inputs.risk.guardrail), planned_openings=planned,
                                  audit=True)
        else:
            yield name, model.run(spec.returns, audit=True)


def year_figures(year: Any) -> tuple[str, ...]:
    """Write one audited path year by hex: its balances, shortfall and cut, and every audited amount."""
    cells = tuple(f'{sheet}:{column}:{float(year.audit[sheet][column]).hex()}'
                  for sheet in sorted(year.audit) for column in sorted(year.audit[sheet]))
    return (float(year.real_balance).hex(), float(year.nominal_balance).hex(), float(year.real_shortfall).hex(),
            float(year.nominal_shortfall).hex(), float(year.real_cut).hex(), *cells)


def sale_prefix(stage: str, population: str) -> dict[str, Any]:
    """Hold the rule of a rule stage on the audited years of the 2,000 endings or the 33 stress codes.

    Each path runs audited at the stage and the one before. Every year before the path's first
    brokerage sale with a yield, read from the earlier stage, must be the same by hex in every
    audited amount, balance, shortfall and cut; a path with no such year must be the same in
    every year. Each year that differs is named.
    """
    with ENGINE[previous(stage)]():
        v170_precision.forget_priced_plans()
        old = {name: (first_sale([year.audit for year in path.years]), [year_figures(year) for year in path.years])
               for name, path in audited_paths(population)}
    with ENGINE[stage]():
        v170_precision.forget_priced_plans()
        new = {name: [year_figures(year) for year in path.years] for name, path in audited_paths(population)}
    moved: list[str] = []
    compared = with_sale = 0
    for name, (first, years) in old.items():
        with_sale += first is not None
        before = len(years) if first is None else first
        compared += before
        moved += [f'{name} year {position + 1}' for position in range(before) if years[position] != new[name][position]]
        if first is None and len(years) != len(new[name]):
            moved.append(f'{name} years: {len(years)} -> {len(new[name])}')
    return {'paths': len(old), 'paths_with_a_yielding_sale': with_sale, 'years_before_the_first_sale': compared,
            'moved_before_first_sale': {'count': len(moved), 'each': moved}}


def market_measured(stage: str, population: str, prefix: bool = True) -> tuple[dict[str, Any], dict[str, Shifts]]:
    """Measure one market population at a stage against the stage before it, plan by plan, on this machine.

    Returns the population's section and each plan's moves. The earlier stage is run with the
    later changes put back, so this measures only on the machine the market was recorded on.
    With ``prefix`` false the endings' ``sale_prefix`` (4,000 audited runs) is left out of the section.
    """
    rule = stage in RULE_STAGES
    if population == ENDINGS:
        earlier_endings, later = endings_at(previous(stage)), endings_at(stage)
        (old, bounds), (new, _) = ending_figures(earlier_endings), ending_figures(later)
        values: dict[str, Any] = {}
        shifts = market_compare(baseline.EXAMPLE, old, new, bounds, counts_for(stage), [], values)
        moves = {baseline.EXAMPLE: shifts} if shifts else {}
        found = {**endings_counted(earlier_endings, later, rule, stage),
                 'moved_by_plan': {name: len(found) for name, found in moves.items()},
                 'failing_trials': {'before': failing_trials(earlier_endings), 'after': failing_trials(later)}}
        if rule:
            for name in ('plans_with_a_yielding_sale', 'years_before_the_first_sale'):
                del found[name]
            found['failing_trials_changed'] = failing_changed(earlier_endings, later)
            if prefix:
                found['sale_prefix'] = sale_prefix(stage, population)
        if stage in VALUE_STAGES:
            if not rule:
                found['failing_trials_changed'] = failing_changed(earlier_endings, later)
            found['values_by_plan'] = {baseline.EXAMPLE: len(values)} if values else {}
            moves = {**moves, 'values': {baseline.EXAMPLE: values} if values else {}}
        return found, moves
    counts, moves, before, after, returns_moved = counts_for(stage), {}, {}, {}, []
    set_values: dict[str, dict[str, Any]] = {}
    for name in market_names(population):
        old, bounds = market_at(previous(stage), population, name)
        new, _ = market_at(stage, population, name)
        values = {}
        shifts = market_compare(name, old, new, bounds, counts, returns_moved, values)
        before[name], after[name] = (outcomes_of(figures) for figures in (old, new))
        if shifts:
            moves[name] = shifts
        if values:
            set_values[name] = values
    found = {'machine': baseline.machine(), **counts.stored(),
             'moved_by_plan': {name: len(shifts) for name, shifts in moves.items()},
             'outcomes_before_sha256': outcomes_digest(before), 'outcomes_after_sha256': outcomes_digest(after)}
    found['outcome_digest_moved'] = found['outcomes_before_sha256'] != found['outcomes_after_sha256']
    if stage in VALUE_STAGES:
        found['values_by_plan'] = {name: len(values) for name, values in set_values.items()}
    if rule:
        if population == 'stress_codes':
            for name in ('plans_with_a_yielding_sale', 'years_before_the_first_sale'):
                del found[name]
            found['sale_prefix'] = sale_prefix(stage, population)
    if stage in VALUE_STAGES:
        moves = {**moves, 'values': set_values}
    if population == 'price_paths':
        found['path_returns_moved'] = {'count': len(returns_moved), 'each': returns_moved}
    elif returns_moved:
        raise ValueError(f'{population} has no return digest, but {returns_moved[0]} moved.')
    return found, moves


def summary() -> dict[str, Any]:
    """Read the summary."""
    found: dict[str, Any] = json.loads(SUMMARY.read_text())
    return found


def file_digest(path: Path) -> str:
    """Hash a file."""
    return sha256(path.read_bytes()).hexdigest()


def section(stage: str, full: bool = False) -> dict[str, Any]:
    """Describe one stage from its file: what it is, what it is measured against and each population's counts.

    A rule stage's long named lists are kept by count unless ``full`` asks for every entry.
    """
    found: dict[str, Any] = {'what': WHAT[stage], 'against': previous(stage), 'file': stage_path(stage).name,
                             'file_sha256': file_digest(stage_path(stage))}
    if STAGES.index(stage) < STAGES.index(FILED_FROM) and market_path(stage).exists():
        found.update({'market_file': market_path(stage).name, 'market_file_sha256': file_digest(market_path(stage))})
    for population in RECORDED:
        counts, moves = counted(stage, population)
        values = stage_values(stage).get(population, {})
        found[population] = {**counts.stored(), 'moved_by_plan': {name: len(shifts) for name, shifts in moves.items()}}
        if stage in VALUE_STAGES:
            found[population]['values_by_plan'] = {name: len(set_) for name, set_ in values.items()}
        if stage in RULE_STAGES:
            found[population]['plan_tax'] = plan_tax(stage, population)
    return strip_named(found) if stage in VALUE_STAGES and not full else found


def market_defects(counts: Mapping[str, Any]) -> list[str]:
    """Name what a market population's section moved that its stage may not move.

    A rule stage's section (one with ``moved_before_first_sale``) may move outcomes: only a move
    before a path's first sale with a yield and an earlier first shortfall are defects.
    """
    if 'moved_outside_oregon' in counts:
        return counts['moved_outside_oregon'].get('each', [f'{counts["moved_outside_oregon"]["count"]} moves'])[:3]
    if 'moved_before_first_sale' in counts:
        prefix = counts.get('sale_prefix', {}).get('moved_before_first_sale', {'each': []})['each']
        return [*counts['moved_before_first_sale']['each'][:3], *prefix[:3], *counts['earlier_shortfalls']['each'][:3]]
    if 'moved_in_the_walk' in counts:
        unexplained = [entry for entry in counts['first_moves_outside_a_dollar'].get('each', [])
                       if '; cause: ' not in entry]
        return [*counts['moved_in_the_walk'].get('each', [f'{counts["moved_in_the_walk"]["count"]} moves'])[:3],
                *unexplained[:3]]
    if 'moved_without_state_tax' in counts:
        return counts['moved_without_state_tax'].get('each', [f'{counts["moved_without_state_tax"]["count"]} moves'])[:3]
    found = [f'{name} {counts[name]}' for name in ('statuses_moved', 'first_shortfall_ages_moved',
                                                    'moves_outside_the_bound', 'failing_trials_moved')
             if counts.get(name)]
    found += counts['other_values_moved'][:3]
    if counts.get('outcome_digest_moved'):
        found.append('the outcome digest')
    return found


def write(stage: str) -> None:
    """Measure a stage on the engine in this checkout and write its file and its section of the summary."""
    if stage != STAGES[-1] and stage not in FUNDING_STAGES:
        raise SystemExit(f'Only the last stage, {STAGES[-1]}, is the engine in this checkout.')
    if stage in FUNDING_STAGES and not stage_path(previous(stage)).exists():
        raise SystemExit(f'Write {previous(stage)} before {stage}: the sections of stage S4 are written in order.')
    target = stage_path(stage)
    if target.exists():
        raise SystemExit(f'{target.name} exists. Delete it in a reviewed change before measuring again.')
    recorded_on = baseline.read(baseline.EXAMPLE)['market']['machine']
    if baseline.machine() != recorded_on:
        raise SystemExit(f'The market is measured on {recorded_on}, where it was recorded, not on {baseline.machine()}.')
    moves: dict[str, Any] = {}
    set_values: dict[str, dict[str, dict[str, Any]]] = {}
    for population in RECORDED:
        moves[population], set_values[population] = {}, {}
        for name in names(population):
            counts, values = counts_for(stage), {}
            with ENGINE[stage]():
                figures = computed(population, name)
            shifts = compare(name, at_stage(population, name, previous(stage)), figures, counts, values)
            if counts.defects():
                raise SystemExit(f'{stage} moves what it may not, or moves outside the bound: '
                                 f'{counts.other_values_moved[:3]} {counts.worst_share_of_the_bound_at} '
                                 f'{getattr(counts, "moved_before_first_sale", [])[:3]} '
                                 f'{getattr(counts, "earlier_shortfalls", [])[:3]} '
                                 f'{getattr(counts, "moved_without_state_tax", [])[:3]} '
                                 f'{getattr(counts, "moved_in_the_walk", [])[:3]} '
                                 f'{getattr(counts, "moved_outside_oregon", [])[:3]}')
            if shifts:
                moves[population][name] = shifts
            if values:
                set_values[population][name] = values
    market: dict[str, dict[str, Any]] = {}
    for population in filed(stage)[len(RECORDED):]:
        market[population], filed_moves = market_measured(stage, population)
        set_values[population] = filed_moves.pop('values', {})
        moves[population] = filed_moves
        refused = market_defects(market[population])
        if refused:
            raise SystemExit(f'{stage} moves in {population} what it may not: {refused}')
    if stage in VALUE_STAGES:
        moves['values'] = set_values
    FOLDER.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(moves, sort_keys=True, separators=(',', ':')).encode()
    with target.open('xb') as raw, gzip.GzipFile(fileobj=raw, mode='wb', mtime=0, compresslevel=9) as stream:
        stream.write(payload)
    forget_runs()
    found = section(stage)
    found.update(market or {ENDINGS: endings_counted(endings_at(previous(stage)), endings_at(stage))})
    if stage in VALUE_STAGES:
        found = strip_named(found)
    stored = summary() if SUMMARY.exists() else {'schema': SCHEMA, 'bound': repr(BOUND), 'stages': {}}
    stored['stages'][stage] = found
    SUMMARY.write_text(json.dumps(stored, indent=1) + '\n')


def measured_market(stage: str) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Shifts]]]:
    """Measure every market population of a stage on this machine, refusing a stage that moves what it may not."""
    recorded_on = baseline.read(baseline.EXAMPLE)['market']['machine']
    if baseline.machine() != recorded_on:
        raise SystemExit(f'The market is measured on {recorded_on}, where it was recorded, not on {baseline.machine()}.')
    sections: dict[str, dict[str, Any]] = {}
    moves: dict[str, dict[str, Shifts]] = {}
    for population in MARKET:
        sections[population], moves[population] = market_measured(stage, population)
        refused = market_defects(sections[population])
        if refused:
            raise SystemExit(f'{stage} moves in {population} what a precision stage may not: {refused}')
    return sections, moves


def write_market(stage: str) -> None:
    """Measure the market of a stage before ``FILED_FROM`` once, and write its market file and summary sections.

    The stage's base-plan file and section must exist already; they are not changed.
    """
    if stage not in STAGES or STAGES.index(stage) >= STAGES.index(FILED_FROM):
        raise SystemExit(f'Only a stage before {FILED_FROM} has a market file; {stage} files its market in its stage file.')
    target = market_path(stage)
    if target.exists():
        raise SystemExit(f'{target.name} exists. Delete it in a reviewed change before measuring again.')
    stored = summary()
    if stage not in stored['stages']:
        raise SystemExit(f'{stage} has no section: write its stage file first.')
    sections, moves = measured_market(stage)
    payload = json.dumps(moves, sort_keys=True, separators=(',', ':')).encode()
    with target.open('xb') as raw, gzip.GzipFile(fileobj=raw, mode='wb', mtime=0, compresslevel=9) as stream:
        stream.write(payload)
    forget_runs()
    found = {name: value for name, value in stored['stages'][stage].items() if name not in MARKET}
    found.update({'market_file': target.name, 'market_file_sha256': file_digest(target)})
    found.update(sections)
    stored['stages'][stage] = found
    SUMMARY.write_text(json.dumps(stored, indent=1) + '\n')


def main() -> None:
    """Print each stage's counts, or with ``--write`` measure the last stage once."""
    parser = ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--write', metavar='STAGE', help='measure this stage on the engine in this checkout')
    parser.add_argument('--write-market', metavar='STAGE', help='measure the market of a stage before S1c once')
    parser.add_argument('--name', metavar='STAGE', help='print every flip, crossing and sign change of a rule stage')
    arguments = parser.parse_args()
    if arguments.name:
        for population, counts in named(arguments.name).items():
            for name in NAMED:
                for entry in counts[name]['each']:
                    print(f'{arguments.name} {population} {name}: {entry}')
        return
    if arguments.write:
        write(arguments.write)
    if arguments.write_market:
        write_market(arguments.write_market)
    for stage, found in summary()['stages'].items():
        for population in (*RECORDED, *(name for name in MARKET if name in found)):
            counts = found[population]
            print(f'{stage} {population}: {counts["moved"]} of {counts["amounts"]} amounts moved in '
                  f'{counts["plans_with_a_move"]} of {counts["plans"]} plans; largest {counts["largest_move"]}; '
                  f'cent flips {counts["cent_flips"]["count"]}, dollar flips {counts["dollar_flips"]["count"]}; '
                  f'zero to nonzero {counts["zero_to_nonzero"]["count"]}, nonzero to zero '
                  f'{counts["nonzero_to_zero"]["count"]}, sign changes {counts["sign_changes"]["count"]}; half a cent or more {counts["moves_of_half_a_cent_or_more"]}; '
                  f'worst share of the bound {counts["worst_share_of_the_bound"]}')
            if 'path_returns_moved' in counts:
                print(f'{stage} {population}: the returns of {counts["path_returns_moved"]["count"]} paths move in '
                      f'their last digits (input digests, each named)')
            if stage in RULE_STAGES:
                print(rule_line(stage, population, counts))
            if stage in STATE_STAGES:
                print(state_line(stage, population, counts))
            if stage in FUNDING_STAGES + OREGON_STAGES:
                print(funding_line(stage, population, counts))
            if stage in OREGON_STAGES:
                print(f'{stage} {population}: moves in a plan whose state is not Oregon '
                      f'{counts["moved_outside_oregon"]["count"]}')


def named(stage: str) -> dict[str, Any]:
    """Recount a rule stage's every named list: base plans from the files, the market on this machine."""
    found = {population: counts for population, counts in section(stage, full=True).items() if population in RECORDED}
    sections, _ = measured_market(stage)
    return {**found, **sections}


def state_line(stage: str, population: str, counts: Mapping[str, Any]) -> str:
    """Write what a state stage moved in one population: each status, age, failing trial, selection flip and digest."""
    flips = counts['selection_flips']
    parts = [f'{stage} {population}: statuses moved {counts["statuses_moved"]}, first shortfall ages moved '
             f'{counts["first_shortfall_ages_moved"]}, selection flips {flips["count"]}, requests moved by less than half a cent '
             f'{counts["requests_moved"]["count"]}, moves held to U3 '
             f'{counts["moves_held_to_u3"]} (worst share of the bound {counts["worst_share_of_the_bound"]} at '
             f'{counts["worst_share_of_the_bound_at"] or "none"}, above it {counts["moves_outside_the_bound"]}), moves '
             f'after a selection flip {counts["moves_after_a_selection_flip"]}, moves in a plan with no state income '
             f'tax {counts["moved_without_state_tax"]["count"]}']
    parts += [f'moved: {item}' for item in counts['other_values_moved']]
    parts += [f'selection flip: {item}' for item in flips.get('each', [])]
    parts += [f'request moved: {item}' for item in counts['requests_moved'].get('each', [])]
    if 'failing_trials_changed' in counts:
        changed = counts['failing_trials_changed']
        parts.append(f'failing trials now failing {changed["now_failing"]}, no longer failing {changed["no_longer_failing"]}')
    if 'before' in counts:
        parts.append(f'outcome digest moved {counts["outcome_digest_moved"]}: before {counts["before"]["outcomes_sha256"]}, '
                     f'after {counts["after"]["outcomes_sha256"]}')
    if 'outcomes_before_sha256' in counts:
        parts.append(f'outcome digest moved {counts["outcome_digest_moved"]}: before {counts["outcomes_before_sha256"]}, '
                     f'after {counts["outcomes_after_sha256"]}')
    return '\n  '.join(parts)


def funding_line(stage: str, population: str, counts: Mapping[str, Any]) -> str:
    """Write what a section of the funding switch moved in one population, each outcome named."""
    parts = [f'{stage} {population}: statuses moved {counts["statuses_moved"]}, first shortfall ages moved '
             f'{counts["first_shortfall_ages_moved"]}, selection flips {counts["selection_flips"]["count"]}, requests moved '
             f'by less than half a cent {counts["requests_moved"]["count"]}, first moves outside a dollar '
             f'{counts["first_moves_outside_a_dollar"]["count"]}, funded years inside the -1e-9 allowance '
             f'{counts["inside_the_allowance"]["count"] if "not_measured" not in counts["inside_the_allowance"] else "not measured"}, conversions dropped {counts["conversions_dropped"]["count"]}, '
             f'moves at S4c {counts["moved_in_the_walk"]["count"]}']
    parts += [f'moved: {item}' for item in counts['other_values_moved']]
    for name in ('first_moves_outside_a_dollar', 'inside_the_allowance', 'conversions_dropped', 'moved_in_the_walk'):
        parts += [f'{name}: {item}' for item in counts[name].get('each', [])]
    if 'failing_trials_changed' in counts:
        changed = counts['failing_trials_changed']
        parts.append(f'failing trials now failing {changed["now_failing"]}, no longer failing {changed["no_longer_failing"]}')
    if 'before' in counts:
        parts.append(f'outcome digest moved {counts["outcome_digest_moved"]}: before {counts["before"]["outcomes_sha256"]}, '
                     f'after {counts["after"]["outcomes_sha256"]}')
    if 'outcomes_before_sha256' in counts:
        parts.append(f'outcome digest moved {counts["outcome_digest_moved"]}: before {counts["outcomes_before_sha256"]}, '
                     f'after {counts["outcomes_after_sha256"]}')
    return '\n  '.join(parts)


def rule_line(stage: str, population: str, counts: Mapping[str, Any]) -> str:
    """Write what a rule stage moved in one population that a precision stage may not: each outcome, named."""
    prefix = counts.get('sale_prefix', {})
    parts = [f'{stage} {population}: largest relative move of a dollar or more {counts["largest_relative_move_of_a_dollar_or_more"]} '
             f'at {counts["largest_relative_move_at"]}; statuses moved {counts["statuses_moved"]}, first shortfall ages '
             f'moved {counts["first_shortfall_ages_moved"]}, earlier shortfalls {counts["earlier_shortfalls"]["count"]}, '
             f'moves before the first sale with a yield '
             f'{counts["moved_before_first_sale"]["count"] + prefix.get("moved_before_first_sale", {}).get("count", 0)}']
    if 'plans_with_a_yielding_sale' in counts:
        parts.append(f'plans or paths with a yielding sale {counts["plans_with_a_yielding_sale"]}, '
                     f'years before it {counts["years_before_the_first_sale"]}')
    if prefix:
        parts.append(f'{prefix["paths_with_a_yielding_sale"]} of {prefix["paths"]} paths sell with a yield, '
                     f'{prefix["years_before_the_first_sale"]} audited years before it unmoved')
    if counts.get('places_added'):
        parts.append(f'{counts["places_added"]} places added ({", ".join(counts["fields_added"])})')
    parts += [f'moved: {item}' for item in counts['other_values_moved']]
    if 'failing_trials_changed' in counts:
        changed = counts['failing_trials_changed']
        parts.append(f'failing trials before {counts["failing_trials"]["before"]}, after {counts["failing_trials"]["after"]}; '
                     f'now failing {changed["now_failing"]}, no longer failing {changed["no_longer_failing"]}')
    for side in ('before', 'after'):
        if side in counts:
            parts.append(f'outcome digest {side} {counts[side]["outcomes_sha256"]}')
    if 'outcomes_before_sha256' in counts:
        parts.append(f'outcome digest before {counts["outcomes_before_sha256"]}, after {counts["outcomes_after_sha256"]}')
    tax = counts.get('plan_tax')
    if tax:
        dust = tax['tax_rises_below_half_a_cent']
        parts.append(f'plan tax lower {tax["counts"]["lower"]}, same {tax["counts"]["same"]}, higher {tax["counts"]["higher"]}, '
                     f'each moved by half a cent or more; same but moved by less than half a cent: '
                     f'{", ".join(tax["same_by_less_than_half_a_cent"]) or "none"}; shortfall ages {tax["shortfall_age"]}')
        parts.append(f'years whose tax rose by half a cent or more {tax["contrary_tax_years"]}; by less than half a cent '
                     f'{dust["count"]}, by plan {dust["by_plan"]}, no cause given')
        parts += [f'tax higher in {name}: years lower {item["tax_lower_in_years"]}, higher {item["tax_higher_in_years"]}, '
                  f'last brokerage year {item["last_brokerage_year"]}, last traditional year '
                  f'{item["last_traditional_year"]}, tax rose in {item["contrary_years"]}: {item["cause"]}'
                  for name, item in tax['higher_explained'].items()]
    return '\n  '.join(parts)


if __name__ == '__main__':
    main()
