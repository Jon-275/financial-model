"""Add guidance to the decision tools and the schedules they use."""

from collections.abc import Callable

import state_tax_table
from risk_engine.scenario import ASSET_ROWS, asset_profile_start
from start_here import STATE_FILING_COMPARISON


TABLE_GUIDES = {
    'Report_Data': ('AK', 'Report data', (
        'These values feed the Summary chart and cash-flow table.',
        'The source values use opening-year dollars. Chart values follow the Dollar view.',
        'Each modeled year has one row, including the opening year.',
    ), 'Summary!B3'),
    'Funding_Calc': ('BF', 'Withdrawal calculation', (
        'The model tries different withdrawal amounts each year.',
        'A trial includes the tax and Marketplace credit it would produce.',
        'Skipped means the model did not need that trial. See Selected draw for the result.',
        'Cash_Flow shows the chosen result for each year.',
        'Linked sources begin in BD. Clear the trial filter to inspect every source row.',
    ), 'Cash_Flow!A1'),
    'Targeting_Calc': ('BF', 'Conversion calculation', (
        'These are the withdrawal and tax trials for one retirement year.',
        'Each run uses the same starting balances and tests a different conversion.',
        'Skipped means the model did not need that trial. The last column identifies the conversion request.',
        'Linked sources begin in BD. Clear the trial filter to inspect every source row.',
    ), 'Income_Targeting!A1'),
}

TAX_LINKS = {
    'J3': ('Federal income tax', 'A4'),
    'J4': ('California income tax', 'A28'),
    'J5': ('Payroll and contribution limits', 'A49'),
    'J6': ('Marketplace premium credits', 'A66'),
    'J7': ('Medicare surcharges', 'A87'),
    'J8': ('Single-filer tables', 'A141'),
    'J9': ('Published tax-year updates', 'A230'),
}


def configure(put: Callable[[str, str, str, str], None], *, with_state_filing: bool = False,
              with_state_catalog: bool = False, with_oregon_preview: bool = False,
              with_oregon_settlement: bool = False, with_oregon_full_horizon: bool = False) -> None:
    """Write guidance for the workbook's decision and calculation sheets."""
    for sheet, (column, title, notes, _) in TABLE_GUIDES.items():
        put(sheet, f'{column}1', title, 'detail_title')
        for row, note in enumerate(notes, 2):
            put(sheet, f'{column}{row}', note, 'report_caption')
        put(sheet, f'{column}7', 'See results', 'report_link')
        put(sheet, f'{column}8', 'View calculation table', 'report_link')

    put('Projection', 'A1', 'Year-by-year projection', 'detail_title')
    put('Projection', 'A2', 'The annual balances feed Cash_Flow, Annual Detail and Summary. Most amounts use future dollars.', 'report_caption')
    put('Healthcare', 'A3', 'Follow coverage and gross cost, then the Marketplace credit, HSA payment and remaining cash cost.', 'report_caption')

    put('Asset_Allocation', 'A1', 'Investment mix', 'detail_title')
    put('Asset_Allocation', 'A2', 'Review the assumptions and choose a profile for working years and retirement on Inputs.', 'report_caption')
    put('Asset_Allocation', 'A3', 'Use the blue cells for edits. Each account’s mix must total 100%.', 'report_caption')
    put('Asset_Allocation', 'A4', 'Expected returns and income', 'detail_band')
    put('Asset_Allocation', 'A14', 'How asset returns move together', 'detail_band')
    put('Asset_Allocation', 'A23', 'Investment profiles by account', 'detail_band')
    put('Asset_Allocation', 'A52', 'Returns and income for each profile', 'detail_band')
    put('Asset_Allocation', 'A68', 'Portfolio mix for the selected retirement profile', 'detail_band')
    put('Asset_Allocation', 'A93', 'Selected profile checks', 'detail_band')
    for row, input_row, label in ((94, 15, 'Working-years profile'), (95, 16, 'Retirement profile')):
        profile = f'Inputs!B{input_row}'
        checks = []
        for number in range(1, 4):
            start = asset_profile_start(number)
            end = start + len(ASSET_ROWS) - 1
            ranges = [f'{column}{start}:{column}{end}' for column in 'BCDE']
            columns = [f'AND(COUNT({cells})={len(ASSET_ROWS)},MIN({cells})>=0,ABS(SUM({cells})-1)<0.000000001)'
                       for cells in ranges]
            checks.append(f'AND({",".join(columns)})')
        valid = f'AND(ISNUMBER({profile}),{profile}=INT({profile}),CHOOSE({profile},{",".join(checks)}))'
        put('Asset_Allocation', f'A{row}', label, 'report_caption')
        put('Asset_Allocation', f'B{row}', f'=IFERROR(IF({valid},"OK","Check mix"),"Check mix")', 'report_active')

    put('Income_Targeting', 'A1', 'Roth conversion comparison', 'detail_title')
    put('Income_Targeting', 'A2', 'Choose a retirement age and enter a conversion in that year’s dollars.', 'report_caption')
    put('Income_Targeting', 'A3', 'Start with zero, then compare tax, healthcare and the cash needed for a larger conversion.', 'report_caption')
    put('Income_Targeting', 'A4', 'Comparison settings', 'detail_band')
    put('Income_Targeting', 'A22', 'Active plan and requested conversion', 'detail_band')
    put('Income_Targeting', 'A33', 'Conversion range', 'detail_band')

    put('Tax_Tables', 'A1', 'Tax rates and limits', 'detail_title')
    tax_note = 'Federal and California tables use separate schedules. Follow the links to review their source years.'
    if with_state_filing:
        tax_note = 'Federal tables apply to both states. California has separate rates. The Florida estimate has zero state income tax.'
        if with_state_catalog:
            tax_note = 'Federal tables apply in all three states. California has separate rates. Florida and Texas have no individual income tax.'
        if with_oregon_preview:
            tax_note = 'California and Oregon use separate state schedules. The Oregon preview uses a 2027 income forecast.'
        if with_oregon_settlement:
            tax_note = 'Oregon uses dated income and payroll assumptions for 2027 and 2028. See Oregon_Dated_Schedule.'
        if with_oregon_full_horizon:
            tax_note = 'Oregon uses dated income forecasts and payroll assumptions. See Oregon_Dated_Schedule.'
        put('README', 'B11', STATE_FILING_COMPARISON, 'report_body')
        put('Inputs', 'A2', 'Choose a scenario in B4. Use the shaded cells in its column. State and filing are in rows 136–137.', 'report_body')
        put('Inputs', 'A3', '=IF(B71<>"OK",B71,IF(B70=0,\'Planning Metrics\'!$B$25,'
            '"Save the first Summary. To compare retirement ages, change only D10 in Example plan."))', 'report_caption')
        put('Inputs', 'J13', 'Tax and shared settings', 'report_link')
        if with_oregon_full_horizon:
            put('README', 'B11', 'Oregon covers ordinary income through age 105. Brokerage cash stays at cost on each path.',
                'report_body')
        elif with_oregon_settlement:
            put('README', 'B11', 'Choose a state and filing profile on Inputs. Oregon covers 2027 and 2028.', 'report_body')
        elif with_oregon_preview:
            put('README', 'B11', 'Choose a state and household filing profile on Inputs. Oregon covers one 2027 cash year.',
                'report_body')
            put('Inputs', 'A3', '=IF(B71<>"OK",B71,IF(B70=0,\'Planning Metrics\'!$B$25,'
                'IF(EXACT(B136,"OR"),"Oregon preview: see the 2027 cash year on Annual Detail.",'
                '"Save the first Summary. To compare retirement ages, change only D10 in Example plan.")))',
                'report_caption')
            put('Oregon_Schedule', 'A33', '2027 employee payroll rates', 'label')
            put('Oregon_Schedule', 'B33', 'https://www.oregon.gov/employ/Businesses/Pages/Current-Tax-Rate.aspx',
                'note')
        for address, note in {
            'G9': 'Joint only. Enter your spouse’s age at the start of the opening year.',
            'G11': 'Use 1 for Single. For Joint, enter how many people earn wages.',
            'G32': 'Enter total annual pre-tax 401(k) contributions for the plan.',
            'G35': 'Enter the annual Roth IRA savings goal for the plan.',
            'G44': 'Enter total yearly benefits for the claim age in row 45.',
            'G54': 'Joint only. Enter your age at first death, or 999 to keep both people.',
        }.items():
            put('Inputs', address, note, 'note')
    put('Tax_Tables', 'A2', tax_note, 'report_caption')
    put('Tax_Tables', 'J1', 'Find a rate or limit', 'report_section')
    for address, (label, _) in TAX_LINKS.items():
        put('Tax_Tables', address, label, 'report_link')
    for row, heading in {
        4: 'Federal income tax · Joint · 2026',
        15: 'Federal long-term gains and qualified dividends · Joint · 2026',
        22: 'Federal deductions · Joint · 2026',
        28: 'California income tax · Joint · 2025',
        41: 'California deductions, credits and additional taxes',
        49: 'Federal payroll taxes · 2026',
        141: 'Single-filer tax tables',
    }.items():
        put('Tax_Tables', f'A{row}', heading, 'detail_band')
    import decision_layout
    decision_layout.configure(put)
    if with_state_catalog and not with_oregon_preview:
        # The plain engine's Tax_Tables hold every state's rules, so the caption names no state.
        put('Tax_Tables', 'A2', state_tax_table.CAPTION, 'report_caption')
