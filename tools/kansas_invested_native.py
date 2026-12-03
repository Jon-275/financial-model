"""Bind the invested Kansas workbook to a private native capture identity."""

from types import ModuleType

from kansas_annual_preview import MAX_AGE, horizon_age_check
import kansas_market_receipt as receipt
import kansas_market_workbook
import native_capture
import native_risk
from state_policy import KANSAS_INVESTED_NATIVE_SCHEMA, KANSAS_INVESTED_NATIVE_WORKBOOK_SCHEMA, WORKBOOK_STATE_POLICY_SCHEMA_CELL


CONTEXT_PREFIX = 'native-risk-ks-v3|'
BATCH_GATE = (f'=IFERROR(IF(NOT({receipt.SHEET}!$B$4),"Review the Kansas tax figures and brokerage facts.",'
              f'IF(NOT({horizon_age_check(str(MAX_AGE))}),"Check household ages through age {MAX_AGE}.",'
              f'{native_risk._validation()[1:]})),"Review invested Kansas market inputs.")')


def financial_context(formula: str) -> str:
    """Attach the separate identity and the confirmed brokerage classification."""
    legacy = kansas_market_workbook.financial_context(formula, variable_cpi=True)
    return legacy.replace(kansas_market_workbook.VARIABLE_CONTEXT_PREFIX, CONTEXT_PREFIX, 1) + '&"t"&Inputs!$B$150&"|"'


def configure(model: ModuleType, display: dict[tuple[str, str], str]) -> None:
    """Prepare the private workbook for the exact scoped native package."""
    put = model.put
    end = native_risk.trial_end_age(native_risk.CONTROL, 'Inputs!$B$53')
    receipt.configure(model, stress_end_age=end, native=True, variable_cpi=True, invested=True)
    put('Market_Paths', 'BB3', financial_context(model.cells['Market_Paths']['BB3']), 'report_caption')
    put('Market_Paths', 'AL3', BATCH_GATE, 'report_caption')
    put('Tax_Tables', WORKBOOK_STATE_POLICY_SCHEMA_CELL, KANSAS_INVESTED_NATIVE_WORKBOOK_SCHEMA, 'note')
    put('Risk_Data', 'Z2', KANSAS_INVESTED_NATIVE_SCHEMA, 'note')
    put('Risk_Data', 'Z1', kansas_market_workbook.freshness(model.cells['Risk_Data']['Z1']), 'report_caption')
    native_capture._outputs(model)
    put('Risk_Trials', 'C7', kansas_market_workbook.capture_gate(model.cells['Risk_Trials']['C7']), 'whole')
    for (sheet, address), value in display.items():
        put(sheet, address, value)
    put('Risk_Trials', 'A2', 'Choose a seeded pair or standard stress. Saved trials begin in row 8.', 'report_caption')
    put('Risk_Trials', 'A4', 'This candidate uses invested brokerage and signed gains and losses.', 'report_caption')
    put('Risk_Data', 'AA4', 'Run market risk on Summary to refresh verified Kansas results.', 'report_caption')
