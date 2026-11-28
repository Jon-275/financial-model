"""Recalculate a disposable Florida state pilot and check both annual models."""

from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from zipfile import ZipFile

from native_model_acceptance import validate_trial
from risk_engine.annual import AnnualModel, reconcile
from risk_engine.scenario import ScenarioError, load_scenario
from state_policy import (
    CALIFORNIA_POLICY, FLORIDA_POLICY, MULTI_STATE_NATIVE_SCHEMA, MULTI_STATE_PREVIEW_MARKET_DISABLED, StatePolicy,
)
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook, q, sheet_parts


def calculate(source: Path, root: Path, name: str, office: str,
              *, inputs: dict[str, int | str], trial: int) -> Path:
    """Save a recalculated copy without changing its source."""
    fixture = root / f'{name}.xlsx'
    output = root / name
    output.mkdir()
    prepare_xlsx(source, fixture, {'Inputs': inputs, 'Risk_Trials': {'B3': trial}}, compact=True)
    return recalculate(fixture, output, output / 'profile', office, 600)


def verify_annual(path: Path, policy: StatePolicy) -> str:
    """Reconcile base and inspected annual values and keep saved risk disabled."""
    try:
        load_scenario(path)
    except ScenarioError as error:
        assert 'preview' in str(error)
    else:
        raise AssertionError('The pilot entered the ordinary risk reader.')
    scenario = load_scenario(path, allow_state_pilot=True)
    assert scenario.state_policy is policy
    model = AnnualModel(scenario)
    receipt = reconcile(model, model.run(model.baseline_returns, audit=True))
    assert receipt['years'] == 7
    with Workbook(path) as book:
        assert book['Inputs']['D128'].value == 12000
        assert book['Inputs']['B128'].value == (12000 if policy is CALIFORNIA_POLICY else 0)
        assert book['Risk_Data']['Z2'].value == MULTI_STATE_NATIVE_SCHEMA
        assert book['Market_Paths']['BB3'].value in (None, '')
        assert book['Risk Results']['B3'].value == MULTI_STATE_PREVIEW_MARKET_DISABLED
        for sheet, cell in (('Summary', 'B7'), ('Annual Detail', 'B3')):
            assert f'State tax {policy.jurisdiction} • {policy.version}' in book[sheet][cell].value
        assert 'modeled state income tax' in book['Planning Metrics']['C38'].value
        if policy is FLORIDA_POLICY:
            assert book['Projection']['AT6'].value == book['Projection']['BY5'].value == 0
            assert book['Projection']['AN6'].value > 0
        else:
            assert book['Projection']['AT6'].value > 0
    print(f'PASS {path.stem}: {receipt["values_compared"]:,} base annual values; '
          f'largest difference ${receipt["max_difference"]:.8f}.', flush=True)
    validate_trial(path, path, allow_state_pilot=True)
    return scenario.digest


def verify_print_scope(path: Path) -> None:
    """Keep fixed print footers valid for both state selections."""
    with ZipFile(path) as archive:
        parts = sheet_parts(archive)
        for sheet in ('Summary', 'Annual Detail'):
            root = ElementTree.fromstring(archive.read(parts[sheet]))
            footer = root.findtext(f'{q("headerFooter")}/{q("oddFooter")}')
            assert 'Planning estimate.' in footer and 'California' not in footer, sheet


def main() -> None:
    """Switch CA to FL and back, then reject an invalid state."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('workbook', type=Path)
    parser.add_argument('--soffice', default='soffice')
    options = parser.parse_args()
    verify_print_scope(options.workbook)
    with TemporaryDirectory(prefix='florida-policy-parity-') as directory:
        root = Path(directory)
        ca = calculate(options.workbook, root, 'ca', options.soffice,
                       inputs={'B4': 1, 'D128': 12000, 'D136': 'CA', 'D53': 42}, trial=1)
        original = verify_annual(ca, CALIFORNIA_POLICY)
        fl = calculate(ca, root, 'fl', options.soffice, inputs={'D136': 'FL'}, trial=2201)
        assert verify_annual(fl, FLORIDA_POLICY) != original
        returned = calculate(fl, root, 'ca-restored', options.soffice,
                             inputs={'D136': 'CA', 'E136': 'FL'}, trial=1)
        assert verify_annual(returned, CALIFORNIA_POLICY) == original
        invalid = calculate(returned, root, 'invalid', options.soffice, inputs={'D136': 'fl'}, trial=1)
        with Workbook(invalid) as book:
            assert book['Inputs']['B129'].value == 'Check state tax jurisdiction'
            assert book['Market_Paths']['J3'].value == 'Check state tax jurisdiction'
            assert book['Summary']['B6'].value == 'Review the item below, then return to Inputs.'
            assert book['Projection']['AT6'].value in (None, '')
        try:
            load_scenario(invalid, allow_state_pilot=True)
        except ScenarioError as error:
            assert 'Inputs!D136' in str(error)
        else:
            raise AssertionError('The preview reader accepted lowercase Florida.')
        print('PASS lowercase Florida is rejected before projection and trial inspection.', flush=True)


if __name__ == '__main__':
    main()
