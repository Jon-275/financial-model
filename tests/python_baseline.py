"""Record what the v1.7.0 Python engine computes for 52 households, once, and read it back.

The record is ``tests/golden/python_v170/``: one file a household and ``MANIFEST.json``.
The households are the twelve state cases, the shipped Texas Example, the 23 audit cases and
sixteen constructed cases. The state cases all withdraw in order 1 with no conversion and no
Marketplace credit; the constructed cases add order 2, capped conversions, the credit, the
retry without a conversion, survivor years, detailed healthcare with Medicare, a later
opening year, a mortgage, a one-time expense, tax-exempt income, a 72(t) election, a
spouse who owns the accounts, a workplace Roth and a last age of 105. Six of them are there
for the brokerage account and healthcare shapes the others lack: a sale with no cost basis, a
basis above the account's value with carried federal and California losses, saving years
followed by sale years, tax-exempt interest beside a sale, sales in survivor years, an
opening year of 2030, COBRA cover, a health savings account whose owner works past the
Medicare age, and Marketplace cover for the spouse alone. All data is fictional.
The engine that wrote it is the one at ``engine_commit`` in the manifest, before any v1.8.0
engine change. A later engine must reproduce the record bit for bit; a figure that is meant
to move is a reviewed change to an expected-moves file, never a new record.

Each household file holds, with every number as a hex float:

- ``scenario``: what the v1.7.0 loader read that is not a year row: the inputs (the rows in
  ``calculated_input_rows`` came from calculated cells, the rest were entered), the one-time
  expenses, the calculated tax table (``tax_formula_cells`` names its formula cells), the
  allocation, the risk settings and the workbook's conventions.
- ``facts``: the calculated cells of the annual sheets that the engine read, by sheet, column
  and year, and the opening row's cells.
- ``recomputed``: each cell the v1.7.0 loader recomputed from inputs and found different in
  its last bits, with the loader's unrounded value. These pairs test ``saved_precision``;
  the cell is the expectation, the loader's value only the number to round.
- ``ledger``: the audited base plan, every audited field of every year.
- ``funding``: every number of every year's ``FundingResult``, tax detail included.
- ``market`` (the Texas Example only): a digest of the 2,000 market endings on the release
  route, where every path, the entered inflation rate included, is priced by ``price_path``
  as the v1.7.0 release run priced it.

Recording runs the v1.7.0 engine and nothing later. ``--write`` refuses to run unless the
``tools`` folder of the checkout is the tree named by ``ENGINE_TREE``, with no uncommitted
change. So record in a scratch checkout of the manifest's ``engine_commit`` (for example
``git worktree add --detach <folder> <engine_commit>``), never by changing this branch:

1. copy ``tests/python_baseline.py`` and the folder ``tests/golden/python_v170`` into it;
2. delete there the household files to replace (a file that exists is never overwritten);
3. run there, with LibreOffice Calc installed, one process at a time (about 5 GB each):

       PYTHONPATH=tools:tests python tests/python_baseline.py --write [--workbooks FOLDER]

4. copy the folder back and change ``MANIFEST`` in ``tests/test_python_baseline.py`` in the
   same reviewed change.

``--workbooks`` keeps each recalculated workbook in a folder and reuses the ones it finds.
"""

from __future__ import annotations

import gzip
import json
import math
import platform
import subprocess
import sys
from argparse import ArgumentParser
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, fields, is_dataclass, replace
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from types import MappingProxyType
from typing import Any

import audit_cases
import input_order
import investment_results
import shared_state_baseline as baseline
from native_capture_acceptance import prepare_trial_copy
from risk_engine import annual, scenario as scenario_module
from risk_engine.annual import PathResult
from risk_engine.funding import FundingResult
from risk_engine.native_annual import NativeAnnualModel
try:  # The v1.7.0 engine this records with has its own ``price_path``; the engine after stage S1c has none.
    from risk_engine.native_annual import price_path
except ImportError:
    from v170_price_path import price_path
from risk_engine.native_paths import NativeReturnModel
from risk_engine.paths import Guardrail, RiskInputs
from risk_engine.scenario import (
    CACHED_INPUT_ROWS, HSA_RETURN_ROWS, Allocation, Cell, Scenario, YearSnapshot, load_state_runtime_scenario,
)
from openpyxl import load_workbook
from state_policy import StatePolicy
from xlsx_read import Workbook

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / 'tests' / 'golden' / 'python_v170'
MANIFEST_FILE = 'MANIFEST.json'
WORKBOOK = ROOT / 'workbook' / 'retirement-model.xlsm'
EXAMPLE = 'texas-example'
# The ``tools`` tree of the v1.7.0 engine: the only engine that may write the record.
ENGINE_TREE = 'ab9ea2901a7259e3951a1da70fda316e0b7cb0e3'
RELEASE_ROUTE = 'release run: every path priced by price_path at the entered inflation rate'
SHEETS = ('Projection', 'Cash_Flow', 'Healthcare', 'Roth_Access')
SNAPSHOT_FIELDS = ('projection', 'cash', 'health', 'roth')
# The market stresses read these cells of every year (native_annual.py); the base plan may not.
ALSO_READ = {'Projection': ('BT', 'BU'), 'Healthcare': ('K',)}
RISK_SETTING_ROWS = range(29, 33)  # pairs, seed, volatility multiplier, inflation variation
SCHEMA = 1

# Entered on the shipped workbook's third scenario, as an audit case's inputs are.
_RETIRED = {'D11': 1, 'D12': 0, 'D13': 0, 'D31': 0, 'D32': 0, 'D33': 0, 'D34': 0, 'D35': 0, 'D52': 0, 'D53': 95}
_MARKETPLACE = {'D101': 1, 'D104': 65, 'D105': 65, 'D108': 2400, 'D109': 2400}
CONSTRUCTED: dict[str, dict[str, int | str]] = {
    # Oregon joint: order 2, capped conversion; income near the joint credit limit and the cap tiers.
    'x-or-joint-o2-conv': {**_RETIRED, 'D136': 'OR', 'D137': 'Joint', 'D8': 62, 'D9': 62, 'D10': 62,
                           'D25': 400000, 'D51': 250000, 'D26': 1600000, 'D27': 150000, 'D30': 100000,
                           'D37': 130000, 'D42': 14000, 'D43': 9000, 'D44': 50000, 'D45': 67,
                           'D47': 40000, 'D48': 2, 'D49': 150000, 'D50': 72},
    # Oregon single: order 2, conversion; income near 100,000 and the 125,000 to 145,000 tiers.
    'x-or-single-o2-conv': {**_RETIRED, 'D136': 'OR', 'D137': 'Single', 'D8': 63, 'D9': 0, 'D10': 63,
                            'D25': 150000, 'D51': 90000, 'D26': 800000, 'D27': 60000, 'D30': 40000,
                            'D37': 85000, 'D42': 9000, 'D43': 6000, 'D44': 30000, 'D45': 67,
                            'D47': 20000, 'D48': 2, 'D49': 70000, 'D50': 72},
    # Missouri joint: order 2, conversion, Marketplace cover for both until 65.
    'x-mo-joint-o2-conv-aca': {**_RETIRED, **_MARKETPLACE, 'D136': 'MO', 'D137': 'Joint', 'D8': 58, 'D9': 58,
                               'D10': 58, 'D25': 250000, 'D51': 150000, 'D26': 600000, 'D27': 100000,
                               'D30': 80000, 'D37': 62000, 'D44': 38000, 'D45': 67, 'D47': 15000, 'D48': 2,
                               'D49': 30000, 'D50': 70, 'D102': 1, 'D103': 1, 'D106': 11000, 'D107': 11000,
                               'D116': 1, 'D117': 1, 'D118': 24000, 'D119': 12000, 'D120': 12000},
    # California single, high income: order 2, large conversion; exemption credit steps, NIIT, AMT phase-out.
    'x-ca-single-high-conv': {**_RETIRED, 'D136': 'CA', 'D137': 'Single', 'D8': 62, 'D9': 0, 'D10': 62,
                              'D25': 1500000, 'D51': 600000, 'D26': 3000000, 'D27': 300000, 'D30': 200000,
                              'D37': 230000, 'D42': 14000, 'D43': 9000, 'D44': 48000, 'D45': 70,
                              'D47': 150000, 'D48': 2, 'D49': 250000, 'D50': 74},
    # Texas single early retiree on the Marketplace: order 1, small conversion; income between the cliffs.
    'x-tx-single-aca': {**_RETIRED, **_MARKETPLACE, 'D136': 'TX', 'D137': 'Single', 'D8': 56, 'D9': 0, 'D10': 56,
                        'D25': 200000, 'D51': 120000, 'D26': 700000, 'D27': 60000, 'D30': 50000,
                        'D37': 52000, 'D44': 30000, 'D45': 67, 'D47': 10000, 'D48': 1, 'D50': 64,
                        'D102': 1, 'D106': 9500, 'D116': 1, 'D119': 9000},
    # Small balances that run out while a conversion is still requested: the retry without a conversion.
    'x-or-joint-retry': {**_RETIRED, 'D136': 'OR', 'D137': 'Joint', 'D8': 62, 'D9': 62, 'D10': 62,
                         'D25': 30000, 'D51': 20000, 'D26': 150000, 'D27': 20000, 'D30': 15000,
                         'D37': 70000, 'D42': 9000, 'D43': 6000, 'D44': 30000, 'D45': 62,
                         'D47': 25000, 'D48': 1, 'D50': 74},
    'x-tx-single-retry': {**_RETIRED, 'D136': 'TX', 'D137': 'Single', 'D8': 60, 'D9': 0, 'D10': 60,
                          'D25': 20000, 'D51': 12000, 'D26': 120000, 'D27': 10000, 'D30': 8000,
                          'D37': 45000, 'D42': 8000, 'D43': 6000, 'D44': 24000, 'D45': 67,
                          'D47': 30000, 'D48': 2, 'D49': 30000, 'D50': 74},
    # Kansas couple on detailed healthcare: the spouse is uncovered for three years before Medicare, both have a
    # Medicare premium and other premiums, the lookback income starts above the first surcharge tier, and
    # the primary dies at 80, so the last 15 years are survivor years.
    'x-ks-joint-survivor-health': {**_RETIRED, 'D136': 'KS', 'D137': 'Joint', 'D8': 66, 'D9': 61, 'D10': 66,
                                   'D25': 600000, 'D51': 400000, 'D26': 2500000, 'D27': 200000, 'D30': 100000,
                                   'D37': 110000, 'D44': 60000, 'D45': 67, 'D47': 60000, 'D48': 2, 'D49': 200000,
                                   'D50': 72, 'D54': 80, 'D55': 0.6, 'D56': 0.7, 'D57': 0.6,
                                   'D101': 1, 'D102': 2, 'D103': 0, 'D104': 65, 'D105': 65, 'D106': 7000,
                                   'D107': 9000, 'D108': 2500, 'D109': 2400, 'D110': 3200, 'D111': 3000,
                                   'D112': 1800, 'D113': 1500, 'D114': 900, 'D115': 700, 'D121': 1,
                                   'D122': 330000, 'D123': 345000, 'D138': 'MFJ', 'D139': 'MFJ', 'D140': 2025,
                                   'D141': 2026},
    # Texas single who opens in 2028: healthcare prices rise faster than general prices, a mortgage ends in
    # May 2036, a one-time expense falls in 2033, and tax-exempt interest and other income are part cash.
    'x-tx-single-late-open': {'D136': 'TX', 'D137': 'Single', 'B130': 2028, 'B132': 0.045, 'D8': 50, 'D9': 0,
                              'D10': 62, 'D11': 1, 'D12': 120000, 'D25': 180000, 'D51': 120000, 'D26': 420000,
                              'D27': 60000, 'D30': 30000, 'D32': 12000, 'D33': 4000, 'D35': 5000, 'D36': 70000,
                              'D37': 62000, 'D38': 18000, 'D39': 2036, 'D40': 5, 'D42': 11000, 'D43': 7000,
                              'D44': 34000, 'D45': 67, 'D46': 6000, 'D89': 0.5, 'D52': 8000, 'D86': 0.8,
                              'D87': 63, 'D88': 70, 'D53': 92, 'A75': 'Roof', 'B75': 2033, 'C75': 25000},
    # Florida couple retiring at 53 with a 72(t) election: the spouse owns the traditional account and the
    # HSA, the opening Roth is a workplace Roth, the primary buys Marketplace cover with the credit, the
    # spouse has COBRA, and the plan runs to age 105.
    'x-fl-joint-sepp-spouse-owner': {'D136': 'FL', 'D137': 'Joint', 'D8': 50, 'D9': 48, 'D10': 53, 'D11': 2,
                                     'D12': 160000, 'D126': 0.6, 'D25': 500000, 'D51': 350000, 'D26': 1400000,
                                     'D27': 150000, 'D28': 2, 'D30': 0, 'D31': 40000, 'D32': 20000, 'D33': 6000,
                                     'D34': 7000, 'D35': 6000, 'D36': 90000, 'D37': 80000, 'D44': 52000,
                                     'D45': 67, 'D53': 105, 'D68': 1, 'D69': 0.045, 'D90': 0.6, 'D91': 0.5,
                                     'D93': 2015, 'D94': 2016, 'D95': 60, 'D96': 60, 'D97': 2,
                                     'D101': 1, 'D102': 1, 'D103': 3, 'D104': 65, 'D105': 65, 'D106': 9500,
                                     'D107': 8800, 'D108': 2400, 'D109': 2400, 'D110': 2800, 'D111': 2800,
                                     'D112': 1500, 'D113': 1500, 'D114': 600, 'D115': 600, 'D116': 1, 'D117': 0,
                                     'D118': 0, 'D119': 9000, 'D120': 0, 'D121': 2, 'D122': 150000,
                                     'D123': 150000, 'D138': 'MFJ', 'D139': 'MFJ', 'D140': 2025, 'D141': 2026},
    # Texas single whose brokerage account opens with no cost basis: the first sale is all gain, and
    # tax-exempt interest, half of it cash, is received in every sale year.
    'x-tx-single-zero-basis-exempt': {
        'D11': 1, 'D12': 0, 'D13': 0, 'D31': 0, 'D32': 0, 'D33': 0, 'D34': 0, 'D35': 0, 'D52': 0, 'D53': 95,
        'D136': 'TX', 'D137': 'Single', 'D8': 61, 'D9': 0, 'D10': 61, 'D25': 900000, 'D51': 0, 'D26': 400000,
        'D27': 50000, 'D30': 30000, 'D37': 60000, 'D42': 10000, 'D43': 7000, 'D44': 30000, 'D45': 67,
        'D46': 9000, 'D89': 0.5, 'D47': 0, 'D48': 1, 'D50': 74},
    # Oregon single who opens in 2030 with a brokerage basis above its value and a carried federal
    # capital loss: sales realize losses, and the carried loss is used over the plan.
    'x-or-single-loss-late-open': {
        'D11': 1, 'D12': 0, 'D13': 0, 'D31': 0, 'D32': 0, 'D33': 0, 'D34': 0, 'D35': 0, 'D52': 0, 'D53': 95,
        'D136': 'OR', 'D137': 'Single', 'B130': 2030, 'D8': 63, 'D9': 0, 'D10': 63, 'D25': 300000,
        'D51': 420000, 'D26': 700000, 'D27': 40000, 'D30': 20000, 'D37': 58000, 'D42': 9000, 'D43': 6000,
        'D44': 32000, 'D45': 67, 'D47': 0, 'D48': 1, 'D50': 74, 'D127': 25000},
    # California single with a brokerage basis above its value and carried federal and California
    # capital losses.
    'x-ca-single-loss-carry': {
        'D11': 1, 'D12': 0, 'D13': 0, 'D31': 0, 'D32': 0, 'D33': 0, 'D34': 0, 'D35': 0, 'D52': 0, 'D53': 95,
        'D136': 'CA', 'D137': 'Single', 'D8': 62, 'D9': 0, 'D10': 62, 'D25': 500000, 'D51': 650000,
        'D26': 900000, 'D27': 80000, 'D30': 50000, 'D37': 70000, 'D42': 11000, 'D43': 7000, 'D44': 34000,
        'D45': 67, 'D47': 0, 'D48': 1, 'D50': 74, 'D127': 40000, 'D128': 30000},
    # Kansas couple who save into the brokerage account for five working years and sell from it once
    # retired, a sale year following a deposit year; both have COBRA cover until Medicare.
    'x-ks-joint-save-cobra-sell': {
        'D136': 'KS', 'D137': 'Joint', 'D8': 52, 'D9': 50, 'D10': 58, 'D11': 2, 'D12': 210000, 'D126': 0.55,
        'D25': 350000, 'D51': 260000, 'D26': 900000, 'D27': 60000, 'D30': 30000, 'D31': 0, 'D32': 20000,
        'D33': 6000, 'D34': 0, 'D35': 0, 'D36': 95000, 'D37': 80000, 'D44': 54000, 'D45': 67, 'D47': 0,
        'D48': 1, 'D50': 74, 'D52': 0, 'D53': 95, 'D101': 1, 'D102': 3, 'D103': 3, 'D104': 65, 'D105': 65,
        'D106': 9000, 'D107': 8500, 'D108': 2400, 'D109': 2400, 'D110': 2800, 'D111': 2800, 'D112': 1500,
        'D113': 1500, 'D114': 600, 'D115': 600, 'D116': 0, 'D117': 0, 'D118': 0, 'D119': 0, 'D120': 0,
        'D121': 1, 'D122': 200000, 'D123': 205000, 'D138': 'MFJ', 'D139': 'MFJ', 'D140': 2025, 'D141': 2026},
    # Missouri couple with a large brokerage account: sales in ten years while both live, then in
    # 21 survivor years after the primary dies at 74.
    'x-mo-joint-survivor-sales': {
        'D11': 1, 'D12': 0, 'D13': 0, 'D31': 0, 'D32': 0, 'D33': 0, 'D34': 0, 'D35': 0, 'D52': 0, 'D53': 95,
        'D136': 'MO', 'D137': 'Joint', 'D8': 64, 'D9': 62, 'D10': 64, 'D25': 2600000, 'D51': 1300000,
        'D26': 600000, 'D27': 100000, 'D30': 60000, 'D37': 100000, 'D42': 13000, 'D43': 9000, 'D44': 56000,
        'D45': 67, 'D47': 0, 'D48': 1, 'D50': 74, 'D54': 74, 'D55': 0.6, 'D56': 0.7, 'D57': 0.6},
    # Florida couple on detailed healthcare: the primary owns the health savings account and works
    # past the Medicare age, so contributions stop at 65; the spouse then buys Marketplace cover with the
    # credit on the spouse-only benchmark until 65.
    'x-fl-joint-hsa-limit-aca': {
        'D136': 'FL', 'D137': 'Joint', 'D8': 62, 'D9': 57, 'D10': 66, 'D11': 1, 'D12': 150000, 'D25': 700000,
        'D51': 500000, 'D26': 900000, 'D27': 80000, 'D30': 40000, 'D31': 30000, 'D32': 15000, 'D33': 5000,
        'D34': 7000, 'D35': 0, 'D36': 90000, 'D37': 80000, 'D44': 50000, 'D45': 67, 'D47': 0, 'D48': 1,
        'D50': 74, 'D52': 0, 'D53': 95, 'D101': 1, 'D102': 3, 'D103': 1, 'D104': 65, 'D105': 65, 'D106': 9000,
        'D107': 9500, 'D108': 2400, 'D109': 2400, 'D110': 2800, 'D111': 2800, 'D112': 1500, 'D113': 1500,
        'D114': 600, 'D115': 600, 'D116': 0, 'D117': 1, 'D118': 0, 'D119': 0, 'D120': 9800, 'D121': 1,
        'D122': 160000, 'D123': 160000, 'D138': 'MFJ', 'D139': 'MFJ', 'D140': 2025, 'D141': 2026},
}

Encoded = Any
Record = dict[str, Any]


@dataclass(frozen=True)
class Household:
    """One recorded household: a state case, the shipped example, an audit case or a constructed case."""

    name: str
    kind: str
    key: str


def households() -> tuple[Household, ...]:
    """Return the 52 households in recording order."""
    states = tuple(Household(case.name, 'state', case.name) for case in baseline.CASES)
    audits = tuple(Household('audit-' + case['id'].replace('/', '-'), 'audit', case['id'])
                   for case in audit_cases.load()['cases'])
    constructed = tuple(Household(name, 'constructed', name) for name in CONSTRUCTED)
    return (*states, Household(EXAMPLE, 'example', 'workbook/retirement-model.xlsm'), *audits, *constructed)


def entered(household: Household) -> Record:
    """Say how a household's workbook is made from files in this repository, before recalculation."""
    if household.kind == 'state':
        return {'workbook': f'release source build ({baseline.OPTION})',
                'overrides': next(case for case in baseline.CASES if case.name == household.key).overrides()}
    if household.kind == 'example':
        return {'workbook': household.key, 'overrides': {}}
    inputs = (CONSTRUCTED[household.key] if household.kind == 'constructed' else
              next(case for case in audit_cases.load()['cases'] if case['id'] == household.key)['inputs'])
    return {'workbook': 'workbook/retirement-model.xlsm',
            'overrides': input_order.route_entries({'Inputs': dict(inputs)}, ordered=True) if inputs else {}}


def path(name: str) -> Path:
    """Return the stored file of a household."""
    return GOLDEN / f'{name}.json.gz'


def is_hex(value: object) -> bool:
    """Say whether a stored value is a hex float rather than text."""
    return isinstance(value, str) and value.lstrip('-').startswith('0x')


def cell(value: object) -> Encoded:
    """Store a loaded cell keeping its type: a float as hex, a whole number, text or blank."""
    if value is None or type(value) is int:
        return value
    if type(value) is float:
        if not math.isfinite(value):
            raise ValueError('A recorded cell must be finite.')
        return value.hex()
    if type(value) is str and not is_hex(value):
        return value
    raise TypeError(f'Cannot record a cell of type {type(value).__name__}.')


def uncell(value: Encoded) -> Cell:
    """Return the cell a stored value encodes."""
    return float.fromhex(value) if is_hex(value) else value


def real(value: object) -> int | float:
    """Return a whole or real number as it is; refuse anything else."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError('Expected a number.')
    return value


def unnumber(value: Encoded) -> float:
    """Return the float a stored hex value encodes; anything else is refused."""
    if not is_hex(value):
        raise ValueError('Expected a stored hex float.')
    return float.fromhex(value)


def number(value: object) -> Encoded:
    """Store a computed figure: every real number as a hex float, so 0 and 0.0 are one value.

    Text, blanks, whole-number years and ages kept as text stay as they are; an exact decimal
    is stored by its text; a tuple or a result record is stored part by part.
    """
    if value is None or isinstance(value, str):
        if is_hex(value):
            raise ValueError('Recorded text must not look like a hex float.')
        return value
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            raise ValueError('A recorded figure must be finite.')
        return float(value).hex()
    if isinstance(value, Decimal):
        return {'decimal': str(value)}
    if isinstance(value, (tuple, list)):
        return [number(item) for item in value]
    if isinstance(value, Mapping):
        return {str(key): number(item) for key, item in value.items()}
    if is_dataclass(value) and not isinstance(value, type):
        # A field that is never compared (the funding walk's counters) is a run's measure, not a figure.
        return {field.name: number(getattr(value, field.name)) for field in fields(value) if field.compare}
    raise TypeError(f'Cannot record a figure of type {type(value).__name__}.')


def count_numbers(value: Encoded) -> int:
    """Count the hex floats in a stored structure."""
    if is_hex(value):
        return 1
    if isinstance(value, Mapping):
        return sum(count_numbers(item) for item in value.values())
    if isinstance(value, list):
        return sum(count_numbers(item) for item in value)
    return 0


class _Read(dict[str, Any]):
    """A row of saved cells that remembers which columns the engine read."""

    def __init__(self, cells: Mapping[str, Any]) -> None:
        """Copy the row and start with nothing read."""
        super().__init__(cells)
        self.seen: set[str] = set()

    def __getitem__(self, key: str) -> Any:
        """Return a cell and note the read."""
        self.seen.add(key)
        return super().__getitem__(key)

    def get(self, key: str, default: Any = None) -> Any:
        """Return a cell or the default and note the read."""
        self.seen.add(key)
        return super().get(key, default)


def _tracked(snapshot: YearSnapshot) -> YearSnapshot:
    """Wrap the four saved rows of one year so that reads are noted."""
    return replace(snapshot, projection=_Read(snapshot.projection), cash=_Read(snapshot.cash),
                   health=_Read(snapshot.health), roth=_Read(snapshot.roth))


@contextmanager
def _observed(pairs: list[tuple[str, float, float]], same: list[int], seen: dict[str, Any]) -> Iterator[None]:
    """Watch the v1.7.0 loader: keep what it recomputes, its one-time expenses and its conventions."""
    matches, one_offs, model_rows = scenario_module._matches, scenario_module._one_offs, scenario_module._model_rows

    def watched_matches(actual: Cell, expected: Cell, location: str) -> None:
        """Run the loader's own comparison, then keep the pair when the last bits differ."""
        matches(actual, expected, location)
        if type(expected) is float and isinstance(actual, (int, float)) and not isinstance(actual, bool):
            if float(actual).hex() == expected.hex():
                same[0] += 1
            else:
                pairs.append((location, expected, float(actual)))

    def watched_one_offs(raw: Any) -> dict[int, float]:
        """Keep the one-time expenses by year, which the scenario does not hold."""
        seen['one_offs'] = one_offs(raw)
        return seen['one_offs']

    def watched_model_rows(*arguments: Any, **options: Any) -> tuple[YearSnapshot, ...]:
        """Keep the two workbook conventions the loader found in the headers."""
        seen['conventions'] = {name: bool(options[name]) for name in ('real_wage_growth', 'benefit_floor')}
        return model_rows(*arguments, **options)

    scenario_module._matches = watched_matches
    scenario_module._one_offs = watched_one_offs
    scenario_module._model_rows = watched_model_rows
    try:
        yield
    finally:
        scenario_module._matches = matches
        scenario_module._one_offs = one_offs
        scenario_module._model_rows = model_rows


def run(model: NativeAnnualModel) -> tuple[PathResult, list[FundingResult]]:
    """Run the audited base plan and return it with each year's funding result, in year order."""
    results: list[FundingResult] = []
    original: Callable[..., FundingResult] = annual.solve_funding

    def solve(*arguments: Any, **options: Any) -> FundingResult:
        """Call the engine's funding solver and keep what it returned."""
        result = original(*arguments, **options)
        results.append(result)
        return result

    annual.solve_funding = solve
    try:
        plan = model.run(model.baseline_returns, audit=True)
    finally:
        annual.solve_funding = original
    if len(results) != len(plan.years):
        raise ValueError('Expected one funding result for each plan year.')
    return plan, results


def ledger(plan: PathResult) -> Record:
    """Store the audited plan: every audited field of every year and the plan's summary figures."""
    years = [{'year': row.year, 'age': row.age,
              **{name: number(getattr(row, name)) for name in (
                  'real_balance', 'nominal_balance', 'real_shortfall', 'nominal_shortfall', 'real_cut')},
              'audit': number(row.audit)} for row in plan.years]
    return {'opening_balance': number(plan.opening_balance), 'real_end': number(plan.ending_balance_real),
            'first_failure_age': plan.first_failure_age, 'max_cash_shortfall': number(plan.max_cash_shortfall),
            'years': years}


def funding(plan: PathResult, results: Sequence[FundingResult]) -> list[Record]:
    """Store every number of each year's funding result, with the calendar year beside it."""
    return [{'year': row.year, **number(result)} for row, result in zip(plan.years, results, strict=True)]


def computed(model: NativeAnnualModel) -> tuple[Record, list[Record]]:
    """Run a model and return its ledger and funding results in stored form."""
    plan, results = run(model)
    return ledger(plan), funding(plan, results)


def endings_digest(endings: Iterable[tuple[str, int, PathResult]], pairs: int) -> Record:
    """Digest each path's policy, trial, first failure age and exact real ending balance, in the order given."""
    digest, failed, count = sha256(), {'fixed': 0, 'flexible': 0}, 0
    for policy, trial, result in endings:
        digest.update(f'{policy}:{trial}:{result.first_failure_age}:{result.ending_balance_real.hex()}\n'.encode())
        failed[policy] += result.first_failure_age is not None
        count += 1
    if count != 2 * pairs:
        raise ValueError('Expected one fixed and one flexible ending for each pair.')
    return {'route': RELEASE_ROUTE, 'endings': count, 'fixed_failed': failed['fixed'],
            'flexible_failed': failed['flexible'], 'endings_sha256': digest.hexdigest()}


def market(model: NativeAnnualModel, settings: Mapping[str, Any]) -> Record:
    """Digest the ending of each paired market path as the v1.7.0 release run computed it.

    The release run (``native_bootstrap.build_captures``) priced the plan through
    ``price_path`` at the entered inflation rate and ran every trial, and the guardrail's
    base plan, on that priced plan. The Example holds inflation fixed, so one priced plan
    serves all 2,000 paths.
    """
    scenario = model.scenario
    rate = scenario.inputs[14]
    priced = price_path(model, (rate,) * len(model.periods), end_age=model.ages[-1])
    base = priced.run(priced.baseline_returns)
    mix = scenario.allocation
    returns = NativeReturnModel(RiskInputs(mix.means, mix.volatilities, mix.correlation, mix.working, mix.retirement))
    flexible = {'guardrail': Guardrail(*(scenario.sequence[row] for row in (6, 7, 8))),
                'planned_openings': priced.planned_openings(base)}

    def endings() -> Iterator[tuple[str, int, PathResult]]:
        """Run each trial with fixed and then with flexible spending."""
        for trial in range(1, int(settings['pairs']) + 1):
            path_returns = returns.market_path(
                priced.ages, priced.retirement_age, int(settings['seed']), trial - 1, unnumber(settings['volatility']),
                scenario.return_basis, priced.baseline_returns, inflation=rate).returns
            yield 'fixed', trial, priced.run(path_returns)
            yield 'flexible', trial, priced.run(path_returns, **flexible)

    return endings_digest(endings(), int(settings['pairs']))


def machine() -> str:
    """Name the kind of machine: market endings use the host's exponential, so they compare only here."""
    return f'{sys.platform}-{platform.machine()}'


def _columns(rows: Sequence[_Read], sheet: str) -> list[str]:
    """Return the columns of one sheet the engine read in any year, with the stress cells."""
    seen = set(ALSO_READ.get(sheet, ())) if rows else set()
    for row in rows:
        seen |= row.seen
    return sorted(seen, key=lambda column: (len(column), column))


def capture(workbook: Path, household: Household, *, load: Callable[[Path], Scenario] = load_state_runtime_scenario,
            made: Record | None = None) -> Record:
    """Load one recalculated workbook with the v1.7.0 loader, run the engine and build its record.

    ``load`` and ``made`` serve ``tests/older_layout_baseline.py``, whose workbooks are older
    layouts that another reader of the v1.7.0 loader admits and that are built another way.
    """
    pairs: list[tuple[str, float, float]] = []
    same = [0]
    seen: dict[str, Any] = {}
    with _observed(pairs, same, seen):
        loaded = load(workbook)
    opening = {name: _Read(getattr(loaded, f'opening_{name}')) for name in SNAPSHOT_FIELDS}
    tracked = replace(loaded, years=tuple(_tracked(year) for year in loaded.years),
                      opening_projection=opening['projection'], opening_cash=opening['cash'],
                      opening_health=opening['health'], opening_roth=opening['roth'])
    model = NativeAnnualModel(tracked)
    plan_ledger, plan_funding = computed(model)
    facts: Record = {'rows': [year.row for year in tracked.years], 'calendar': [year.year for year in tracked.years],
                     'opening': {}, 'years': {}}
    for sheet, name in zip(SHEETS, SNAPSHOT_FIELDS):
        facts['opening'][sheet] = {column: cell(opening[name][column])
                                   for column in _columns([opening[name]], '')}
        rows = [getattr(year, name) for year in tracked.years]
        facts['years'][sheet] = {column: [cell(dict.get(row, column)) for row in rows]
                                 for column in _columns(rows, sheet)}
    raw = load_workbook(workbook, read_only=True, keep_links=False)
    try:
        tax_formulas = sorted(
            item.coordinate for row in raw['Tax_Tables'].iter_rows(max_row=scenario_module.TAX_TABLE_LAST_ROW, max_col=8)
            for item in row if item.data_type == 'f')
    finally:
        raw.close()
    settings = None
    if household.kind == 'example':
        with Workbook(workbook) as saved:
            pairs_count, seed, volatility, vary = (saved['Risk_Settings'][f'B{row}'].value for row in RISK_SETTING_ROWS)
        if vary:
            raise ValueError('The recorded example holds inflation fixed.')
        settings = {'pairs': int(real(pairs_count)), 'seed': int(real(seed)),
                    'volatility': cell(float(real(volatility)))}
    calculated_rows = sorted(row for row in {*CACHED_INPUT_ROWS, *HSA_RETURN_ROWS, *investment_results.CELLS}
                             if row in loaded.inputs)
    record: Record = {
        'schema': SCHEMA, 'household': household.name, 'kind': household.kind, 'key': household.key,
        'entered': entered(household) if made is None else made,
        'input_digest': loaded.digest,
        'scenario': {
            'selected': loaded.selected,
            'inputs': {str(row): cell(value) for row, value in loaded.inputs.items()},
            'calculated_input_rows': calculated_rows,
            'one_offs': {str(year): cell(value) for year, value in seen['one_offs'].items()},
            'conventions': seen['conventions'],
            'tax': {address: cell(value) for address, value in loaded.tax.items()},
            'tax_formula_cells': [address for address in tax_formulas if address in loaded.tax],
            'allocation': number(loaded.allocation),
            'sequence': {str(row): cell(value) for row, value in loaded.sequence.items()},
            'stress_returns': [cell(value) for value in loaded.stress_returns],
            'return_basis': loaded.return_basis,
            'retained_investment_basis': loaded.retained_investment_basis,
            'state_policy': asdict(loaded.state_policy),
            'state_pilot': loaded.state_pilot, 'state_filing': loaded.state_filing,
        },
        'facts': facts,
        'recomputed': {'identical': same[0],
                       'different': [[location, value.hex(), saved.hex()] for location, value, saved in pairs]},
        'ledger': plan_ledger, 'funding': plan_funding,
    }
    if settings is not None:
        record['risk_settings'] = settings
        record['market'] = {'machine': machine(), **market(NativeAnnualModel(loaded), settings)}
    return record


def scenario_from(record: Mapping[str, Any]) -> Scenario:
    """Rebuild the scenario the v1.7.0 loader produced, holding only the cells the engine read."""
    stored, facts = record['scenario'], record['facts']
    mix = stored['allocation']

    def matrix(rows: Sequence[Sequence[str]]) -> tuple[tuple[float, ...], ...]:
        """Return a stored table of hex floats as tuples."""
        return tuple(tuple(float.fromhex(value) for value in row) for row in rows)

    def vector(values: Sequence[str]) -> tuple[float, ...]:
        """Return a stored list of hex floats as a tuple."""
        return tuple(float.fromhex(value) for value in values)

    allocation = Allocation(
        tuple(mix['asset_names']), vector(mix['means']), vector(mix['volatilities']),
        vector(mix['ordinary_yields']), vector(mix['qualified_yields']), matrix(mix['correlation']),
        matrix(mix['working']), matrix(mix['retirement']))
    def row(cells: Mapping[str, Encoded]) -> Mapping[str, Cell]:
        """Return one stored row of cells as a read-only mapping."""
        return MappingProxyType({column: uncell(value) for column, value in cells.items()})

    def year_row(sheet: str, position: int) -> Mapping[str, Cell]:
        """Return one year's stored cells of one sheet."""
        return row({column: values[position] for column, values in facts['years'][sheet].items()})

    projection, cash, health, roth = (row(facts['opening'][sheet]) for sheet in SHEETS)
    years = tuple(
        YearSnapshot(number_of_row, year, *(year_row(sheet, position) for sheet in SHEETS))
        for position, (number_of_row, year) in enumerate(zip(facts['rows'], facts['calendar'], strict=True)))
    return Scenario(
        selected=stored['selected'],
        inputs=MappingProxyType({int(key): uncell(value) for key, value in stored['inputs'].items()}),
        tax=MappingProxyType({address: uncell(value) for address, value in stored['tax'].items()}),
        allocation=allocation,
        sequence=MappingProxyType({int(key): real(uncell(value)) for key, value in stored['sequence'].items()}),
        stress_returns=vector(stored['stress_returns']), return_basis=stored['return_basis'],
        opening_projection=projection, opening_cash=cash, opening_health=health, opening_roth=roth,
        years=years, digest=record['input_digest'], workbook_sha256='',
        retained_investment_basis=stored['retained_investment_basis'],
        state_policy=StatePolicy(**stored['state_policy']), state_pilot=stored['state_pilot'],
        state_filing=stored['state_filing'])


def read(name: str, folder: Path | None = None) -> Record:
    """Load a stored household."""
    with gzip.open((folder or GOLDEN) / f'{name}.json.gz', 'rt', encoding='utf-8') as stream:
        return json.load(stream)


def write(record: Mapping[str, Any], folder: Path | None = None) -> Path:
    """Store a new household file; refuse to replace one that exists."""
    target = (folder or GOLDEN) / f'{record["household"]}.json.gz'
    if target.exists():
        raise FileExistsError(f'{target.name} exists. Delete it in a reviewed change before recording again.')
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(record, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    with target.open('xb') as raw, gzip.GzipFile(fileobj=raw, mode='wb', mtime=0, compresslevel=9) as stream:
        stream.write(payload)
    return target


def counts(record: Mapping[str, Any]) -> dict[str, int]:
    """Count what one household file holds."""
    facts = record['facts']
    opening = sum(1 for cells in facts['opening'].values() for value in cells.values() if value is not None)
    annual_cells = sum(1 for columns in facts['years'].values() for values in columns.values()
                       for value in values if value is not None)
    return {
        'years': len(facts['rows']),
        'fact_cells': opening + annual_cells,
        'scenario_cells': len(record['scenario']['inputs']) + len(record['scenario']['tax']),
        'recomputed_identical': record['recomputed']['identical'],
        'recomputed_different': len(record['recomputed']['different']),
        'ledger_numbers': count_numbers(record['ledger']),
        'funding_numbers': count_numbers(record['funding']),
    }


def manifest(engine_commit: str, tools_tree: str, folder: Path | None = None) -> Record:
    """Describe the stored record: who wrote it, each file's hash and counts, and the totals."""
    folder = folder or GOLDEN
    entries = []
    for household in households():
        record = read(household.name, folder)
        entries.append({'household': household.name, 'kind': household.kind, 'key': household.key,
                        'sha256': sha256((folder / f'{household.name}.json.gz').read_bytes()).hexdigest(),
                        'input_digest': record['input_digest'], **counts(record)})
    names = [name for name in entries[0] if name not in ('household', 'kind', 'key', 'sha256', 'input_digest')]
    return {
        'schema': SCHEMA, 'baseline': 'v1.7.0', 'engine_commit': engine_commit, 'tools_tree': tools_tree,
        'recorded_on': {'machine': machine(), 'python': platform.python_version()},
        'regenerate': ('In a scratch checkout of engine_commit (git worktree add --detach), never on a working '
                       'branch: copy in tests/python_baseline.py and tests/golden/python_v170, delete the household '
                       'files to replace, and run "PYTHONPATH=tools:tests python tests/python_baseline.py --write" '
                       'with LibreOffice Calc installed. The recorder refuses any other tools tree. Copy the folder '
                       'back and update MANIFEST in tests/test_python_baseline.py in the same change.'),
        'households': entries,
        'totals': {'households': len(entries), **{name: sum(entry[name] for entry in entries) for name in names}},
    }


def manifest_digest(folder: Path | None = None) -> str:
    """Hash the manifest file, which names the hash of every household file."""
    return sha256(((folder or GOLDEN) / MANIFEST_FILE).read_bytes()).hexdigest()


def _git(*arguments: str) -> str:
    """Return one line from git about this checkout."""
    return subprocess.run(['git', '-C', str(ROOT), *arguments], check=True, capture_output=True, text=True).stdout.strip()


def calculated(selected: Sequence[Household], keep: Path | None) -> Iterator[tuple[Household, Path]]:
    """Yield each household's recalculated workbook, one Calc process at a time, reusing kept files."""
    record = audit_cases.load()
    audit_cases.identify(record, WORKBOOK)
    cases = {case['id']: case for case in record['cases']}
    states = {case.name: case for case in baseline.CASES}
    with TemporaryDirectory(prefix='python-baseline-') as temporary:
        work = Path(temporary)
        source: Path | None = None
        clean: Path | None = None
        for household in selected:
            kept = None if keep is None else keep / f'{household.name}.xlsx'
            if household.kind == 'example' or (household.kind == 'audit' and not cases[household.key]['recalculate']):
                yield household, WORKBOOK
                continue
            if kept is not None and kept.is_file():
                yield household, kept
                continue
            if household.kind == 'state':
                source = source or baseline.build_source(work / 'build')
                saved = baseline.recalculate_case(source, states[household.key], work)
            else:
                if clean is None:
                    clean = work / 'clean.xlsx'
                    prepare_trial_copy(WORKBOOK, clean)
                case = cases[household.key] if household.kind == 'audit' else {
                    'id': household.key, 'inputs': CONSTRUCTED[household.key]}
                saved = audit_cases.calculate(case, clean, work)
            if kept is not None:
                kept.parent.mkdir(parents=True, exist_ok=True)
                copyfile(saved, kept)
                saved = kept
            yield household, saved


def refusal(tools_tree: str, uncommitted: str) -> str | None:
    """Say why this checkout may not write the record, or ``None`` when it is the v1.7.0 engine, unchanged."""
    if tools_tree != ENGINE_TREE:
        return (f'Record only with the v1.7.0 engine: this checkout\'s tools tree is {tools_tree}, the record\'s is '
                f'{ENGINE_TREE}. Use a scratch checkout of the manifest\'s engine_commit.')
    if uncommitted:
        return 'Record from a checkout whose tools/ folder has no uncommitted change.'
    return None


def main() -> None:
    """Record the households that have no stored file, then write the manifest."""
    parser = ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--write', action='store_true', help='record households that have no stored file')
    parser.add_argument('--workbooks', type=Path, help='keep and reuse recalculated workbooks in this folder')
    arguments = parser.parse_args()
    if not arguments.write:
        for entry in json.loads((GOLDEN / MANIFEST_FILE).read_text())['households']:
            print(entry['household'], entry['years'], entry['ledger_numbers'], entry['funding_numbers'])
        print('manifest', manifest_digest())
        return
    refused = refusal(_git('rev-parse', 'HEAD:tools'), _git('status', '--porcelain', '--', 'tools'))
    if refused:
        raise SystemExit(refused)
    missing = [household for household in households() if not path(household.name).exists()]
    for household, workbook in calculated(missing, arguments.workbooks):
        print('wrote', write(capture(workbook, household)).name, flush=True)
    target = GOLDEN / MANIFEST_FILE
    if missing or not target.exists():
        target.write_text(json.dumps(manifest(_git('rev-parse', 'HEAD'), _git('rev-parse', 'HEAD:tools')), indent=1) + '\n')
    print('manifest', manifest_digest())


if __name__ == '__main__':
    main()
