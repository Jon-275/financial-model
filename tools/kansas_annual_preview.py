"""Author the guarded, macro-free Kansas annual settlement preview."""

from collections.abc import Callable
from types import ModuleType

import funding_search
import tax_policy
from example_inputs import BASE_SCENARIO
from input_record import SECOND_ROW
from state_policy import (
    KANSAS_CANDIDATE_POLICY, KANSAS_PREVIEW_INPUT_ROWS, KANSAS_PREVIEW_SCHEMA,
    WORKBOOK_JURISDICTION_LABEL, WORKBOOK_JURISDICTION_ROW,
    WORKBOOK_STATE_POLICY_SCHEMA_CELL, WORKBOOK_STATE_POLICY_SELECTOR_FORMULA,
)

RESIDENCE, EXEMPT_RETIREMENT = KANSAS_PREVIEW_INPUT_ROWS
VERSION = 'B275'
UNAVAILABLE = 'Market risk and trials are unavailable in the Kansas annual preview.'
STATE = f'Inputs!$B${WORKBOOK_JURISDICTION_ROW}'
BASIS = 'Inputs!$B$51=Inputs!$B$25'


def facts() -> tax_policy.KansasWorksheetInputs:
    """Supply explicit classifications to the shared Kansas candidate expression."""
    return tax_policy.KansasWorksheetInputs(
        jurisdiction=STATE, policy_version='Tax_Tables!$B$275',
        full_year_residence=f'EXACT(Inputs!$B${RESIDENCE},"Yes")',
        standard_deduction='TRUE()', matching_capital_basis=BASIS,
        supported_items='EXACT(Inputs!$B$129,"OK")', exempt_retirement=f'Inputs!$B${EXEMPT_RETIREMENT}',
        us_obligation_interest='0', non_kansas_municipal_interest='0', kpers_contributions='0',
    )


def _scope(prior: str) -> str:
    """Withhold the annual workbook row until its declared cash facts qualify."""
    selected = f'INDEX(D{EXEMPT_RETIREMENT}:F{EXEMPT_RETIREMENT},1,B4)'
    active_year_income = 'IF(AND(B53>=B87,B53<=B88),B52,0)'
    state_formula = ','.join(f'_xlfn.ISFORMULA({col}{WORKBOOK_JURISDICTION_ROW})' for col in 'DEF')
    residence_formula = ','.join(f'_xlfn.ISFORMULA({col}{RESIDENCE})' for col in 'DEF')
    exemption_formula = ','.join(f'_xlfn.ISFORMULA({col}{EXEMPT_RETIREMENT})' for col in 'DEF')
    version = f'Tax_Tables!$B${VERSION[1:]}'
    zero = ','.join(f'B{row}=0' for row in (13, 14, 27, *range(31, 36), 44, 46, 47, 101, 116, 117, 127, 128))
    checks = (
        (f'AND(EXACT(B136,"KS"),NOT(CHOOSE(B4,{state_formula})),'
         f'EXACT({version},"{KANSAS_CANDIDATE_POLICY.version}"),NOT(_xlfn.ISFORMULA({version})))',
         'Select KS and use the approved Kansas tax table'),
        ('AND(B130=2026,B53=B8+1,Tax_Tables!$B$219=1)',
         'Use opening year 2026 and one cash year'),
        (f'AND(EXACT(B{RESIDENCE},"Yes"),NOT(CHOOSE(B4,{residence_formula})))',
         'Confirm full-year Kansas residence'),
        ('AND(B53<B67,B53<=71,OR(B137="Single",AND(B9+1<=71,B9+1<B67,B54>=B53)),B68=0)',
         'Kansas preview excludes required distributions, SEPP and survivor years'),
        (f'AND({zero})',
         'Use ordinary wages or taxable retirement with no Social Security, ACA, account contributions or loss carry'),
        ('AND(B25=B51,OR(B25=0,IF(B53<B10,AND(B63=0,B65=0),AND(B64=0,B66=0))))',
         'Use brokerage at cost basis with zero investment income'),
        (f'AND(COUNT({selected})=1,NOT(CHOOSE(B4,{exemption_formula})),B{EXEMPT_RETIREMENT}>=0,'
         f'B{EXEMPT_RETIREMENT}<={active_year_income},'
         'OR(B52=0,B86=1))',
         'Classify Kansas-exempt retirement within the taxable cash retirement income'),
    )
    for condition, message in reversed(checks):
        prior = f'IF({condition},{prior},"{message}")'
    return f'=IFERROR({prior},"Check Kansas tax inputs")'


def _examples(put: Callable[..., None]) -> None:
    """Seed three fictional cases in the diagnostic package."""
    common = {8: 62, 9: 60, 10: 64, 11: 1, 12: 50_000, 13: 0, 14: 0, 25: 0, 26: 0, 27: 0,
              30: 0, 31: 0, 32: 0, 33: 0, 34: 0, 35: 0, 36: 40_000, 37: 0, 42: 0, 43: 0,
              44: 0, 46: 0, 47: 0, 51: 0, 52: 0, 53: 63, 98: 0, 137: 'Single'}
    examples = (
        ('Single wage example', {}),
        ('Joint pension example', {8: 66, 9: 63, 10: 67, 12: 0, 37: 60_000, 52: 65_000,
                                    53: 67, 137: 'Joint', EXEMPT_RETIREMENT: 5000}),
        ('Single lower spending', {36: 35_000}),
    )
    put('Inputs', 'B4', 1, 'input')
    for column, (name, changes) in zip('DEF', examples, strict=True):
        put('Inputs', f'{column}7', name, 'input')
        for address, value in (BASE_SCENARIO | common | changes).items():
            put('Inputs', f'{column}{address}', value)


def configure(m: ModuleType) -> None:
    """Bind the diagnostic input and report scope to the selected Kansas quote."""
    put = m.put
    for row, label, default, note in (
        (WORKBOOK_JURISDICTION_ROW, WORKBOOK_JURISDICTION_LABEL, 'KS',
         'Kansas only in this one-year preview.'),
        (RESIDENCE, 'Full-year Kansas residence', 'Yes',
         'Select Yes only if every filer lived in Kansas for all of 2027.'),
        (EXEMPT_RETIREMENT, 'Kansas-exempt taxable retirement income', 0,
         'Included in federal taxable retirement income. Enter eligible Kansas-exempt benefits, such as KPERS.'),
    ):
        put('Inputs', f'A{row}', label, 'label')
        active = (WORKBOOK_STATE_POLICY_SELECTOR_FORMULA if row == WORKBOOK_JURISDICTION_ROW
                  else f'INDEX($D{row}:$F{row},1,$B$4)')
        put('Inputs', f'B{row}', f'={active}', 'input_active')
        for column in 'DEF':
            put('Inputs', f'{column}{row}', default, 'input' if row != EXEMPT_RETIREMENT else 'decimal_input')
        put('Inputs', f'G{row}', note, 'note')
    _examples(put)
    put('Inputs', 'B129', _scope(m.cells['Inputs']['B129'].removeprefix('=')), 'note')
    put('Inputs', 'G129', 'This preview uses the standard deduction and assumes no dependents or credits.', 'note')
    put('Inputs', 'G52', 'Enter the full taxable cash retirement income, including any Kansas-exempt portion.', 'note')
    put('Inputs', 'A2', 'Choose a scenario in B4. Review Kansas and the household filing profile in rows 136–137.', 'report_body')
    put('Inputs', 'A3', '=IF(B70=0,\'Planning Metrics\'!$B$25,"Open Projection to review the 2027 cash year.")',
        'report_caption')
    put('Tax_Tables', 'A266', 'State tax workbook schema', 'note')
    put('Tax_Tables', WORKBOOK_STATE_POLICY_SCHEMA_CELL, KANSAS_PREVIEW_SCHEMA, 'note')
    put('Tax_Tables', 'A275', 'Kansas state tax policy version', 'note')
    put('Tax_Tables', VERSION, KANSAS_CANDIDATE_POLICY.version, 'note')
    put('Tax_Tables', 'D275', KANSAS_CANDIDATE_POLICY.income_source, 'note')
    put('Tax_Tables', 'A2', 'The preview uses federal and Kansas schedules for 2027. See row 275 for the Kansas source.',
        'report_caption')
    put('Projection', 'AS4', 'Kansas taxable income', 'header')
    put('Projection', 'AT4', 'Kansas income tax', 'header')
    put('Projection', 'AU6', m.active(6, '0'))
    cols = funding_search.columns(tax_policy, kansas_2027=True)
    for col, key in (('AS', 'KansasTaxable'), ('AT', 'KansasIncomeTax')):
        put('Projection', f'{col}6', m.active(6, m.fd(cols[key], m.group(6)+m.STEPS-1)))
    put('Summary', 'B6', '=IF(Inputs!$B$70=0,"Kansas annual preview • 2027",'
        '"Kansas • 2027 • "&IF(Inputs!$B$137="Single","Single","Married filing jointly"))', 'report_caption')
    put('Summary', f'B{SECOND_ROW + 5}', '=IF(Inputs!$B$70=0,"Review the Kansas tax inputs.",'
        f'"Full-year Kansas residence • "&Inputs!$B${RESIDENCE}&"   |   Kansas-exempt retirement • "&'
        f'TEXT(Inputs!$B${EXEMPT_RETIREMENT},"$#,##0.00"))', 'report_caption')
    for cell, value in {
        'B3': 'Kansas annual preview',
        'B5': 'Review one 2027 cash year for a fictional Kansas household.',
        'B8': 'Open Summary and Projection to review the Single wage example.',
        'B10': 'Try the Joint pension example',
        'B11': 'Choose scenario 2 in Inputs B4 to see how Kansas-exempt retirement income affects state tax.',
        'B14': 'Review annual cash and tax',
        'B15': 'Use Projection and Cash_Flow to see the income, tax and withdrawals for 2027.',
        'B19': 'Keep the .xlsx format. The preview calculates the annual case without macros.',
    }.items():
        put('README', cell, value)
    put('Summary', 'F13', 'Unavailable in the Kansas annual preview.', 'report_caption')
    put('Summary', 'C38', 'Federal and Kansas income tax, plus modeled federal payroll tax.', 'note')
    put('Income_Targeting', 'A2', 'Roth conversion comparisons are unavailable in the Kansas annual preview.')
    put('Income_Targeting', 'A3', '')
    put('Income_Targeting', 'B6', '=0')
    put('Income_Targeting', 'B7', 'Unavailable in Kansas preview')
    put('Trial_Inputs', 'B70', '=0', 'whole')
    put('Market_Paths', 'AL3', UNAVAILABLE, 'report_caption')
    put('Market_Paths', 'AL4', UNAVAILABLE, 'report_caption')
    put('Risk_Data', 'Z1', 'invalid')
    put('Risk_Data', 'Z2', KANSAS_PREVIEW_SCHEMA)
