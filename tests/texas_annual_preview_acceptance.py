"""Compare Texas, Florida and the existing California calculations in Calc."""

from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from zipfile import ZipFile

from florida_policy_parity import CONVERSION_REQUEST, CONVERSION_SCENARIO, calculate, verify_conversions
from native_model_acceptance import validate_trial
from risk_engine.annual import AnnualModel, reconcile
from risk_engine.scenario import Scenario, ScenarioError, load_state_runtime_scenario
from state_catalog import PREVIEW_MARKET_DISABLED, PREVIEW_SCHEMA
from state_filing_preview_acceptance import BASE_INPUTS, preview_scenario, verify_annual, verify_invalid
from state_tax_table import state_codes
from state_policy import CALIFORNIA_POLICY, FLORIDA_POLICY, TEXAS_POLICY, WORKBOOK_JURISDICTION_ERROR
from xlsx_read import Workbook, q, sheet_parts


def verify_preview(path: Path, state: str, trial: int) -> Scenario:
    """Reconcile the base and live trial and confirm that stored results stay unavailable."""
    scenario = preview_scenario(path)
    assert scenario.state_policy.jurisdiction == state
    model = AnnualModel(scenario)
    receipt = reconcile(model, model.run(model.baseline_returns, audit=True))
    assert receipt['years'] == 4
    with Workbook(path) as book:
        effective_loss = 12_000 if state == 'CA' else 0
        assert book['Inputs']['D128'].value == 12_000
        for name in ('Inputs', 'Trial_Inputs'):
            assert book[name]['B136'].value == state
            assert book[name]['B128'].value == effective_loss
        for name in ('Projection', 'Trial_Projection'):
            ledger = book[name]
            assert ledger['BY5'].value == effective_loss
            assert ledger['AR6'].value > 0
            if state != 'CA':
                for column in ('AS', 'AT', 'AU', 'BX', 'BY', 'CC', 'CD'):
                    assert all(ledger[f'{column}{row}'].value == 0 for row in (6, 7)), (name, column)
        assert scenario.state_policy.version in book['Summary']['B7'].value
        assert ('Texas resident' in book['Summary']['B6'].value) == (state == 'TX')
        assert ('No Texas individual income tax' in book['Summary']['B7'].value) == (state == 'TX')
        assert book['Risk_Trials']['B3'].value == trial
        assert book['Risk_Trials']['C7'].value == 1
        assert book['Risk_Trials']['A8'].value in (None, '')
        assert book['Market_Paths']['AL3'].value == PREVIEW_MARKET_DISABLED
        assert book['Market_Paths']['BB3'].value in (None, '')
        assert book['Risk_Data']['Z1'].value == 'invalid'
        assert book['Risk_Data']['Z2'].value == PREVIEW_SCHEMA
        assert all(book['Risk_Data'][f'Z{row}'].value in (None, '') for row in range(6, 12))
    try:
        load_state_runtime_scenario(path)
    except ScenarioError as error:
        assert 'state catalog preview' in str(error), error
    else:
        raise AssertionError('The state catalog preview entered native runtime admission.')
    print(f'PASS {path.stem}: {receipt["values_compared"]:,} annual values', flush=True)
    validate_trial(path, path, allow_state_filing_preview=True)
    return scenario


def same_annual(actual: Scenario, expected: Scenario) -> None:
    """Compare every independent reader snapshot, including opening balances."""
    assert actual.years == expected.years
    for name in ('opening_projection', 'opening_cash', 'opening_health', 'opening_roth'):
        assert getattr(actual, name) == getattr(expected, name), name


def check_household(source: Path, baseline: Path, root: Path, office: str, profile: str, trial: int) -> None:
    """Compare matched Florida and Texas, then both California build versions."""
    label = profile.lower()
    inputs = {**BASE_INPUTS, 'D137': profile, 'D139': 'MFJ' if profile == 'Joint' else 'Single'}
    fl = calculate(source, root, f'fl-{label}', office, inputs={**inputs, 'D136': 'FL'}, trial=trial)
    tx = calculate(fl, root, f'tx-{label}', office, inputs={'D136': 'TX'}, trial=trial)
    florida = verify_preview(fl, 'FL', trial)
    texas = verify_preview(tx, 'TX', trial)
    same_annual(texas, florida)
    assert texas.digest != florida.digest
    ca = calculate(tx, root, f'ca-{label}', office, inputs={'D136': 'CA'}, trial=trial)
    old = calculate(baseline, root, f'ca-v5-{label}', office, inputs={**inputs, 'D136': 'CA'}, trial=trial)
    california = verify_preview(ca, 'CA', trial)
    verify_annual(old, CALIFORNIA_POLICY, profile, preview=True)
    same_annual(california, preview_scenario(old))
    print(f'PASS {profile}: exact FL/TX annual parity and exact CA v5 parity', flush=True)


def check_conversion(source: Path, root: Path, office: str) -> None:
    """Verify that targeting includes the same tax and ACA rules after switching states."""
    targeting = {'B5': 61, 'B21': CONVERSION_REQUEST, 'B36': CONVERSION_REQUEST}
    overrides = {**CONVERSION_SCENARIO, 'B130': 2026, 'D52': 36_000, 'D104': 65, 'D121': 1, 'D137': 'Single'}
    florida = calculate(source, root, 'fl-conversion', office, inputs=overrides, trial=0, targeting=targeting)
    texas = calculate(florida, root, 'tx-conversion', office, inputs={'D136': 'TX'}, trial=0, targeting=targeting)
    for path, policy in ((florida, FLORIDA_POLICY), (texas, TEXAS_POLICY)):
        verify_conversions(path, policy, scenario=preview_scenario(path))
    same_annual(preview_scenario(texas), preview_scenario(florida))


def main() -> None:
    """Run the preview package, calculation and admission checks."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('workbook', type=Path, help='Packaged Texas annual preview')
    parser.add_argument('baseline', type=Path, help='Packaged v5 CA/FL annual preview')
    parser.add_argument('--soffice', default='soffice')
    args = parser.parse_args()
    with ZipFile(args.workbook) as archive:
        assert 'xl/vbaProject.bin' not in archive.namelist()
        inputs = ElementTree.fromstring(archive.read(sheet_parts(archive)['Inputs']))
        validations = inputs.find(q('dataValidations'))
        rule, = (rule for rule in validations if rule.get('sqref') == 'D136:F136')
        # The preview prices every state from the shared table, so its list is the table's header.
        assert rule.get('type') == 'list' and rule.findtext(q('formula1')) == state_codes()
    with TemporaryDirectory(prefix='texas-annual-preview-') as directory, ThreadPoolExecutor(max_workers=2) as pool:
        root = Path(directory)
        jobs = [pool.submit(check_household, args.workbook, args.baseline, root, args.soffice, profile, trial)
                for profile, trial in (('Joint', 1), ('Single', 1001))]
        invalid = calculate(args.workbook, root, 'unsupported-state', args.soffice,
                            inputs={**BASE_INPUTS, 'D136': 'NY'}, trial=1)
        verify_invalid(invalid, WORKBOOK_JURISDICTION_ERROR, 'Inputs!D136')
        for job in jobs:
            job.result()
        # After the households: the conversion check runs the engine by the rule before H2
        # (``h2_undone``), which changes the engine for the whole process while it runs.
        check_conversion(args.workbook, root, args.soffice)


if __name__ == '__main__':
    main()
