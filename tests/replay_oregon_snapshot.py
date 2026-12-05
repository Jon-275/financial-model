"""Run the original Oregon comparator after the delivery verifier checks both source trees."""

from argparse import ArgumentParser
from json import dumps
from pathlib import Path
import sys


def main() -> None:
    """Use the reviewed import precedence with the supplied source-only snapshots."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('saved', type=Path)
    parser.add_argument('audit', type=Path)
    parser.add_argument('reference', type=Path)
    arguments = parser.parse_args()
    # The archive driver has already matched both snapshot indexes and all
    # source bytes to the pinned Git trees in the unchanged evidence receipt.
    sys.path[:0] = [str(arguments.reference / 'tools'), str(arguments.audit / 'tests')]
    from oregon_combined_batch_acceptance import audit

    print(dumps(audit(arguments.saved), sort_keys=True))


if __name__ == '__main__':
    main()
