"""Record and compare the Python tax engine's state pricing before the state quote refactor.

A seeded grid of fictional tax inputs is priced for California, Florida, Texas and Kansas,
both filing statuses and several years, using the federal and state tables of a workbook
built from the current source. Every result field is stored as an exact hex float, so the
refactor must reproduce the engine bit for bit. Write the file once with ``--write``; an
existing file is never overwritten.
"""

from __future__ import annotations

import gzip
import json
import random
from argparse import ArgumentParser
from collections.abc import Iterator
from dataclasses import asdict, dataclass, is_dataclass
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

from risk_engine.california_exemption import CaliforniaExemptionPolicy
from risk_engine.tax import KansasTaxInputs, TaxInputs, TaxTables, YearTax
from risk_engine.workbook_cent_requests import funding_requirements
from state_policy import (
    CALIFORNIA_POLICY_V1, FLORIDA_POLICY, KANSAS_CANDIDATE_POLICY, KANSAS_PLANNING_POLICY, TEXAS_POLICY, StatePolicy,
)
from xlsx_read import Workbook
from fresh_risk_fixture import fresh_risk_workbook


ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / 'tests' / 'golden' / 'state_quote_v1_tax.json.gz'
SEED = 1700
CANDIDATES_PER_YEAR = 12


@dataclass(frozen=True)
class Setting:
    """One state policy, filing status, year and pair of ages to price."""

    policy: StatePolicy
    status: str
    year: int
    ages: tuple[int, int]
    dated_exemption: bool = False

    @property
    def key(self) -> str:
        """Name the setting in the stored record."""
        suffix = '-dated' if self.dated_exemption else ''
        return f'{self.policy.version}|{self.status}|{self.year}|{self.ages[0]}-{self.ages[1]}{suffix}'


def tax_cells() -> dict[str, object]:
    """Read the numeric Tax_Tables cells of a fresh build, with published tables on."""
    with Workbook(fresh_risk_workbook()) as book:
        cells: dict[str, object] = {cell.coordinate: cell.value for row in book['Tax_Tables'].iter_rows()
                                    for cell in row if type(cell.value) in (int, float)}
    cells['B219'] = 1
    return cells


def settings() -> Iterator[Setting]:
    """List every priced setting: released states, both statuses, early and late years."""
    # California is recorded under ca-individual-v1, which saved workbooks still use.
    for policy in (CALIFORNIA_POLICY_V1, FLORIDA_POLICY, TEXAS_POLICY, KANSAS_PLANNING_POLICY):
        for status in ('Single', 'MFJ'):
            for year in (2026, 2027, 2031, 2045, 2069):
                if policy is KANSAS_PLANNING_POLICY and year == 2026:
                    continue
                for ages in ((60, 58), (66, 67)):
                    yield Setting(policy, status, year, ages)
    for status in ('Single', 'MFJ'):
        for ages in ((60, 58), (66, 67)):
            yield Setting(KANSAS_CANDIDATE_POLICY, status, 2027, ages)
            yield Setting(CALIFORNIA_POLICY_V1, status, 2026, ages, dated_exemption=True)


def year_tax(tables: dict[StatePolicy, TaxTables], setting: Setting) -> YearTax:
    """Build the engine's tax year for a setting with a 3% index from 2026."""
    inflation = .03
    index = (1 + inflation) ** (setting.year - 2026)
    primary, spouse = setting.ages
    spouse = 0 if setting.status == 'Single' and setting.policy.jurisdiction == 'KS' else spouse
    exemption = None
    if setting.dated_exemption:
        seniors = int(primary >= 65) + int(setting.status == 'MFJ' and spouse >= 65)
        exemption = CaliforniaExemptionPolicy(setting.year, setting.status,
                                              personal=1 if setting.status == 'Single' else 2, senior=seniors)
    return tables[setting.policy].for_year(setting.year, inflation, index, setting.status, primary, spouse,
                                           california_exemption=exemption)


def candidates(rng: random.Random, setting: Setting, tax: YearTax) -> Iterator[tuple[TaxInputs, float, float, float]]:
    """Draw fictional incomes, draws, conversions and gains, including losses and benefits."""
    for _ in range(CANDIDATES_PER_YEAR):
        wages = rng.choice((0.0, rng.uniform(0, 420_000)))
        payroll, sdi = tax.payroll_taxes(wages * .6, wages * .4)
        fields = dict(
            ordinary_income=wages + rng.choice((0.0, rng.uniform(0, 30_000))),
            qualified_dividends=rng.uniform(0, 25_000), investment_interest=rng.uniform(0, 15_000),
            tax_exempt_interest=rng.choice((0.0, rng.uniform(0, 8_000))),
            social_security=rng.choice((0.0, rng.uniform(10_000, 70_000))),
            hsa_contribution=rng.choice((0.0, rng.uniform(0, 8_000))),
            payroll_tax=payroll, sdi=sdi,
            opening_federal_loss=rng.choice((0.0, rng.uniform(0, 40_000))),
            opening_ca_loss=rng.choice((0.0, rng.uniform(0, 40_000))) if setting.policy is CALIFORNIA_POLICY_V1 else 0.0,
        )
        if setting.policy.jurisdiction == 'KS':
            exempt = rng.choice((0.0, min(fields['ordinary_income'], 9_000.0)))
            income: TaxInputs = KansasTaxInputs(
                **fields, full_year_kansas_resident=True, standard_deduction=True,
                matches_federal_capital_basis=True, unsupported_items=(),
                federal_taxable_kansas_exempt_retirement=exempt,
                federal_taxable_us_obligation_interest=min(fields['investment_interest'], 2_000.0),
                federal_exempt_non_kansas_municipal_interest=fields['tax_exempt_interest'],
                federal_excluded_kpers_contributions=0.0,
            )
        else:
            income = TaxInputs(**fields)
        draw = rng.choice((0.0, rng.uniform(0, 250_000)))
        conversion = rng.choice((0.0, 0.0, rng.uniform(0, 120_000)))
        gain = rng.choice((0.0, rng.uniform(-60_000, 900_000), rng.uniform(900_000, 1_400_000)))
        yield income, draw, conversion, gain


def _plain(value: object) -> object:
    """Turn numbers into exact hex strings and dataclasses into dictionaries."""
    if is_dataclass(value) and not isinstance(value, type):
        record = asdict(value)
        # The recorded states read no shared-state household, so the record keeps the form it was written in.
        if isinstance(value, TaxInputs) and record.pop('household') is not None:
            raise TypeError('Cannot record a shared-state household.')
        return _plain(record)
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, Decimal):
        return f'D{value}'
    if isinstance(value, (int, float)):
        return float(value).hex()
    raise TypeError(f'Cannot record {type(value).__name__}.')


def price_all() -> dict[str, list[object]]:
    """Price every setting and candidate with the engine in this checkout."""
    cells = tax_cells()
    tables = {policy: TaxTables.from_cells(cells, state_policy=policy) for policy in (
        CALIFORNIA_POLICY_V1, FLORIDA_POLICY, TEXAS_POLICY, KANSAS_CANDIDATE_POLICY, KANSAS_PLANNING_POLICY)}
    record: dict[str, list[object]] = {}
    for setting in settings():
        # Seed by everything except the state, so matched FL and TX settings price the same inputs.
        rng = random.Random(f'{SEED}|{setting.status}|{setting.year}|{setting.ages}|{setting.dated_exemption}')
        tax = year_tax(tables, setting)
        rows: list[object] = [{'payroll': _plain(tax.payroll_taxes(90_000.0, 60_000.0))}]
        for income, draw, conversion, gain in candidates(rng, setting, tax):
            rows.append({
                'inputs': _plain((income, draw, conversion, gain)),
                'result': _plain(tax.evaluate(income, draw, conversion, gain)),
                'cash': _plain(tax.cash_tax_and_income(income, draw, conversion, gain)),
            })
        if setting.dated_exemption:
            income = TaxInputs(50_000.0, social_security=30_000.0)
            rows.append({'cutoffs': _plain(funding_requirements(tax, income, marketplace=True))})
        record[setting.key] = rows
    return record


def read() -> dict[str, list[object]]:
    """Load the stored pricing record."""
    with gzip.open(BASELINE, 'rt', encoding='utf-8') as stream:
        return json.load(stream)['settings']


def digest() -> str:
    """Hash the stored record so a change to it shows in review."""
    return sha256(BASELINE.read_bytes()).hexdigest()


def write(commit: str) -> None:
    """Store the record; refuse to replace one that exists."""
    payload = json.dumps({'source_commit': commit, 'seed': SEED, 'settings': price_all()},
                         sort_keys=True, separators=(',', ':')).encode()
    BASELINE.parent.mkdir(parents=True, exist_ok=True)
    with BASELINE.open('xb') as raw, gzip.GzipFile(filename='', fileobj=raw, mode='wb', mtime=0) as stream:
        stream.write(payload)


def main() -> None:
    """Record the baseline, or report how many priced rows differ from it."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true')
    parser.add_argument('--commit', default='')
    arguments = parser.parse_args()
    if arguments.write:
        write(arguments.commit)
        print('digest', digest())
        return
    stored, current = read(), price_all()
    moved = [key for key in stored.keys() | current.keys() if stored.get(key) != current.get(key)]
    print(f'{len(moved)} settings differ', *sorted(moved)[:20], sep='\n  ')
    raise SystemExit(1 if moved else 0)


if __name__ == '__main__':
    main()
