"""Build the desktop workbook's VBA project from its reviewed text source."""

from argparse import ArgumentParser
from collections.abc import Callable, Mapping, Sequence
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
from ordered_input_runner import runner_source as ordered_runner_source
from filing_native_candidate import verify_filing_candidate
from filing_policy_runner import filing_policy_runner_source, reject_filing_runner_layout
from release_workbook import approved_workbook_receipt
from risk_engine.scenario import workbook_has_explicit_state_policy
import state_catalog
from state_policy import (
    WORKBOOK_CA_POLICY_VERSION_CELL, StatePolicy, runner_for, saved_california,
)
from formula_sources import SourceBank
from state_policy_runner import (
    FIRST_YEAR_SOURCES, state_policy_runner_source, verify_pairing, with_source_bank, workbook_source_bank,
)
from vba_declarations import audit_vba_declarations
from vba_lint import lint_module, lint_project, old_runner_counted
import vba_modules
from vba_modules import VbaModule
from xlsx_values import X, sheet_parts
from vba_installation import MACRO_TYPE, WORKBOOK_TYPE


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
                            ordered: bool = False) -> str:
    """Select one audited source without changing the published default."""
    if ordered and not (state_filing_preflight or state_catalog_preflight):
        raise ValueError('The ordered input layout requires the combined filing or state catalog preflight.')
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
    state_catalog_preflight: bool = False, engine: bool = False,
) -> None:
    """Require the selected runner, exact document links, empty modules and approved references.

    With `engine` the project must also hold every engine module, each equal to its own
    source. The caller sets the flag. It is never read from the workbook being audited, so
    a workbook that carries engine modules fails the default audit.
    """
    engine_modules = vba_modules.ENGINE if engine else ()
    with ZipFile(path) as archive:
        book = etree.fromstring(archive.read('xl/workbook.xml'))
        _reject_mfs_diagnostic(book)
        ordered = book.find(f"{{*}}sheets/{{*}}sheet[@name='{input_order.SHEET}']") is not None
        expected_runner = _runner_source(
            state_policy_preflight, test_runner_source, filing_candidate=filing_candidate,
            multi_state_preflight=multi_state_preflight, state_filing_preflight=state_filing_preflight,
            state_catalog_preflight=state_catalog_preflight, ordered=ordered,
        )
        if filing_candidate:
            verify_filing_candidate(path)
        else:
            raw = load_workbook(path, read_only=True, keep_links=False)
            try:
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
        engine_sources = _engine_sources(engine_modules)
        document_modules = set(_vba_codenames(archive).values())
        audit_project_metadata(archive.read('xl/vbaProject.bin'), document_modules | {MODULE, *engine_sources})
    source_name = 'state-policy preflight' if state_policy_preflight else 'published'
    if filing_candidate:
        source_name = 'filing qualification'
    if multi_state_preflight:
        source_name = 'multi-state preflight'
    if state_filing_preflight:
        source_name = 'combined filing and state preflight'
    if state_catalog_preflight:
        source_name = 'state catalog preflight'
    _audit_modules(path, document_modules, {MODULE: expected_runner, **engine_sources}, source_name,
                   engine=engine_modules)


def _engine_sources(engine: Sequence[VbaModule]) -> dict[str, str]:
    """Read the engine sources and require each to carry its own module name."""
    sources = vba_modules.sources(engine)
    for name, source in sources.items():
        if name == MODULE:
            raise ValueError(f'An engine module may not take the name of the runner, {MODULE}.')
        if source.splitlines()[:1] != [f'Attribute VB_Name = "{name}"']:
            raise ValueError(f'Engine module {name} must start with its own Attribute VB_Name line.')
    return sources


def _findings_text(findings: Sequence[object]) -> str:
    """Count the findings and show the first few in an error message."""
    shown = '; '.join(str(finding) for finding in findings[:5])
    return f'{len(findings)} findings: {shown}' + ('; ...' if len(findings) > 5 else '')


def _audit_modules(path: str | Path, document_modules: set[str], expected: Mapping[str, str], source_name: str,
                   *, engine: Sequence[VbaModule] = ()) -> None:
    """Check each reviewed VBA module against its own source, and all empty Excel document modules.

    `expected` maps each standard module to its source text. `engine` lists the expected
    modules that are engine modules: each must also pass the port-rule lint, and all
    packaged modules together must pass the project checks. Of the project findings only
    the old runner's own counted casing findings are left out (`vba_lint.old_runner_counted`);
    any other finding in the runner, such as a call to the engine's test entry, is refused.
    """
    with ExcelFile(path) as workbook:
        modules = workbook.vba_modules()
        if (set(modules) != document_modules | expected.keys() or document_modules & expected.keys()
                or workbook.forms()):
            raise ValueError('The VBA project contains unexpected modules or forms.')
        embedded = {name: modules.pop(name) for name in expected}
        for name, source in expected.items():
            if embedded[name].splitlines() != source.splitlines():
                if name == MODULE:
                    raise ValueError(f'The embedded runner differs from its {source_name} source.')
                raise ValueError(f'The embedded module {name} differs from its source.')
            audit_vba_declarations(embedded[name])
        for module in engine:
            if findings := lint_module(module, embedded[module.name]):
                raise ValueError(f'Engine module {module.name} breaks the VBA port rules. {_findings_text(findings)}')
        if engine:
            # The old runner's casing findings are not new: Excel already re-cases five of its
            # identifiers, and `desktop_vba` allows for them. `tools/vba_lint.py` counts them.
            if findings := [finding for finding in lint_project(embedded) if not old_runner_counted(finding)]:
                raise ValueError(f'The VBA modules cannot be packaged together. {_findings_text(findings)}')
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


def verify_released_project(path: str | Path) -> None:
    """Verify the source and VBA metadata for the exact approved release workbook."""
    receipt = approved_workbook_receipt(path)
    verify_project(path, state_policy_preflight=receipt.state_policy_preflight,
                   multi_state_preflight=receipt.multi_state_preflight, state_filing_preflight=receipt.state_filing_preflight,
                   state_catalog_preflight=receipt.state_catalog_preflight)


def package_macro(
    source: str | Path, destination: str | Path, *, state_policy_preflight: bool = False, test_runner_source: str | None = None,
    filing_candidate: bool = False, multi_state_preflight: bool = False, state_filing_preflight: bool = False,
    state_catalog_preflight: bool = False, engine: bool = False,
) -> None:
    """Package the default released runner or an explicitly selected candidate.

    With `engine` the engine modules are added beside the runner, each as its own text.
    They are never patched: one text serves every workbook variant.
    """
    source, destination = Path(source), Path(destination)
    if source.suffix.lower() != '.xlsx' or destination.suffix.lower() != '.xlsm':
        raise ValueError('Use an .xlsx calculation workbook and a new .xlsm destination.')
    if destination.exists():
        raise FileExistsError(destination)
    with ZipFile(source) as original:
        book = etree.fromstring(original.read('xl/workbook.xml'))
        _reject_mfs_diagnostic(book)
    ordered = book.find(f"{{*}}sheets/{{*}}sheet[@name='{input_order.SHEET}']") is not None
    source_text = _runner_source(state_policy_preflight, test_runner_source, filing_candidate=filing_candidate,
                                 multi_state_preflight=multi_state_preflight, state_filing_preflight=state_filing_preflight,
                                 state_catalog_preflight=state_catalog_preflight,
                                 ordered=ordered)
    if filing_candidate:
        verify_filing_candidate(source)
    else:
        draft = load_workbook(source, read_only=True, keep_links=False)
        try:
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
    source_text = _fitted_runner(source_text, test_runner_source, lambda: workbook_source_bank(source))
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as directory:
        build = Path(directory) / 'retirement-model.xlsm'
        with ZipFile(source) as original, ZipFile(build, 'x', ZIP_DEFLATED, compresslevel=5) as output:
            if 'xl/vbaProject.bin' in original.namelist():
                raise ValueError('Expected a calculation workbook without an embedded project.')
            for part in original.namelist():
                content = original.read(part)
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
            project = workbook.add_vba_project()
            project.add_module(MODULE, code)
            for name, text in _engine_sources(vba_modules.ENGINE if engine else ()).items():
                project.add_module(name, text.replace('\n', '\r\n'))
            workbook.save()
        verify_project(build, state_policy_preflight=state_policy_preflight, test_runner_source=test_runner_source,
                       filing_candidate=filing_candidate, multi_state_preflight=multi_state_preflight,
                       state_filing_preflight=state_filing_preflight, state_catalog_preflight=state_catalog_preflight,
                       engine=engine)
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
    args = parser.parse_args()
    package_macro(args.source, args.destination, state_policy_preflight=args.state_policy_preflight,
                  multi_state_preflight=args.multi_state_preflight, state_filing_preflight=args.state_filing_preflight,
                  state_catalog_preflight=args.state_catalog_preflight or args.release)
