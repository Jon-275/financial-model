"""Build the reader-facing plan from the existing annual schedules."""

from collections.abc import Callable

from openpyxl.utils.cell import absolute_coordinate

import risk_presentation as risk
import state_catalog
import state_tax_table
from filing_profile import PROFILE_ROW
from state_policy import (
    CALIFORNIA_POLICY, FLORIDA_POLICY, WORKBOOK_CA_POLICY_VERSION_CELL, WORKBOOK_FLORIDA_POLICY_VERSION_CELL,
    WORKBOOK_JURISDICTION_ROW,
)
from targeting import DETAIL as CONVERSION_DETAIL

SUMMARY = 'Summary'
METRICS = 'Planning Metrics'
METRICS_REF = f"'{METRICS}'!"
METRIC_SECTIONS = {
    7: 'Spending benchmark before income',
    14: 'At retirement',
    22: 'Funding and balances',
    37: 'Taxes and conversions',
    44: 'Healthcare at retirement (future dollars)',
    49: 'Scenario comparison',
}
APPENDIX = 'Annual Detail'
INDEX = 'Appendix'
DOLLAR_VIEW_CELL = 'K18'
TODAY_DOLLARS = 'Today’s dollars'
FUTURE_DOLLARS = 'Future dollars'
FUTURE_VIEW = f'{SUMMARY}!$K$18="{FUTURE_DOLLARS}"'
DECISION_TABS = (METRICS, 'Asset_Allocation', 'Income_Targeting', 'Risk_Settings', 'Tax_Tables')
DETAIL_GROUPS = (
    ('Report detail', (
        (APPENDIX, 'Annual detail', 'Income, spending, withdrawals, taxes and unpaid costs for every year.'),
        (risk.SHEET, 'Market risk detail', 'Compare funding by path, early market losses and balances by age.'),
    )),
    ('Annual schedules', (
        ('Cash_Flow', 'Annual cash flow', 'Income, tax, spending, withdrawals and unpaid costs.'),
        ('Projection', 'Full projection', 'Year-by-year income, assets and portfolio balances.'),
        ('Roth_Access', 'Roth account access', 'Balances and available withdrawals by owner.'),
        ('Healthcare', 'Healthcare', 'Coverage, premiums and credits by person.'),
    )),
    ('Calculation checks', (
        ('Checks', 'Model checks', 'Reconcile cash, taxes, accounts and healthcare.'),
    )),
    ('Supporting data and calculations', (
        (CONVERSION_DETAIL, 'Conversion detail', 'Tax, healthcare costs and withdrawals for each tested conversion.'),
        ('Report_Data', 'Report data', 'Source values for the plan and its chart.'),
        ('Funding_Calc', 'Withdrawal calculation', 'The funding trials for each projected year.'),
        ('Targeting_Calc', 'Conversion calculation', 'The funding trials for the conversion comparison.'),
        (risk.DATA_SHEET, 'Market risk data', 'Saved simulation results and their input comparison.'),
    )),
    ('Market trial calculations', (
        ('Funding_Paths', 'Funding paths', 'Annual income, withdrawals and unpaid costs for the low, median and high paths.'),
        ('Funding_Path_Data', 'Funding path source data', 'Saved annual values for the three paths. Money is in each year’s dollars.'),
        ('Risk_Trials','Market trials','Native Excel results for paired market paths and stresses.'),
        ('Market_Paths','Market path and prices','Returns, inflation and spending cuts for a selected trial.'),
        ('Random_Numbers','Random number method','Visible trial seeds, state transitions and uniform draws.'),
        ('Trial_Inputs','Trial assumptions','Linked plan inputs and the selected stress overrides.'),
        ('Trial_Cash_Flow','Trial cash flow','Income, draws, taxes, spending and unpaid costs.'),
        ('Trial_Projection','Trial projection','Balances and account activity for the selected path.'),
        ('Trial_Roth_Access','Trial Roth access','Owner-specific availability and Roth balance changes.'),
        ('Trial_Healthcare','Trial healthcare','Coverage costs, credits and additional medical reserves.'),
        ('Trial_Checks','Trial checks','Annual reconciliation for the selected path.'),
        ('Trial_Funding_Calc','Trial withdrawal calculation','The same annual withdrawal and tax solver used by the main plan.'),
    )),
)
FIRST_TRANSITION_ROW = 41
LAST_TRANSITION_ROW = 53
FIRST_APPENDIX_ROW = 6
LAST_APPENDIX_ROW = 131
STRESS_FIRST_ROW = 97
REPORT_PAGE_BREAKS = (32,64,96,128,160)
# Leave two rows below the final group so navigation cannot overlap its items.
INDEX_LINK_ROW = 8 + sum(len(items)+2 for _,items in DETAIL_GROUPS)
CASH_HEADERS = ('Year', 'Age', 'Income used', 'Savings used', 'Other spending',
                'Healthcare', 'Tax due', 'Unpaid')
SINGLE_FILING = 'EXACT(Inputs!$B$137,"Single")'
SINGLE_FILING_SUFFIX = f'&IF({SINGLE_FILING},"   •   Single filer (diagnostic)","")'


def opening_filing_label(reference: str) -> str:
    """Show the opening filing status using the supported federal labels."""
    return f'IF(EXACT({reference},"Joint"),"Married Filing Jointly",IF(EXACT({reference},"Single"),"Single",""))'


def display_dollars(real_amount, price_index):
    return f'({real_amount})*IF({FUTURE_VIEW},{price_index},1)'


def price_index_at(position):
    return f'INDEX(Projection!$G$5:$G$130,{position})'


def move_metrics(template, updates, styles, put):
    """Keep the supporting calculations on their own worksheet."""
    for row in template.iter_rows(max_col=3):
        for cell in row:
            updates.setdefault(cell.coordinate, cell.value)
    metrics = list(updates.items())
    updates.clear()
    styles.clear()
    currency = {5, 6, 8, 9, 15, 16, 17, 18, 19, 24, 27, 28, 29, 30, 31,
                32, 34, 38, 40, 42, 45, 46, 47}
    percent = {12, 39, 41}
    for address, value in metrics:
        if value is None:
            continue
        column, row = address[0], int(address[1:])
        style = {'A': 'report_body', 'B': 'report_row', 'C': 'report_caption_gutter'}[column]
        if column == 'B':
            if row == 3:
                style = 'report_active'
            elif row == 25:
                style = 'report_body'
            elif row in currency:
                style = 'report_money'
            elif row in percent:
                style = 'report_percent'
        put(METRICS, address, value, style)
    put(METRICS, 'A1', 'Planning metrics', 'report_title')
    put(METRICS, 'A2', '=IF(Inputs!$B$70=0,"Check Inputs","Scenario "&Inputs!$B$7&"   •   Retire at age "&Inputs!$B$10&"   •   Plan through age "&Inputs!$B$53)', 'report_caption')
    put(METRICS, 'A3', 'Does the plan cover its costs?', 'report_section')
    for row, label in {
        6: 'Workplace Roth unavailable at end (today’s dollars)',
        9: 'Spending after the mortgage ends (today’s dollars)',
        16: 'Portfolio at retirement (today’s dollars)',
        19: 'Savings available at retirement (future dollars)',
        25: 'Funding calculation status',
        27: 'Largest outstanding cost balance (future dollars)',
        28: 'Portfolio at age 65 (today’s dollars)',
        34: 'First-year Roth savings below target (future dollars)',
        38: 'Total tax, final working year (future dollars)',
        40: 'Total tax, first retirement year (future dollars)',
        42: 'Total Roth converted (future dollars)',
    }.items():
        put(METRICS, f'A{row}', label, 'report_body')
    for row, label in METRIC_SECTIONS.items():
        put(METRICS, f'A{row}', label, 'detail_band')
    for address, label, style in (
        ('E1', 'Related views', 'report_section'),
        ('E2', 'Back to Summary', 'report_link'),
        ('E3', 'Open Annual Detail', 'report_link'),
        ('E4', 'Open Cash_Flow', 'report_link'),
    ):
        put(METRICS, address, label, style)


def _annual_amounts(row):
    cash = lambda col: f'Cash_Flow!{col}{row}'
    proj = lambda col: f'Projection!{col}{row}'
    paid = f'({cash("N")}+{cash("P")})'
    real_amounts = (
        cash('A'), cash('B'),
        f'MIN({cash("C")},{paid})/{proj("G")}',
        f'(MAX(0,{paid}-{cash("C")})+{cash("E")})/{proj("G")}',
        f'({cash("D")}-{proj("BA")})/{proj("G")}',
        f'{proj("BA")}/{proj("G")}',
        f'({cash("F")}+{cash("M")})/{proj("G")}',
        f'{cash("V")}/{proj("G")}',
        proj('BN'),
    )
    return (*real_amounts[:2], *(display_dollars(amount, proj('G')) for amount in real_amounts[2:]))


def configure(put: Callable[[str, str, str, str], None], *, with_single_filing_profile: bool = False,
              with_state_filing: bool = False) -> None:
    """Author the printable Summary and Annual Detail for the active plan."""
    def summary(address, value, style='report_body'):
        put(SUMMARY, address, value, style)

    def appendix(address, value, style='report_body'):
        put(APPENDIX, address, value, style)

    ok = 'Report_Data!$Q$2>0'
    opening_only = 'Report_Data!$Q$2=1'
    end_age = 'Inputs!$B$53'
    retirement = 'Report_Data!$Q$5'
    gap = 'Report_Data!$Q$6'
    first_age = f'INDEX(Projection!$C$5:$C$130,{gap})'
    unpaid_tax = f'INDEX(Cash_Flow!$O$5:$O$130,{gap})'
    unpaid_spending = f'INDEX(Cash_Flow!$Q$5:$Q$130,{gap})'
    cpi = price_index_at(gap)
    scenario = risk.short_scenario_name('Inputs!$B$7')
    profile = SINGLE_FILING_SUFFIX if with_single_filing_profile and not with_state_filing else ''
    context = f'=IFERROR("Scenario: "&{scenario}&"   •   Opening year: "&TEXT(Inputs!$B$130,"0"){profile},"Choose a scenario on Inputs")'
    dollars = '"$#,##0"'
    first_gap = display_dollars(f'({unpaid_tax}+{unpaid_spending})/{cpi}', cpi)
    end_cpi = price_index_at('Report_Data!$Q$2')
    cents = '"$#,##0.00"'

    summary('B2', '1 / Retirement outlook', 'report_kicker')
    summary('B3', 'Your retirement plan', 'report_title')
    summary('B5', context, 'report_caption')
    summary('B6', f'=IF({ok},"Retire at age "&Inputs!$B$10&"   •   Plan through age "&{end_age}&" • US federal and California taxes • Prepared "&TEXT(TODAY(),"mmm d, yyyy"),"Review the item below, then return to Inputs.")', 'report_caption')
    summary('B8', f'=IF({ok},IF({gap}=0,"Base plan covers spending and taxes through age "&{end_age}&".","First shortfall at age "&{first_age}&" ("&{METRICS_REF}$B$26&")."),"Review the plan inputs or calculation")', 'report_result')
    summary('B9', f'=IF({ok},IF({gap}=0,"Based on the assumptions in this scenario.",IF({first_gap}<0.01,"Less than $0.01",TEXT({first_gap},{cents}))&" in "&IF({unpaid_tax}>0,IF({unpaid_spending}>0,"spending and taxes","taxes"),"spending")&" goes unpaid in that year."),IF({METRICS_REF}$B$25="Check funding calculation","Review the year flagged on Checks.",{METRICS_REF}$B$25))', 'report_body')
    summary('B11', f'=IF({ok},"Estimated portfolio at age "&{end_age},"")', 'report_caption')
    summary('B12', f'=IF({ok},{display_dollars(f"{METRICS_REF}$B$29", end_cpi)},"")', 'report_amount')
    summary('F11', f'=IF({ok},IF({risk.CURRENT},"Market simulation · Fixed spending","Market risk"),"")', 'report_caption')
    summary('F12', risk.display(f'{risk.success_fraction("AF8")}&" paths"'), 'report_count')
    summary('F13', risk.display(
        f'"Paid all modeled costs on time ("&TEXT({risk.result("AF8")},{risk.SUCCESS_PERCENT})&")."',
        f'IF({opening_only},"Extend the plan to run market risk",'
        f'IF({ok},{risk.short_status()},""))',
    ), 'report_caption')
    restricted = display_dollars(f'{METRICS_REF}$B$6', end_cpi)
    summary('B13', f'=IF(N({METRICS_REF}$B$6)>0,TEXT({restricted},{dollars})&" in unavailable workplace Roth","")', 'report_caption')
    summary('B29', f'=IF({FUTURE_VIEW},"Future dollars use each year’s prices.","Today’s dollars use opening-year prices.")&" Balances are before estimated tax on traditional savings."', 'report_caption')
    summary('B30', risk.display(
        '"The band shows the middle 80% at each age. Its edges can come from different paths."'
    ), 'report_caption')
    summary('B31', risk.display(
        f'"Risk results are current. Run "&{risk.result("AF2")}&" • Conditional on these assumptions."',
        f'IF({opening_only},"Extend the plan on Inputs to run market risk.",{risk.status_message()})',
    ), 'report_caption')

    summary('B33', f'="2 / Retirement cash flow   •   "&{scenario}', 'report_kicker')
    summary('B34', 'How you’ll pay for retirement', 'report_title')
    summary('B36', f'=IF(AND({ok},SUM(Projection!$N$6:$N$130)>0),"Social Security is included from age "&MAX(Inputs!$B$45,Inputs!$B$8+1)&" in this projection.","")', 'report_caption')
    summary('B38', f'=IF(Report_Data!$Q$4>0,"Income and savings used to pay bills around retirement.",IF({ok},"This projection ends before the first modeled retirement year.","Cash flow is available after you resolve the item on page 1."))')
    summary('B39', f'=IF({FUTURE_VIEW},"Future dollars show what you expect to pay or receive in each year.","Today’s dollars show opening-year purchasing power. The forecast includes inflation.")', 'report_caption')
    for column, label in zip('BCDEFGHI', CASH_HEADERS):
        summary(f'{column}40', label, 'report_table_head')
    for row in range(FIRST_TRANSITION_ROW, LAST_TRANSITION_ROW + 1):
        offset = row - FIRST_TRANSITION_ROW
        position = f'(Report_Data!$Q$3+{offset})'
        for index, (column, source) in enumerate(zip('BCDEFGHI', ('E', 'A', 'F', 'K', 'L', 'M', 'N', 'I'))):
            style = 'report_row_alt' if index < 2 else 'report_money_alt'
            if row % 2 == 0:
                style = 'report_row' if index < 2 else 'report_money'
            amount = f'INDEX(Report_Data!${source}$2:${source}$127,{position})'
            if index >= 2:
                amount = display_dollars(amount, price_index_at(position))
            summary(f'{column}{row}', f'=IF({offset}<Report_Data!$Q$4,{amount},"")', style)
    summary('B55', 'Income used can include pay after pre-tax savings, Social Security, other cash income and Marketplace credits.', 'report_caption')
    summary('B56', 'Savings used includes HSA payments. Spending and tax due include prior unpaid bills.', 'report_caption')
    summary('B57', f'=IF({ok},"Income timing","")', 'report_section')
    no_benefit = '"No Social Security benefit is entered for the couple."'
    if with_single_filing_profile or with_state_filing:
        no_benefit = f'IF({SINGLE_FILING},"No Social Security benefit is entered.",{no_benefit})'
    summary('B58', f'=IF({ok},IF(Inputs!$B$44=0,{no_benefit},'
            'IF(Inputs!$B$45>Inputs!$B$53,"Social Security starts after the selected end age.",'
            'IF(Report_Data!$Q$4=0,"The plan ends before a full retirement year.",'
            'IF(Inputs!$B$45<=MAX(Inputs!$B$10,Inputs!$B$8+1),"Social Security is included from the first projected retirement year.",'
            '"Cash income and accessible savings must cover retirement costs until Social Security starts at age "&Inputs!$B$45&".")))),"")')
    first_single = 'MAX(Inputs!$B$8+1,Inputs!$B$54+1)'
    survivor_note = (f'IF(AND({ok},{first_single}<=Inputs!$B$53),"From age "&{first_single}'
                     '&", the plan uses single-filer tax rules and "&TEXT(Inputs!$B$56,"0%")&" of the couple’s living costs.","")')
    if with_single_filing_profile or with_state_filing:
        survivor_note = (f'IF({SINGLE_FILING},IF({ok},'
                         f'"This plan uses single-filer tax rules from the first projected year.",""),{survivor_note})')
    summary('B59', '=' + survivor_note, 'report_caption')
    bridge = f'AND({ok},ISNUMBER({METRICS_REF}$B$19))'
    summary('B60', f'=IF({bridge},"Early retirement access","")', 'report_section')
    bridge_cpi = price_index_at(retirement)
    bridge_amount = display_dollars(f'{METRICS_REF}$B$19/{bridge_cpi}', bridge_cpi)
    summary('B61', f'=IF({bridge},"Brokerage and accessible Roth funds total "&TEXT({bridge_amount},{dollars})'
            '&" in the first retirement year. See Roth_Access for withdrawal rules.","")')

    summary('B65', f'="3 / Risk and decisions   •   "&{scenario}', 'report_kicker')
    summary('B66', 'What could change the outcome', 'report_title')
    summary('B68', risk.display('"Funding in three market paths"', '"Key plan decisions"'), 'report_section')
    summary('B69', risk.display(
        '"Three fixed-spending paths near the 10th, 50th and 90th percentiles of ending balances in today’s dollars."',
        f'IF({opening_only},"Set an end age after the opening age to run market risk.",'
        f'IF({ok},{risk.status_message()},"Resolve the plan item on page 1 to see funding results."))',
    ), 'report_caption')
    for column, label, plan_label in zip(
        'BEGH',
        ('Market outcome', 'Ending portfolio', 'First shortfall age', 'Unpaid that year'),
        ('Plan decision', 'Your setting', 'Unit', 'When it applies'),
    ):
        summary(f'{column}70', risk.display(f'"{label}"', f'"{plan_label}"'), 'report_table_head')
    choices = (
        ('Retirement timing', 'TEXT(Inputs!$B$10,"0")', 'Age', 'Retirement begins'),
        ('Retirement spending', 'Inputs!$B$37', 'Per year', 'Before healthcare'),
        ('Roth IRA savings goal', 'Inputs!$B$35', 'Per year', 'While working'),
    )
    for row, ((label, case_row), (choice, setting, unit, timing)) in enumerate(zip(risk.CASES, choices), 71):
        amount = risk.result(f'AI{case_row}')
        age = risk.result(f'AH{case_row}')
        path_balance = risk.case_dollars(risk.result(f'AG{case_row}'),case_row,ending=True)
        path_amount = risk.case_dollars(amount,case_row)
        style = 'report_row_alt' if row % 2 else 'report_row'
        money = 'report_money_alt' if row % 2 else 'report_money'
        summary(f'B{row}', risk.display(f'"{label}"', f'"{choice}"'), style)
        summary(f'E{row}', risk.display(path_balance, f'IF({ok},{setting},"")'), money)
        summary(f'G{row}', risk.display(risk.age_or_none(age), f'"{unit}"'), style)
        summary(f'H{row}', risk.display(f'IF(ISNUMBER({amount}),{risk.shortfall(path_amount)},"")', f'"{timing}"'), style)
    failures = f'({risk.result("AF5")}-{risk.success_count("AF8")})'
    median_age = risk.result('AF18')
    summary('B74', risk.display(
        f'IF(ISNUMBER({median_age}),TEXT({failures},"#,##0")&IF({failures}=1," path"," paths")'
        f'&" had unpaid costs. Median first shortfall age: "'
        f'&IF(MOD({median_age},1)=0,TEXT({median_age},"0"),TEXT({median_age},"0.0"))&".",'
        '"All fixed-spending paths paid their required costs.")'
    ), 'report_caption')
    summary('B75', risk.display(
        f'IF({FUTURE_VIEW},"Future dollars.","Today’s dollars.")&" Each case follows one complete path. Later repayment does not remove an earlier shortfall."',
        '"Spending and savings inputs are in today’s dollars."',
    ), 'report_caption')
    summary('B76', 'Would temporary spending cuts help?', 'report_section')
    rate = lambda cell: f'TEXT({risk.result(cell)},{risk.PERCENT})'
    summary('B77', risk.display(
        f'"Paid on time • Fixed "&{risk.success_fraction("AF8")}&" • Flexible "&{risk.success_fraction("AF9")}',
        f'IF({ok},"Decide how much recurring retirement spending you could cut in a downturn.","")',
    ))
    cuts, median_cuts = risk.result('AF10'), risk.result('AF11')
    summary('B78', risk.display(
        f'IF({cuts}>0,TEXT({cuts},"#,##0")&" of "&TEXT({risk.result("AF5")},"#,##0")'
        f'&" flexible paths needed cuts. "&IF({median_cuts}=0,"The median was zero years because most needed none.",'
        f'"Median years across all flexible paths: "&TEXT({median_cuts},"0.0")&"."),'
        '"No flexible paths needed cuts.")'
    ), 'report_caption')
    summary('B79', risk.display(
        f'"The rule reduces non-mortgage living costs by "&TEXT({risk.result("AF13")}*{risk.result("AF14")},{risk.PERCENT})'
        f'&" when the opening balance falls below "&{rate("AF12")}&" of plan."'
    ), 'report_caption')
    summary('B80','Cuts leave mortgage, healthcare and one-time expenses due. Tax follows the revised withdrawals.','report_caption')
    summary('B81', 'Early stock losses', 'report_section')
    stress_rate, years = risk.result('AF28'), risk.result('AF17')
    fixed_age, flex_age = risk.result('AG28'), risk.result('AI28')
    summary('B82', risk.display(
        f'IF(AND({years}>0,ISNUMBER({stress_rate}),{stress_rate}<0),"Lowest tested stock return: "&'
        f'TEXT({stress_rate},{risk.PERCENT})&" a year for the first "&{years}&IF({years}=1," retirement year"," retirement years")'
        f'&". First shortfall: "&'
        f'IF(ISNUMBER({fixed_age}),"age "&{fixed_age},"none")&" with fixed spending and "&'
        f'IF(ISNUMBER({flex_age}),"age "&{flex_age},"none")&" with flexible spending.",'
        '"No early retirement stock losses were tested for this scenario.")',
        f'IF({ok},"Risk Results shows how the plan handles stock losses early in retirement.","")',
    ))
    target = f'ISNUMBER({METRICS_REF}$B$16)'
    benchmark_cpi = price_index_at('MAX(1,Inputs!$B$10-Inputs!$B$8)')
    projected = display_dollars(f'{METRICS_REF}$B$16', benchmark_cpi)
    summary('B84', f'=IF(AND({ok},{target}),"Savings at retirement ("&IF({FUTURE_VIEW},"future","today’s")&" dollars): "&TEXT({projected},{dollars})&". The funding result includes income timing and tax.","")', 'report_caption')
    summary('B86', 'Next decision', 'report_section')
    summary('B87', f'=IF({ok},IF({risk.CURRENT},IF({gap}>0,'
            '"Save this Summary as a PDF. Try later retirement or lower spending. Rerun market risk and compare the first shortfall.",'
            '"Save this Summary as a PDF. Change spending, retirement age or savings. Rerun market risk and compare the reports."),'
            f'IF({opening_only},"Extend the plan on Inputs before testing market risk.",'
            '"Save the base report now, or run market risk to include updated results before changing another assumption.")),'
            '"Resolve the item on page 1 before comparing scenarios.")')
    summary('B90', 'Change to test', 'report_caption')
    for column in 'DEFGHI':
        summary(f'{column}90', '', 'report_write_in')
    summary('B92',risk.display(
        f'"Seed "&{risk.result("AF6")}&". "&TEXT({risk.result("AF5")},"#,##0")&" paths per policy. "'
        '&IF(Risk_Settings!$B$9=1,"Compound-growth returns. ","Average annual returns. ")'
        f'&IF({risk.NATIVE},Risk_Data!$BB$19&".","Expected inflation.")'),'report_caption')
    summary('B94','Markets and prices can behave differently from these assumptions. Review the plan regularly.','report_caption')

    _stress_page(summary, ok, scenario, with_single_filing_profile=with_single_filing_profile or with_state_filing)

    summary('K3', 'Plan navigation', 'report_section')
    for address, label in {
        'K5': 'Edit assumptions', 'K6': 'Retirement cash flow',
        'K7': 'Market risk and decisions', 'K8': 'How to print',
        'K9': 'Inflation and longevity',
        'K10': 'Annual detail', 'K11': 'Appendix and model details',
        'K12': 'Market risk results', 'K13': 'Annual cash flow', 'K14': 'Account access',
        'K15': 'Market risk settings', 'K34': 'Input decisions', 'K35': 'Spending decisions',
        'K36': 'Investment mix', 'K37': 'Roth conversion comparison',
        'K38': 'Planning metrics', 'K39': 'Tax rates and limits',
    }.items():
        summary(address, label, 'report_link')
    summary('K17', 'Dollar view', 'report_section')
    summary(DOLLAR_VIEW_CELL, TODAY_DOLLARS, 'report_active')
    summary('K19', 'Select a view before printing.', 'report_caption')
    summary('K20', 'Annual balance data', 'report_link')
    summary('K22',f'=IF({risk.CURRENT},"Risk results are current.",{risk.status_message()})','report_caption')
    summary('K24',risk.display(f'"Last completed: "&{risk.result("AF2")}'),'report_caption')
    summary('K25', 'Today’s dollars use opening-year prices.', 'report_caption')
    summary('K27', 'Future dollars use each year’s projected prices.', 'report_caption')
    summary('K29', 'Print the plan', 'report_section')
    summary('K30', 'Choose File → Print.', 'report_caption')
    summary('K31', 'Use Active Sheets. Select only Summary for all six pages.', 'report_caption')

    appendix('B2', 'Annual projection', 'report_title')
    appendix('L2', 'Back to Summary', 'report_link')
    appendix('B3', context, 'report_caption')
    appendix('B4', f'=IF({FUTURE_VIEW},"Future dollars","Today’s dollars")&" from the view on Summary. The first row gives opening balances. Tax due includes carryover."', 'report_caption')
    for column, label in zip('BCDEFGHIJ', (*CASH_HEADERS, 'Portfolio')):
        appendix(f'{column}5', label, 'report_table_head')
    for row in range(FIRST_APPENDIX_ROW, LAST_APPENDIX_ROW + 1):
        source = row - FIRST_APPENDIX_ROW + 5
        for index, (column, amount) in enumerate(zip('BCDEFGHIJ', _annual_amounts(source))):
            style = 'report_row' if index < 2 else 'report_money'
            appendix(f'{column}{row}', f'=IF({ok},IF(Report_Data!$Q$2>={source - 4},{amount},""),"")', style)


def configure_policy_scope(put: Callable[[str, str, str, str], None], *,
                           with_single_filing_profile: bool = False,
                           with_multi_state_policy: bool = False,
                           with_state_filing: bool = False, with_state_catalog: bool = False,
                           with_oregon_preview: bool = False, with_oregon_settlement: bool = False,
                           with_oregon_full_horizon: bool = False, with_shared_kansas: bool = False) -> None:
    """Show the selected state policy and table provenance on the report."""
    with_multi_state_policy = with_multi_state_policy or with_state_filing
    jurisdiction = f'Inputs!$B${WORKBOOK_JURISDICTION_ROW}'
    version = f'Tax_Tables!{absolute_coordinate(WORKBOOK_CA_POLICY_VERSION_CELL)}'
    mode = 'Tax_Tables!$B$219'
    published = (f'Published tables ({CALIFORNIA_POLICY.published_income_year} income / '
                 f'{CALIFORNIA_POLICY.published_sdi_year} SDI)')
    caption = f'IF({mode}=1,"{published}","Baseline tax tables")'
    if with_multi_state_policy:
        florida = f'EXACT({jurisdiction},"{FLORIDA_POLICY.jurisdiction}")'
        california = f'EXACT({jurisdiction},"{CALIFORNIA_POLICY.jurisdiction}")'
        florida_version = f'Tax_Tables!{absolute_coordinate(WORKBOOK_FLORIDA_POLICY_VERSION_CELL)}'
        version = f'IF({florida},{florida_version},{version})'
        caption = f'IF({florida},"No Florida individual income tax",{caption})'
        coverage = f'IF({florida},"US federal taxes • Florida resident","US federal and California taxes")'
        states = [florida, california]
        federal_only = florida
        if with_state_catalog:
            texas = f'EXACT({jurisdiction},"TX")'
            # The plain catalog keeps every state's version in the shared state tax table.
            texas_cell = (state_catalog.TEXAS_VERSION_CELL if with_oregon_preview
                          else state_tax_table.version_cell('TX'))
            texas_version = f'Tax_Tables!{absolute_coordinate(texas_cell)}'
            version = f'IF({texas},{texas_version},{version})'
            caption = f'IF({texas},"No Texas individual income tax",{caption})'
            coverage = f'IF({texas},"US federal taxes • Texas resident",{coverage})'
            states.append(texas)
            federal_only = f'OR({florida},{texas})'
        if with_oregon_preview:
            oregon = f'EXACT({jurisdiction},"OR")'
            oregon_version = f'Tax_Tables!{absolute_coordinate(state_catalog.OREGON_VERSION_CELL)}'
            version = f'IF({oregon},{oregon_version},{version})'
            oregon_caption = 'Oregon forecasts for 2027 and 2028' if with_oregon_settlement else '2027 Oregon income forecast'
            if with_oregon_full_horizon:
                oregon_caption = 'Dated Oregon income forecasts'
            caption = f'IF({oregon},"{oregon_caption}",{caption})'
            coverage = f'IF({oregon},"US federal and Oregon taxes",{coverage})'
            states.append(oregon)
        if with_shared_kansas:
            kansas = f'EXACT({jurisdiction},"KS")'
            version = f'IF({kansas},Tax_Tables!$B$275,{version})'
            caption = f'IF({kansas},"Kansas 2027 published and later nominal forecasts",{caption})'
            coverage = f'IF({kansas},"US federal and Kansas taxes",{coverage})'
            states.append(kansas)
        report_ok = f'AND(Report_Data!$Q$2>0,OR({",".join(states)}))'
        put(SUMMARY, 'B6', f'=IF({report_ok},"Retire at age "&Inputs!$B$10&" • Plan through age "'
            f'&Inputs!$B$53&" • "&{coverage}&" • Prepared "&TEXT(TODAY(),"mmm d, yyyy"),'
            '"Review the item below, then return to Inputs.")', 'report_caption')
    scope = (f'"Opening year "&TEXT(Inputs!$B$130,"0")&" • State tax "&{jurisdiction}&" • "&{version}'
             f'&" • "&{caption}')
    mode_ok = f'AND(ISNUMBER({mode}),OR({mode}=0,{mode}=1))'
    mode_error = '"Review tax table mode on Tax_Tables."'
    inputs_ok = 'AND(Inputs!$B$129="OK",Inputs!$B$133="OK")'
    scope_formula = (f'=IFERROR(IF({inputs_ok},IF({mode_ok},{scope},{mode_error}),'
                     f'"Review tax and opening year on Inputs."),{mode_error})')
    scenario = 'Inputs!$B$7'
    if with_state_filing:
        name = risk.short_scenario_name(scenario, maximum=23)
        filing = opening_filing_label(f'Inputs!$B${PROFILE_ROW}')
        short_scope = f'{filing}&" • State "&{jurisdiction}&" • "&{version}'
        ready = f'AND({report_ok},{mode_ok},{filing}<>"")'
        put(SUMMARY, 'B5', f'=IFERROR("Scenario: "&{name}&IF({ready}," • Opening filing: "&{filing},""),'
            '"Choose a scenario on Inputs")', 'report_caption')
        put(SUMMARY, 'B7', scope_formula, 'report_caption')
        put(APPENDIX, 'B3', f'=IFERROR(IF({ready},"Scenario: "&{name}&" • "&{short_scope},'
            f'{SUMMARY}!$B$7),"Review tax and filing on Inputs.")', 'report_caption')
        table = f'IF({federal_only},"Federal tables",IF({mode}=1,"Published California tables","Baseline tax tables"))'
        if with_oregon_preview:
            table = f'IF({oregon},"Oregon income forecast",{table})'
        if with_shared_kansas:
            table = f'IF({kansas},"Kansas 2027 published and later nominal forecasts",{table})'
        put(APPENDIX, 'B4', f'=IF({FUTURE_VIEW},"Future dollars","Today’s dollars")'
            f'&IF({ready}," • "&{table},"")&". Opening balances first. Tax due includes carryover."', 'report_caption')
        risk_scope = f'"Opening year "&TEXT(Inputs!$B$130,"0")&" • "&{short_scope}'
        put(risk.SHEET, 'B9', risk.display(risk_scope), 'report_caption')
        return
    if with_single_filing_profile:
        scenario = f'IF({SINGLE_FILING},{risk.short_scenario_name(scenario)},{scenario}){SINGLE_FILING_SUFFIX}'
    put(SUMMARY, 'B5', f'=IFERROR("Scenario: "&{scenario},"Choose a scenario on Inputs")', 'report_caption')
    put(SUMMARY, 'B7', scope_formula, 'report_caption')
    scope_ref = f'{SUMMARY}!$B$7'
    put(APPENDIX, 'B3', f'=IFERROR({scope_ref}&" • Scenario: "&Inputs!$B$7,{scope_ref})', 'report_caption')
    put(risk.SHEET, 'B9', risk.display(scope_ref), 'report_caption')


def _stress_page(summary: Callable[[str, str, str], None], plan_ok: str, scenario: str, *,
                 with_single_filing_profile: bool) -> None:
    """Keep seven independent stresses together on their own report page."""
    ready=f'AND({risk.CURRENT},{risk.NATIVE})'
    summary('B97', f'="4 / Inflation and longevity   •   "&{scenario}', 'report_kicker')
    summary('B98','Test a more demanding retirement','report_title')
    summary('B100',f'=IF({ready},"Each test uses fixed spending. Unpaid costs are in "&'
            f'IF({FUTURE_VIEW},"future dollars.","today’s dollars."),'
            f'IF({risk.NATIVE},{risk.status_message()},"These tests require the macro-enabled workbook release."))','report_caption')
    summary('B102','Inflation and a longer retirement','report_section')
    summary('B110','Higher healthcare costs','report_section')
    medical_note = 'Medical budgets are annual amounts for a couple in opening-year dollars. Survivor costs follow your settings.'
    if with_single_filing_profile:
        medical_note = (f'=IF({SINGLE_FILING},"Medical budgets are annual amounts for one person in opening-year dollars.",'
                        f'"{medical_note}")')
    summary('B111', medical_note, 'report_caption')
    headers=(('B','Test'),('E','End age'),('F','Paid all costs'),('G','First shortfall age'),('H','Unpaid in that year'))
    for row in (103,112):
        for column,label in headers:summary(f'{column}{row}',label,'report_table_head')
    labels=('Inflation at 4%','Inflation at 5%','Plan through at least age 100','Plan through at least age 105',
            'Higher inflation and weaker returns','Medical budget of $18,000','Medical budget of $25,000')
    for report_row,source_row,label in zip((*range(104,109),113,114),range(23,30),labels,strict=True):
        suffix='_alt' if report_row%2 else ''
        summary(f'B{report_row}',label,'report_label'+suffix)
        for column,value,style in (
            ('E',f'Risk_Data!M{source_row}','report_case_age'),
            ('F',f'IF(Risk_Data!L{source_row}=1,"Yes","No")','report_case_age'),
            ('G',risk.age_or_none(f'Risk_Data!N{source_row}'),'report_case_age'),
            ('H',f'IF(ISNUMBER(Risk_Data!O{source_row}),'
                   f'{risk.shortfall(display_dollars(f"Risk_Data!O{source_row}",f"Risk_Data!P{source_row}"))},"")','report_cost'),
        ):
            summary(f'{column}{report_row}',f'=IF({ready},{value},"")',style+suffix)
    summary('B115','The medical tests add a cash reserve when the modeled budget is lower. Extra reserves are not assumed eligible for HSA reimbursement.','report_caption')
    summary('B117','What to review','report_section')
    failed='COUNTIF(Risk_Data!$L$23:$L$29,0)'
    insight=(f'IF({failed}>0,TEXT({failed},"0")&" of seven tests had unpaid costs. Use the first unpaid age and cost to compare later retirement or lower spending.",'
             '"All seven tests paid the entered costs. Review medical costs, inflation and the end age each year.")')
    summary('B118',f'=IF({ready},{insight},IF({plan_ok},"Review the base plan, then run market risk to compare these tests.","Resolve the plan inputs before comparing tests."))','report_body')
    summary('B120','How to read these results','report_section')
    summary('B121','The combined test uses 5% inflation, asset returns two percentage points lower and a plan through at least age 105. Medical tests keep the base return and inflation assumptions.','report_caption')
    summary('B124',f'=IF({ready},"Each test starts from the base plan. The results show the effect of those assumptions.","")','report_caption')


def index_rows():
    row = 8
    for title, schedules in DETAIL_GROUPS:
        yield row, title, schedules
        row += len(schedules) + 2


def configure_index(put):
    put(INDEX, 'B3', 'Appendix', 'report_title')
    put(INDEX, 'B5', 'Inspect the schedules, source data and calculations behind your plan.', 'report_body')
    put(INDEX, 'B6', 'Print Summary for the six-page report. Print Annual Detail separately for the full timeline.', 'report_caption')
    for row, title, schedules in index_rows():
        put(INDEX, f'B{row}', title, 'report_section')
        for offset, (_, label, description) in enumerate(schedules, 1):
            put(INDEX, f'B{row + offset}', label, 'report_link')
            put(INDEX, f'E{row + offset}', description, 'report_caption')
    put(INDEX, f'B{INDEX_LINK_ROW}', 'Back to Summary', 'report_link')
