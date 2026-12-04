"""Call the archived slot-aware Kansas comparison with explicit oracle paths."""

from argparse import ArgumentParser
from io import BytesIO
from pathlib import Path
import sys


def compare(saved: Path, filing: str, slot: int, overlay: Path, oracle: Path) -> tuple[int, int, int]:
    """Reuse the archived Kansas fixture, fiscal receipt and funding comparison."""
    # The historical entry point put this overlay ahead of the independent
    # Kansas tests. Select the same import order without sibling path names.
    sys.path[:0] = [str(overlay), str(oracle)]
    import input_order
    from shared_kansas_invested_acceptance import CASES, SETTINGS, check_receipt, compare as check_cell
    from shared_kansas_invested_acceptance import compare_batch, fixture_for_slot
    from xlsx_read import Workbook

    inputs, settings = CASES[filing], SETTINGS | {'B29': 1000}
    with Workbook(BytesIO(saved.read_bytes())) as book:
        fixture = input_order.route_entries(fixture_for_slot(inputs, 1, settings, slot=slot), ordered=True)
        for sheet, expected in fixture.items():
            for address, value in expected.items():
                check_cell(book[sheet][address], value, f'{sheet}!{address}')
        check_receipt(book, inputs, settings, slot=slot)
        return compare_batch(book, inputs, settings, book['Market_Paths']['BB3'].value)


def main() -> None:
    """Report the complete Kansas comparison in its archived format."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('filing', choices=('single', 'joint'))
    parser.add_argument('saved', type=Path)
    parser.add_argument('--slot', type=int, choices=(1, 2, 3), required=True)
    parser.add_argument('--overlay', type=Path, required=True)
    parser.add_argument('--oracle', type=Path, required=True)
    args = parser.parse_args()
    trials, fields, years = compare(args.saved, args.filing, args.slot, args.overlay, args.oracle)
    print(f'Kansas {args.filing}: {trials} independently settled captures, {fields} compared fields, {years} ranked tax years.')


if __name__ == '__main__':
    main()
