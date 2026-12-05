"""Call the archived slot-aware Kansas comparison with explicit oracle paths."""

from argparse import ArgumentParser
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import sys
from types import ModuleType


def load_overlay(path: Path, expected_sha256: str) -> ModuleType:
    """Load only the checked source bytes and never search the overlay directory."""
    source = path.read_bytes()
    if sha256(source).hexdigest() != expected_sha256:
        raise ValueError('The Kansas comparator overlay SHA-256 changed after preflight.')
    overlay = ModuleType('archived_kansas_acceptance')
    overlay.__file__ = str(path)
    exec(compile(source, str(path), 'exec'), overlay.__dict__)
    return overlay


def compare(saved: Path, filing: str, slot: int, overlay: Path, expected_sha256: str,
            oracle: Path) -> tuple[int, int, int]:
    """Reuse the archived Kansas fixture, fiscal receipt and funding comparison."""
    # The historical oracle tests precede the writer's verified sources.
    sys.path.insert(0, str(oracle))
    import input_order
    from xlsx_read import Workbook

    adapter = load_overlay(overlay, expected_sha256)
    inputs, settings = adapter.CASES[filing], adapter.SETTINGS | {'B29': 1000}
    with Workbook(BytesIO(saved.read_bytes())) as book:
        fixture = input_order.route_entries(adapter.fixture_for_slot(inputs, 1, settings, slot=slot), ordered=True)
        for sheet, expected in fixture.items():
            for address, value in expected.items():
                adapter.compare(book[sheet][address], value, f'{sheet}!{address}')
        adapter.check_receipt(book, inputs, settings, slot=slot)
        return adapter.compare_batch(book, inputs, settings, book['Market_Paths']['BB3'].value)


def main() -> None:
    """Report the complete Kansas comparison in its archived format."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('filing', choices=('single', 'joint'))
    parser.add_argument('saved', type=Path)
    parser.add_argument('--slot', type=int, choices=(1, 2, 3), required=True)
    parser.add_argument('--overlay', type=Path, required=True)
    parser.add_argument('--overlay-sha256', required=True)
    parser.add_argument('--oracle', type=Path, required=True)
    args = parser.parse_args()
    trials, fields, years = compare(args.saved, args.filing, args.slot, args.overlay, args.overlay_sha256, args.oracle)
    print(f'Kansas {args.filing}: {trials} independently settled captures, {fields} compared fields, {years} ranked tax years.')


if __name__ == '__main__':
    main()
