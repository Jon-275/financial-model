"""Verify the ordered editor preserves financial results and field validation."""

from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from lxml import etree

import input_order
from risk_engine.annual import AnnualModel, reconcile
from risk_engine.scenario import SCENARIO_INPUT_ROWS, load_scenario
from six_state_release_matrix import STATES
from state_policy import STATE_TABLE_COLUMNS, STATE_TABLE_HEADER_ROW
from workbook_protection_acceptance import check as check_protection
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook
from xlsx_values import X, sheet_parts


ROOF = {'A75': 'Roof replacement', 'B75': 2032, 'C75': 12000}
# The state dropdowns list the shared state table's header, one column per state (CA to MO).
STATE_HEADER = tuple(f'{STATE_TABLE_COLUMNS[state]}{STATE_TABLE_HEADER_ROW}' for state in STATES)
STATE_LIST = f'Tax_Tables!${STATE_HEADER[0][0]}${STATE_TABLE_HEADER_ROW}:${STATE_HEADER[-1][0]}${STATE_TABLE_HEADER_ROW}'


def verify_layout(path: Path) -> None:
    """Check ownership, guide links and the actual location of key fields."""
    assert all(f'D{row}' in input_order.ENTRIES for row in SCENARIO_INPUT_ROWS)
    with ZipFile(path) as archive:
        parts = sheet_parts(archive)
        workbook = etree.fromstring(archive.read('xl/workbook.xml'))
        assert workbook.find(f'{X}sheets/{X}sheet[@name="Inputs"]').get('state') == 'hidden'
        editor = etree.fromstring(archive.read(parts[input_order.SHEET]))
        rows = editor.find(X + 'sheetData')
        assert int(rows[-1].get('r')) == input_order.EXPENSE_FIRST + 7
        controls = {rule.get('sqref'): rule for rule in editor.find(X + 'dataValidations')}
        for original, choices in (('D136', STATE_LIST), ('D137', '"Joint,Single"')):
            rule = controls[input_order.ENTRIES[original]]
            assert rule.get('type') == 'list' and rule.findtext(X + 'formula1') == choices
        root = etree.fromstring(archive.read(parts['Inputs']))
        for old in input_order.ENTRIES:
            assert root.findtext(f'.//{X}c[@r="{old}"]/{X}f') == input_order.relay(old)[1:]
        check_protection(archive)
    with Workbook(path) as book:
        sheet = book[input_order.SHEET]
        assert sheet['B8'].value == 2026 and sheet['C8'].value == 'Shared'
        assert sheet['A9'].value == 'State tax jurisdiction' and sheet['A10'].value == 'Household filing profile'
        assert sheet[f'A{input_order.EXPENSE_HEADING}'].value == 'One-time expenses'
        assert tuple(book['Tax_Tables'][address].value for address in STATE_HEADER) == STATES
        assert sheet[f'G{input_order.EXPENSE_FIRST}'].value == input_order.EXPENSE_EXAMPLE
        assert all(sheet[field].value is None for field in input_order.fixture_entries(ROOF))


def calculate(source: Path, root: Path, name: str, changes: dict, office: str) -> Path:
    """Recalculate only a disposable copy of the source workbook."""
    fixture = root / f'{name}.xlsx'
    output = root / name
    output.mkdir()
    prepare_xlsx(source, fixture, {input_order.SHEET: input_order.fixture_entries(changes)}, compact=True)
    return recalculate(fixture, output, output / 'profile', office, 600)


def verify_result(path: Path, scenario_id: int, roof: bool) -> float:
    """Check the base plan against the independent reader and expected expense year."""
    scenario = load_scenario(path)
    model = AnnualModel(scenario)
    receipt = reconcile(model, model.run(model.baseline_returns, audit=True))
    assert receipt['years'] == 60
    state, profile = ('TX', 'Single') if scenario_id == 1 else ('CA', 'Joint')
    with Workbook(path) as book:
        view, model_inputs, projection = book[input_order.SHEET], book['Inputs'], book['Projection']
        assert view['A3'].value == 'Ready to review'
        assert (model_inputs['B4'].value, model_inputs['B136'].value, model_inputs['B137'].value) == (
            scenario_id, state, profile,
        )
        assert [projection[f'AX{row}'].value for row in (10, 12)] == [0, 0]
        assert projection['B11'].value == 2032
        expected = 12000 * (1.025 ** 6) if roof else 0
        assert isclose(projection['AX11'].value, expected, abs_tol=.001)
        assert view[input_order.ENTRIES['D136']].value == 'TX'
        assert view[input_order.ENTRIES['E136']].value == 'CA'
        # The release build has valid market settings and no saved market run yet.
        assert book['Risk_Data']['Z1'].value == 'missing'
        end = book['Summary']['B12'].value
    print(f'PASS {state} {profile}, roof={roof}: {receipt["values_compared"]:,} values, ending portfolio {end:.2f}.',
          flush=True)
    return end


def verify_unused_phase(path: Path) -> None:
    """A plan ending before retirement can leave retirement spending blank."""
    scenario = load_scenario(path)
    assert scenario.inputs[37] == 0
    with Workbook(path) as book:
        editor = book[input_order.SHEET]
        assert all(editor[f'B{input_order.ROWS[row]}'].value in (None, '') for row in (9, 37))
    model = AnnualModel(scenario)
    assert reconcile(model, model.run(model.baseline_returns, audit=True))['years'] == 2
    print('PASS the unused retirement budget stays blank and calculates as zero.', flush=True)


def verify_invalid(path: Path, text: str) -> None:
    """Reject edits that bypass Excel's entry rules."""
    with Workbook(path) as book:
        assert book['Inputs']['B70'].value == 0
        assert text in book[input_order.SHEET]['A3'].value
        assert not any(cell.data_type == 'e' for row in book['Planning Metrics'].iter_rows() for cell in row)
    print(f'PASS pasted invalid input: {text}', flush=True)


def main() -> None:
    """Exercise the physical editor, both household scenarios and pasted inputs."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('workbook', type=Path)
    parser.add_argument('--soffice', default='soffice')
    args = parser.parse_args()
    verify_layout(args.workbook)
    with TemporaryDirectory(prefix='ordered-inputs-') as folder, ThreadPoolExecutor(max_workers=2) as pool:
        root = Path(folder)
        def run(name: str, changes: dict) -> Path:
            """Calculate one case with its own office process."""
            return calculate(args.workbook, root, name, changes, args.soffice)

        cases = {
            (scenario, roof): pool.submit(run, f'{scenario}-{int(roof)}',
                                          {'B4': scenario, **({'D9': None} if scenario == 1 else {}),
                                           **(ROOF if roof else {})})
            for scenario in (1, 2) for roof in (False, True)
        }
        invalid = [(pool.submit(run, 'state', {'D136': 'XX'}), 'state tax jurisdiction'),
                   (pool.submit(run, 'expense', {'B75': 2032, 'C75': -1}), 'One-time expenses'),
                   (pool.submit(run, 'age', {'D10': None}), 'Enter your retirement age'),
                   (pool.submit(run, 'spouse-age', {'B4': 2, 'E9': None}), 'Enter your spouse’s age')]
        phase = pool.submit(run, 'unused-retirement', {'D53': 37, 'D37': None, 'D9': ''})
        zero = pool.submit(run, 'explicit-zero', {'D9': 0})
        # CA Joint moved by -$8.88 (from 3733243.35615218) when #410 rounded the California exemption
        # credit to whole dollars (ca-individual-v2); the owner approved the change on Dec 12, 2026.
        for scenario, benchmark in ((1, 1957047.44343761), (2, 3733234.47493281)):
            clear = verify_result(cases[scenario, False].result(), scenario, False)
            with_roof = verify_result(cases[scenario, True].result(), scenario, True)
            assert isclose(clear, benchmark, rel_tol=0, abs_tol=.01) and with_roof < clear
        for future, text in invalid:
            verify_invalid(future.result(), text)
        verify_unused_phase(phase.result())
        with Workbook(zero.result()) as book:
            assert book[input_order.SHEET][f'B{input_order.ROWS[9]}'].value == 0


if __name__ == '__main__':
    main()
