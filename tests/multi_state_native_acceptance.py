"""Reconcile a saved state-policy Mac run and verify an optional selection change."""

from argparse import ArgumentParser
from dataclasses import dataclass
from math import isfinite
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from filing_profile import PROFILE_ROW, SINGLE_DORMANT_INPUTS
from native_capture_acceptance import check_refresh_date
from native_excel_acceptance import assumptions, compared_fields, funding, positions, same_saved_value, trials
from native_filing_desktop_acceptance import compare_retained
from native_results import ENGINE
from risk_engine.annual import reconcile
from risk_engine.native_annual import NativeAnnualModel
from risk_engine.scenario import load_state_runtime_scenario
import state_catalog
import state_filing
from state_policy import MULTI_STATE_NATIVE_SCHEMA, WORKBOOK_JURISDICTION_LABEL
from state_policy_runner import verify_pairing
from xlsx_read import Workbook, col_letter


@dataclass(frozen=True, slots=True)
class Batch:
    """Exact controls and local identity of a completed batch."""

    count: int
    seed: int
    context: str


def _capture_records(book: Workbook, rows: dict[int, int], context: str) -> None:
    """Verify literal, complete signatures for the exact trial and funding ranges."""
    captures = (
        (trials.SHEET, trials.FIRST, trials.LAST, trials.SIGNATURE_COLUMN, set(rows.values())),
        (funding.DATA_SHEET, funding.FIRST_ROW, funding.LAST_ROW, funding.SIGNATURE_COLUMN,
         set(range(funding.FIRST_ROW, funding.LAST_ROW + 1))),
    )
    for name, first, last, signature, active in captures:
        sheet = book[name]
        signature_column = col_letter(signature)
        for row in range(first, last + 1):
            for column, cell in sheet.rows.get(row, {}).items():
                extra = row not in active and cell.value not in (None, '')
                if column <= signature and (cell.formula is not None or extra):
                    raise AssertionError(f'{name}!{cell.coordinate} is outside the literal saved batch.')
            if row in active:
                for column in ('A', 'C'):
                    cell = sheet[f'{column}{row}']
                    if type(cell.value) not in (int, float):
                        raise AssertionError(f'{name}!{cell.coordinate} needs a numeric capture ID or validity flag.')
                for column in ('B', signature_column):
                    cell = sheet[f'{column}{row}']
                    if cell.value != context:
                        raise AssertionError(f'{name}!{cell.coordinate} differs from the complete record.')
    for code, row in rows.items():
        check_refresh_date(book[trials.SHEET], book[trials.SHEET][f'AB{row}'], code)


def _completed_batch(path: Path, schema: str = MULTI_STATE_NATIVE_SCHEMA) -> Batch:
    """Read a completed workbook with exact live and stored record agreement."""
    with Workbook(path) as book:
        results = book['Risk_Data']
        for address, expected in {'Z2': schema, 'Z4': ENGINE, 'Z5': 'current'}.items():
            if results[address].value != expected:
                raise AssertionError(f'Risk_Data!{address} differs from the expected native status.')
        count = book['Risk_Settings']['B29'].value
        seed = book['Risk_Settings']['B30'].value
        if type(count) is not int or not 1 <= count <= trials.CAPACITY:
            raise AssertionError('Risk_Settings!B29 needs a valid number of paired paths.')
        if type(seed) is not int or not 0 <= seed < 2**32:
            raise AssertionError('Risk_Settings!B30 needs a valid random seed.')
        stamp = results['Z7'].value
        if type(stamp) not in (int, float) or not isfinite(stamp) or stamp <= 0:
            raise AssertionError('Risk_Data!Z7 needs a valid completed run time.')
        record = results['Z8']
        if (record.formula is not None or not isinstance(record.value, str) or not record.value
                or record.value != book['Market_Paths']['BB3'].value):
            raise AssertionError('Risk_Data!Z8 must contain the complete live assumption record.')
        _capture_records(book, positions(book), record.value)
        return Batch(count, seed, record.value)


def compare_current(reference: Path, desktop: Path, *, state: str, pairs: int | None = None,
                    expected_reused: int | None = None, profile: str | None = None,
                    catalog: bool = False) -> Batch:
    """Require a matched independent reference and reconcile the saved Mac batch."""
    return reconcile_current(reference, desktop, state=state, pairs=pairs, expected_reused=expected_reused,
                             profile=profile, catalog=catalog)[0]


def reconcile_current(reference: Path, desktop: Path, *, state: str, pairs: int | None = None,
                      expected_reused: int | None = None, profile: str | None = None,
                      catalog: bool = False) -> tuple[Batch, dict[str, int]]:
    """Reconcile the saved Mac batch and count what the base and trial comparisons covered."""
    if reference.samefile(desktop):
        raise AssertionError('Use separate independent reference and desktop workbooks.')
    if catalog and profile is None:
        raise ValueError('The state catalog comparison requires the selected household profile.')
    schema = state_catalog.NATIVE_SCHEMA if catalog else (
        state_filing.NATIVE_SCHEMA if profile is not None else MULTI_STATE_NATIVE_SCHEMA)
    for path in (reference, desktop):
        verify_pairing(path, with_multi_state_runtime=profile is None,
                       with_state_filing_runtime=profile is not None and not catalog, with_state_catalog=catalog)
    expected, actual = (load_state_runtime_scenario(path) for path in (reference, desktop))
    if expected.state_policy.jurisdiction != state or actual.state_policy.jurisdiction != state:
        raise AssertionError('The reference and Mac capture must use the requested state.')
    if expected.selected != actual.selected:
        raise AssertionError('The reference and Mac capture select different scenario slots.')
    if profile is not None and any(scenario.inputs.get(PROFILE_ROW) != profile for scenario in (expected, actual)):
        raise AssertionError('The reference and Mac capture must use the requested household profile.')
    expected_batch, actual_batch = (_completed_batch(path, schema) for path in (reference, desktop))
    if (expected_batch.count, expected_batch.seed) != (actual_batch.count, actual_batch.seed):
        raise AssertionError('Use an independent reference with the same pair count and seed as the Mac capture.')
    if pairs is not None and actual_batch.count != pairs:
        raise AssertionError('The Mac capture has a different pair count from the requested check.')
    model = NativeAnnualModel(actual)
    receipt = reconcile(model, model.run(model.baseline_returns, audit=True))
    print(f'PASS {state} annual calculation across {receipt["values_compared"]:,} fields, held to the engine under the '
          f'workbook\'s own cent requests; the whole-dollar walk moves {receipt["known_walk_values_differing"]:,} of '
          f'{receipt["known_walk_values"]:,} base values by more than a cent.')
    compared = compared_fields(reference, desktop, expected_reused)
    if compared is None:
        raise AssertionError('The Mac trials or ranked funding histories differ from the independent reference.')
    return actual_batch, {'outcomes': compared.outcomes, 'ranked_histories': funding.LAST_ROW - funding.FIRST_ROW + 1,
                          'compared_fields': sum(compared.fields.values()), 'base_years': receipt['years'],
                          'base_compared_fields': receipt['values_compared'],
                          'base_known_walk_values_differing': receipt['known_walk_values_differing']}


def check_hidden_risk_results(before: Workbook, after: Workbook) -> None:
    """Confirm the report and funding views hide the previously visible figures."""
    for name, addresses in (
        ('Summary', ('F12', 'K24')),
        ('Risk Results', ('B7', 'F7')),
        (funding.SHEET, ('A6', 'B6')),
    ):
        for address in addresses:
            if before[name][address].value in (None, '') or after[name][address].value not in (None, ''):
                raise AssertionError(f'{name}!{address} did not hide the prior captured result.')


def compare_stale_pair(desktop: Path, switched: Path, batch: Batch, *, filing_switch: bool = False) -> int:
    """Check a state-only edit hides the complete prior batch and preserves its cells."""
    if desktop.samefile(switched):
        raise AssertionError('Save the switched state in a separate workbook.')
    previous, active = (load_state_runtime_scenario(path) for path in (desktop, switched))
    same_state = previous.state_policy == active.state_policy
    same_profile = previous.inputs.get(PROFILE_ROW) == active.inputs.get(PROFILE_ROW)
    if (previous.selected != active.selected or same_state != filing_switch or same_profile == filing_switch):
        raise AssertionError('Change only the chosen state or household profile in the same scenario slot.')
    with Workbook(desktop) as before, Workbook(switched) as after:
        results, market = after['Risk_Data'], after['Market_Paths']
        if results['Z1'].value != 'stale' or results['Z8'].value != batch.context or market['BB3'].value == batch.context:
            raise AssertionError('The selection change did not mark the retained batch stale.')
        if (after['Risk_Settings']['B29'].value, after['Risk_Settings']['B30'].value) != (batch.count, batch.seed):
            raise AssertionError('The state switch changed market run settings.')
        prior, current = assumptions(before), assumptions(after)
        exclusions = {WORKBOOK_JURISDICTION_LABEL, 'Selected input 128'}
        if filing_switch:
            exclusions = {state_filing.PROFILE_LABEL, *(f'Selected input {row}' for row in SINGLE_DORMANT_INPUTS)}
        if prior.keys() != current.keys() or any(
            not same_saved_value(prior[label], current[label]) for label in prior.keys() - exclusions
        ):
            raise AssertionError('The state switch changed other effective assumptions.')
        loss = f'{col_letter(active.selected + 3)}128'
        if not same_saved_value(before['Inputs'][loss].value, after['Inputs'][loss].value):
            raise AssertionError(f'Inputs!{loss} changed the entered California loss.')
        check_hidden_risk_results(before, after)
    return compare_retained(desktop, switched)


def main() -> None:
    """Run the matched comparison and, if supplied, the state-switch proof."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('reference', type=Path, help='Independently bootstrapped workbook for the same format')
    parser.add_argument('desktop', type=Path, help='Workbook saved after the Mac run')
    parser.add_argument('--state', choices=tuple(policy.jurisdiction for policy in state_catalog.POLICIES), required=True)
    parser.add_argument('--profile', choices=('Joint', 'Single'), help='Require the combined workbook and selected profile')
    parser.add_argument('--catalog', action='store_true', help='Require the native state catalog format')
    parser.add_argument('--pairs', type=int, help='Expected number of paired paths')
    parser.add_argument('--expect-reused', type=int, help='Expected number of verified flexible paths reused')
    parser.add_argument('--stale-pair', type=Path, help='Separate Mac save after switching the active state')
    parser.add_argument('--stale-profile-pair', type=Path, help='Separate Mac save after switching the active profile')
    args = parser.parse_args()
    if args.catalog and args.profile is None:
        parser.error('--catalog requires --profile')
    if args.state == 'TX' and not args.catalog:
        parser.error('Texas requires --catalog')
    batch = compare_current(args.reference, args.desktop, state=args.state, pairs=args.pairs,
                            expected_reused=args.expect_reused, profile=args.profile, catalog=args.catalog)
    print(f'PASS {batch.count:,} {args.state} pairs, 33 stresses and three ranked funding histories.')
    if args.stale_pair is not None:
        retained = compare_stale_pair(args.desktop, args.stale_pair, batch)
        print(f'PASS the state switch hid the prior batch and preserved {retained:,} trial and funding cells.')
    if args.stale_profile_pair is not None:
        retained = compare_stale_pair(args.desktop, args.stale_profile_pair, batch, filing_switch=True)
        print(f'PASS the filing switch hid the prior batch and preserved {retained:,} trial and funding cells.')


if __name__ == '__main__':
    main()
