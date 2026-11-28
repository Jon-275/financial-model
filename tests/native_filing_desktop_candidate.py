"""Create two fictional inputs for the Single v3 desktop verification."""

from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory

from irmaa_return_history_acceptance import COMMON, build
from native_capture import CAPACITY
from package_macro import package_macro
from xlsx_acceptance import prepare_xlsx


def prepare(destination: Path, pairs: int = 100) -> None:
    """Stage the guarded reference and the executable workbook as one fixture."""
    if pairs not in (100, CAPACITY):
        raise ValueError('Choose 100 or 1,000 paired paths.')
    if destination.exists():
        raise FileExistsError('Choose a new directory for the disposable test workbooks.')
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as directory:
        root = Path(directory)
        guarded, executable, fixture = (root / name for name in ('guarded', 'executable', 'fixture'))
        for folder in (guarded, executable, fixture):
            folder.mkdir()
        inputs = {'B4': 1, **{f'D{row}': value for row, value in COMMON.items()}}
        if pairs == CAPACITY:
            inputs['D53'] = 95
        risk = {'B29': pairs, 'B30': 2026, 'B31': 1}
        comparison_draft = build(guarded, mode='--test-single-native-identity')
        prepare_xlsx(comparison_draft, fixture / 'comparison.xlsx', {
            'Inputs': inputs, 'Risk_Settings': risk, 'Risk_Trials': {'B3': 2001},
        })
        desktop_draft = build(executable, mode='--test-single-native-candidate')
        source = executable / 'desktop.xlsx'
        prepare_xlsx(desktop_draft, source, {
            'Inputs': inputs, 'Risk_Settings': risk, 'Risk_Trials': {'B3': 0},
        })
        package_macro(source, fixture / 'single-v3-qualification.xlsm', filing_candidate=True)
        fixture.rename(destination)


def main() -> None:
    """Write a new fixture directory for a desktop qualification run."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--pairs', type=int, default=100, choices=(100, CAPACITY))
    args = parser.parse_args()
    prepare(args.destination, args.pairs)


if __name__ == '__main__':
    main()
