"""Author a standalone Kansas trial with invested brokerage and signed basis."""

from dataclasses import replace
from types import ModuleType

from openpyxl.utils.cell import coordinate_from_string

import funding_search
import kansas_variable_cpi
import tax_policy
from kansas_annual_preview import FIRST_CASH_ROW, SAVED_UNAVAILABLE, horizon_age_check
from kansas_market_receipt import CPI_MODE
from state_policy import (
    KANSAS_BROKERAGE_FACTS_ROW, KANSAS_INVESTED_BENEFIT_TRIAL_SCHEMA,
    KANSAS_INVESTED_LIVE_PREVIEW_SCHEMA, KANSAS_INVESTED_STRESS_PREVIEW_SCHEMA,
    KANSAS_PREVIEW_INPUT_ROWS,
    WORKBOOK_JURISDICTION_ROW, WORKBOOK_STATE_POLICY_SCHEMA_CELL,
)
from tax_policy import KansasWorksheetInputs


_FINANCIAL_PROJECTION_COLUMNS = (
    'V', 'W', 'Y', 'AE', 'AS', 'AT', 'AV', 'BB', 'BC', 'BD', 'BE', 'BF', 'BG', 'BH', 'BN', 'BV', 'BW', 'BY', 'CE', 'CF',
)
_TRIAL_STATUS = 'Market_Paths!$AL$7'
_INVALID_PATH = '"Review the trial year, return or loss carryover"'
_BENEFIT_PATHS = 'OR(B3<=2000,B3=2001,B3=2101,B3=2201)'
SETTLEMENT_STATUS = ('=IFERROR(IF(J3<>"OK",J3,IF(B3=0,"Choose a paired trial",'
                     'IF(AND(Trial_Inputs!B70>1,COUNT(Trial_Projection!$AT$6:$AT$130)=Trial_Inputs!B70-1,'
                     'COUNTIF(Trial_Cash_Flow!$AM$5:$AM$130,"OK")=Trial_Inputs!B70,'
                     'COUNTIF(Trial_Healthcare!$T$6:$T$130,"Missing*")+COUNTIF(Trial_Healthcare!$T$6:$T$130,"Confirm*")=0),'
                     f'"OK",{_INVALID_PATH}))),{_INVALID_PATH})')


def _market_row_check(row: int) -> str:
    """Bind the settled year to the corresponding typed market inputs and price path."""
    year, cpi, price = (f'Market_Paths!${column}${row+1}' for column in ('A', 'F', 'G'))
    taxable = f'Market_Paths!$AA${row+1}'
    retirement = f'Market_Paths!$AB${row+1}:$AD${row+1}'
    previous = f'Projection!$G${row-1}'
    cumulative = f'{previous}*(1+{cpi})'
    return (
        f'AND(COUNT({year},{cpi},{price},{taxable},{retirement},{previous})=8,'
        f'{year}=Projection!$B${row},{cpi}>-1,{previous}>0,{price}>0,'
        f'ABS({price}-{cumulative})<=0.000000000001*MAX({price},{cumulative}),'
        f'GESTEP(-1,{taxable})=0,MIN({retirement})>=-1)'
    )


def _prior_carry_check(row: int) -> str:
    """Match the consumed federal loss to the selected prior funding candidate."""
    prior = f'Projection!$BW${row-1}'
    actual_column = funding_search.detail_column(funding_search.columns(tax_policy)['ClosingFedLoss'])
    source = ('Inputs!$B$127' if row == FIRST_CASH_ROW
              else f'Funding_Calc!${actual_column}${1 + (row-6)*funding_search.ROWS}')
    return f'AND(COUNT({prior},{source})=2,{prior}={source})'


def _benefit_inputs() -> str:
    """Require the same literal-confirmed benefit and claim age in the cloned Inputs."""
    benefit, trial_benefit = 'Inputs!$B$44', 'Trial_Inputs!$B$44'
    claim, trial_claim = 'Inputs!$B$45', 'Trial_Inputs!$B$45'
    return (f'AND(ISNUMBER({trial_benefit}),_xlfn.ISFORMULA({trial_benefit}),'
            f'{trial_benefit}={benefit},IF({benefit}=0,TRUE(),'
            f'AND(ISNUMBER({trial_claim}),_xlfn.ISFORMULA({trial_claim}),{trial_claim}={claim})))')


def _benefit_year(row: int) -> str:
    """Check the selected year's price and the benefit's own post-claim high-water mark."""
    age, price, index, amount = (f'Projection!${column}${row}' for column in ('C', 'G', 'CG', 'N'))
    claim, benefit = 'Inputs!$B$45', 'Inputs!$B$44'
    prior, market = f'Projection!$CG${row-1}', f'Market_Paths!$G${row+1}'
    linked = f'Market_Paths!$AG${row+1}'
    expected = f'IF({age}<={claim},{market},MAX({prior},{market}))'
    return (
        f'AND(_xlfn.ISFORMULA({amount}),ISNUMBER({amount}),'
        f'IF({benefit}=0,{amount}=0,'
        f'AND({age}=Inputs!$B$8+{row-5},COUNT({index},{price},{linked})=3,'
        f'{price}={market},{index}={linked},_xlfn.ISFORMULA({index}),'
        f'IF({age}>{claim},ISNUMBER({prior}),TRUE()),'
        f'ABS({index}-{expected})<=0.000000000001*MAX({index},{expected}),'
        f'ABS({amount}-IF({age}>={claim},{benefit}*{index},0))'
        f'<=0.000000000001*MAX(1,{amount},{benefit}*{index}))))'
    )


def inspection_formula(inspection: str, standard_selector: str | None = None, *, social_security: bool = False) -> str:
    """Require matched opening facts before the trial starts calculating."""
    facts_row = KANSAS_BROKERAGE_FACTS_ROW
    residence, exempt_pension = KANSAS_PREVIEW_INPUT_ROWS
    numeric_facts = (25, 51, 127, exempt_pension)
    linked_facts = ','.join(f'Trial_Inputs!$B${row}=Inputs!$B${row}' for row in numeric_facts)
    numeric = ','.join(f'Trial_Inputs!$B${row}' for row in numeric_facts)
    matched = (f'AND(EXACT(Trial_Inputs!$B${facts_row},"Yes"),'
               f'EXACT(Inputs!$B${facts_row},Trial_Inputs!$B${facts_row}),'
               f'EXACT(Trial_Inputs!$B${WORKBOOK_JURISDICTION_ROW},"KS"),'
               f'EXACT(Trial_Inputs!$B${residence},Inputs!$B${residence}),'
               f'COUNT({numeric})={len(numeric_facts)},{linked_facts})')
    selector = 'AND(ISNUMBER(B3),B3=INT(B3),B3>=0,B3<=2000)'
    selection_tip = 'Choose a seeded fixed or flexible pair'
    if standard_selector is not None:
        selector = f'AND(ISNUMBER(B3),B3=INT(B3),{standard_selector})'
        selection_tip = 'Choose a listed seeded pair or standard stress'
    if social_security:
        selector = f'AND({selector},{_BENEFIT_PATHS})'
        selection_tip = 'Choose a seeded pair, 2001, 2101 or 2201'
    checks = (
        ('EXACT(Inputs!B129,"OK")', 'Inputs!B129'),
        (selector, f'"{selection_tip}"'),
        (CPI_MODE, '"Choose fixed or variable inflation"'),
        (matched, '"Check Kansas brokerage tax facts"'),
        *(((_benefit_inputs(), '"Check Kansas trial benefit and claim age"'),) if social_security else ()),
        (horizon_age_check('$F$3'), '"Check the ages and survivor settings"'),
    )
    gate = inspection.removeprefix('=')
    for condition, message in reversed(checks):
        gate = f'IF({condition},{gate},{message})'
    return f'=IFERROR({gate},"Check Kansas trial inputs")'


def fiscal_scope(row: int, facts: KansasWorksheetInputs, *, social_security: bool = False) -> str:
    """Verify the active market row and its exact consumed prior loss before settlement."""
    carry = _prior_carry_check(row)
    checks = (facts.supported_items, _market_row_check(row), carry)
    if social_security:
        checks += (_benefit_year(row),)
    guard = replace(facts, supported_items=f'AND({",".join(checks)})')
    return kansas_variable_cpi.trial_scope(row, guard)


def configure(model: ModuleType, years: dict[int, KansasWorksheetInputs], inspection: str, *,
              standard_selector: str | None = None, native: bool = False, social_security: bool = False) -> None:
    """Verify each selected Kansas trial row and expose results only for a complete path."""
    put = model.put
    facts_row = KANSAS_BROKERAGE_FACTS_ROW
    put('Trial_Inputs', f'A{facts_row}', f'=Inputs!A{facts_row}', 'label')
    put('Trial_Inputs', f'B{facts_row}', f'=Inputs!B{facts_row}', 'input_active')
    if social_security and (native or standard_selector is None):
        raise ValueError('Use the dedicated macro-free benefit trial with the standard selector.')
    put('Market_Paths', 'AL4', inspection_formula(inspection, standard_selector, social_security=social_security), 'report_caption')
    if not native:
        schema = (KANSAS_INVESTED_STRESS_PREVIEW_SCHEMA if standard_selector is not None
                  else KANSAS_INVESTED_LIVE_PREVIEW_SCHEMA)
        if social_security:
            schema = KANSAS_INVESTED_BENEFIT_TRIAL_SCHEMA
        put('Market_Paths', 'AL3', SAVED_UNAVAILABLE, 'report_caption')
        put('Market_Paths', 'BB3', '', 'note')
        put('Tax_Tables', WORKBOOK_STATE_POLICY_SCHEMA_CELL, schema, 'note')
        put('Risk_Data', 'Z1', 'invalid')
        put('Risk_Data', 'Z2', schema, 'note')
    columns = _FINANCIAL_PROJECTION_COLUMNS + (('AH', 'AI', 'AK') if social_security else ())
    for row, facts in years.items():
        address = kansas_variable_cpi.funding_check_address(row)
        put('Trial_Funding_Calc', address, fiscal_scope(row, facts, social_security=social_security), 'note')
        ready = kansas_variable_cpi.fiscal_ready(row)
        for column in columns:
            field = f'{column}{row}'
            value = model.cells['Trial_Projection'][field].removeprefix('=')
            put('Trial_Projection', field, f'=IF({ready},{value},"")')

    put('Market_Paths', 'AK7', 'Trial settlement', 'label')
    put('Market_Paths', 'AL7', SETTLEMENT_STATUS, 'report_caption')
    if native:
        return
    for address, value in tuple(model.cells['Risk_Trials'].items()):
        _, row = coordinate_from_string(address)
        if row == 7 and address not in ('A7', 'B7', 'C7') and isinstance(value, str) and value.startswith('='):
            put('Risk_Trials', address, f'=IF(EXACT({_TRIAL_STATUS},"OK"),{value[1:]},"")')
    put('Risk_Trials', 'B6', 'Trial settlement', 'header')
    put('Risk_Trials', 'B7', '=' + _TRIAL_STATUS, 'report_caption')
    put('Risk_Trials', 'A2', 'Enter a seeded trial number in B3. Check row 7 for the settlement.', 'report_caption')
    put('Risk_Trials', 'A4', 'Fixed and flexible pairs share invested returns. Add 1,000 to inspect the flexible pair.', 'report_caption')
    put('Risk Results', 'B3', SAVED_UNAVAILABLE, 'report_caption')
    put('Risk Results', 'B4', 'Use Risk_Trials to inspect a fixed or flexible pair before saving any evidence.', 'report_caption')
    put('Summary', 'F13', 'Saved market results are unavailable in this preview.', 'report_caption')
    if standard_selector is not None:
        put('Risk_Trials', 'A2', 'Enter a seeded pair or standard stress in B3. Check row 7 for the settlement.',
            'report_caption')
        put('Risk_Trials', 'A4', 'Early-loss pairs use 2001–2013 and 2101–2113. Use 2201–2207 for named stresses.',
            'report_caption')
        put('Risk Results', 'B4', 'Use Risk_Trials to inspect a seeded path or standard stress.', 'report_caption')
    if social_security:
        put('Risk_Trials', 'A4', 'Use 2001 or 2101 for an early loss, or 2201 for 4% inflation.', 'report_caption')
        put('Risk Results', 'B4', 'Inspect a seeded pair or one of the listed Kansas benefit stresses.', 'report_caption')
