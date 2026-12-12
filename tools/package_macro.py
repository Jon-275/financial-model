"""Build the desktop workbook's VBA project from its reviewed text source."""

from argparse import ArgumentParser
from collections.abc import Callable
from io import BytesIO
from os import link
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree
from openpyxl import Workbook, load_workbook
from pyopenvba import ExcelFile
from pyopenvba.cfb import CFB
from pyopenvba.vba import decompress

import input_order
from oregon_state_details import PREFLIGHT_SCHEMA as OREGON_ORDERED_PREFLIGHT_SCHEMA
from oregon_combined_credit_quote import SCHEMA as OREGON_COMBINED_QUOTE_SCHEMA, SHEET as OREGON_COMBINED_QUOTE_SHEET
from ordered_input_runner import runner_source as ordered_runner_source
from filing_native_candidate import verify_filing_candidate
from filing_policy_runner import filing_policy_runner_source, reject_filing_runner_layout
from kansas_market_runner import kansas_market_runner_source
from kansas_market_workbook import require_kansas_market_layout
from oregon_market_runner import (
    ORDERED_SCHEMA as OREGON_ORDERED_NATIVE_SCHEMA, SCHEMA as OREGON_NATIVE_SCHEMA,
    oregon_market_runner_source, require_oregon_market_layout,
)
from kansas_dated_savings_workbook import SCHEMA as KANSAS_DATED_SAVINGS_SCHEMA
from release_workbook import approved_workbook_receipt
from risk_engine.scenario import workbook_has_explicit_state_policy
import state_catalog
from shared_catalog_runner import require_layout as require_shared_layout, runner_source as shared_runner_source
from state_policy import (
    KANSAS_MARKET_NATIVE_SCHEMAS, KANSAS_MARKET_WORKBOOK_SCHEMAS, KANSAS_PREVIEW_SCHEMAS,
    WORKBOOK_CA_POLICY_VERSION_CELL, WORKBOOK_STATE_POLICY_SCHEMA_CELL, StatePolicy, runner_for, saved_california,
)
from formula_sources import SourceBank
from state_policy_runner import (
    FIRST_YEAR_SOURCES, state_policy_runner_source, verify_pairing, with_source_bank, workbook_source_bank,
)
from vba_declarations import audit_vba_declarations, desktop_vba
from xlsx_values import X, sheet_parts
from vba_installation import MACRO_TYPE, WORKBOOK_TYPE, verify_installation_tree


SOURCE = Path(__file__).resolve().parent / 'vba' / 'RunMarketRisk.bas'
MODULE = 'MarketRiskRunner'
MFS_DIAGNOSTIC_SHEETS = {'mfs diagnostic', 'mfs inputs', 'mfs returns', 'mfs audit'}
MFS_DIAGNOSTIC_MARKER = '_mfs_diagnostic_v1'


def _reject_mfs_diagnostic(book: etree._Element) -> None:
    """Keep the separate-return source workbook out of all runner packages."""
    sheets = {sheet.get('name', '').casefold() for sheet in book.findall('{*}sheets/{*}sheet')}
    markers = {name.get('name', '').casefold() for name in book.findall('{*}definedNames/{*}definedName')}
    if MFS_DIAGNOSTIC_SHEETS.intersection(sheets) or MFS_DIAGNOSTIC_MARKER in markers:
        raise ValueError('The one-year MFS diagnostic cannot use the Retirement Planner runner.')


def audit_project_metadata(payload: bytes, module_names: set[str], *, excel_saved: bool = False) -> None:
    """Check the build's project layout and local-profile text in its binary records."""
    project = CFB.from_bytes(payload)
    streams = set(project.list_streams_at(('VBA',)))
    required = module_names | {'dir', '_VBA_PROJECT'}
    extras = streams - required
    if (set(project.list_storages_at()) != {'VBA'}
            or set(project.list_streams_at()) != {'PROJECT', 'PROJECTwm'}
            or project.list_storages_at(('VBA',))
            or not required <= streams
            or any(not excel_saved or not re.fullmatch(r'__SRP_[0-9a-f]+', name) for name in extras)):
        raise ValueError('The source-built VBA project contains unexpected records.')
    # The directory is compressed. Excel also stores library paths as UTF-16.
    directory = decompress(project.get_stream_at(('VBA',), 'dir'))
    for record in (payload, directory):
        for location in ('/users/', '/home/', '\\users\\', 'macintosh hd:users:'):
            for encoding in ('ascii', 'utf-16le', 'utf-16be'):
                if location.encode(encoding) in record.lower():
                    raise ValueError('The VBA project contains a local profile path.')


def _runner_source(state_policy_preflight: bool, test_runner_source: str | None, *,
                   source_bank: SourceBank | Callable[[], SourceBank | None] | None = None, **selection: Any) -> str:
    """Select the runner and fit its per-year funding refresh to the workbook's source bank.

    Packaging and verification pass the bank read from the workbook. Without one, or for a
    workbook with no trial solver, the released text keeps its placeholder rows.
    """
    source = _selected_runner_source(state_policy_preflight, test_runner_source, **selection)
    return _fitted_runner(source, test_runner_source, source_bank)


def _fitted_runner(source: str, test_runner_source: str | None,
                   source_bank: SourceBank | Callable[[], SourceBank | None] | None) -> str:
    """Fit a selected runner's per-year funding refresh to the workbook's source bank."""
    if test_runner_source is not None or FIRST_YEAR_SOURCES not in source or source_bank is None:
        return source
    bank = source_bank() if callable(source_bank) else source_bank
    return source if bank is None else with_source_bank(source, bank)


def _selected_runner_source(state_policy_preflight: bool, test_runner_source: str | None, *,
                            filing_candidate: bool = False, multi_state_preflight: bool = False,
                            state_filing_preflight: bool = False, state_catalog_preflight: bool = False,
                            oregon_market_preflight: bool = False, kansas_market_preflight: bool = False,
                            kansas_variable_cpi_preflight: bool = False, kansas_invested_preflight: bool = False,
                            ordered_catalog_preflight: bool = False, ordered_catalog_marketplace: bool = False,
                            ordered_five_state_invested_preflight: bool = False, ordered: bool = False,
                            retirement_source_sha256: str | None = None, retirement_receipt_recovery: bool = False) -> str:
    """Select one audited source without changing the published default."""
    if retirement_receipt_recovery and retirement_source_sha256 is None:
        raise ValueError('Select the six-state retirement source with the receipt recovery writer.')
    kansas_modes = (kansas_market_preflight, kansas_variable_cpi_preflight, kansas_invested_preflight)
    private_catalogs = (ordered_catalog_preflight, ordered_catalog_marketplace, ordered_five_state_invested_preflight,
                        retirement_source_sha256 is not None)
    if any(private_catalogs):
        if (not ordered or state_policy_preflight or multi_state_preflight or state_filing_preflight
                or state_catalog_preflight or oregon_market_preflight or any(kansas_modes)
                or filing_candidate or test_runner_source is not None
                or sum(private_catalogs) != 1):
            raise ValueError('Select the private ordered catalog preflight on its own.')
        if retirement_source_sha256 is not None:
            from shared_cash_retirement_writer import runner_source

            return runner_source(SOURCE.read_text(encoding='ascii'), retirement_source_sha256,
                                 receipt_recovery=retirement_receipt_recovery)
        if ordered_five_state_invested_preflight:
            from shared_kansas_invested_runner import runner_source

            return runner_source(SOURCE.read_text(encoding='ascii'))
        return shared_runner_source(SOURCE.read_text(encoding='ascii'), marketplace=ordered_catalog_marketplace)
    if ordered and not (state_filing_preflight or state_catalog_preflight or oregon_market_preflight):
        raise ValueError('The ordered input layout requires the combined filing or state catalog preflight.')
    if any(kansas_modes):
        if (sum(kansas_modes) != 1
                or state_policy_preflight or multi_state_preflight or state_filing_preflight or state_catalog_preflight
                or oregon_market_preflight or filing_candidate or test_runner_source is not None):
            raise ValueError('Select the Kansas market preflight on its own.')
        return kansas_market_runner_source(SOURCE.read_text(encoding='ascii'), variable_cpi=kansas_variable_cpi_preflight,
                                           invested=kansas_invested_preflight)
    if oregon_market_preflight:
        if (state_policy_preflight or multi_state_preflight or state_filing_preflight or state_catalog_preflight
                or filing_candidate or test_runner_source is not None):
            raise ValueError('Select the Oregon market preflight on its own.')
        return oregon_market_runner_source(SOURCE.read_text(encoding='ascii'), ordered=ordered)
    if state_catalog_preflight:
        if (state_policy_preflight or multi_state_preflight or state_filing_preflight or filing_candidate
                or test_runner_source is not None):
            raise ValueError('The state catalog must use only its reviewed preflight.')
        source = state_policy_runner_source(SOURCE.read_text(encoding='ascii'), with_state_catalog=True)
        return ordered_runner_source(source) if ordered else source
    if state_filing_preflight:
        if state_policy_preflight or multi_state_preflight or filing_candidate or test_runner_source is not None:
            raise ValueError('The combined filing and state candidate must use only its reviewed preflight.')
        source = state_policy_runner_source(SOURCE.read_text(encoding='ascii'), with_state_filing_runtime=True)
        return ordered_runner_source(source) if ordered else source
    if multi_state_preflight:
        if state_policy_preflight or filing_candidate or test_runner_source is not None:
            raise ValueError('The multi-state candidate must use only its reviewed preflight.')
        return state_policy_runner_source(SOURCE.read_text(encoding='ascii'), with_multi_state_runtime=True)
    if filing_candidate:
        if state_policy_preflight or test_runner_source is not None:
            raise ValueError('The disposable filing candidate must use only its reviewed preflight.')
        return filing_policy_runner_source(SOURCE.read_text(encoding='ascii'))
    if test_runner_source is not None:
        if state_policy_preflight:
            raise ValueError('Use either the state-policy preflight or a local test source.')
        return test_runner_source
    source = SOURCE.read_text(encoding='ascii')
    return state_policy_runner_source(source) if state_policy_preflight else source


def verify_project(
    path: str | Path, *, state_policy_preflight: bool = False, test_runner_source: str | None = None,
    filing_candidate: bool = False, multi_state_preflight: bool = False, state_filing_preflight: bool = False,
    state_catalog_preflight: bool = False, oregon_market_preflight: bool = False, kansas_market_preflight: bool = False,
    kansas_variable_cpi_preflight: bool = False, kansas_invested_preflight: bool = False,
    ordered_catalog_preflight: bool = False, ordered_catalog_marketplace: bool = False,
    ordered_five_state_invested_preflight: bool = False, retirement_source_sha256: str | None = None,
) -> None:
    """Require the selected runner, exact document links, empty modules and approved references."""
    with ZipFile(path) as archive:
        book = etree.fromstring(archive.read('xl/workbook.xml'))
        _reject_mfs_diagnostic(book)
        ordered = book.find(f"{{*}}sheets/{{*}}sheet[@name='{input_order.SHEET}']") is not None
        recovery = False
        if retirement_source_sha256 is not None:
            from shared_cash_retirement_writer import RECEIPT_RECOVERY_MARKER, installed_writer_marker

            recovery = installed_writer_marker(archive) == RECEIPT_RECOVERY_MARKER
        expected_runner = _runner_source(
            state_policy_preflight, test_runner_source, filing_candidate=filing_candidate,
            multi_state_preflight=multi_state_preflight, state_filing_preflight=state_filing_preflight,
            state_catalog_preflight=state_catalog_preflight, oregon_market_preflight=oregon_market_preflight,
            kansas_market_preflight=kansas_market_preflight, kansas_variable_cpi_preflight=kansas_variable_cpi_preflight,
            kansas_invested_preflight=kansas_invested_preflight,
            ordered_catalog_preflight=ordered_catalog_preflight, ordered_catalog_marketplace=ordered_catalog_marketplace,
            ordered_five_state_invested_preflight=ordered_five_state_invested_preflight, ordered=ordered,
            retirement_source_sha256=retirement_source_sha256, retirement_receipt_recovery=recovery
        )
        if filing_candidate:
            verify_filing_candidate(path)
        else:
            raw = load_workbook(path, read_only=True, keep_links=False)
            try:
                if retirement_source_sha256 is not None:
                    from shared_cash_retirement_writer import verify_layout

                    verify_layout(raw, book, archive, retirement_source_sha256)
                elif ordered_catalog_preflight or ordered_catalog_marketplace or ordered_five_state_invested_preflight:
                    require_shared_layout(raw, book, marketplace=ordered_catalog_marketplace or ordered_five_state_invested_preflight,
                                          kansas_invested=ordered_five_state_invested_preflight)
                elif oregon_market_preflight:
                    require_oregon_market_layout(raw, book, ordered=ordered)
                elif kansas_market_preflight or kansas_variable_cpi_preflight or kansas_invested_preflight:
                    require_kansas_market_layout(raw, book, variable_cpi=kansas_variable_cpi_preflight,
                                                 invested=kansas_invested_preflight)
                else:
                    _require_compatible_layout(raw, multi_state_preflight=multi_state_preflight,
                                               state_filing_preflight=state_filing_preflight,
                                               state_catalog_preflight=state_catalog_preflight)
            finally:
                raw.close()
        # Fit the runner after the layout checks, so the source bank is read only from an admitted workbook.
        expected_runner = _fitted_runner(expected_runner, test_runner_source, lambda: workbook_source_bank(path))
        if test_runner_source is None:
            expected_runner = runner_for(expected_runner, _saved_california(path))
        if state_catalog_preflight:
            verify_pairing(Path(path), with_state_catalog=True)
        elif state_policy_preflight or multi_state_preflight or state_filing_preflight:
            verify_pairing(Path(path), with_multi_state_runtime=multi_state_preflight,
                           with_state_filing_runtime=state_filing_preflight)
        expected = {MODULE, *_vba_codenames(archive).values()}
        audit_project_metadata(archive.read('xl/vbaProject.bin'), expected)
    source_name = 'state-policy preflight' if state_policy_preflight else 'published'
    if filing_candidate:
        source_name = 'filing qualification'
    if multi_state_preflight:
        source_name = 'multi-state preflight'
    if state_filing_preflight:
        source_name = 'combined filing and state preflight'
    if state_catalog_preflight:
        source_name = 'state catalog preflight'
    if oregon_market_preflight:
        source_name = 'Oregon market preflight'
    if any((kansas_market_preflight, kansas_variable_cpi_preflight, kansas_invested_preflight)):
        source_name = 'Kansas market preflight'
    if ordered_five_state_invested_preflight:
        source_name = 'shared invested Kansas preflight'
    if retirement_source_sha256 is not None:
        source_name = 'six-state retirement'
    _audit_modules(path, expected, expected_runner, source_name)


def _audit_modules(path: str | Path, expected: set[str], expected_runner: str, source_name: str, *,
                   excel_saved: bool = False) -> None:
    """Check the one reviewed VBA module and all empty Excel document modules."""
    with ExcelFile(path) as workbook:
        modules = workbook.vba_modules()
        if set(modules) != expected or workbook.forms():
            raise ValueError('The VBA project contains unexpected modules or forms.')
        runner = modules.pop(MODULE)
        if excel_saved:
            options = {'ordered': True, 'shared': True, 'retirement': True}
            equal = desktop_vba(runner, **options) == desktop_vba(expected_runner, **options)
        else:
            equal = runner.splitlines() == expected_runner.splitlines()
        if not equal:
            raise ValueError(f'The embedded runner differs from its {source_name} source.')
        audit_vba_declarations(runner)
        for source in modules.values():
            if any(line.strip() and not line.startswith('Attribute VB_') for line in source.splitlines()):
                raise ValueError('Unexpected code in a workbook or worksheet module.')
        refs = workbook.references()
        if {ref.name for ref in refs} != {'Office', 'stdole'} or len(refs) != 2:
            raise ValueError('Unexpected library reference in the VBA project.')
        for ref in refs:
            location = (ref.libid + ref.libid_secondary).replace('\\', '/').lower()
            if '/users/' in location or '/home/' in location or '@' in location:
                raise ValueError('A VBA reference contains a local profile path.')


def _require_compatible_layout(workbook: Workbook, *, multi_state_preflight: bool,
                               state_filing_preflight: bool = False, state_catalog_preflight: bool = False) -> None:
    """Keep completed and partial schema markers with their own runner."""
    from risk_engine.scenario import workbook_has_multi_state_policy, workbook_has_state_catalog, workbook_has_state_filing

    if ('Risk_Data' in workbook.sheetnames
            and workbook['Risk_Data']['Z2'].value == KANSAS_DATED_SAVINGS_SCHEMA):
        raise ValueError('The dated Kansas savings workbook is macro-free.')
    if ('Risk_Data' in workbook.sheetnames
            and workbook['Risk_Data']['Z2'].value in (
                state_catalog.ORDERED_COMBINED_CREDIT_SCHEMA, state_catalog.ORDERED_COMBINED_CREDIT_BOUND_SCHEMA,
                state_catalog.ORDERED_COMBINED_CREDIT_LIVE_SPENDING_SCHEMA,
                state_catalog.ORDERED_SHARED_COMBINED_CREDIT_SCHEMA, state_catalog.ORDERED_SHARED_CREDIT_CUTOFF_SCHEMA,
                state_catalog.ORDERED_SHARED_CREDIT_TRIAL_SCHEMA, state_catalog.ORDERED_SHARED_CREDIT_UPPER_SCHEMA,
                state_catalog.ORDERED_SHARED_OR_KS_LIVE_SCHEMA, state_catalog.ORDERED_SHARED_OR_KS_TRIAL_SCHEMA,
                *state_catalog.ORDERED_OR_KS_MEDICARE_SCHEMAS,
                state_catalog.ORDERED_OREGON_SAMPLED_CPI_SCHEMA, state_catalog.ORDERED_OREGON_AUTOMATIC_CPI_SCHEMA,
                state_catalog.ORDERED_OREGON_COMMON_CPI_SCHEMA, state_catalog.ORDERED_OREGON_COMMON_MEDICARE_SCHEMA)):
        raise ValueError('The ordered Oregon combined-credit intake is macro-free.')
    if ('Risk_Data' in workbook.sheetnames
            and workbook['Risk_Data']['Z2'].value == OREGON_COMBINED_QUOTE_SCHEMA):
        raise ValueError('The Oregon combined credit quote is macro-free.')
    if (('Tax_Tables' in workbook.sheetnames
         and workbook['Tax_Tables'][WORKBOOK_STATE_POLICY_SCHEMA_CELL].value in KANSAS_PREVIEW_SCHEMAS)
            or ('Risk_Data' in workbook.sheetnames and workbook['Risk_Data']['Z2'].value in KANSAS_PREVIEW_SCHEMAS)):
        raise ValueError('The Kansas annual preview is macro-free.')
    if (('Tax_Tables' in workbook.sheetnames
         and workbook['Tax_Tables'][WORKBOOK_STATE_POLICY_SCHEMA_CELL].value in KANSAS_MARKET_WORKBOOK_SCHEMAS)
            or ('Risk_Data' in workbook.sheetnames and workbook['Risk_Data']['Z2'].value in KANSAS_MARKET_NATIVE_SCHEMAS)):
        raise ValueError('The native Kansas workbook requires its dedicated preflight.')
    if ('Risk_Data' in workbook.sheetnames
            and workbook['Risk_Data']['Z2'].value in (OREGON_NATIVE_SCHEMA, OREGON_ORDERED_NATIVE_SCHEMA)):
        raise ValueError('The native Oregon workbook requires its dedicated preflight.')
    if ('Risk_Data' in workbook.sheetnames
            and workbook['Risk_Data']['Z2'].value in (
                state_catalog.ORDERED_NATIVE_SCHEMA, state_catalog.ORDERED_MARKETPLACE_NATIVE_SCHEMA,
                state_catalog.ORDERED_FIVE_STATE_INVESTED_NATIVE_SCHEMA)):
        raise ValueError('The shared native workbook requires its dedicated preflight.')
    if ('Risk_Data' in workbook.sheetnames
            and workbook['Risk_Data']['Z2'].value == OREGON_ORDERED_PREFLIGHT_SCHEMA):
        raise ValueError('The ordered Oregon market preflight is macro-free.')
    if (('Risk_Data' in workbook.sheetnames and workbook['Risk_Data']['Z2'].value
         in (state_catalog.ORDERED_PREVIEW_SCHEMA, state_catalog.KANSAS_RISK_SCHEMA,
             state_catalog.KANSAS_TRIAL_SCHEMA, state_catalog.KANSAS_MARKETPLACE_TRIAL_SCHEMA,
             state_catalog.KANSAS_RECEIPT_SCHEMA, state_catalog.KANSAS_INVESTED_ANNUAL_SCHEMA,
             state_catalog.KANSAS_INVESTED_TRIAL_SCHEMA, state_catalog.KANSAS_INVESTED_STRESS_SCHEMA,
             state_catalog.KANSAS_INVESTED_SETTLEMENT_SCHEMA))
            or ('Tax_Tables' in workbook.sheetnames and
                workbook['Tax_Tables'][WORKBOOK_STATE_POLICY_SCHEMA_CELL].value == state_catalog.KANSAS_WORKBOOK_SCHEMA)):
        raise ValueError('The ordered state catalog preflight is macro-free.')
    if state_catalog_preflight:
        if 'Risk_Data' not in workbook.sheetnames or workbook['Risk_Data']['Z2'].value != state_catalog.NATIVE_SCHEMA:
            raise ValueError('The state catalog preflight requires the native v6 workbook.')
        return  # The dedicated pairing check verifies the complete formula graph.
    if workbook_has_state_catalog(workbook):
        raise ValueError('The state catalog preview or runtime cannot use a legacy market runner.')
    if state_filing_preflight:
        return  # The dedicated pairing check verifies the complete formula graph.
    if workbook_has_state_filing(workbook):
        raise ValueError('A combined filing and state workbook requires its dedicated preflight.')
    reject_filing_runner_layout(workbook)
    if workbook_has_multi_state_policy(workbook) and not multi_state_preflight:
        raise ValueError('A multi-state workbook requires its dedicated preflight and risk context.')


def _vba_codenames(archive: ZipFile) -> dict[str, str]:
    """Read the workbook and worksheet code names linked to the VBA document modules."""
    book = etree.fromstring(archive.read('xl/workbook.xml'))
    properties = book.find(X + 'workbookPr')
    if properties is None or properties.get('codeName') != 'ThisWorkbook':
        raise ValueError('The workbook has an unexpected VBA workbook codename.')
    sheets = book.find(X + 'sheets')
    parts = sheet_parts(archive)
    if sheets is None or not len(sheets) or len(parts) != len(sheets):
        raise ValueError('The approved workbook must have one VBA link for each calculation sheet.')
    codenames = {'': 'ThisWorkbook'}
    for position, (name, part) in enumerate(parts.items(), 1):
        with archive.open(part) as stream:
            children = etree.iterparse(stream, events=('start',), tag=X + 'sheetPr',
                                       resolve_entities=False, load_dtd=False, no_network=True)
            node = next(children, (None, None))[1]
        codename = node.get('codeName') if node is not None else None
        if codename != f'Sheet{position}':
            raise ValueError(f'The workbook lost the VBA document link for {name}.')
        codenames[name] = codename
    return codenames


def _saved_california(path: str | Path) -> StatePolicy:
    """Return the California policy the workbook was built for, from its Tax_Tables version cell."""
    book = load_workbook(path, read_only=True, keep_vba=False)
    try:
        version = (book['Tax_Tables'][WORKBOOK_CA_POLICY_VERSION_CELL].value
                   if 'Tax_Tables' in book.sheetnames else None)
    finally:
        book.close()
    return saved_california(version)


def _verify_retirement_project(path: str | Path, source_sha256: str, *, excel_saved: bool) -> str:
    from shared_cash_retirement_writer import RECEIPT_RECOVERY_MARKER, installed_writer_marker

    with ZipFile(path) as archive:
        expected = {MODULE, *_vba_codenames(archive).values()}
        recovery = installed_writer_marker(archive) == RECEIPT_RECOVERY_MARKER
        audit_project_metadata(archive.read('xl/vbaProject.bin'), expected, excel_saved=excel_saved)
    expected_runner = runner_for(_runner_source(False, None, ordered=True, retirement_source_sha256=source_sha256,
                                                retirement_receipt_recovery=recovery), _saved_california(path))
    _audit_modules(path, expected, expected_runner, 'six-state retirement release', excel_saved=excel_saved)
    return expected_runner


def verify_retirement_release_project(path: str | Path, source_sha256: str) -> str:
    """Verify and return the exact runner from a reviewed six-state build."""
    return _verify_retirement_project(path, source_sha256, excel_saved=False)


def verify_retirement_desktop_project(path: str | Path, source_sha256: str) -> str:
    """Verify a raw Excel save, allowing the known Excel cache records and recasing."""
    return _verify_retirement_project(path, source_sha256, excel_saved=True)


def retirement_publication_project(candidate: Path, saved: Path, source_sha256: str) -> bytes:
    """Restore the source build only after verifying the completed Mac workbook's VBA and codenames."""
    from shared_cash_retirement_writer import installed_writer_marker

    verify_retirement_release_project(candidate, source_sha256)
    with ZipFile(candidate) as reviewed, ZipFile(saved) as desktop:
        if installed_writer_marker(reviewed) != installed_writer_marker(desktop):
            raise ValueError('The Mac workbook changed the installed retirement writer version.')
        if _vba_codenames(reviewed) != _vba_codenames(desktop):
            raise ValueError('The Mac workbook changed its VBA document codenames.')
        binary = reviewed.read('xl/vbaProject.bin')
    verify_retirement_desktop_project(saved, source_sha256)
    return binary


def verify_released_project(path: str | Path) -> None:
    """Verify the source and VBA metadata for the exact approved release workbook."""
    receipt = approved_workbook_receipt(path)
    if receipt.retirement_source_sha256 is not None:
        verify_retirement_release_project(path, receipt.retirement_source_sha256)
        return
    verify_project(path, state_policy_preflight=receipt.state_policy_preflight,
                   multi_state_preflight=receipt.multi_state_preflight, state_filing_preflight=receipt.state_filing_preflight,
                   state_catalog_preflight=receipt.state_catalog_preflight)


def package_macro(
    source: str | Path, destination: str | Path, *, state_policy_preflight: bool = False, test_runner_source: str | None = None,
    filing_candidate: bool = False, multi_state_preflight: bool = False, state_filing_preflight: bool = False,
    state_catalog_preflight: bool = False, oregon_market_preflight: bool = False, kansas_market_preflight: bool = False,
    kansas_variable_cpi_preflight: bool = False, kansas_invested_preflight: bool = False,
    ordered_catalog_preflight: bool = False, ordered_catalog_marketplace: bool = False,
    ordered_five_state_invested_preflight: bool = False, retirement_source_sha256: str | None = None,
    retirement_receipt_recovery: bool = False,
) -> None:
    """Package the default released runner or an explicitly selected candidate."""
    source, destination = Path(source), Path(destination)
    if source.suffix.lower() != '.xlsx' or destination.suffix.lower() != '.xlsm':
        raise ValueError('Use an .xlsx calculation workbook and a new .xlsm destination.')
    if destination.exists():
        raise FileExistsError(destination)
    audited_installation = ordered_five_state_invested_preflight or retirement_source_sha256 is not None
    source_archive = BytesIO(source.read_bytes()) if audited_installation else source
    with ZipFile(source_archive) as original:
        book = etree.fromstring(original.read('xl/workbook.xml'))
        _reject_mfs_diagnostic(book)
    if book.find(f"{{*}}sheets/{{*}}sheet[@name='{OREGON_COMBINED_QUOTE_SHEET}']") is not None:
        raise ValueError('The Oregon combined credit quote is macro-free.')
    ordered = book.find(f"{{*}}sheets/{{*}}sheet[@name='{input_order.SHEET}']") is not None
    source_text = _runner_source(state_policy_preflight, test_runner_source, filing_candidate=filing_candidate,
                                 multi_state_preflight=multi_state_preflight, state_filing_preflight=state_filing_preflight,
                                 state_catalog_preflight=state_catalog_preflight,
                                 oregon_market_preflight=oregon_market_preflight,
                                 kansas_market_preflight=kansas_market_preflight,
                                 kansas_variable_cpi_preflight=kansas_variable_cpi_preflight,
                                 kansas_invested_preflight=kansas_invested_preflight,
                                 ordered_catalog_preflight=ordered_catalog_preflight,
                                 ordered_catalog_marketplace=ordered_catalog_marketplace,
                                 ordered_five_state_invested_preflight=ordered_five_state_invested_preflight,
                                 ordered=ordered, retirement_source_sha256=retirement_source_sha256,
                                 retirement_receipt_recovery=retirement_receipt_recovery)
    overrides = {}
    if retirement_source_sha256 is not None:
        from shared_cash_retirement_writer import installed_parts, prepare_installation

        installation = prepare_installation(source_archive.getvalue(), retirement_source_sha256,
                                            receipt_recovery=retirement_receipt_recovery)
        overrides = installed_parts(installation)
    elif filing_candidate:
        verify_filing_candidate(source)
    else:
        draft = load_workbook(source_archive, read_only=True, keep_links=False)
        try:
            if ordered_catalog_preflight or ordered_catalog_marketplace or ordered_five_state_invested_preflight:
                require_shared_layout(draft, book, marketplace=ordered_catalog_marketplace or ordered_five_state_invested_preflight,
                                      kansas_invested=ordered_five_state_invested_preflight)
            elif oregon_market_preflight:
                require_oregon_market_layout(draft, book, ordered=ordered)
            elif kansas_market_preflight or kansas_variable_cpi_preflight or kansas_invested_preflight:
                require_kansas_market_layout(draft, book, variable_cpi=kansas_variable_cpi_preflight,
                                             invested=kansas_invested_preflight)
            else:
                _require_compatible_layout(draft, multi_state_preflight=multi_state_preflight,
                                           state_filing_preflight=state_filing_preflight,
                                           state_catalog_preflight=state_catalog_preflight)
                if (not (state_policy_preflight or multi_state_preflight or state_filing_preflight or state_catalog_preflight)
                        and test_runner_source is None
                        and workbook_has_explicit_state_policy(draft)):
                    raise ValueError('An explicit state policy workbook requires the state-policy preflight candidate.')
        finally:
            draft.close()
    if state_catalog_preflight:
        verify_pairing(source, with_state_catalog=True)
    elif state_policy_preflight or multi_state_preflight or state_filing_preflight:
        verify_pairing(source, with_multi_state_runtime=multi_state_preflight,
                       with_state_filing_runtime=state_filing_preflight)
    # Fit the runner after the layout checks, so the source bank is read only from an admitted workbook.
    source_text = _fitted_runner(source_text, test_runner_source, lambda: workbook_source_bank(source_archive))
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as directory:
        build = Path(directory) / 'retirement-model.xlsm'
        with ZipFile(source_archive) as original, ZipFile(build, 'x', ZIP_DEFLATED, compresslevel=5) as output:
            if 'xl/vbaProject.bin' in original.namelist():
                raise ValueError('Expected a calculation workbook without an embedded project.')
            for part in original.namelist():
                content = overrides[part] if part in overrides else original.read(part)
                if part == '[Content_Types].xml':
                    root = etree.fromstring(content)
                    main = root.find("{*}Override[@PartName='/xl/workbook.xml']")
                    if main is None or main.get('ContentType') != WORKBOOK_TYPE:
                        raise ValueError('Expected an ordinary Excel workbook.')
                    main.set('ContentType', MACRO_TYPE)
                    content = etree.tostring(root, encoding='UTF-8', xml_declaration=True, standalone=True)
                output.writestr(part, content)
        with ExcelFile(build) as workbook:
            code = source_text.replace('\n', '\r\n')
            workbook.add_vba_project().add_module(MODULE, code)
            workbook.save()
        verify_project(build, state_policy_preflight=state_policy_preflight, test_runner_source=test_runner_source,
                       filing_candidate=filing_candidate, multi_state_preflight=multi_state_preflight,
                       state_filing_preflight=state_filing_preflight, state_catalog_preflight=state_catalog_preflight,
                       oregon_market_preflight=oregon_market_preflight, kansas_market_preflight=kansas_market_preflight,
                       kansas_variable_cpi_preflight=kansas_variable_cpi_preflight,
                       kansas_invested_preflight=kansas_invested_preflight,
                       ordered_catalog_preflight=ordered_catalog_preflight,
                       ordered_catalog_marketplace=ordered_catalog_marketplace,
                       ordered_five_state_invested_preflight=ordered_five_state_invested_preflight,
                       retirement_source_sha256=retirement_source_sha256)
        if audited_installation:
            with ZipFile(source_archive) as original, ZipFile(build) as installed:
                verify_installation_tree(original, installed, overrides=overrides)
        # One filesystem operation publishes the complete file and refuses to overwrite another run.
        link(build, destination)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('destination', type=Path)
    preflight = parser.add_mutually_exclusive_group()
    preflight.add_argument('--state-policy-preflight', action='store_true',
                           help='Package the reviewed California preflight for desktop qualification.')
    preflight.add_argument('--multi-state-preflight', action='store_true',
                           help='Package the CA and FL preflight for desktop qualification.')
    preflight.add_argument('--state-filing-preflight', action='store_true',
                           help='Package the combined Joint, Single, CA and FL preflight for desktop qualification.')
    preflight.add_argument('--release', action='store_true',
                           help='Package the release: the plain six-state engine with its state catalog runner.')
    preflight.add_argument('--state-catalog-preflight', action='store_true',
                           help='Package the six-state catalog runner (the same runner as --release).')
    preflight.add_argument('--oregon-market-preflight', action='store_true',
                           help='Package the Oregon native market runner for desktop qualification.')
    preflight.add_argument('--kansas-market-preflight', action='store_true',
                           help='Package the Kansas native market runner for desktop qualification.')
    preflight.add_argument('--kansas-variable-cpi-preflight', action='store_true',
                           help='Package the Kansas variable-inflation candidate for desktop qualification.')
    preflight.add_argument('--kansas-invested-preflight', action='store_true',
                           help='Package the private invested Kansas candidate for desktop qualification.')
    preflight.add_argument('--ordered-catalog-preflight', action='store_true',
                           help='Package the private four-state ordered desktop runner.')
    preflight.add_argument('--ordered-catalog-marketplace', action='store_true',
                           help='Package the private dated Oregon Marketplace desktop runner.')
    preflight.add_argument('--ordered-five-state-invested-preflight', action='store_true',
                           help='Package the private shared runner with invested Kansas receipts.')
    preflight.add_argument('--retirement-source-sha256',
                           help='Package the exact reviewed six-state retirement source.')
    parser.add_argument('--retirement-receipt-recovery', action='store_true',
                        help='Install the six-state writer with bounded Missouri receipt recovery.')
    args = parser.parse_args()
    package_macro(args.source, args.destination, state_policy_preflight=args.state_policy_preflight,
                  multi_state_preflight=args.multi_state_preflight, state_filing_preflight=args.state_filing_preflight,
                  state_catalog_preflight=args.state_catalog_preflight or args.release,
                  oregon_market_preflight=args.oregon_market_preflight, kansas_market_preflight=args.kansas_market_preflight,
                  kansas_variable_cpi_preflight=args.kansas_variable_cpi_preflight,
                  kansas_invested_preflight=args.kansas_invested_preflight,
                  ordered_catalog_preflight=args.ordered_catalog_preflight,
                  ordered_catalog_marketplace=args.ordered_catalog_marketplace,
                  ordered_five_state_invested_preflight=args.ordered_five_state_invested_preflight,
                  retirement_source_sha256=args.retirement_source_sha256,
                  retirement_receipt_recovery=args.retirement_receipt_recovery)
