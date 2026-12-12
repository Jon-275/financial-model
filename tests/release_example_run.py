"""Run the market analysis on the shipped release workbook with the independent runner.

The release ships with empty market results (R1). The checks that read a completed run, and the
example PDF check, use this copy: the shipped workbook with the independent 1,000-pair run of its
own inputs, built the same way the example PDF's reference is.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from native_bootstrap import bootstrap
from native_capture_acceptance import prepare_trial_copy


def run_release_example(release: Path, destination: Path, office: str = 'soffice', timeout: int = 600) -> None:
    """Write the release with the independent market run of its own saved inputs to a new .xlsx."""
    if destination.suffix.lower() != '.xlsx' or destination.exists():
        raise ValueError('Use a new .xlsx output path for the example run.')
    with TemporaryDirectory(dir=destination.parent) as directory:
        copy = Path(directory) / 'release.xlsx'
        prepare_trial_copy(release, copy)
        bootstrap(copy, destination, office, timeout, state_catalog_candidate=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('release', type=Path)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--soffice', default='soffice')
    args = parser.parse_args()
    run_release_example(args.release, args.destination, args.soffice)
