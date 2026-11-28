"""Compare a disposable Single v3 Mac save with its independent result."""

from argparse import ArgumentParser
from itertools import combinations
from json import loads
from pathlib import Path
from sys import path

path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from filing_risk_identity import FILING_NATIVE_SCHEMA, FILING_ROWS
from filing_risk_identity import read_selected_filing_identity, validate_native_filing_context
from native_capture_acceptance import compare_rows
from native_excel_acceptance import compare_restoration, funding, positions, same, same_saved_value, trials, value
from xlsx_read import Workbook


CAPTURE_RANGES = (
    (trials.SHEET, trials.FIRST, trials.LAST, trials.SIGNATURE_COLUMN),
    (funding.DATA_SHEET, funding.FIRST_ROW, funding.LAST_ROW, funding.SIGNATURE_COLUMN),
)


def _match(cell: str, actual: object, expected: object) -> None:
    """Identify a discrepancy without printing any workbook values."""
    if actual != expected:
        raise AssertionError(f'{cell} differs from the expected desktop state.')


def compare(reference: Path, desktop: Path) -> int:
    """Reconcile each capture to an independent result and the native filing record."""
    expected = loads(reference.read_text())
    _match('Comparison schema', expected['schema'], 'filing-candidate-comparison-v1')
    pairs = expected['paired_paths']
    if type(pairs) is not int or pairs not in (100, trials.CAPACITY):
        raise AssertionError('The comparison needs 100 or 1,000 paired paths.')
    _match('Outcomes', expected['trial_count'], 2 * pairs + 33)
    _match('Seed', expected['seed'], 2026)
    with Workbook(desktop) as book:
        results, market, inputs, tables = (book[name] for name in ('Risk_Data', 'Market_Paths', 'Inputs', 'Tax_Tables'))
        for address, target in {
            'Z1': 'current', 'Z2': FILING_NATIVE_SCHEMA, 'Z5': 'current', 'Z6': 'complete',
            'Z10': pairs, 'Z11': 2026, 'AB3': 2 * pairs + 33,
        }.items():
            _match(f'Risk_Data!{address}', results[address].value, target)
        stamp = results['Z7'].value
        if type(stamp) not in (int, float) or stamp <= 0:
            raise AssertionError('Risk_Data!Z7 needs a completed run time.')
        record = results['Z8'].value
        _match('Market_Paths!BB3', market['BB3'].value, record)
        selection = ('B4', *(f'{col}{row}' for row in FILING_ROWS for col in 'BDEF'))
        raw = {address: '=' + inputs[address].formula if inputs[address].formula is not None else inputs[address].value
               for address in selection}
        cached = {address: inputs[address].value for address in selection if address.startswith('B')}
        identity = read_selected_filing_identity(raw, cached)
        _match('Active filing history', identity.values, ('Single', 'MFJ', 'Single', 2025, 2026))
        validate_native_filing_context(results['Z2'].value, record, filing_identity=identity,
                                       raw_tables={address: tables[address].value for address in ('A268', 'B268')})

        compare_count = 0
        for name, first, last, signature in CAPTURE_RANGES:
            sheet = book[name]
            expected_cells = expected['cells'][name]
            if name == trials.SHEET:
                for row in range(first, first + expected['trial_count']):
                    stamp = value(sheet, row, 28)
                    if type(stamp) not in (int, float) or not 0 < stamp < 2958466 or stamp != int(stamp):
                        raise AssertionError(f'{name}!AB{row} needs a captured refresh date.')
            actual_cells = {
                cell.coordinate: cell.value
                for row, cells in sheet.rows.items() if first <= row <= last
                for column, cell in cells.items()
                if column <= signature and cell.value not in (None, '') and
                not (name == trials.SHEET and column == 28)
            }
            active = {address: target for address, target in expected_cells.items() if target not in (None, '')}
            _match(f'{name} capture addresses', actual_cells.keys(), active.keys())
            for address, target in active.items():
                # Spreadsheet apps can encode calculated numeric text differently.
                # Every stored native record must equal the full native record.
                target = record if target == expected['context_sha256'] else target
                if not same(actual_cells[address], target):
                    raise AssertionError(f'{name}!{address} differs from the independent comparison.')
            compare_count += len(active)
    return compare_count


def compare_retained(reference: Path, desktop: Path) -> int:
    """Prove a stale or invalid edit preserved the prior completed batch."""
    with Workbook(reference) as before, Workbook(desktop) as after:
        _match('Prior risk result', before['Risk_Data']['Z1'].value, 'current')
        if after['Risk_Data']['Z1'].value not in ('stale', 'invalid'):
            raise AssertionError('The edited workbook must suppress its prior result.')
        for address in ('Z2', 'Z4', 'Z6', 'Z7', 'Z8', 'Z9', 'Z10', 'Z11', 'AB3'):
            _match(f'Risk_Data!{address}', after['Risk_Data'][address].value, before['Risk_Data'][address].value)
        count = 0
        for name, first, last, signature in CAPTURE_RANGES:
            prior, observed = before[name], after[name]
            for row in range(first, last + 1):
                for column in range(1, signature + 1):
                    if not same_saved_value(value(prior, row, column), value(observed, row, column)):
                        raise AssertionError(f'{name} row {row}, column {column} changed the prior batch.')
                count += signature
    return count


def _compare_retry_inspection(recovered: Workbook, selector: int) -> None:
    """Check the recalculated trial and funding detail against their saved captures."""
    trial_sheet = recovered[trials.SHEET]
    trial_row = positions(recovered).get(selector)
    if trial_row is None:
        raise AssertionError('The retry is missing the selected trial.')
    compare_rows(trial_sheet, trial_sheet, trials.FIRST - 1, trial_row, trials.SIGNATURE_COLUMN,
                 selector, refresh_date=True)

    paths = recovered[funding.DATA_SHEET]
    ranked = [row for row in range(funding.FIRST_ROW, funding.LAST_ROW + 1) if value(paths, row, 1) == selector]
    if len(ranked) != 1:
        raise AssertionError('Select one of the three ranked trials to check its full funding detail.')
    compare_rows(paths, paths, funding.CURRENT_ROW, ranked[0], funding.SIGNATURE_COLUMN, selector, first=2)


def compare_recovery(reference: Path, before: Path, cancelled: Path, retry: Path) -> int:
    """Check saved cancellation, retained results and a fresh successful retry."""
    if any(left.samefile(right) for left, right in combinations((before, cancelled, retry), 2)):
        raise AssertionError('Use three separate desktop saves for the recovery exercise.')
    compare(reference, before)
    with Workbook(before) as prior, Workbook(cancelled) as stopped, Workbook(retry) as recovered:
        result = stopped['Risk_Data']
        for address in ('Z1', 'Z6'):
            _match(f'Risk_Data!{address}', result[address].value, 'cancelled')
        _match('Cancellation explanation', result['Z9'].value, 'Run cancelled. No new results were published.')
        for address in ('Z2', 'Z4', 'Z5'):
            _match(f'Risk_Data!{address}', result[address].value, prior['Risk_Data'][address].value)
        cancelled_status = 'Run cancelled. Choose Run market risk to try again.'
        for name, status, hidden in (
            ('Risk Results', 'B3', ('B7', 'F7', 'F13')),
            ('Summary', 'K22', ('F12', 'K24')),
        ):
            sheet = stopped[name]
            _match(f'{name}!{status}', sheet[status].value, cancelled_status)
            for address in hidden:
                if sheet[address].value not in (None, ''):
                    raise AssertionError(f'{name}!{address} still displays the previous batch.')
        selector = prior[trials.SHEET]['B3'].value
        if type(selector) not in (int, float) or not float(selector).is_integer() or selector <= 0:
            raise AssertionError('Select a completed trial before testing cancellation.')
        if not same_saved_value(recovered[trials.SHEET]['B3'].value, selector):
            raise AssertionError('The retry inspection selector differs from the prior trial.')
        prior_run, retry_run = (book['Risk_Data'] for book in (prior, recovered))
        _match('Retry assumption record', retry_run['Z8'].value, prior_run['Z8'].value)
        stamp = retry_run['Z7'].value
        if type(stamp) not in (int, float) or stamp <= prior_run['Z7'].value:
            raise AssertionError('The retry must publish a newer completed run.')
        _compare_retry_inspection(recovered, int(selector))
    compare_restoration(before, cancelled)
    return compare(reference, retry)


def main() -> None:
    """Reconcile current results or verify preservation after editing or cancellation."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('reference', type=Path)
    parser.add_argument('desktop', type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--retained', action='store_true',
                      help='Use a prior workbook as the reference for a stale or invalid save.')
    mode.add_argument('--recovery', type=Path, nargs=2, metavar=('BEFORE', 'CANCELLED'),
                      help='Verify a cancelled save and use the desktop argument as the completed retry.')
    args = parser.parse_args()
    if args.retained:
        print(f'PASS {compare_retained(args.reference, args.desktop):,} prior trial and funding fields preserved.')
    elif args.recovery:
        before, cancelled = args.recovery
        print(f'PASS {compare_recovery(args.reference, before, cancelled, args.desktop):,} reconciled fields after recovery.')
    else:
        print(f'PASS {compare(args.reference, args.desktop):,} filled fields across every trial and three ranked paths.')


if __name__ == '__main__':
    main()
