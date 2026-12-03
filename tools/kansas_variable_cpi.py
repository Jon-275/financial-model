"""Use the dated market CPI in each guarded Kansas trial cash year."""

from types import ModuleType

from openpyxl.utils.cell import coordinate_from_string

from funding_search import ROWS as FUNDING_ROWS, SHARED_KANSAS_SCOPE_COLUMN, detail_address
from kansas_annual_preview import FIRST_CASH_ROW, STATE
from native_risk import _rename
from state_policy import KANSAS_VARIABLE_CPI_PREVIEW_SCHEMA, WORKBOOK_STATE_POLICY_SCHEMA_CELL
from tax_policy import KANSAS_CHECK_CELL, KANSAS_NEEDS_FACTS, KANSAS_READY, KansasWorksheetInputs, kansas_candidate_scope


VARIABLE_PATH = 'AND(Risk_Settings!$B$32=1,Market_Paths!$B$3>=1,Market_Paths!$B$3<=2000)'


def index_proof(row: int, fixed_check: str) -> str:
    """Check the market year, opening basis and independent cumulative product."""
    current = f'Projection!$H${row}'
    previous = f'Projection!$H${row - 1}'
    year = f'Projection!$B${row}'
    market_year, rate, index = (f'Market_Paths!${column}${row + 1}' for column in 'AFJ')
    cumulative = f'{previous}*(1+{rate})'
    opening = f',{previous}=1' if row == FIRST_CASH_ROW else ''
    checks = (f'AND(ISNUMBER({previous}),{previous}>0,ISNUMBER({rate}),{rate}>-1,'
              f'ISNUMBER({market_year}),{market_year}={year},ISNUMBER({index}),'
              f'Inputs!$B$14=Market_Paths!$F$7,{current}={index}{opening},'
              f'ABS({current}-{cumulative})<=0.000000000001*MAX({current},{cumulative}))')
    return f'IF({VARIABLE_PATH},{checks},{fixed_check})'


def funding_check_address(row: int, *, shared: bool = False) -> str:
    """Find the dated guard inside the existing funding-row layout."""
    column = SHARED_KANSAS_SCOPE_COLUMN if shared else coordinate_from_string(KANSAS_CHECK_CELL.replace('$', ''))[0]
    return detail_address(f'{column}{2 + (row - FIRST_CASH_ROW) * FUNDING_ROWS}')


def fiscal_ready(row: int, *, shared: bool = False) -> str:
    """Read the actual trial-year funding check for the native receipt."""
    return f'EXACT(Trial_Funding_Calc!{funding_check_address(row, shared=shared)},"{KANSAS_READY}")'


def trial_scope(row: int, facts: KansasWorksheetInputs, *, shared: bool = False) -> str:
    """Write the guarded cumulative scope for one cloned funding year."""
    def projection(column: str) -> str:
        """Refer to the fiscal row used by the funding compiler."""
        return f'Projection!${column}${row}'

    scope = kansas_candidate_scope(
        projection, f'Projection!$BW${row-1}', f'Projection!$BY${row-1}', facts,
        index_check=lambda ordinary: index_proof(row, ordinary),
    )
    status = f'IF(NOT({row}-4>Inputs!$B$70),IF({scope},"{KANSAS_READY}","{KANSAS_NEEDS_FACTS}"),"")'
    if shared:
        status = f'IF(EXACT({STATE},"KS"),{status},"")'
    return _rename('=' + status)


def configure_trial_checks(model: ModuleType, years: dict[int, KansasWorksheetInputs]) -> None:
    """Add the preview identity and replace only the cloned trial funding scope checks."""
    model.put('Tax_Tables', WORKBOOK_STATE_POLICY_SCHEMA_CELL, KANSAS_VARIABLE_CPI_PREVIEW_SCHEMA, 'note')
    for row, facts in years.items():
        model.put('Trial_Funding_Calc', funding_check_address(row), trial_scope(row, facts), 'note')


def configure_shared_trial_checks(model: ModuleType, years: dict[int, KansasWorksheetInputs], last_row: int) -> None:
    """Reprice each active Kansas trial and reject a partial inspected ledger."""
    for row, facts in years.items():
        address = funding_check_address(row, shared=True)
        model.put('Trial_Funding_Calc', address, trial_scope(row, facts, shared=True), 'note')
    model.put('Risk_Trials', 'C7', shared_cash_capture(model.cells['Risk_Trials']['C7'], last_row), 'whole')


def shared_cash_capture(original: str, last_row: int) -> str:
    """Reject incomplete active Kansas trial tax settlement."""
    count = f'COUNT(Trial_Projection!$AT${FIRST_CASH_ROW}:$AT${last_row})'
    complete = f'OR(NOT(EXACT({STATE},"KS")),{count}=MAX(0,Trial_Inputs!$B$70-1))'
    return f'=IF({complete},{original[1:]},0)'
