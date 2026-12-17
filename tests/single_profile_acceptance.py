"""Compare the fictional one-person plan with the independent annual ledger."""

from pathlib import Path
from shutil import which
from subprocess import run
from sys import executable, path
from tempfile import TemporaryDirectory

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
path.insert(0, str(ROOT / 'tools'))

from filing_profile import MARKET_DISABLED_REASON
from risk_engine.annual import AnnualModel, reconcile
from risk_engine.facts import plan_facts, scenario_inputs
from risk_engine.report import run_analysis
from risk_engine.scenario import ScenarioError, load_scenario
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx


BASE = {
    8: 62, 10: 64, 13: 0, 14: 0, 37: 42_000, 42: 12_000, 43: 8_000, 44: 40_000, 45: 64,
    53: 66, 54: 63, 55: .6, 56: .7, 57: .6, 101: 1, 102: 1, 104: 65, 106: 8_000,
    108: 2_500, 110: 1_500, 112: 1_000, 114: 300, 116: 1, 119: 9_000, 121: 1,
    122: 118_000, 123: 118_000,
}


def calculate(draft: Path, root: Path, name: str, inputs: dict, office: str) -> Path:
    """Isolate the input copy, Calc profile and recalculated result."""
    source = root / f'{name}.xlsx'
    output = root / name
    output.mkdir()
    prepare_xlsx(draft, source, {'Inputs': inputs}, compact=True)
    return recalculate(source, output, output / 'profile', office, 600)


def verify_profile(path: Path, *, solo: bool) -> None:
    """Require explicit diagnostic access and reconcile every modeled period."""
    try:
        load_scenario(path)
    except ScenarioError as error:
        if str(error) != MARKET_DISABLED_REASON:
            raise
    else:
        raise AssertionError('The diagnostic workbook passed the ordinary risk reader.')
    scenario = load_scenario(path, allow_household_diagnostic=True)
    try:
        run_analysis(scenario, trials=1, seed=2026, volatility=0, source_sha256=scenario.workbook_sha256,
                     workbook_calculation='LibreOffice Calc')
    except ValueError as error:
        if str(error) != MARKET_DISABLED_REASON:
            raise
    else:
        raise AssertionError('The diagnostic workbook produced a market-risk report.')
    model = AnnualModel(scenario)
    # The model holds no saved row: compare the computed facts and the workbook's saved cells with the plan.
    facts = plan_facts(scenario_inputs(scenario)).years
    households = ['Single'] * 4 if solo else ['Joint', 'Survivor', 'Survivor', 'Survivor']
    assert [year.household for year in facts] == [row.projection['CH'] for row in scenario.years] == households
    assert [p.filing_status for p in model.periods] == (['Single'] * 4 if solo else ['MFJ', 'Single', 'Single', 'Single'])
    period = model.periods[1]
    assert period.social_security == (40_000 if solo else 24_000)
    # Computed at full precision since stage S1a: the survivor share of 42,000 is 29,400 in its last digits.
    assert abs(period.core_spending - (42_000 if solo else 29_400)) < 1e-6, period.core_spending
    assert scenario.opening_roth['D'] == (8_000 if solo else 4_000)
    assert scenario.opening_roth['E'] == (0 if solo else 4_000)
    if solo:
        assert all(not p.has_spouse and not p.survivor for p in model.periods)
        assert facts[1].aca[2] == scenario.years[1].health['O'] == 15_960
    rollforward = model.run(model.baseline_returns, audit=True)
    receipt = reconcile(model, rollforward)
    # The years from the first brokerage sale with a yield are known H2 differences, counted, not compared.
    # Both profiles first sell with a yield in their second year: one year of 96 values is compared.
    assert (receipt['years'], receipt['years_reconciled'], receipt['values_compared'], receipt['known_h2_values']) \
        == (4, 1, 96, 288), receipt
    print(f'PASS {path.stem}: {receipt["values_compared"]} annual workbook values reconciled in '
          f'{receipt["years_reconciled"]} years; {receipt["known_h2_values"]} values in {receipt["known_h2_years"]} '
          f'years from the first brokerage sale with a yield are known H2 differences.', flush=True)


def verify_invalid(path: Path, expected: str) -> None:
    """An invalid profile must suppress projection values and name the input error."""
    book = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    try:
        assert book['Inputs']['B70'].value == 0
        assert expected in book['Inputs']['B71'].value
        assert book['Projection']['CH5'].value in (None, '')
    finally:
        book.close()


def main() -> None:
    """Build and compare a primary-only and a joint-to-survivor diagnostic."""
    office = which('soffice')
    if office is None:
        raise SystemExit('LibreOffice Calc is required for the filing-profile acceptance check.')
    with TemporaryDirectory() as directory:
        root = Path(directory)
        template = ROOT / 'workbook/build-template.xlsx'
        plan, xml, draft = (root / name for name in ('plan.json', 'authored.xlsx', 'draft.xlsx'))
        steps = (('model_plan.py', template, plan, '--test-single-filing-profile'),
                 ('author_model.py', plan, xml), ('package_model.py', template, plan, xml, draft))
        for tool, *args in steps:
            run([executable, str(ROOT / 'tools' / tool), *map(str, args)], check=True, capture_output=True)
        inputs = {f'{c}{r}': v for c in 'DE' for r, v in BASE.items()}
        inputs.update({'D137': 'Single', 'E137': 'Joint'})
        inputs.update({f'D{r}': 'Unused' for r in (54, 55, 56, 57)})
        inputs.update({f'D{r}': None for r in (
            9, 11, 90, 91, 92, 94, 96, 103, 105, 107, 109, 111, 113, 115, 117, 118, 120, 126,
        )})
        verify_profile(calculate(draft, root, 'single', inputs | {'B4': 1}, office), solo=True)
        verify_profile(calculate(draft, root, 'survivor', inputs | {'B4': 2}, office), solo=False)
        verify_invalid(calculate(draft, root, 'formula-profile', inputs | {'B4': 1, 'D137': '="Single"'}, office),
                       'Enter Joint or Single')
        verify_invalid(calculate(draft, root, 'spouse-owner', inputs | {'B4': 1, 'D97': 2}, office),
                       'assign the traditional account')


if __name__ == '__main__':
    main()
