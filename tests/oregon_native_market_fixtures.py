"""Create paired fictional Oregon Mac Excel and extended stress-source fixtures."""

from argparse import ArgumentParser
from pathlib import Path

from fixtures import COMMON
from package_macro import package_macro
from xlsx_acceptance import prepare_xlsx


def overrides(filing: str, pairs: int) -> dict[str, dict]:
    """Use the same seed and asset assumptions at both test sizes."""
    allocation = {f'{column}9': 0 for column in 'BCDE'}
    for first in (26, 35, 44):
        allocation.update({f'B{first + offset}': int(offset == 3) for offset in range(5)})
    inputs = {
        **COMMON['Inputs'], 'B130': 2026, 'B131': 0, 'D8': 62, 'D9': 60, 'D10': 65,
        'D12': 92_000, 'D13': .025, 'D14': .02, 'D15': 1, 'D16': 2,
        'D25': 40_000, 'D26': 850_000, 'D36': 65_000, 'D37': 55_000, 'D51': 40_000,
        'D53': 70, 'D98': 0, 'D101': 0, 'D116': 0, 'D117': 0, 'D127': 0, 'D128': 0,
        'D132': 0, 'D136': 'OR', 'D137': 'Single', 'D139': 'Single', 'D141': 2026,
        'D143': 1920, 'D144': 0, 'D145': 1880, 'D146': 0,
    }
    if filing == 'joint':
        inputs.update({'D11': 2, 'D12': 300_000, 'D25': 95_000, 'D26': 1_950_000,
                       'D36': 130_000, 'D37': 102_000, 'D51': 95_000, 'D126': 2/3,
                       'D137': 'Joint', 'D139': 'MFJ', 'D144': 1800, 'D146': 1700})
    return {
        'Inputs': inputs, 'Asset_Allocation': allocation, 'Tax_Tables': {'B219': 1},
        'Risk_Settings': {'B29': pairs, 'B30': 2026, 'B31': 1, 'B32': 1, 'B35': 0},
        'Risk_Trials': {'B3': 0},
    }


def ordered_overrides(filing: str, pairs: int) -> dict[str, dict]:
    """Move the same fictional facts into the ordered plan and payroll editor."""
    values = overrides(filing, pairs)
    inputs = values['Inputs']
    hours = {f'D{visible}': inputs.pop(f'D{canonical}') for visible, canonical in zip(range(12, 16), range(143, 147))}
    if filing == 'single':
        for spouse in ('D13', 'D15'):
            hours.pop(spouse)
        inputs = {'E' + key[1:] if key.startswith('D') else key: value for key, value in inputs.items()}
        hours = {'E' + key[1:]: value for key, value in hours.items()}
        inputs['B4'] = 2
    else:
        inputs['D53'] = 63
    values['Inputs'] = inputs
    values['State Details'] = hours
    return values


def main() -> None:
    """Package one exact trial workbook and its companion age-105 plan."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='Macro-free Oregon native market build.')
    parser.add_argument('output', type=Path)
    parser.add_argument('filing', choices=('single', 'joint'))
    parser.add_argument('pairs', type=int, choices=(5, 1000))
    parser.add_argument('--ordered', action='store_true')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    layout = 'ordered-native' if args.ordered else 'native'
    stem = f'mac-oregon-{layout}-{args.filing}-{args.pairs}'
    draft = args.output / f'{stem}-source.xlsx'
    desktop = args.output / f'{stem}.xlsm'
    extended = args.output / f'{stem}-long.xlsx'
    for path in (draft, desktop, extended):
        if path.exists():
            raise FileExistsError(path)
    values = ordered_overrides(args.filing, args.pairs) if args.ordered else overrides(args.filing, args.pairs)
    prepare_xlsx(args.source, draft, values)
    package_macro(draft, desktop, oregon_market_preflight=True)
    last_age = 'E53' if args.ordered and args.filing == 'single' else 'D53'
    prepare_xlsx(args.source, extended, {**values, 'Inputs': {**values['Inputs'], last_age: 105}})
    print(desktop)
    print(extended)


if __name__ == '__main__':
    main()
