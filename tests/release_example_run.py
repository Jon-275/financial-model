"""Run the market analysis on the shipped release workbook with the independent runner.

The release ships with empty market results (R1). The checks that read a completed run, and the
example PDF check, use this copy: the shipped workbook with the independent 1,000-pair run of its
own inputs, built the same way the example PDF's reference is. With ``--h2-undone`` the run uses
the engine's brokerage income rule before H2 (``h2_undone``), which the workbook's VBA engine and
formulas still compute: the example PDF shows that run until the VBA engine carries H2.
"""

from __future__ import annotations

import argparse
from contextlib import nullcontext
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from native_bootstrap import bootstrap
from native_capture_acceptance import prepare_trial_copy


def run_release_example(release: Path, destination: Path, office: str = 'soffice', timeout: int = 600,
                        *, h2_rule_undone: bool = False) -> None:
    """Write the release with the independent market run of its own saved inputs to a new .xlsx.

    With ``h2_rule_undone`` the whole run uses the brokerage income rule before H2, as the workbook does.
    """
    if destination.suffix.lower() != '.xlsx' or destination.exists():
        raise ValueError('Use a new .xlsx output path for the example run.')
    if h2_rule_undone:
        import h2_undone  # here, not at the top: h2_undone imports python_baseline, which needs the tools path
        rule = h2_undone.undone()
    else:
        rule = nullcontext()
    with TemporaryDirectory(dir=destination.parent) as directory, rule:
        copy = Path(directory) / 'release.xlsx'
        prepare_trial_copy(release, copy)
        bootstrap(copy, destination, office, timeout, state_catalog_candidate=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('release', type=Path)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--soffice', default='soffice')
    parser.add_argument('--h2-undone', action='store_true',
                        help='Run on the brokerage income rule before H2, which the workbook still computes')
    args = parser.parse_args()
    run_release_example(args.release, args.destination, args.soffice, h2_rule_undone=args.h2_undone)
