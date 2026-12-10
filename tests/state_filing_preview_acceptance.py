"""Recalculate state and household choices in a preview or a release in Calc."""

from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from zipfile import ZipFile

import input_order
from filing_profile import PROFILE_ROW
from florida_policy_parity import CONVERSION_REQUEST, CONVERSION_SCENARIO, calculate, verify_conversions
from irmaa_return_history_acceptance import COMMON
from native_capture_acceptance import prepare_trial_copy
from native_model_acceptance import validate_trial
from prepare_native_cache import prepare_cache_copy
from risk_engine.annual import AnnualModel, reconcile
from risk_engine.scenario import Scenario, ScenarioError, load_scenario
import state_filing
import state_catalog
import state_tax_table
from state_policy import (
    CALIFORNIA_POLICIES, CALIFORNIA_POLICY, FLORIDA_POLICY, TEXAS_POLICY, StatePolicy, WORKBOOK_JURISDICTION_ERROR,
    saved_california,
)
from six_state_workbook_acceptance import verify_dropdowns
from workbook_recalc import recalculate
from xlsx_acceptance import is_retirement_fixture, prepare_xlsx, use_editable_scenario
from xlsx_read import Workbook, q, sheet_parts


BASE_INPUTS = {
    'B4': 1, 'B130': 2026, **{f'D{row}': value for row, value in COMMON.items()},
    'D10': 64, 'D12': 90_000, 'D36': 48_000, 'D104': 64, 'D128': 12_000,
}
FILING_CASES = (
    (CALIFORNIA_POLICY, 'Joint', 1), (CALIFORNIA_POLICY, 'Single', 2201),
    (FLORIDA_POLICY, 'Joint', 1001), (FLORIDA_POLICY, 'Single', 1),
)
TEXAS_CASES = ((TEXAS_POLICY, 'Joint', 1001), (TEXAS_POLICY, 'Single', 1))


def preview_scenario(path: Path) -> Scenario:
    """Read the preview only through the explicit independent annual route."""
    try:
        load_scenario(path)
    except ScenarioError as error:
        assert 'preview' in str(error), error
    else:
        raise AssertionError('The guarded preview entered the ordinary analysis route.')
    return load_scenario(path, allow_state_filing_preview=True)


def verify_annual(
    path: Path, policy: StatePolicy, profile: str, *, preview: bool,
    schema: str = state_filing.NATIVE_SCHEMA, active_trial: int | None = None,
) -> None:
    """Check selected state, household, payroll, Medicare and the stored-results guard."""
    if active_trial is None:
        scenario = preview_scenario(path) if preview else load_scenario(path)
        # A California workbook is read under the version it names.
        assert (scenario.state_policy is policy or policy is CALIFORNIA_POLICY
                and scenario.state_policy in CALIFORNIA_POLICIES.values()) and scenario.inputs[PROFILE_ROW] == profile
        model = AnnualModel(scenario)
        receipt = reconcile(model, model.run(model.baseline_returns, audit=True))
        assert receipt['years'] == 4
    with Workbook(path) as book:
        inputs, trial_inputs = book['Inputs'], book['Trial_Inputs']
        assert inputs['B136'].value == trial_inputs['B136'].value == policy.jurisdiction
        assert inputs['B137'].value == trial_inputs['B137'].value == profile
        assert inputs['B141'].value == trial_inputs['B141'].value == 2026
        expected_loss = 12_000 if policy is CALIFORNIA_POLICY else 0
        assert inputs['F128' if active_trial is not None else 'D128'].value == 12_000
        assert inputs['B128'].value == trial_inputs['B128'].value == expected_loss
        for name in ('Projection', 'Trial_Projection'):
            projection = book[name]
            assert projection['BY5'].value == expected_loss
            assert projection['CH6'].value == profile
            assert projection['CH7'].value == ('Survivor' if profile == 'Joint' else 'Single')
            assert projection['F6'].value == ('MFJ' if profile == 'Joint' else 'Single')
            assert projection['F7'].value == 'Single'
            assert projection['AR6'].value > 0
            assert (projection['AU6'].value > 0 if policy is CALIFORNIA_POLICY else projection['AU6'].value == 0)
            if policy in (FLORIDA_POLICY, TEXAS_POLICY):
                assert projection['AT6'].value == projection['AT7'].value == 0
            elif active_trial is not None:
                assert projection['AS6'].value > 0 and projection['AT6'].value > 0
        for name in ('Healthcare', 'Trial_Healthcare'):
            assert book[name]['W7'].value == 1
        market, results = book['Market_Paths'], book['Risk_Data']
        assert market['J3'].value == market['AL4'].value == market['AL5'].value == market['AL6'].value == 'OK'
        assert inputs['B142'].value == 'OK'
        assert results['Z2'].value == schema
        if active_trial is not None:
            assert inputs['B4'].value == 3
            assert market['AL3'].value == 'OK' and results['Z1'].value != 'current'
            assert book['Risk_Trials']['B3'].value == active_trial
        elif preview:
            assert market['AL3'].value == state_filing.PREVIEW_MARKET_DISABLED
            assert market['BB3'].value in (None, '') and results['Z1'].value == 'invalid'
            assert all(results[f'Z{row}'].value in (None, '') for row in range(6, 12))
        else:
            assert market['AL3'].value == 'OK'
            prefix = state_catalog.NATIVE_CONTEXT if schema == state_catalog.NATIVE_SCHEMA else state_filing.NATIVE_CONTEXT
            assert market['BB3'].value.startswith(prefix)
            assert results['Z1'].value != 'current'
        assert book['Risk_Trials']['C7'].value == 1
        first_stored_path = book['Risk_Trials']['A8'].value
        assert first_stored_path in (None, '') if preview or active_trial is not None else first_stored_path == 1
        opening_filing = 'Married Filing Jointly' if profile == 'Joint' else 'Single'
        assert opening_filing in book['Summary']['B5'].value
        # The caption names the California version the workbook was built for.
        assert (saved_california(book['Tax_Tables']['B267'].value) if policy is CALIFORNIA_POLICY
                else policy).version in book['Summary']['B7'].value
        assert opening_filing in book['Annual Detail']['B3'].value
        if active_trial is not None:
            assert f'State tax {policy.jurisdiction}' in book['Summary']['B7'].value
            assert f'State {policy.jurisdiction}' in book['Annual Detail']['B3'].value
    if active_trial is not None:
        print(f'PASS active {path.stem}: base and trial {active_trial} filing, payroll, state tax and Medicare.',
              flush=True)
    else:
        print(f'PASS {path.stem}: {receipt["values_compared"]:,} base annual values.', flush=True)
        validate_trial(path, path, allow_state_filing_preview=preview)


def verify_invalid(path: Path, prefix: str, location: str) -> None:
    """Check a malformed active control blocks annual calculations and trial inspection."""
    with Workbook(path) as book:
        assert book['Inputs']['B70'].value == book['Trial_Inputs']['B70'].value == 0
        assert book['Market_Paths']['J3'].value.startswith(prefix)
        assert book['Risk_Data']['Z1'].value == 'invalid'
    try:
        load_scenario(path, allow_state_filing_preview=True)
    except ScenarioError as error:
        assert location in str(error), error
    else:
        raise AssertionError(f'The preview accepted invalid input at {location}.')
    print(f'PASS {path.stem}: {location} blocks the base and trial.', flush=True)


def verify_longer_history(path: Path) -> None:
    """Allow a short inspection when only the extended batch needs a past return."""
    preview_scenario(path)
    with Workbook(path) as book:
        market = book['Market_Paths']
        assert book['Inputs']['B142'].value == market['AL5'].value == market['J3'].value == 'OK'
        assert market['AL6'].value.startswith('Enter the matching tax year')
        assert book['Risk_Trials']['C7'].value == 1
    print('PASS the short inspection stays available when only a longer trial needs the return.', flush=True)


def verify_active(workbook: Path, office: str) -> None:
    """Exercise both filing choices in the editable scenario for CA, FL and TX."""
    verify_dropdowns(workbook)
    with TemporaryDirectory(prefix='state-filing-active-') as directory, ThreadPoolExecutor(max_workers=2) as pool:
        root = Path(directory)
        source = root / 'clean.xlsm'
        prepare_trial_copy(workbook, source)

        def annual(policy: StatePolicy, profile: str, trial: int) -> None:
            name = f'{policy.jurisdiction.lower()}-{profile.lower()}'
            answers = {**BASE_INPUTS, 'D136': policy.jurisdiction, 'D137': profile,
                       'D139': 'MFJ' if profile == 'Joint' else 'Single'}
            changes = {'Inputs': answers, 'Risk_Trials': {'B3': trial},
                       'Risk_Settings': {'B29': 1}, 'Risk_Data': {'Z6': 'running'}}
            use_editable_scenario(changes)
            fixture, output = root / f'{name}.xlsm', root / name
            output.mkdir()
            prepare_xlsx(source, fixture, changes, compact=True)
            result = recalculate(fixture, output, output / 'profile', office, 600)
            verify_annual(result, policy, profile, preview=False,
                          schema=state_catalog.ORDERED_OREGON_COMMON_MEDICARE_SCHEMA, active_trial=trial)

        for future in [pool.submit(annual, *case) for case in FILING_CASES + TEXAS_CASES]:
            future.result()


def main() -> None:
    """Verify applicable state and household combinations and tax guards."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('workbook', type=Path, help='Packaged combined workbook')
    parser.add_argument('--runtime', action='store_true', help='Check the runnable release layout')
    parser.add_argument('--soffice', default='soffice')
    args = parser.parse_args()
    if args.runtime and is_retirement_fixture(args.workbook):
        verify_active(args.workbook, args.soffice)
        return
    runtime_schema = state_filing.NATIVE_SCHEMA
    if args.runtime:
        with Workbook(args.workbook) as book:
            count, record = (book['Risk_Data'][key].value for key in ('Z10', 'Z8'))
            runtime_schema = book['Risk_Data']['Z2'].value
            assert runtime_schema in (state_filing.NATIVE_SCHEMA, state_catalog.NATIVE_SCHEMA)
    with ZipFile(args.workbook) as archive:
        parts = sheet_parts(archive)
        ordered = input_order.SHEET in parts
        sheet_name, address = input_order.literal_location('D137', ordered=ordered)
        sheet = ElementTree.fromstring(archive.read(parts[sheet_name]))
        rules = sheet.find(q('dataValidations'))
        expected = address if ordered else 'D137:F137'
        filing_rule, = (rule for rule in rules if rule.get('sqref') == expected)
        assert filing_rule.get('type') == 'list' and filing_rule.findtext(q('formula1')) == '"Joint,Single"'
        if args.runtime:
            state_sheet, state_address = input_order.literal_location('D136', ordered=ordered)
            assert state_sheet == sheet_name
            targets = [f'{column}{state_address[1:]}' for column in 'DEF'] if ordered else ['D136:F136']
            # A catalog workbook built since the shared state table lists the table's header;
            # one built before lists its three states by name.
            choices = ({'"CA,FL,TX"', state_tax_table.state_codes()} if runtime_schema == state_catalog.NATIVE_SCHEMA
                       else {'"CA,FL"'})
            for target in targets:
                state_rule, = (rule for rule in rules if rule.get('sqref') == target)
                assert state_rule.get('type') == 'list' and state_rule.findtext(q('formula1')) in choices
    with TemporaryDirectory(prefix='state-filing-preview-') as directory, ThreadPoolExecutor(max_workers=2) as pool:
        root = Path(directory)
        source = args.workbook
        if args.runtime:
            cached = root / 'release-cache.xlsm'
            checked = prepare_cache_copy(source, cached, count, record)
            print(f'Checked {checked:,} saved assumption records before the state and filing matrix.', flush=True)
            source = cached

        def annual(policy: StatePolicy, profile: str, trial: int) -> None:
            """Calculate and independently price one state and household combination."""
            name = f'{policy.jurisdiction.lower()}-{profile.lower()}'
            answers = {**BASE_INPUTS, 'D136': policy.jurisdiction, 'D137': profile,
                       'D139': 'MFJ' if profile == 'Joint' else 'Single'}
            path = calculate(source, root, name, args.soffice, inputs=answers, trial=trial)
            verify_annual(path, policy, profile, preview=not args.runtime, schema=runtime_schema)

        def invalid(name: str, address: str, value: str | int, prefix: str) -> None:
            """Calculate one deliberately invalid active input."""
            answers = {**BASE_INPUTS, 'D136': 'FL', address: value}
            path = calculate(args.workbook, root, name, args.soffice, inputs=answers, trial=1)
            verify_invalid(path, prefix, f'Inputs!{address}')

        cases = FILING_CASES
        if runtime_schema == state_catalog.NATIVE_SCHEMA:
            cases += TEXAS_CASES
        futures = [pool.submit(annual, policy, profile, trial) for policy, profile, trial in cases]
        if args.runtime:
            for future in futures:
                future.result()
            return
        futures.extend(pool.submit(invalid, name, address, value, prefix) for name, address, value, prefix in (
            ('invalid-state', 'D136', 'fl', WORKBOOK_JURISDICTION_ERROR),
            ('invalid-profile', 'D137', 'single', 'Check household identity'),
            ('invalid-history', 'D141', 2025, 'Enter the matching tax year'),
        ))
        for future in futures:
            future.result()

        longer = calculate(args.workbook, root, 'longer-history', args.soffice,
                           inputs={**BASE_INPUTS, 'D136': 'FL', 'D53': 63, 'D141': None}, trial=1)
        verify_longer_history(longer)
        targeting = {'B5': 61, 'B21': CONVERSION_REQUEST, 'B36': CONVERSION_REQUEST}
        florida = calculate(args.workbook, root, 'single-conversion-fl', args.soffice, trial=0, targeting=targeting,
                            inputs={**CONVERSION_SCENARIO, 'B130': 2026, 'D52': 36_000, 'D104': 65,
                                    'D121': 1, 'D137': 'Single'})
        verify_conversions(florida, FLORIDA_POLICY, scenario=preview_scenario(florida))
        california = calculate(florida, root, 'single-conversion-ca', args.soffice,
                               inputs={'D136': 'CA'}, trial=0, targeting=targeting)
        verify_conversions(california, CALIFORNIA_POLICY, scenario=preview_scenario(california))


if __name__ == '__main__':
    main()
