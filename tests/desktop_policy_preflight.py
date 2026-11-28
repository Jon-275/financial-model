"""Package a disposable workbook with the reviewed state-policy runner."""

from argparse import ArgumentParser
from pathlib import Path

from package_macro import package_macro
from state_policy_runner import state_policy_runner_source as overlay, verify_pairing as verify_pairing


def prepare(draft: Path, destination: Path) -> Path:
    """Package a fresh copy for native Excel qualification."""
    package_macro(draft, destination, state_policy_preflight=True)
    return destination


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('draft', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    print(prepare(args.draft, args.destination))
