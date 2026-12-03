"""Settle one Oregon year from its certified combined-credit withdrawal."""

from fractions import Fraction
from types import ModuleType

from openpyxl.utils.cell import coordinate_from_string

from oregon_combined_credit_quote import SHEET as QUOTE
from oregon_combined_credit_search import EPSILON, EXACT_CARRY_UNITS, SCALE, SHEET as SEARCH
from published_tax import SCALARS
from risk_engine.oregon_tax import OregonIncomeBasis, _INCOME_SCHEDULES, _income_chart


SHEET = 'Oregon Annual Settlement'
SCHEMA = 'oregon-combined-credit-settlement-v1'


def _exempt_first_bracket(joint: bool) -> int:
    """Return the 2027 taxable ceiling where the exemption proves zero state tax."""
    basis = OregonIncomeBasis.LEGISLATIVE_REVENUE_2026
    upper, base, lower, rate = _income_chart(joint, basis)[0]
    exemption = _INCOME_SCHEDULES[basis].exemption_credit * (2 if joint else 1)
    maximum_tax = base + (upper - lower) * Fraction(str(rate))
    return int(upper) if max(base, maximum_tax) <= exemption else 0


def configure(model: ModuleType, *, sheet: str = SHEET, search_sheet: str = SEARCH, quote_sheet: str = QUOTE,
              schema: str = SCHEMA, fixed_year: int | None = None, schema_cell: str = 'Z2') -> None:
    """Publish tax-first expenses and the next calendar's at-cost carrying balances.

    Ledgers in one workbook layout share its Risk_Data!Z2 schema. Independently
    versioned ledgers must each specify a dedicated Risk_Data cell.
    """
    schema_column, schema_row = coordinate_from_string(schema_cell.upper())
    schema_address = f'{schema_column}{schema_row}'
    schema_ref = f'Risk_Data!${schema_column}${schema_row}'
    model.MODULES.append(sheet)
    search = f"'{search_sheet}'!"
    quote = f"'{quote_sheet}'!"
    ready = f'OR(EXACT({search}B5,"Funded"),EXACT({search}B5,"Unfunded"))'

    def put(address: str, value: str, style: str = 'report_caption') -> None:
        """Write one settlement figure or label to its owned worksheet."""
        model.put(sheet, address, value, style)

    put('A1', 'Oregon annual settlement', 'report_title')
    put('A2', 'Enter the household and cash facts on Oregon Credit Quote and Oregon Funding Search.')
    put('A3', 'Open funding inputs', 'report_link')
    put('C3', 'Open household inputs', 'report_link')
    put('A4', 'Result and tax basis', 'detail_band')
    put('A5', 'Readiness', 'label')
    reconciled = (f'AND(EXACT({schema_ref},"{schema}"),NOT(_xlfn.ISFORMULA({schema_ref})),'
                  f'EXACT({quote}B5,"OK"),ISNUMBER({quote}B11),'
                  f'E12>=0,E17>=0,E19>=0,E21>=0,E22>=0,E23>=0,E24>=0,E31>=0,E32=E31,E35>=0,'
                  f'ABS(E24-E25-{search}B9)<{EPSILON})')
    put('B5', f'=IFERROR(IF({ready},IF({reconciled},{search}B5,"Check the settlement reconciliation"),'
              f'{search}B5),"Check the settlement reconciliation")')
    put('A11', 'Cash and expenses', 'detail_band')
    put('A27', 'Carry to the next opening year', 'detail_band')
    rows = {
        6: ('Cash year', f'{quote}B15'),
        7: ('Federal income schedule', 'IF(E6=2027,"Published 2027 federal schedule","2028 forecast from published 2027 federal schedule")'),
        8: ('Marketplace credit schedule', 'IF(E6=2027,"2027 coverage with published rates and the 2026 HHS guideline",'
            '"2028 forecast with prior-year inflation and 2027 contribution rates")'),
        9: ('Oregon income schedule', 'IF(E6=2027,"2027 nominal estimate using the 2026 Legislative Revenue Office basis",'
            '"2028 CPI-U forecast (330 assumed) with unchanged Oregon rates")'),
        12: ('Cash available', f'{search}B14+{search}B7+{search}B8+E13'),
        13: ('Marketplace credit received as cash', f'{quote}B7'),
        14: ('Oregon retirement credit applied to tax', f'{quote}B8'),
        15: ('Current federal and Oregon income tax', f'{quote}B11'),
        16: ('Opening unpaid tax', f'{search}B16'),
        17: ('Tax paid', 'MIN(E12,E15+E16)'),
        18: ('Opening unpaid expenses', f'{search}B20'),
        19: ('Prior expenses paid', 'MIN(E18,E12-E17)'),
        20: ('Current expenses due', f'{search}B15'),
        21: ('Current expenses paid', 'MIN(E20,MAX(0,E12-E17-E19))'),
        22: ('Closing unpaid tax', 'MAX(0,E15+E16-E17)'),
        23: ('Closing unpaid expenses', 'MAX(0,E18-E19)+MAX(0,E20-E21)'),
        24: ('Residual cash deposited into brokerage', 'MAX(0,E12-E17-E19-E21)'),
        25: ('Total unpaid tax and expenses', 'E22+E23'),
        28: ('Next opening year', 'E6+1'),
        29: ('Opening brokerage basis', f'{search}B17'),
        30: ('Brokerage basis used', f'{search}B7'),
        31: ('Closing brokerage balance', f'(ROUND({search}B17*{SCALE},0)-ROUND({search}B7*{SCALE},0))/{SCALE}+E24'),
        32: ('Closing brokerage tax basis', f'(ROUND(E29*{SCALE},0)-ROUND(E30*{SCALE},0))/{SCALE}+E24'),
        33: ('Full opening IRA balance', f'{search}B21'),
        34: ('IRA withdrawal', f'{search}B8'),
        35: ('Closing full IRA balance', f'(ROUND(E33*{SCALE},0)-ROUND(E34*{SCALE},0))/{SCALE}'),
    }
    if fixed_year == 2028:
        # The 2027 closing basis and liabilities already contain the precise
        # computed settlement. Do not quantize any of those amounts on reuse.
        rows[31] = (rows[31][0], f'MAX(0,{search}B17-{search}B7)+E24')
        rows[32] = (rows[32][0], 'MAX(0,E29-E30)+E24')
        rows[35] = (rows[35][0], 'MAX(0,E33-E34)')
    for row, (label, expression) in rows.items():
        put(f'A{row}', label, 'label')
        put(f'E{row}', f'=IF({ready},{expression},"")')
        style = 'whole' if row in (6, 28) else 'report_caption' if row in (7, 8, 9) else 'settlement_amount'
        put(f'B{row}', f'=IF(OR(B5="Funded",B5="Unfunded"),E{row},"")', style)
    if fixed_year == 2027:
        # In this restricted region the poverty line proves zero Marketplace
        # credit, and the deductions, Oregon exemption and AMT bound prove zero
        # tax. A positive settlement pays all obligations. The brokerage draw
        # cancels against the deposit, leaving only exact four-decimal amounts.
        magi = f'{quote}B34'
        joint = f'EXACT({quote}B16,"Joint")'
        amt = f'IF({joint},{SCALARS[235][1]},{SCALARS[236][1]})'
        exempt = f'IF({joint},{_exempt_first_bracket(True)},{_exempt_first_bracket(False)})'
        units = {row: f'ROUND({search}B{row}*{SCALE},0)' for row in (8, 14, 15, 16, 17, 20)}
        closing = f'{units[17]}+{units[14]}+{units[8]}-{units[16]}-{units[20]}-{units[15]}'
        proved = (f'AND(B24>0,B22=0,B23=0,{magi}<{quote}B35,'
                  f'{magi}<=MIN({quote}B37,{quote}B44+{exempt},{amt})*{SCALE},'
                  f'ABS(({closing})/{SCALE}-B32)<{EPSILON})')
        put(EXACT_CARRY_UNITS, f'=IF(B5="Funded",IF({proved},{closing},""),"")', 'whole')
    carry_note = ('The 2028 opening amounts link directly to these closing amounts.' if fixed_year == 2027 else
                  'These figures are the closing balances of the two-year estimate.' if fixed_year == 2028 else
                  'Use these closing values as the next year’s opening facts when they fit that year’s input precision.')
    put('A37', carry_note)
    model.put('Risk_Data', schema_address, schema, 'note')
    model.put('README', 'B15', 'Open Oregon Annual Settlement for the tax, expenses and closing balances.', 'report_caption')
