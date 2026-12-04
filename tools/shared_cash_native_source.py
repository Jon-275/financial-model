"""Author and verify the private six-state source before any VBA is installed."""

from collections import defaultdict
from collections.abc import Callable
from contextlib import closing
from io import BytesIO
from pathlib import Path
import re
from types import ModuleType, SimpleNamespace
from zipfile import ZipFile

from lxml.etree import _Element
from openpyxl import Workbook, load_workbook
from openpyxl.utils.cell import coordinate_to_tuple, range_boundaries

import input_order
import irmaa_history
from kansas_annual_preview import shared_fact_relay
import kansas_market_receipt
import kansas_shared_invested_trial
from kansas_variable_cpi import shared_cash_capture
from missouri_retirement_receipt import RETIREMENT_RECEIPT
import native_capture as capture
import native_funding_paths as paths_capture
from native_results import ENGINE, VALID_CAPTURE_COUNT_FORMULA, _status
import native_risk
import native_return_precision as precision
from ordered_input_reader import OrderedInputs
from oregon_dated_settlement import DATED_SCHEDULE, configure as configure_oregon_schedule
from oregon_market_runner import RECEIPT_SHEET, receipt_inspection
from oregon_market_workbook import configure_preflight as configure_oregon_preflight
from oregon_shared_combined_route import STATE as OREGON_STATE, Selection, base_only_capture
from oregon_shared_live_trial import _admit as admit_oregon_trial, bind_capture, guard_capture_sources
from package_model import CT, paths, q, read, x
from risk_engine.scenario import TAX_TABLE_LAST_ROW
from shared_catalog_runner import _require_cells
from shared_kansas_invested_runner import AUDIT_RANGE, SAVED_RECEIPT, configure_receipt, verify_receipt_layout
from state_catalog import (
    KANSAS_WORKBOOK_SCHEMA, ORDERED_FIVE_STATE_INVESTED_NATIVE_CONTEXT, ORDERED_FIVE_STATE_NATIVE_MARKERS,
    KANSAS_BASIS_ROW, KANSAS_CANONICAL_ROWS,
    ORDERED_OREGON_COMMON_MEDICARE_EDITOR as RETIREMENT_EDITOR,
    ORDERED_OREGON_COMMON_MEDICARE_SCHEMA as RETIREMENT_SCHEMA,
    ORDERED_SHARED_NATIVE_SOURCE_EDITOR as SOURCE_EDITOR,
    ORDERED_SHARED_NATIVE_SOURCE_SCHEMA as SCHEMA,
)
from workbook_protection import require_locked_default_format, uses_default_worksheet_format


MOUNTED_EDITOR = 'ordered-private-six-state-native-source-v1'
CONTEXT_PREFIX = 'native-risk-private-six-state-source-v1|'
MO_WITHHELD = 'Missouri saved market results are unavailable.'
OR_WITHHELD = 'Oregon saved market results are unavailable.'
SOURCE_ONLY = 'Prepare this private workbook for verification. Saved market results are empty.'
RETIREMENT_SOURCE_ONLY = 'Install the checked six-state retirement runner before running market risk.'
QUALIFIED_STATES = ('CA', 'FL', 'TX', 'KS')
VALID_STATES = (*QUALIFIED_STATES, 'OR', 'MO')
_STATE = 'Inputs!$B$136'
_FISCAL_READY = 'IF(AL6="OK",AL4,AL6)'
EDITABLE_MISSOURI_POLICY = 'Missouri_Policy'
EDITABLE_MISSOURI_POLICY_VERSION = 'missouri-editable-policy-v1'
# Excel's Formula property drops the quotes around this simple sheet name.
_MO_POLICY_VERSION = f'{EDITABLE_MISSOURI_POLICY}!$B$2'
_MO_POLICY_READY = f'{EDITABLE_MISSOURI_POLICY}!$B$4'
_MO_MARKET_CHECK = 'AL7'
EDITABLE_MISSOURI_GUARD = (
    f'IFERROR(AND(NOT(_xlfn.ISFORMULA({_MO_POLICY_VERSION})),'
    f'EXACT({_MO_POLICY_VERSION},"{EDITABLE_MISSOURI_POLICY_VERSION}"),'
    f'_xlfn.ISFORMULA({_MO_POLICY_READY}),ISLOGICAL({_MO_POLICY_READY}),{_MO_POLICY_READY}),FALSE())'
)
_QUALIFIED = ','.join(f'EXACT({_STATE},"{state}")' for state in QUALIFIED_STATES)
_SOURCE_OR_MOUNTED = ','.join(f'EXACT(\'Plan Inputs\'!$J$1,"{value}")' for value in (SOURCE_EDITOR, MOUNTED_EDITOR))
AL3 = (
    '=IFERROR(IF(AND(NOT(_xlfn.ISFORMULA(Risk_Data!$Z$2)),'
    f'EXACT(Risk_Data!$Z$2,"{SCHEMA}"),NOT(_xlfn.ISFORMULA(\'Plan Inputs\'!$J$1)),OR({_SOURCE_OR_MOUNTED})),'
    f'IF(EXACT({_STATE},"MO"),"{MO_WITHHELD}",IF(EXACT({_STATE},"OR"),"{OR_WITHHELD}",'
    f'IF(OR({_QUALIFIED}),IF(AND(EXACT({_STATE},"KS"),NOT(IFERROR(Kansas_Market_Receipt!$B$4,FALSE()))),'
    f'"Review the Kansas policy calendar and required stress years.",{_FISCAL_READY}),"Choose a reviewed state."))),'
    '"Use the matching private source."),"Review the selected plan before market risk.")'
)


def batch_gate(*, stable_parameters: bool = False) -> str:
    """Require the stable calibration marker only in its explicit authoring mode."""
    if not stable_parameters:
        return AL3
    marker = precision.MARKER_CELL
    return (f'=IF(AND(NOT(_xlfn.ISFORMULA({marker})),EXACT({marker},"{precision.MARKER}")),'
            f'{AL3[1:]},"Restore the reviewed return parameters.")')


def _context(put: Callable[[str, object, str], None], tax_value: Callable[[str], object], *,
             stable_parameters: bool = False, editable_missouri: bool = False) -> None:
    """Reuse the complete typed field list under the independent private identity."""
    former = f'="{ORDERED_FIVE_STATE_INVESTED_NATIVE_CONTEXT}"'
    prefix = precision.CONTEXT_PREFIX if stable_parameters else CONTEXT_PREFIX

    def typed(address: str, value: str, style: str) -> None:
        """Install the typed expression with the same physical entry checks as the editor."""
        if address == 'BB3':
            if not value.startswith(former):
                raise ValueError('The private source requires the full typed state context.')
            value = f'="{prefix}"' + value[len(former):]
        if 'ISFORMULA(Inputs!' in value:
            value = input_order.entry_checks(value)
        put(address, value, style)

    refs = (('Missouri editable policy', f'IF(EXACT({_STATE},"MO"),{_MO_POLICY_VERSION},"")'),) if editable_missouri else ()
    capture.write_context(typed,tax_value,with_state_policy=True,with_state_filing_runtime=True,
                        with_state_catalog=True,shared_catalog=True,marketplace=True,kansas=True,kansas_invested=True,
                        additional_refs=refs)


def _result_formulas(put: Callable[[str, object, str], None]) -> None:
    """Give unqualified routes no usable saved state, even when old values are present."""
    def guarded(address: str, formula: str, style: str) -> None:
        """Place the selected-state gate before any existing activity sentinel."""
        if address == 'Z1':
            status = kansas_market_receipt.shared_freshness(formula)
            formula = f'=IF(Market_Paths!$AL$3="OK",{status[1:]},"invalid")'
        put(address, formula, style)

    _status(guarded)
    put('AB3', VALID_CAPTURE_COUNT_FORMULA, 'whole')


def _signatures(put: Callable[[str, str, object, str], None]) -> None:
    """Publish the exact typed record before and after each current capture."""
    for sheet, end in ((capture.SHEET, capture.SIGNATURE), (paths_capture.DATA_SHEET, paths_capture.SIGNATURE)):
        for column in ('B',end):
            put(sheet,f'{column}7','='+capture.CONTEXT,'report_caption')


def _editable_missouri_market_prefix() -> str:
    """Dispatch Missouri without expanding the existing gate past Excel's formula limit."""
    return f'=IF(EXACT({_STATE},"MO"),{_MO_MARKET_CHECK},'


def _editable_missouri_market_check() -> str:
    """Require the live Missouri policy and the ordinary household and market checks."""
    inspection = native_risk.filing_inspection_formula(with_state_policy=True, with_irmaa_history=True)[1:]
    inspection = input_order.editor_instructions(input_order.entry_checks(inspection))
    ready = f'AND({EDITABLE_MISSOURI_GUARD},EXACT(Trial_Inputs!$B$136,"MO"),Inputs!$B$129="OK")'
    return f'=IF({ready},{inspection},"Review the Missouri plan and tax inputs.")'


def configure(model: ModuleType, baseline: Workbook, *, stable_parameters: bool = False,
              retirement: bool = False, editable_missouri: bool = False) -> None:
    """Prepare capture data and state gates without adding controls or a writer."""
    def tax_value(address: str) -> object:
        """Use the final authored tax field or its original template value."""
        cells = model.cells['Tax_Tables']
        return cells[address] if address in cells else baseline['Tax_Tables'][address].value

    schema = RETIREMENT_SCHEMA if retirement else SCHEMA
    if editable_missouri and not retirement:
        raise ValueError('Select the six-state retirement source for editable Missouri.')
    if model.cells['Risk_Data'].get('Z2') != schema or (retirement and not stable_parameters):
        raise ValueError('Build the matching private cash calculations before the native source.')
    configure_receipt(model)
    _context(lambda address,value,style: model.put(capture.MARKET,address,value,style),tax_value,
             stable_parameters=stable_parameters, editable_missouri=editable_missouri)
    _result_formulas(lambda address,value,style: model.put('Risk_Data',address,value,style))
    _signatures(model.put)
    gate = RETIREMENT_SOURCE_ONLY if retirement else batch_gate(stable_parameters=stable_parameters)
    model.put(capture.MARKET,'AL3',gate,'report_caption')
    if stable_parameters:
        precision.configure(model)
    if editable_missouri:
        market = model.cells[capture.MARKET]
        prior = market['AL4']
        if not isinstance(prior, str) or not prior.startswith('=') or _MO_MARKET_CHECK in market:
            raise ValueError('Use the existing annual trial validation and an empty Missouri check cell.')
        model.put(capture.MARKET, 'AL4', f'{_editable_missouri_market_prefix()}{prior[1:]})', 'report_caption')
        model.put(capture.MARKET, _MO_MARKET_CHECK, _editable_missouri_market_check(), 'report_caption')
    model.put(input_order.SHEET,input_order.MARKER,RETIREMENT_EDITOR if retirement else SOURCE_EDITOR,'note')
    model.put('Risk_Data','AA4',SOURCE_ONLY,'report_caption')


def _current_contract(*, retirement: bool = False) -> SimpleNamespace:
    """Recreate the capture formulas and the unmounted Oregon receipt."""
    cells: dict[str, dict[str, object]] = defaultdict(dict)

    def put(sheet: str, address: str, value: object, _style: str = 'money') -> None:
        """Collect the market capture authoring without the annual model."""
        cells[sheet][address] = value

    model = SimpleNamespace(cells=cells,put=put,MODULES=[],native_names={capture.SHEET:capture.capture_names()})
    capture._outputs(model)
    put(capture.SHEET,'A7','=B3')
    paths_capture.configure(model)
    annual_end = 4 + capture.ANNUAL_CAPACITY
    if retirement:
        valid = receipt_inspection(cells[capture.SHEET]['C7'],shared=True)
    else:
        years = configure_oregon_schedule(model, full_horizon=True, with_marketplace=True,
                                          ordered=True, payroll_editor=SOURCE_EDITOR)
        configure_oregon_preflight(model, years, annual_end, shared=True, marketplace=True)
        valid = cells[capture.SHEET]['C7']
    checked_cash = shared_cash_capture(valid,annual_end)
    put(capture.SHEET,'C7',base_only_capture(kansas_market_receipt.shared_capture(checked_cash)))
    kansas_shared_invested_trial.configure_display(model,with_standard_stresses=True,native=True)
    if retirement:
        from oregon_combined_native import CAPTURE_REF

        put(capture.SHEET,'C7',f'=IF({OREGON_STATE},0,{cells[capture.SHEET]["C7"][1:]})')
        guard_capture_sources(model, CAPTURE_REF)
    else:
        bind_capture(model,(Selection(2027,trial=True),Selection(2028,trial=True)))
    _signatures(put)
    return model


def _market_checks() -> dict[str,dict[str,object]]:
    """Rebuild the protected live and full-batch conditions that feed AL3."""
    cells: dict[str,dict[str,object]] = defaultdict(dict)

    def put(sheet: str, address: str, value: str, _style: str = 'note') -> None:
        """Collect the protected formulas before the ordered editor binds them."""
        cells[sheet][address] = value

    model = SimpleNamespace(cells=cells,put=put)
    cells[capture.SHEET]['A2'] = ''
    codes = native_risk.listed_trial_codes('B3',with_diagnostic=False)
    legacy_codes = native_risk.listed_trial_codes('B3')
    state = cells[capture.MARKET]
    state['J3'] = (f'=IF(IF(ISNUMBER(B3),AND(B3=INT(B3),{legacy_codes}),FALSE()),'
                   'AL4,"Enter a listed trial number")')
    state['AL4'] = native_risk.oregon_trial_validation(
        with_state_policy=True,with_irmaa_history=True,with_settlement=True,
        with_full_horizon=True,with_marketplace=True,with_state_details=True)
    inspection = native_risk.filing_inspection_formula(with_state_policy=True,with_irmaa_history=True)
    kansas_shared_invested_trial.configure_selector(model,inspection,codes,with_standard_stresses=True)
    admit_oregon_trial(model,SCHEMA)
    for address,end_age in (('AL5','$F$3'),('AL6',native_risk.BATCH_HISTORY_HORIZON)):
        put(capture.MARKET,address,irmaa_history.workbook_status_formula(end_age=end_age,prefix='Inputs!'))
    ordered = {address:input_order.editor_instructions(input_order.entry_checks(value))
               for address,value in state.items()}
    bank = Selection(2027,trial=True).sheet
    return {capture.MARKET:ordered,bank:{'J4':cells[bank]['J4']}}


def _require_names(workbook: Workbook, xml: _Element, sheet: str, names: dict[str,str]) -> None:
    """Require exact local ranges and reject duplicates under another scope."""
    scope = str(workbook.sheetnames.index(sheet))
    expected = {}
    for key,area in names.items():
        target,location = area.split('!',1) if '!' in area else (sheet,area)
        target = target.strip("'")
        expected[key] = (f"'{target}'!{location}",f'{target}!{location}')
    seen = set()
    for node in xml.findall('{*}definedNames/{*}definedName'):
        key = node.get('name')
        if key not in expected:
            continue
        if (key in seen or node.get('localSheetId') != scope
                or (node.text or '') not in expected[key]):
            raise ValueError(f'The private capture range {key} is displaced or duplicated.')
        seen.add(key)
    if seen != set(expected):
        raise ValueError('The private source is missing a required capture range.')


def require_empty_saved_targets(archive: ZipFile) -> None:
    """Inspect only physical cells and refuse saved values, errors or formulas."""
    rectangles = {
        'Risk_Data':('$Z$6:$Z$11',),
        capture.SHEET:(f'$A${capture.FIRST}:${capture.SIGNATURE}${capture.LAST}',),
        paths_capture.DATA_SHEET:(f'$A${paths_capture.FIRST_ROW}:${paths_capture.SIGNATURE}${paths_capture.LAST_ROW}',),
        kansas_market_receipt.SHEET:(SAVED_RECEIPT,AUDIT_RANGE),
        RECEIPT_SHEET:('$BS$6:$EE$131',),
    }
    sheets = paths(archive)
    for name, areas in rectangles.items():
        bounds = tuple(range_boundaries(area) for area in areas)
        for cell in read(archive,sheets[name]).iter(x('c')):
            inline = cell.find(x('is'))
            if (cell.find(x('f')) is None and not cell.findtext(x('v'))
                    and (inline is None or not any(inline.itertext()))):
                continue
            address = cell.get('r')
            row, col = coordinate_to_tuple(address)
            if any(left <= col <= right and top <= row <= bottom for left,top,right,bottom in bounds):
                raise ValueError(f'{name}!{address} must be a blank saved target.')


def _require_selected_inputs(workbook: Workbook) -> None:
    """Read the physical selected inputs through the checked canonical relay map."""
    inputs = OrderedInputs(workbook['Inputs'],workbook[input_order.SHEET])
    selected = inputs['B4'].value
    if type(selected) is not int or selected not in (1,2,3):
        raise ValueError('Choose one literal scenario in the private source.')
    col = 'DEF'[selected - 1]
    # The donor is prepared with a literal MO before the mount extends the dropdown.
    if inputs[f'{col}136'].value not in VALID_STATES or inputs[f'{col}137'].value not in ('Single','Joint'):
        raise ValueError('Choose a reviewed literal state and filing profile.')


def _tax_values(workbook: Workbook) -> dict[str,object]:
    """Read the same dated values used to author the market context."""
    return {f'{col}{row}': value for row, values in enumerate(
        workbook['Tax_Tables'].iter_rows(max_row=TAX_TABLE_LAST_ROW,max_col=8,values_only=True),1)
        for col,value in zip('ABCDEFGH',values,strict=True)}


def _require_current_capture(workbook: Workbook, xml: _Element, current: SimpleNamespace) -> None:
    """Check every authored capture cell and its worksheet-local range bindings."""
    for sheet in (capture.SHEET, paths_capture.DATA_SHEET):
        fields = {cell: value for cell, value in current.cells[sheet].items() if coordinate_to_tuple(cell)[0] == 7}
        _require_cells(workbook, sheet, fields)
    _require_names(workbook, xml, capture.SHEET, current.native_names[capture.SHEET])


def _require_formulas(workbook: Workbook, xml: _Element, *, stable_parameters: bool = False) -> None:
    """Verify the private markers, state gate, typed context and capture formulas."""
    state_choice = 'INDEX($D$136:$F$136,1,$B$4)'
    facts = (*KANSAS_CANONICAL_ROWS,KANSAS_BASIS_ROW)
    _require_cells(workbook,'Inputs',{
        input_order.MARKER:SOURCE_EDITOR,
        'B136':f'=IFERROR(IF(ISBLANK({state_choice}),"",{state_choice}),"")',
        'B137':'=INDEX($D$137:$F$137,1,$B$4)',
        **{f'B{row}':shared_fact_relay(row) for row in facts},
    })
    _require_cells(workbook,'Trial_Inputs',{
        **{f'B{row}':f'=IF(ISBLANK(Inputs!B{row}),"",Inputs!B{row})' for row in (136,137,*KANSAS_CANONICAL_ROWS)},
        f'B{KANSAS_BASIS_ROW}':f'=Inputs!B{KANSAS_BASIS_ROW}',
    })
    _require_cells(workbook,'State Details',{'H1':SOURCE_EDITOR})
    _require_cells(workbook,input_order.SHEET,{input_order.MARKER:SOURCE_EDITOR})
    _require_cells(workbook,'Tax_Tables',{'B266':KANSAS_WORKBOOK_SCHEMA,**dict(ORDERED_FIVE_STATE_NATIVE_MARKERS)})
    tax = _tax_values(workbook)
    market: dict[str,object] = {'AL3':batch_gate(stable_parameters=stable_parameters)}
    _context(lambda address,value,_style: market.update({address:value}),tax.get,stable_parameters=stable_parameters)
    if stable_parameters:
        market.update(precision.authored_cells())
    elif workbook[capture.MARKET][precision.MARKER_CELL].value is not None:
        raise ValueError('Choose the matching stable return source and writer on purpose.')
    _require_cells(workbook,capture.MARKET,market)
    for sheet,checks in _market_checks().items():
        _require_cells(workbook,sheet,checks)
    result: dict[str,object] = {'Z2':SCHEMA,'Z4':ENGINE}
    _result_formulas(lambda address,value,_style: result.update({address:value}))
    _require_cells(workbook,'Risk_Data',result)
    current = _current_contract()
    _require_current_capture(workbook, xml, current)
    _require_names(workbook,xml,RECEIPT_SHEET,current.native_names[RECEIPT_SHEET])
    _require_cells(workbook,RECEIPT_SHEET,current.cells[RECEIPT_SHEET])
    verify_receipt_layout(workbook,xml)
    _require_selected_inputs(workbook)


def require_source(source: Path, *, stable_parameters: bool = False) -> str:
    """Require an unmounted, unpopulated private authoring package."""
    if source.suffix != '.xlsx':
        raise ValueError('Use the original macro-free six-state native source.')
    payload = source.read_bytes()
    return require_source_bytes(payload,stable_parameters=stable_parameters)


def require_uninstalled_archive(archive: ZipFile) -> _Element:
    """Require a macro-free native source with no old results or run controls."""
    names = archive.namelist()
    content = read(archive,'[Content_Types].xml')
    wb = content.find(f'{q(CT,"Override")}[@PartName="/xl/workbook.xml"]')
    if (wb is None or wb.get('ContentType') !=
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml'
            or len(names) != len(set(names))
            or any(any(part in name.lower() for part in ('vbaproject','externallink','activex')) for name in names)):
        raise ValueError('Use the original macro-free six-state native source.')
    for name in names:
        if name.startswith('xl/drawings/drawing') and name.endswith('.xml'):
            if any(item.get('macro') for item in read(archive,name).iter()):
                raise ValueError('The private native source must remain free of run controls.')
    xml = read(archive,'xl/workbook.xml')
    sheets = {'Inputs',input_order.SHEET,'State Details','Tax_Tables','Risk_Data','Trial_Inputs',capture.MARKET,
              capture.SHEET,paths_capture.DATA_SHEET,kansas_market_receipt.SHEET,RECEIPT_SHEET,DATED_SCHEDULE}
    if not sheets.issubset(paths(archive)):
        raise ValueError('The private native source is missing a required worksheet.')
    require_empty_saved_targets(archive)
    return xml


def retirement_capture_formula() -> str:
    """Return the exact unopened C7 fallback for the combined source."""
    return _current_contract(retirement=True).cells[capture.SHEET]['C7']


def _require_mounted_missouri_locks(archive: ZipFile, xml: _Element) -> None:
    """Keep the verified Missouri receipt and owner calculations hidden and locked."""
    files = paths(archive)
    states = {tab.get('name'): tab.get('state') for tab in xml.find(x('sheets'))}
    names = tuple(name for name in files if re.fullmatch(r'M[JS] [0-9]{3}', name.upper()))
    require_locked_default_format(read(archive, 'xl/styles.xml'))
    if {name[:2].upper() for name in names} != {'MS', 'MJ'}:
        raise ValueError('The assembled Missouri calculation needs both protected profiles.')
    for name in (*names, RETIREMENT_RECEIPT):
        sheet = read(archive, files[name])
        protection = sheet.find(x('sheetProtection'))
        if (states.get(name) != 'hidden' or protection is None or protection.get('sheet') not in ('1', 'true')
                or sheet.find(x('protectedRanges')) is not None
                or not uses_default_worksheet_format(sheet)):
            raise ValueError(f'The assembled Missouri calculation sheet {name} must stay hidden and locked.')


def require_editable_missouri_policy(workbook: Workbook, archive: ZipFile, xml: _Element) -> None:
    """Keep editable Missouri on the common workbook without any prepared case bank."""
    files = paths(archive)
    if (RETIREMENT_RECEIPT in files or any(re.fullmatch(r'M[JS] [0-9]{3}', name.upper()) for name in files)
            or EDITABLE_MISSOURI_POLICY not in files):
        raise ValueError('The editable Missouri workbook needs its own live policy and no prepared cases.')
    tab = xml.find(f'{{*}}sheets/{{*}}sheet[@name="{EDITABLE_MISSOURI_POLICY}"]')
    sheet = read(archive, files[EDITABLE_MISSOURI_POLICY])
    protection = sheet.find(x('sheetProtection'))
    if (tab is None or tab.get('state') not in ('hidden', 'veryHidden') or protection is None
            or protection.get('sheet') not in ('1', 'true') or sheet.find(x('protectedRanges')) is not None):
        raise ValueError('Protect and hide the editable Missouri policy.')
    _require_cells(workbook, EDITABLE_MISSOURI_POLICY, {'B2': EDITABLE_MISSOURI_POLICY_VERSION})
    if workbook[EDITABLE_MISSOURI_POLICY]['B4'].data_type != 'f':
        raise ValueError('The editable Missouri policy needs a live admission formula.')
    status = workbook[capture.MARKET]['AL4'].value
    if not isinstance(status, str) or not status.startswith(_editable_missouri_market_prefix()):
        raise ValueError('Use the common household and risk checks for the editable Missouri trial.')
    _require_cells(workbook, capture.MARKET, {_MO_MARKET_CHECK: _editable_missouri_market_check()})


def require_retirement_source_bytes(payload: bytes, *, mounted: bool = False, editable_missouri: bool = False) -> None:
    """Verify the immutable combined compiler output before mounting or packaging."""
    from oregon_combined_native import verify_contract

    if mounted and editable_missouri:
        raise ValueError('An editable Missouri source cannot include prepared cases.')
    with ZipFile(BytesIO(payload)) as archive:
        xml = require_uninstalled_archive(archive)
        has_missouri = RETIREMENT_RECEIPT in paths(archive)
        if mounted != has_missouri:
            raise ValueError('Use the required unmounted or assembled six-state retirement source.')
        if mounted:
            _require_mounted_missouri_locks(archive, xml)
        with closing(load_workbook(BytesIO(payload),read_only=True,keep_links=False)) as workbook:
            if editable_missouri:
                require_editable_missouri_policy(workbook, archive, xml)
            result: dict[str,object] = {'Z2':RETIREMENT_SCHEMA,'Z4':ENGINE,'AA4':SOURCE_ONLY}
            if any(workbook['Risk_Data'][cell].value is not None for cell in ('Z12','Z13','Z15')):
                raise ValueError('The retirement source already contains an installed writer receipt.')
            _result_formulas(lambda address,value,_style: result.update({address:value}))
            _require_cells(workbook,'Risk_Data',result)
            market = {'AL3':RETIREMENT_SOURCE_ONLY,**precision.authored_cells()}
            _context(lambda cell,value,_style: market.update({cell:value}),
                     _tax_values(workbook).get,stable_parameters=True,editable_missouri=editable_missouri)
            _require_cells(workbook,capture.MARKET,market)
            _require_current_capture(workbook, xml, _current_contract(retirement=True))
            _require_cells(workbook,input_order.SHEET,{input_order.MARKER:RETIREMENT_EDITOR})
            _require_selected_inputs(workbook)
            verify_contract(workbook,xml)
            verify_receipt_layout(workbook,xml)


def require_source_bytes(payload: bytes, *, stable_parameters: bool = False) -> str:
    """Validate the original source bytes before installing any native writer."""
    with ZipFile(BytesIO(payload)) as archive:
        xml = require_uninstalled_archive(archive)
        with closing(load_workbook(BytesIO(payload),read_only=True,keep_links=False)) as workbook:
            _require_formulas(workbook,xml,stable_parameters=stable_parameters)
    return SOURCE_EDITOR
