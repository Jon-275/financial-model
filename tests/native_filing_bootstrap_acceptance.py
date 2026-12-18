"""Check the independent comparator on a disposable guarded v3 draft."""

import argparse
from collections.abc import Callable
from hashlib import sha256
import json
from pathlib import Path
from re import fullmatch
from shutil import which
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from lxml import etree

from fresh_risk_fixture import fresh_risk_workbook
from irmaa_return_history_acceptance import COMMON, build
from native_bootstrap import MarketTapeReceipt, _read_plan, compare_filing_candidate, read_filing_candidate
from native_capture import CAPACITY, FIRST, LAST, SHEET, SIGNATURE
from native_funding_paths import DATA_SHEET, FIRST_ROW, LAST_ROW
from risk_engine.annual import reconcile
from risk_engine.native_annual import NativeAnnualModel
from risk_engine.paths import ReturnPath
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import q, sheet_parts
from xlsx_values import write_values


def prepare(draft: Path, path: Path, choices: dict[str, object], *, pairs: int = 100) -> None:
    """Preserve the full annual solver grid for stress ages not active in the base plan."""
    prepare_xlsx(draft, path, {
        'Inputs': {'B4': 1, 'B130': 2026, **{f'D{row}': value for row, value in COMMON.items()}, **choices},
        'Risk_Trials': {'B3': 0},
        'Risk_Settings': {'B29': pairs, 'B31': int(pairs == CAPACITY)},
    })


def stale_saved_status(source: Path, target: Path) -> None:
    """Change a selected status cache without changing the matching literal or formula."""
    with ZipFile(source) as original, ZipFile(target, 'x') as changed:
        part = sheet_parts(original)['Inputs']
        for member in original.infolist():
            payload = original.read(member)
            if member.filename == part:
                sheet = etree.fromstring(payload)
                cell = sheet.find(f".//{q('c')}[@r='B139']")
                assert cell.find(q('f')) is not None
                cell.set('t', 'str')
                cell.find(q('v')).text = 'MFJ'
                payload = etree.tostring(sheet, encoding='UTF-8', xml_declaration=True)
            changed.writestr(member, payload)


def reject(action: Callable[[], object], message: str) -> None:
    """Require a failure naming the input or guard that makes comparison unsafe."""
    try:
        action()
    except ValueError as error:
        assert message in str(error), (message, str(error))
    else:
        raise AssertionError(f'Expected rejection containing {message!r}')


def verify_report(source: Path, output: Path, original_digest: str, *, pairs: int, end_age: int) -> None:
    """Require all expected trial IDs and a hashed context with no capture date."""
    result = json.loads(output.read_text())
    assert result['source_sha256'] == sha256(source.read_bytes()).hexdigest() == original_digest
    assert result['paired_paths'] == pairs and result['trial_count'] == 2 * pairs + 33
    assert result['base_end_age'] == end_age and result['stress_end_age'] == 105
    assert result['base_years'] == end_age - 62
    # The years from the first brokerage sale with a yield are counted as known H2 differences, not compared.
    assert result['base_values_compared'] + result['base_known_h2_values'] == 96 * (end_age - 62)
    assert result['base_known_h2_years'] * 96 == result['base_known_h2_values']
    # Until unit K-5 the base years are held to the engine under the workbook's own cent requests, and what
    # the whole-dollar walk moves is counted over every audited value of every base year.
    assert result['base_held_to'] == 'cent requests'
    assert result['base_known_walk_values'] == 96 * (end_age - 62)
    assert type(result['base_known_walk_values_differing']) is int
    assert 0 <= result['base_known_walk_values_differing'] <= result['base_known_walk_values']
    assert (result['base_known_walk_max_difference'] > 0.01) == (result['base_known_walk_values_differing'] > 0)
    # The stress years past the plan's last age are computed from entered inputs with no second
    # recalculation, so none is compared with Calc: the receipt says zero and counts those years
    # (codes 2203, 2204 and 2205 run to ages 100, 105 and 105).
    assert result['stress_values_compared'] == 0
    assert result['stress_years_not_reconciled'] == sum(max(0, age - end_age) for age in (100, 105, 105))
    for key in ('return_tape_sha256', 'inflation_tape_sha256'):
        assert fullmatch(r'[0-9a-f]{64}', result[key]), key
    context = result['context_sha256']
    assert len(context) == 64 and 'native-risk-v3|' not in output.read_text()
    trials = result['cells'][SHEET]
    ids = [*range(1, pairs + 1), *range(1001, 1001 + pairs),
           *range(2001, 2014), *range(2101, 2114), *range(2201, 2208)]
    for row, trial in enumerate(ids, FIRST):
        assert trials[f'A{row}'] == trial
        assert trials[f'B{row}'] == trials[f'{SIGNATURE}{row}'] == context
        assert f'AB{row}' not in trials
    funding = result['cells'][DATA_SHEET]
    funding_ids = {funding[f'A{row}'] for row in range(FIRST_ROW, LAST_ROW + 1)}
    assert len(funding_ids) == 3 and funding_ids.issubset(range(1, pairs + 1))


# The receipt's base fields and the reconcile figure each one carries.
BASE_FIELDS = ('years', 'values_compared', 'first_yielding_sale_year', 'known_h2_years', 'known_h2_values',
               'known_h2_values_differing', 'held_to', 'known_walk_values', 'known_walk_values_differing',
               'known_walk_max_difference')


def verify_base_fields(result: dict[str, object], saved: Path) -> None:
    """Reconcile the same plan here and require each base field of the receipt to be that figure."""
    candidate = read_filing_candidate(saved)
    assert candidate.scenario.digest == result['scenario_digest']
    model = NativeAnnualModel(candidate.scenario)
    found = reconcile(model, model.run(model.baseline_returns, audit=True))
    for name in BASE_FIELDS:
        assert type(result[f'base_{name}']) is type(found[name]) and result[f'base_{name}'] == found[name], (
            name, result[f'base_{name}'], found[name])
    print(f'PASS {len(BASE_FIELDS)} base fields equal a second reconciliation of the same plan: '
          f'{found["values_compared"]:,} values held, H2 {found["known_h2_values_differing"]:,} of '
          f'{found["known_h2_values"]:,} differ, the walk moves {found["known_walk_values_differing"]:,} of '
          f'{found["known_walk_values"]:,} (largest {found["known_walk_max_difference"]:.2f}).', flush=True)


def verify(draft: Path, root: Path, office: str, pairs: int = 100) -> None:
    """Reconcile the expected results and exercise freshness and horizon failures."""
    source, output = root / 'candidate.xlsx', root / 'expected.json'
    end_age = 95 if pairs == CAPACITY else 66
    prepare(draft, source, {'D53': end_age}, pairs=pairs)
    digest = sha256(source.read_bytes()).hexdigest()
    recorded: list[tuple[int, int]] = []
    original_record = MarketTapeReceipt.record

    def capture(receipt: MarketTapeReceipt, index: int, code: int,
                prices: tuple[tuple[int, float], ...], returns: ReturnPath) -> None:
        """Observe the actual marked capture calls, then hash their values."""
        recorded.append((index, code))
        final_age = max(end_age, 100 if code == 2203 else 105 if code in (2204, 2205) else end_age)
        assert tuple(year for year, _ in prices) == tuple(range(2027, 2027 + final_age - 62))
        original_record(receipt, index, code, prices, returns)

    with patch.object(MarketTapeReceipt, 'record', capture):
        compare_filing_candidate(source, output, office, 600)
    verify_report(source, output, digest, pairs=pairs, end_age=end_age)
    report = json.loads(output.read_text())
    assert sorted(recorded) == [(index, report['cells'][SHEET][f'A{FIRST + index}'])
                                for index in range(2 * pairs + 33)]
    print(f'PASS {2 * pairs + 33:,} expected trials and three funding paths. Input workbook unchanged.', flush=True)

    calculated = root / 'calculated'
    calculated.mkdir()
    saved = recalculate(source, calculated, root / 'saved-profile', office, 600)
    assert read_filing_candidate(saved).filing_identity == ('Single', 'MFJ', 'Single', 2025, 2026)
    verify_base_fields(report, saved)
    reject(lambda: _read_plan(saved), 'Build the native template')
    reject(lambda: read_filing_candidate(fresh_risk_workbook()), 'v3 filing candidate')
    stale = root / 'stale.xlsx'
    stale_saved_status(saved, stale)
    reject(lambda: read_filing_candidate(stale), 'saved filing value differs')
    captured = root / 'captured.xlsx'
    write_values(saved, captured, {SHEET: {f'{SIGNATURE}{LAST}': 'prior signed result'}})
    reject(lambda: read_filing_candidate(captured), 'empty market result areas')
    print('PASS stale identity, old schema, captured row and ordinary bootstrap refusals.', flush=True)

    short = root / 'short.xlsx'
    prepare(draft, short, {'D53': 63, 'D104': 64, 'D139': None})
    missing = root / 'absent.json'
    reject(lambda: compare_filing_candidate(short, missing, office, 600), 'opening-year return')
    assert not missing.exists()
    print('PASS missing history needed only by the extended calendar. No receipt written.', flush=True)


def main() -> None:
    """Run the independent comparator checks on an authored, unbootstrapped workbook."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('draft', nargs='?', type=Path, help='Workbook generated with --test-single-native-identity')
    parser.add_argument('--pairs', type=int, choices=(100, CAPACITY), default=100)
    args = parser.parse_args()
    office = which('soffice')
    if office is None:
        parser.error('LibreOffice Calc is required.')
    with TemporaryDirectory() as directory:
        root = Path(directory)
        verify(args.draft or build(root, mode='--test-single-native-identity'), root, office, args.pairs)


if __name__ == '__main__':
    main()
