"""Compare one saved Excel run of a shared-state case with the independent Python calculation.

The last output line is the JSON result six_state_release_matrix.py audit requires.
"""

from argparse import ArgumentParser
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from multi_state_native_acceptance import reconcile_current
from native_bootstrap import MarketTapeReceipt, bootstrap
from risk_engine.scenario import ScenarioError
from six_state_release_matrix import FILINGS, OUTCOMES, PAIRS, STATES, independent_result
from state_policy import ENGINE_JURISDICTIONS
from xlsx_values import write_values


def verify_case(fixture: Path, saved: Path, state: str, profile: str, *,
                soffice: str = 'soffice', timeout: int = 3600) -> dict:
    """Build a Python reference from the staged input, then reconcile the saved Excel run with it."""
    if state not in STATES or profile not in FILINGS:
        raise ValueError('Choose one of the six states and Single or Joint.')
    if state not in ENGINE_JURISDICTIONS:
        priced = ', '.join(sorted(ENGINE_JURISDICTIONS))
        raise ValueError(f'The Python annual model prices {priced} only, so it cannot verify {state}.')
    tape = MarketTapeReceipt()
    with TemporaryDirectory() as directory:
        # The bootstrap builds only from empty market results; a staged input may keep the
        # candidate's saved run, so the reference starts from a copy with no completed batch.
        fresh, reference = Path(directory) / 'fresh.xlsm', Path(directory) / 'reference.xlsx'
        write_values(fixture, fresh, {'Risk_Data': {'Z6': None}})
        bootstrap(fresh, reference, soffice, timeout, state_catalog_candidate=True, tape=tape)
        batch, counts = reconcile_current(reference, saved, state=state, pairs=PAIRS, profile=profile, catalog=True)
    result = {'state': state, 'profile': profile, 'pairs': batch.count, 'seed': batch.seed,
              **counts, **tape.fingerprints(OUTCOMES)}
    independent_result(json.dumps(result), shared=True)
    return result


def main() -> None:
    """Print the comparison, ending with one JSON line, or exit 1 with the reason."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path, help='The staged input.xlsm of the case')
    parser.add_argument('saved', type=Path, help='The reopened.xlsm saved by Excel')
    parser.add_argument('state', choices=STATES)
    parser.add_argument('profile', choices=FILINGS)
    parser.add_argument('--soffice', default='soffice')
    parser.add_argument('--timeout', type=int, default=3600, help='Seconds allowed for each LibreOffice calculation')
    args = parser.parse_args()
    try:
        result = verify_case(args.input, args.saved, args.state, args.profile,
                             soffice=args.soffice, timeout=args.timeout)
    except (AssertionError, ScenarioError, ValueError) as error:
        parser.exit(1, f'FAIL {error}\n')
    print(json.dumps(result, sort_keys=True))


if __name__ == '__main__':
    main()
