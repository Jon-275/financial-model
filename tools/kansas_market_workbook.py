"""Bind the Kansas trial compiler to a dedicated native batch contract."""

from types import ModuleType, SimpleNamespace

from lxml.etree import _Element
from openpyxl.utils.cell import column_index_from_string, coordinate_from_string
from openpyxl import Workbook

from funding_search import ROWS as FUNDING_ROWS
from kansas_annual_preview import MAX_AGE, _brokerage_ok, configure_live_trial, horizon_age_check, planning_facts
from kansas_variable_cpi import trial_scope
import kansas_market_receipt as receipt
from native_capture import CONTEXT_PREFIX as BASE_CONTEXT, _outputs, write_context
from native_results import ENGINE, _status
import native_risk
from state_policy import (
    KANSAS_BROKERAGE_FACTS_ROW, KANSAS_INVESTED_NATIVE_SCHEMA, KANSAS_INVESTED_NATIVE_WORKBOOK_SCHEMA,
    KANSAS_MARKET_NATIVE_SCHEMA as SCHEMA, KANSAS_MARKET_WORKBOOK_SCHEMA as WORKBOOK_SCHEMA,
    KANSAS_PREVIEW_INPUT_ROWS, KANSAS_PLANNING_POLICY, KANSAS_VARIABLE_CPI_NATIVE_SCHEMA,
    KANSAS_VARIABLE_CPI_WORKBOOK_SCHEMA, WORKBOOK_STATE_POLICY_SCHEMA_CELL,
)


CONTEXT_PREFIX = 'native-risk-ks-v1|'
VARIABLE_CONTEXT_PREFIX = 'native-risk-ks-v2|'
DISPLAY_FIELDS = (('Summary', 'F13'), ('Summary', 'B31'), ('Risk Results', 'B3'), ('Risk Results', 'B4'))
BATCH_GATE = (f'=IFERROR(IF(NOT({receipt.SHEET}!$B$4),"Review the Kansas tax figures, plan and fixed inflation.",'
              f'IF(NOT({horizon_age_check(str(MAX_AGE))}),"Check household ages through age {MAX_AGE}.",'
              f'IF(NOT({_brokerage_ok(str(MAX_AGE), prefix="Inputs!")}),'
              f'"Keep brokerage at cost and enter zero returns and income through age {MAX_AGE}.",'
              f'{native_risk._validation()[1:]}))),"Review Kansas market inputs.")')
VARIABLE_BATCH_GATE = BATCH_GATE.replace('plan and fixed inflation', 'plan and inflation assumptions')
CONTEXT_TAIL = ('&"t"&Inputs!$B$136&"|t"&Inputs!$B$137&"|t"&Tax_Tables!$B$266'
                '&"|t"&Tax_Tables!$B$275&"|"')


def freshness(original: str) -> str:
    """Require a matching state receipt as well as the shared result checks."""
    return (f'=IF(AND(Z6="complete",Market_Paths!AL3="OK",NOT(IFERROR({receipt.SHEET}!$B$7,FALSE()))),'
            f'"stale",{original[1:]})')


def financial_context(formula: str, *, variable_cpi: bool = False) -> str:
    """Extend the existing typed financial identity with the Kansas contract."""
    old_prefix = f'="{BASE_CONTEXT}"'
    if not formula.startswith(old_prefix):
        raise ValueError('Kansas needs the complete shared financial assumption expression.')
    prefix = VARIABLE_CONTEXT_PREFIX if variable_cpi else CONTEXT_PREFIX
    return f'="{prefix}"' + formula[len(old_prefix):] + CONTEXT_TAIL


def capture_gate(valid: str) -> str:
    """Check fiscal readiness before returning any capture validity flag."""
    return f'=IF(IFERROR({receipt.SHEET}!$B$5,FALSE()),{valid[1:]},0)'


def configure(model: ModuleType, display: dict[tuple[str, str], str], *, variable_cpi: bool = False) -> None:
    """Enable capture for this guarded development workbook only."""
    put = model.put
    put('Market_Paths', 'BB3', financial_context(model.cells['Market_Paths']['BB3'], variable_cpi=variable_cpi),
        'report_caption')
    put('Market_Paths', 'AL3', VARIABLE_BATCH_GATE if variable_cpi else BATCH_GATE, 'report_caption')
    workbook_schema = KANSAS_VARIABLE_CPI_WORKBOOK_SCHEMA if variable_cpi else WORKBOOK_SCHEMA
    put('Tax_Tables', WORKBOOK_STATE_POLICY_SCHEMA_CELL, workbook_schema, 'note')
    put('Risk_Data', 'Z2', KANSAS_VARIABLE_CPI_NATIVE_SCHEMA if variable_cpi else SCHEMA, 'note')
    put('Risk_Data', 'Z1', freshness(model.cells['Risk_Data']['Z1']), 'report_caption')
    valid = model.cells['Risk_Trials']['C7']
    put('Risk_Trials', 'C7', capture_gate(valid), 'whole')
    for (sheet, address), formula in display.items():
        put(sheet, address, formula)
    put('Risk_Trials', 'A2', 'Choose a paired trial or a stress in 2001–2013, 2101–2113 or 2201–2207.',
        'report_caption')
    put('Risk_Data', 'AA4', 'Run market risk on Summary to refresh the Kansas results.', 'report_caption')


def _read_cells(workbook: Workbook, sheet: str, end: int) -> dict[str, object]:
    """Read formula text and literals in one pass without using calculated caches."""
    return {cell.coordinate: cell.value for row in workbook[sheet].iter_rows(max_row=end)
            for cell in row if cell.value is not None}


def require_kansas_market_layout(workbook: Workbook, xml: _Element, *, variable_cpi: bool = False,
                                 invested: bool = False) -> None:
    """Require the state's actual receipt formulas, local names and native control graph."""
    required = {'Inputs', 'Projection', 'Tax_Tables', 'Risk_Data', 'Risk_Settings', receipt.SHEET,
                'Funding_Path_Data', *native_risk.MODEL_SHEETS.values(), *native_risk.NATIVE_SHEETS}
    if not required.issubset(workbook.sheetnames):
        raise ValueError('Kansas market qualification requires its complete trial and receipt workbook.')
    tables, results = workbook['Tax_Tables'], workbook['Risk_Data']
    workbook_schema = KANSAS_VARIABLE_CPI_WORKBOOK_SCHEMA if variable_cpi else WORKBOOK_SCHEMA
    runner_schema = KANSAS_VARIABLE_CPI_NATIVE_SCHEMA if variable_cpi else SCHEMA
    if invested:
        workbook_schema, runner_schema = KANSAS_INVESTED_NATIVE_WORKBOOK_SCHEMA, KANSAS_INVESTED_NATIVE_SCHEMA
    if (tables[WORKBOOK_STATE_POLICY_SCHEMA_CELL].value != workbook_schema
            or tables['B275'].value != KANSAS_PLANNING_POLICY.version
            or results['Z2'].value != runner_schema or results['Z4'].value != ENGINE):
        raise ValueError('Use the reviewed Kansas workbook, policy and market runner together.')

    expected_market: dict[str, str] = {}
    expected_capture: dict[str, str] = {}

    def put(sheet: str, address: str, value: str, _style: str = '') -> None:
        """Collect only the canonical market and trial capture formulas."""
        if sheet == 'Market_Paths':
            expected_market[address] = value
        if sheet == 'Risk_Trials' and address == 'C7':
            expected_capture[address] = value

    model = SimpleNamespace(put=put)
    native_risk._calendar_and_returns(model, with_single_native_profile=True, with_kansas_stresses=not invested)
    inspection = native_risk.filing_inspection_formula(with_state_policy=False, with_irmaa_history=False)
    standard_codes = native_risk.listed_trial_codes('B3', with_diagnostic=False)
    if invested:
        from kansas_invested_live import SETTLEMENT_STATUS, inspection_formula
        from kansas_invested_native import BATCH_GATE as invested_gate, financial_context as invested_context
        expected_market['AL4'] = inspection_formula(inspection, standard_codes)
        expected_market['AL7'] = SETTLEMENT_STATUS
    else:
        configure_live_trial(model, inspection, with_market_receipt=True, native=True, variable_cpi=variable_cpi,
                             standard_codes=standard_codes)
    _outputs(model)
    table_values = _read_cells(workbook, 'Tax_Tables', 275)
    write_context(lambda key, value, style: put('Market_Paths', key, value, style), table_values.get)
    expected_market['AL3'] = invested_gate if invested else VARIABLE_BATCH_GATE if variable_cpi else BATCH_GATE
    base_context = expected_market['BB3']
    expected_market['BB3'] = (invested_context(base_context) if invested
                             else financial_context(base_context, variable_cpi=variable_cpi))
    # The cloned annual compiler replaces placeholder spending cuts and adds
    # their comparison inputs after the market calendar is authored.
    for row in range(6, 132):
        expected_market.pop(f'AE{row}')
        expected_market.pop(f'AF{row}')
    last_market_row = max(131, max(int(cell[2:]) for cell in expected_market if cell.startswith('BA')))
    market = _read_cells(workbook, 'Market_Paths', last_market_row)
    if mismatch := next((key for key, value in expected_market.items() if market.get(key) != value), None):
        raise ValueError(f'The Kansas market workbook has an altered calendar or financial context at {mismatch}.')
    statuses = {}
    _status(lambda key, value, _style: statuses.__setitem__(key, value))
    if results['Z1'].value != freshness(statuses['Z1']) or results['Z5'].value != statuses['Z5']:
        raise ValueError('The Kansas market workbook must require both financial and policy receipts.')
    if workbook['Risk_Trials']['C7'].value != capture_gate(expected_capture['C7']):
        raise ValueError('Kansas captures must require the active fiscal years and normal financial checks.')
    inputs = workbook['Trial_Inputs']
    for row in (136, 137, *KANSAS_PREVIEW_INPUT_ROWS):
        if inputs[f'B{row}'].value != f'=IF(ISBLANK(Inputs!B{row}),"",Inputs!B{row})':
            raise ValueError('Kansas trials must read the active state, household and pension facts.')

    if invested:
        for row in (25, 51, 127):
            if inputs[f'B{row}'].value != f'=IF(ISBLANK(Inputs!B{row}),"",Inputs!B{row})':
                raise ValueError('The invested Kansas trial must read the active opening balance, basis and carry.')
        if inputs[f'B{KANSAS_BROKERAGE_FACTS_ROW}'].value != f'=Inputs!B{KANSAS_BROKERAGE_FACTS_ROW}':
            raise ValueError('The invested Kansas trial must read the active brokerage classification.')

    _require_fiscal_columns(workbook, variable_cpi=variable_cpi, invested=invested)
    cells, names = {}, {}
    model = SimpleNamespace(MODULES=[], native_names=names,
                            put=lambda _sheet, address, value, _style: cells.__setitem__(address, value))
    receipt.configure(model, stress_end_age=native_risk.trial_end_age(native_risk.CONTROL, 'Inputs!$B$53'),
                      native=True, variable_cpi=variable_cpi or invested, invested=invested)
    last_receipt_row = max(coordinate_from_string(address)[1] for address in cells)
    raw = _read_cells(workbook, receipt.SHEET, last_receipt_row)
    if mismatch := next((address for address, value in cells.items() if raw.get(address) != value), None):
        raise ValueError(f'The Kansas workbook has an altered fiscal receipt at {receipt.SHEET}!{mismatch}.')
    _require_local_names(workbook, xml, names[receipt.SHEET])


def _require_fiscal_columns(workbook: Workbook, *, variable_cpi: bool, invested: bool = False) -> None:
    """Keep the annual source columns linked to the settled year and active horizon."""
    year = receipt.SOURCE_YEAR
    for prefix, first in (('', 'CI'), ('Trial_', 'CL')):
        first_column = column_index_from_string(first)
        rows = workbook[f'{prefix}Projection'].iter_rows(
            min_row=6, max_row=130, min_col=first_column, max_col=first_column + 1, values_only=True)
        for row, values in enumerate(rows, 6):
            guard = f'=IF({row}-4>{prefix}Inputs!$B$70,"",IF(ISNUMBER(AT{row}),'
            if values != (guard + f'IF(B{row}={year},"Published","Nominal forecast"),""))',
                          guard + f'{year},""))'):
                raise ValueError(f'The Kansas {prefix}Projection fiscal source changed in row {row}.')

    check_column = column_index_from_string('BA')
    rows = workbook['Trial_Funding_Calc'].iter_rows(
        min_row=2, max_row=2 + 124 * FUNDING_ROWS, min_col=check_column, max_col=check_column, values_only=True)
    variable_years = (planning_facts(annual_end=130, with_market_receipt=True, native=True,
                                     brokerage='signed' if invested else None) if variable_cpi or invested else {})
    for index, (check,) in enumerate(rows):
        if index % FUNDING_ROWS:
            if check is not None:
                raise ValueError('A Kansas fiscal check is outside its authored funding group.')
        else:
            row = 6 + index // FUNDING_ROWS
            prefix = f'=IF(NOT({row}-4>Trial_Inputs!$B$70),IF('
            if invested:
                from kansas_invested_live import fiscal_scope
                valid = check == fiscal_scope(row, variable_years[row])
            elif variable_cpi:
                valid = check == trial_scope(row, variable_years[row])
            else:
                valid = (isinstance(check, str) and check.startswith(prefix)
                         and f'Trial_Projection!$B${row}={year + row - 6},' in check)
            if not valid:
                raise ValueError(f'The Kansas funding check no longer follows trial year {row}.')


def _require_local_names(workbook: Workbook, xml: _Element, names: dict[str, str]) -> None:
    """Require one exact local range for every Kansas receipt name."""
    sheet_id = str(workbook.sheetnames.index(receipt.SHEET))
    actual = {}
    for node in xml.findall('{*}definedNames/{*}definedName'):
        key = node.get('name', '')
        if key not in names:
            continue
        address = node.text or ''
        if (node.get('localSheetId') != sheet_id or key in actual
                or address not in (f"'{receipt.SHEET}'!{names[key]}", f'{receipt.SHEET}!{names[key]}')):
            raise ValueError('The Kansas workbook has a displaced or duplicate policy receipt range.')
        actual[key] = names[key]
    if actual != names:
        raise ValueError('The Kansas workbook is missing a policy receipt range.')
