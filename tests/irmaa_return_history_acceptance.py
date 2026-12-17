"""Exercise dated Medicare lookback returns in the visible and live trial ledgers."""

import argparse
from pathlib import Path
from shutil import which
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from lxml import etree

from single_profile_acceptance import BASE, ROOT
from filing_profile import MARKET_DISABLED_REASON
from risk_engine.annual import AnnualModel, reconcile
from risk_engine.scenario import ScenarioError, load_scenario
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook, q, sheet_parts

COMMON = {
    **BASE, 9: 60, 10: 62, 104: 63, 122: 150_000, 123: 150_000, 137: 'Single',
    138: 'MFJ', 139: 'Single', 140: 2025, 141: 2026,
}
CASES = {
    'single-history': ({}, {}, 2001),
    'survivor-transition': ({137: 'Joint', 138: 'Single', 139: 'MFJ'}, {}, 2001),
    'spouse-only': ({9: 62, 54: 999, 104: 68, 105: 63, 109: 2_500, 137: 'Joint', 138: 'Single'}, {}, 2001),
    'two-covered': ({9: 62, 54: 999, 105: 63, 109: 2_500, 122: 250_000, 123: 250_000,
                     137: 'Joint', 139: 'MFJ'}, {}, 2001),
    'dormant': ({104: 65, 122: None, 123: 'Unused', 138: 'MFS', 139: 'Unused', 140: 2021, 141: None},
                {}, 2001),
    'missing-status': ({138: None}, {}, 2001),
    'unsupported-status': ({138: 'MFS'}, {}, 2001),
    'missing-magi': ({122: None}, {}, 2001),
    'wrong-year': ({}, {'B130': 2027}, 2001),
    'ambiguous': ({9: 62, 105: 63, 137: 'Joint', 138: 'Single'}, {}, 2001),
    'extended-missing': ({53: 63, 104: 64, 139: None}, {}, 2203),
    'extended-present': ({53: 63, 104: 64, 139: 'MFJ'}, {}, 2203),
}
INVALID = {
    'missing-status': 'Enter MFJ',
    'unsupported-status': 'Enter MFJ',
    'missing-magi': 'Enter Medicare income',
    'wrong-year': 'Enter the matching tax year',
    'ambiguous': 'Two covered people need joint return information',
}


def build(root: Path, *, mode: str = '--test-single-irmaa-history') -> Path:
    """Author an opt-in draft without any captured market batch."""
    template = ROOT / 'workbook/build-template.xlsx'
    plan, authored, draft = (root / name for name in ('plan.json', 'authored.xlsx', 'draft.xlsx'))
    for tool, *args in (
        ('model_plan.py', template, plan, mode),
        ('author_model.py', plan, authored),
        ('package_model.py', template, plan, authored, draft),
    ):
        run([executable, str(ROOT / 'tools' / tool), *map(str, args)], check=True, capture_output=True)
    return draft


def calculate(draft: Path, root: Path, name: str, office: str) -> Path:
    """Save one synthetic plan in an isolated Calc instance."""
    changes, general, trial = CASES[name]
    source = root / f'{name}.xlsx'
    saved = root / name
    saved.mkdir()
    overrides = {'Inputs': {'B4': 1, **{f'D{r}': value for r, value in (COMMON | changes).items()}, **general},
                 'Risk_Trials': {'B3': trial}, 'Risk_Settings': {'B31': 0}}
    prepare_xlsx(draft, source, overrides, compact=True)
    return recalculate(source, saved, saved / 'profile', office, 600)


def reject(path: Path, expected: str) -> None:
    """Reject a bad return or cached lookback using the independent reader."""
    try:
        load_scenario(path, allow_household_diagnostic=True)
    except ScenarioError as error:
        assert expected in str(error), (path.stem, str(error))
    else:
        raise AssertionError((path.stem, 'accepted invalid Medicare return history'))


def stale_lookback(path: Path, target: Path) -> None:
    """Change one saved lookback status while preserving its formula and typed inputs."""
    with ZipFile(path) as original, ZipFile(target, 'x') as changed:
        part = sheet_parts(original)['Healthcare']
        for name in original.namelist():
            data = original.read(name)
            if name == part:
                sheet = etree.fromstring(data)
                cell = sheet.find(f".//{q('c')}[@r='Z6']")
                assert cell.find(q('f')) is not None
                saved = cell.find(q('v'))
                saved.text = 'Single'
                cell.set('t', 'str')
                data = etree.tostring(sheet, encoding='UTF-8', xml_declaration=True)
            changed.writestr(name, data)


def verify(path: Path, name: str) -> None:
    """Check base readiness, live trial readiness and per-person surcharge accounting."""
    with Workbook(path) as book:
        inputs, market = book['Inputs'], book['Market_Paths']
        trial, health, base = book['Trial_Inputs'], book['Healthcare'], book['Projection']
        for address in ('G122', 'G123'):
            assert inputs[address].value == 'For a return Medicare uses, enter adjusted gross income plus tax-exempt interest.'
        assert market['AL3'].value == MARKET_DISABLED_REASON
        assert book['Risk_Trials']['C7'].value == 0
        if name in INVALID:
            expected = INVALID[name]
            assert expected in inputs['B142'].value and expected in market['AL5'].value
            assert inputs['B70'].value == trial['B70'].value == 0
            assert base['CH5'].value in (None, '')
            reject(path, expected)
            return
        assert inputs['B142'].value == 'OK'
        assert inputs['B70'].value > 1
        if name == 'extended-missing':
            assert market['F3'].value == 100
            assert 'opening-year return' in market['AL5'].value
            assert trial['B70'].value == 0
        else:
            assert market['AL5'].value == market['J3'].value == 'OK'
            assert trial['B70'].value > 1
        if name == 'extended-present':
            assert trial['B70'].value == 39
            assert book['Trial_Healthcare']['Z7'].value == 'MFJ'
            assert book['Trial_Healthcare']['L7'].value == 0
        if name == 'single-history':
            assert [health[f'Z{row}'].value for row in (6, 7, 8)] == ['MFJ', 'Single', 'Single']
            assert base['F6'].value == 'Single'
            assert health['L6'].value == 0 < health['L7'].value
            assert health['Y8'].value == base['AK6'].value + base['AG6'].value
        if name == 'survivor-transition':
            assert [health[f'Z{row}'].value for row in (6, 7, 8, 9)] == ['Single', 'MFJ', 'MFJ', 'Single']
            assert health['L6'].value > 0 == health['L7'].value
        if name == 'two-covered':
            assert health['W6'].value == health['X6'].value == 1
            assert health['L6'].value == 2 * health['AA6'].value > 0
        if name == 'spouse-only':
            assert health['W6'].value == 0 and health['X6'].value == 1
            assert health['L6'].value == health['AA6'].value > 0
        if name == 'dormant':
            assert health['Z6'].value in (None, '') and health['Z7'].value in (None, '')
            assert health['L6'].value == health['L7'].value == 0
    model = AnnualModel(load_scenario(path, allow_household_diagnostic=True))
    receipt = reconcile(model, model.run(model.baseline_returns, audit=True))
    assert receipt['values_compared'] + receipt['known_h2_values'] > 0
    # A case whose first year sells with a yield compares no year under H2 (ruling 2026-12-16).
    # The formulas tax the income of the whole opening value, so by that rule every value of every year agrees.
    import h2_undone  # here, not at the top: h2_undone imports python_baseline, which needs the tools path

    with h2_undone.undone():
        undone = reconcile(model, model.run(model.baseline_returns, audit=True))
    assert undone['known_h2_values_differing'] == 0 and undone['values_compared'] + undone['known_h2_values'] > 0, undone
    if name == 'single-history':
        forged = path.parent / 'stale-irmaa.xlsx'
        stale_lookback(path, forged)
        reject(forged, 'Healthcare!Z6')


def main() -> None:
    """Build a disposable workbook and run the selected return-history fixtures."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case', action='append', choices=CASES)
    parser.add_argument('--draft', type=Path)
    parser.add_argument('--work-dir', type=Path)
    args = parser.parse_args()
    office = which('soffice')
    if office is None:
        parser.error('LibreOffice Calc is required.')
    with TemporaryDirectory() as directory:
        root = Path(directory) if args.work_dir is None else args.work_dir.resolve()
        if args.work_dir is not None:
            root.mkdir()
        draft = args.draft if args.draft is not None else build(root)
        for name in dict.fromkeys(args.case or CASES):
            verify(calculate(draft, root, name, office), name)
            print(f'PASS {name}', flush=True)


if __name__ == '__main__':
    main()
