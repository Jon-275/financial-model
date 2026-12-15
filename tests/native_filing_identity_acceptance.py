"""Verify the packaged v3 Single diagnostic through native Calc save and reopen."""

from argparse import ArgumentParser
from collections.abc import Callable
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from lxml import etree

from irmaa_return_history_acceptance import COMMON, build
from desktop_policy_preflight import prepare as prepare_state_macro
from filing_profile import MARKET_DISABLED_REASON
from filing_risk_identity import FILING_NATIVE_SCHEMA, FILING_ROWS, FilingRiskIdentity
from filing_risk_identity import read_selected_filing_identity, validate_native_filing_context
from native_bootstrap import bootstrap
from package_macro import package_macro
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook, q, sheet_parts


CASES = {
    'known': {},
    'active-edit': {'D139': 'MFJ'},
    'inactive-edit': {'E139': 'MFJ'},
    'blank': {f'D{row}': None for row in (122, 123, 138, 139, 140, 141)} | {'D104': 65},
    'base-ready-batch-blocked': {'D53': 63, 'D104': 64, 'D141': None},
    'longevity-blocked': {'D53': 63, 'D104': 64, 'D141': None},
    'longevity-ready': {'D53': 63, 'D104': 64},
}


def calculate(draft: Path, root: Path, name: str, office: str, *, trial: int = 2001) -> Path:
    """Create a disposable trial input and recalculate it in an isolated profile."""
    source, output = root / f'{name}.xlsx', root / name
    output.mkdir()
    overrides = {'Inputs': {'B4': 1, **{f'D{row}': value for row, value in COMMON.items()}, **CASES[name]},
                 'Risk_Trials': {'B3': trial}, 'Risk_Settings': {'B31': 0}}
    prepare_xlsx(draft, source, overrides, compact=True)
    return recalculate(source, output, output / 'profile', office, 600)


def inspect(path: Path) -> tuple[FilingRiskIdentity, str]:
    """Check literal inputs, calculated values, versions and the still-blocked report."""
    with Workbook(path) as book:
        inputs, tables, results, market = (book[name] for name in ('Inputs', 'Tax_Tables', 'Risk_Data', 'Market_Paths'))
        schema = results['Z2']
        assert schema.value == FILING_NATIVE_SCHEMA and schema.formula is None
        assert tables['B266'].value == 'workbook-state-policy-v1'
        assert tables['B267'].value == 'ca-individual-v2'
        assert inputs['B136'].value == 'CA'
        assert inputs['B142'].value == market['AL5'].value == market['AL6'].value == market['J3'].value == 'OK'
        assert market['AL3'].value == MARKET_DISABLED_REASON
        assert book['Trial_Inputs']['B70'].value > 1
        assert book['Risk_Trials']['C7'].value == 0
        assert book['Risk_Trials']['B8'].value is None
        assert all(results[address].value in (None, '') for address in ('Z6', 'Z7', 'Z8'))
        assert results['Z1'].value == 'invalid'

        selected = ('B4', *(f'{col}{row}' for row in FILING_ROWS for col in 'BDEF'))
        raw = {address: '=' + inputs[address].formula if inputs[address].formula is not None else inputs[address].value
               for address in selected}
        cached = {address: inputs[address].value for address in selected if address.startswith('B')}
        identity = read_selected_filing_identity(raw, cached)
        context = market['BB3'].value
        assert isinstance(context, str) and market['BB3'].formula is not None
        validate_native_filing_context(schema.value, context, filing_identity=identity,
                                       raw_tables={address: tables[address].value for address in ('A268', 'B268')})
        return identity, context


def stale_cache(path: Path, target: Path, sheet: str, address: str, wrong_value: str) -> None:
    """Change a saved formula result while keeping its formula and input values."""
    with ZipFile(path) as original, ZipFile(target, 'x') as changed:
        target_part = sheet_parts(original)[sheet]
        for member in original.infolist():
            data = original.read(member)
            if member.filename == target_part:
                xml = etree.fromstring(data)
                cell = xml.find(f".//{q('c')}[@r='{address}']")
                assert cell is not None and cell.find(q('f')) is not None
                saved = cell.find(q('v'))
                assert saved is not None
                saved.text = wrong_value
                cell.set('t', 'str')
                data = etree.tostring(xml, encoding='UTF-8', xml_declaration=True)
            changed.writestr(member, data)


def reject(action: Callable[[], object], expected: str) -> None:
    """Require the specific reason an invalid or publishing action was refused."""
    try:
        action()
    except ValueError as error:
        assert expected in str(error), (expected, str(error))
    else:
        raise AssertionError(f'Expected refusal containing {expected!r}')


def verify_batch_history(draft: Path, root: Path, office: str) -> None:
    """Calculate the same return inputs against the base and age-105 horizons."""
    cases = (('base-ready-batch-blocked', 2001, 63, 'OK', False),
             ('longevity-blocked', 2204, 105, 'opening-year return', False),
             ('longevity-ready', 2204, 105, 'OK', True))
    for name, trial, end_age, inspection, ready in cases:
        calculated = calculate(draft, root, name, office, trial=trial)
        with Workbook(calculated) as book:
            market = book['Market_Paths']
            assert book['Inputs']['B142'].value == 'OK'
            assert market['F3'].value == end_age
            assert inspection in market['AL5'].value
            assert market['AL6'].formula and 'MAX(Inputs!$B$53,105)' in market['AL6'].formula
            assert ('OK' if ready else 'opening-year return') in market['AL6'].value
            assert market['AL3'].value == MARKET_DISABLED_REASON
            assert book['Risk_Trials']['C7'].value == 0
            assert not book['Risk_Data']['Z6'].value
    print('PASS full-batch history through age 105, with the guarded batch still disabled.')


def verify(draft: Path, root: Path, office: str) -> None:
    """Verify binding, no-op inactive edits, stale caches and the publication refusal."""
    known, active, inactive, blank = (calculate(draft, root, name, office) for name in ('known', 'active-edit', 'inactive-edit', 'blank'))
    identity, record = inspect(known)
    assert identity.values == ('Single', 'MFJ', 'Single', 2025, 2026)
    assert inspect(inactive) == (identity, record)
    changed, changed_record = inspect(active)
    assert changed.values == ('Single', 'MFJ', 'MFJ', 2025, 2026)
    assert changed_record == record.removesuffix(identity.context_suffix) + changed.context_suffix
    absent, blank_record = inspect(blank)
    assert absent.values == ('Single', None, None, None, None)
    assert blank_record.endswith(absent.context_suffix)

    corrupt_inputs, corrupt_context = root / 'stale-inputs.xlsx', root / 'stale-context.xlsx'
    stale_cache(known, corrupt_inputs, 'Inputs', 'B139', 'MFJ')
    reject(lambda: inspect(corrupt_inputs), 'Inputs!B139 saved filing')
    stale_cache(known, corrupt_context, 'Market_Paths', 'BB3', changed_record)
    reject(lambda: inspect(corrupt_context), 'does not match the selected filing')

    default_macro, state_macro, published = (root / name for name in ('default.xlsm', 'state.xlsm', 'published.xlsx'))
    reject(lambda: package_macro(draft, default_macro), 'filing-profile workbook')
    reject(lambda: prepare_state_macro(draft, state_macro), 'filing-profile workbook')
    # Use the verified Calc output to exercise bootstrap's existing reader and publication order.
    with patch('native_bootstrap._calculate', return_value=known):
        reject(lambda: bootstrap(draft, published, office, 600), 'Build the native template')
    assert not any(path.exists() for path in (default_macro, state_macro, published))
    verify_batch_history(draft, root, office)
    print('PASS native filing identity, active/inactive edits, blank history, stale caches and publication refusals.')


def main() -> None:
    """Build and check the guarded diagnostic in isolated disposable paths."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--work-dir', type=Path)
    parser.add_argument('--soffice', default=which('soffice'))
    args = parser.parse_args()
    if args.soffice is None:
        parser.error('LibreOffice Calc is required.')
    with TemporaryDirectory() as directory:
        root = Path(directory) if args.work_dir is None else args.work_dir.resolve()
        if args.work_dir is not None:
            root.mkdir()
        verify(build(root, mode='--test-single-native-identity'), root, args.soffice)


if __name__ == '__main__':
    main()
