"""Author the scoped Oregon Marketplace and IRA quote for one supplied payout."""

from types import ModuleType

from oregon_candidate_worksheet import candidate_formulas
from oregon_dated_settlement import Year
from oregon_ira_credit_worksheet import amount_formula
from published_tax import FEDERAL, SCALARS
from risk_engine.oregon_marketplace import _PUBLISHED_BANDS, _PUBLISHED_GUIDELINE


SHEET = 'Oregon Credit Quote'
SCHEMA = 'oregon-combined-credit-quote-v1'
SCALE = 10_000
MAX_AMOUNT = 10_000_000
INPUTS = {
    'B15': ('Tax year', 'Choose 2027 or projected 2028.'),
    'B16': ('Filing', 'Enter Single or Joint.'),
    'B17': ('Prior-year inflation (basis points)', 'Enter 0 for 2027. For 2028 enter 250 for 2.50%, for example.'),
    'B18': ('Primary December 31 age', 'Enter the age in the selected tax year.'),
    'B19': ('Spouse December 31 age', 'Enter the age for Joint. Leave blank for Single.'),
    'B20': ('IRA owner', 'Enter 1 for primary or 2 for spouse.'),
    'B21': ('Confirm tax facts', 'Enter 1 for full-year Oregon, standard deductions, and a fully taxable qualifying IRA.'),
    'B22': ('Taxable nonpension income', 'Use ordinary unadjusted income only. Enter 0 if absent.'),
    'B23': ('Taxable IRA withdrawal', 'Enter the proposed distribution from the selected owner’s IRA.'),
    'B26': ('Primary eligible all year', 'Enter 1 for confirmed eligibility or 0 for no coverage.'),
    'B27': ('Spouse eligible all year', 'Enter 1 or 0 for Joint. Leave blank for Single.'),
    'B28': ('Actual eligible premiums', 'Enter the annual amount paid for the covered adults.'),
    'B29': ('Eligible benchmark premiums', 'Use the annual benchmark for the same covered adults.'),
    'B30': ('Confirm coverage facts', 'Enter 1 after checking public coverage, Medicare and employer plans.'),
}

# Ordinary marginal rate increments, IRS Rev. Proc. 2026-35 Table 1 and Table 3.
_FEDERAL_SLOPES = ('0.10', '0.02', '0.10', '0.02', '0.08', '0.03', '0.02')
_AMT_LOWER, _AMT_UPPER, _AMT_PHASEOUT = '0.26', '0.28', '0.5'


def _literal(address: str, *, linked: bool = False) -> str:
    """Require a numeric literal or a declared prior-year formula."""
    formula = f'_xlfn.ISFORMULA({address})'
    return f'ISNUMBER({address}),{formula if linked else f"NOT({formula})"}'


def _whole(address: str, lower: int, upper: int, *, linked: bool = False) -> str:
    """Bound an integer input before using it in an exact expression."""
    return f'AND({_literal(address, linked=linked)},{address}>={lower},{address}<={upper},{address}=INT({address}))'


def _money(address: str, positive: bool = False, *, linked: bool = False) -> str:
    """Refuse extra precision before mapping a decimal dollar amount to exact units."""
    threshold = '>' if positive else '>='
    return (f'AND({_literal(address, linked=linked)},{address}{threshold}0,{address}<={MAX_AMOUNT},'
            f'GESTEP({address},ROUND({address},4)),GESTEP(ROUND({address},4),{address}))')


def _status(joint: str, schedule_verified: str, *, funding: bool = False,
            fixed_year: int | None = None, carried_household: bool = False) -> str:
    """Explain the first missing fact and withhold the entire candidate when invalid."""
    money = (_money('B22') if funding else
             f'AND({_money("B22")},{_money("B23")},{_income_units()}<={MAX_AMOUNT*SCALE})')
    filing_check = '_xlfn.ISFORMULA(B16)' if carried_household else 'NOT(_xlfn.ISFORMULA(B16))'
    single_spouse = 'EXACT(B19,"")' if carried_household else 'ISBLANK(B19)'
    primary = _whole('B18', 18, 120, linked=carried_household)
    spouse = _whole('B19', 18, 120, linked=carried_household)
    owner = _whole('B20', 1, 2, linked=carried_household)
    checks = (
        (f'AND({_whole("B15", fixed_year or 2027, fixed_year or 2028)},EXACT(B3,"{SCHEMA}"),NOT(_xlfn.ISFORMULA(B3)))',
         f'Use the {fixed_year} calendar' if fixed_year else 'Choose 2027 or projected 2028'),
        (f'AND({filing_check},OR({joint},EXACT(B16,"Single")))', 'Enter Single or Joint'),
        (f'AND({_whole("B17", 0, 10_000)},OR(B15=2028,B17=0))', 'Enter prior-year inflation in whole basis points'),
        (f'AND({primary},IF({joint},{spouse},{single_spouse}))', 'Enter year-end ages for each adult'),
        (f'AND({owner},OR({joint},B20=1),{_whole("B21", 1, 1)})',
         'Confirm the IRA owner and tax facts'),
        (money, 'Enter income and withdrawal to four decimal places'),
        (f'AND({_whole("B26", 0, 1)},IF({joint},{_whole("B27", 0, 1)},ISBLANK(B27)))',
         'Confirm Marketplace coverage for each adult'),
        (f'AND({_whole("B30", 1, 1)},OR(B26=1,B27=1),OR(B26=0,B18<65),OR(B27<>1,B19<65))',
         'Check full-year coverage and covered adults’ ages'),
        (f'AND({_money("B28", True)},{_money("B29", True)})', 'Enter positive premiums to four decimal places'),
        (schedule_verified, 'Restore the dated Oregon income schedule'),
    )
    result = '"OK"'
    for condition, message in reversed(checks):
        result = f'IF({condition},{result},"{message}")'
    return f'=IFERROR({result},"Check the tax and coverage facts")'


def aca_credit_formula(magi_units: str, fpl_units: str, actual: str, benchmark: str) -> str:
    """Price ACA using integer cutoffs and unrounded contribution amounts.

    The caller supplies MAGI and guideline in ten-thousandths of a dollar.
    Multiplying the income by 100 keeps all band tests in exact integers.
    At the supported $10 million maximum those products remain below 2^53.
    """
    ratio = f'({magi_units}/{fpl_units})'
    rate = str(_PUBLISHED_BANDS[-1][3])
    for start, end, low, high in reversed(_PUBLISHED_BANDS[:-1]):
        band = str(low) if low == high else f'{low}+({ratio}-{start})*({high}-{low})/({end}-{start})'
        boundary = round(end*100)
        rate = f'IF(GESTEP(100*{magi_units},{boundary}*{fpl_units}),{rate},{band})'
    eligible = f'AND(GESTEP({magi_units},{fpl_units}),GESTEP(4*{fpl_units},{magi_units}))'
    return f'IF({eligible},MIN({actual},MAX(0,{benchmark}-{magi_units}/{SCALE}*({rate}))),0)'


def _regular_tax(taxable: str, index: str, filing_rows: int) -> str:
    """Apply the published ordinary marginal increments at forecast thresholds."""
    return '+'.join(f'{slope}*MAX(0,{taxable}-{floor}*{index})'
                    for floor, slope in zip(FEDERAL[filing_rows], _FEDERAL_SLOPES, strict=True))


def _income_units() -> str:
    """Convert both literal dollar amounts before adding them or checking their sum."""
    return f'ROUND(B22*{SCALE},0)+ROUND(B23*{SCALE},0)'


def dated_formula(years: dict[int, Year], key: str) -> str:
    """Resolve a policy figure from the two reviewed annual schedules."""
    return f'IF(B15=2027,{years[2027].schedule(key)},{years[2028].schedule(key)})'


def formulas(years: dict[int, Year]) -> dict[int, tuple[str, str]]:
    """Return the common quote formulas in their original B-column coordinates."""
    joint = 'EXACT(B16,"Joint")'
    filing = f'IF({joint},"MFJ","Single")'
    fields = {
        'federal_agi': 'B6', 'federal_income_tax': 'B10', 'filing': filing,
        'primary_age': 'B18', 'spouse_age': 'B19', 'primary_blind': 'FALSE()', 'spouse_blind': 'FALSE()',
        'oregon_agi': 'B6', 'allowable_aca': 'B7', 'standard_deduction': 'B44', 'eligible_federal_tax': 'B43',
        'federal_subtraction': 'B42', 'taxable_income': 'B45', 'gross_oregon_tax': 'B46', 'exemption_credit': 'B47',
    }
    state = candidate_formulas(lambda key: fields.get(key, '0'), validate=False,
                               schedule_ref=lambda key: dated_formula(years, key))
    seniors = f'(--(B18>=65)+IF({joint},--(B19>=65),0))'
    standard = f'IF({joint},{SCALARS[231][1]}+{seniors}*{SCALARS[233][1]},{SCALARS[232][1]}+{seniors}*{SCALARS[234][1]})*B36'
    exemption = f'IF({joint},{SCALARS[235][1]},{SCALARS[236][1]})*B36'
    phaseout = f'IF({joint},{SCALARS[237][1]},{SCALARS[238][1]})*B36'
    amt_step = f'{SCALARS[239][1]}*B36'
    return {
        6: ('Marketplace and Oregon income', f'B34/{SCALE}'),
        7: ('Federal Marketplace premium credit', aca_credit_formula('B34', 'B35', 'B28', 'B29')),
        8: ('Oregon retirement-income credit', amount_formula(filing, 'IF(B20=1,B18,B19)', 'B23', 'B6', 'B48', 'TRUE()')),
        9: ('Oregon income tax', 'MAX(0,B48-B8)'),
        10: ('Federal income tax before Marketplace credit', 'MAX(B40,B41)'),
        11: ('Combined income tax before Marketplace credit', 'B9+B10'),
        34: ('Income in exact $0.0001 units', _income_units()),
        35: ('Poverty guideline in exact $0.0001 units',
             f'IF({joint},{_PUBLISHED_GUIDELINE["MFJ"]},{_PUBLISHED_GUIDELINE["Single"]})*({SCALE}+B17)'),
        36: ('Federal forecast factor', f'({SCALE}+B17)/{SCALE}'),
        37: ('Federal standard deduction', standard),
        38: ('Federal regular taxable income', 'MAX(0,B6-B37)'),
        39: ('Federal alternative minimum taxable income', f'MAX(0,B6-MAX(0,{exemption}-{_AMT_PHASEOUT}*MAX(0,B6-{phaseout})))'),
        40: ('Federal regular income tax', f'IF({joint},{_regular_tax("B38", "B36", 6)},{_regular_tax("B38", "B36", 144)})'),
        41: ('Federal tentative minimum tax', f'{_AMT_LOWER}*MIN(B39,{amt_step})+{_AMT_UPPER}*MAX(0,B39-{amt_step})'),
        42: ('Oregon federal tax subtraction', state['federal_subtraction']),
        43: ('Federal tax eligible for subtraction', state['eligible_federal_tax']),
        44: ('Oregon standard deduction', state['standard_deduction']),
        45: ('Oregon taxable income', state['taxable_income']),
        46: ('Oregon gross income tax', state['gross_oregon_tax']),
        47: ('Oregon exemption credit', state['exemption_credit']),
        48: ('Oregon income tax before retirement credit', state['oregon_tax']),
        49: ('Oregon income schedule', dated_formula(years, 'B2')),
    }


def configure(model: ModuleType, years: dict[int, Year], *, funding_sheet: str | None = None,
              sheet: str = SHEET, fixed_year: int | None = None, prior_quote: str | None = None) -> None:
    """Write the fixed-draw quote or expose the search's selected quote."""
    if prior_quote and not funding_sheet:
        raise ValueError('An Oregon quote carried from the prior year requires a funding sheet.')
    for year in (2027, 2028):
        if years[year].year != year:
            raise ValueError('The Oregon credit quote requires both exact annual schedules.')
    model.MODULES.append(sheet)

    def put(address: str, value: str | int, style: str = 'report_caption') -> None:
        """Keep each quote field on the dedicated worksheet."""
        model.put(sheet, address, value, style)

    def verified(year: int) -> str:
        """Require the verified policy calculation rather than a typed success flag."""
        status = years[year].schedule('verified')
        return f'AND(_xlfn.ISFORMULA({status}),{status})'

    put('A1', 'Oregon credits on a proposed withdrawal', 'report_title')
    put('A2', 'Enter a fictional annual case to estimate credits and tax on the proposed IRA withdrawal.')
    put('B3', SCHEMA, 'note')
    put('A4', 'Candidate result', 'detail_band')
    put('A5', 'Readiness', 'label')
    joint = 'EXACT(B16,"Joint")'
    put('B5', _status(joint, f'IF(B15=2027,{verified(2027)},{verified(2028)})', funding=bool(funding_sheet),
                      fixed_year=fixed_year, carried_household=bool(prior_quote)))
    for row, name in ((14, 'Household and withdrawal'), (25, 'Marketplace coverage'), (32, 'Calculation details')):
        put(f'A{row}', name, 'detail_band')
    for address, (label, hint) in INPUTS.items():
        row = address[1:]
        put(f'A{row}', label, 'label')
        put(address, '', 'quote_amount_input' if row in ('22', '23', '28', '29') else 'input')
        put(f'C{row}', hint)
    if fixed_year is not None:
        put('B15', fixed_year, 'whole')
        put('C15', f'This tab uses the {fixed_year} calendar.')
    if prior_quote:
        preceding = f"'{prior_quote}'!"
        for row, expression in (
            (16, f'{preceding}B16'), (18, f'{preceding}B18+1'),
            (19, f'IF(EXACT(B16,"Joint"),{preceding}B19+1,"")'), (20, f'{preceding}B20'),
        ):
            put(f'B{row}', f'=IF(EXACT({preceding}B5,"OK"),{expression},"")', 'whole' if row != 16 else 'label')
            put(f'C{row}', 'Confirmed by the 2027 household facts.')
    guard = 'B5="OK"'
    if funding_sheet:
        put('A23', 'Selected IRA withdrawal', 'label')
        put('B23', f'=IF(ISNUMBER(\'{funding_sheet}\'!B8),\'{funding_sheet}\'!B8,"")', 'quote_amount')
        put('C23', f'The selected IRA draw comes from {funding_sheet}.')
        guard = f'AND({guard},ISNUMBER(B23))'
    for row, (label, expression) in formulas(years).items():
        style = 'whole' if row in (34, 35) else 'report_caption' if row == 49 else 'cents'
        if row == 34 and prior_quote:
            expression = f"'{funding_sheet}'!E8"
            label, style = 'Income scaled by 10,000', 'settlement_amount'
        put(f'A{row}', label, 'label')
        put(f'B{row}', f'=IF({guard},{expression},"")', style)
    model.put('Inputs', 'B147', '=IF(EXACT(B136,"OR"),"Use Oregon Credit Quote for a proposed withdrawal","")', 'note')
    model.put('Inputs', 'D136', 'OR')
    model.put('Risk_Data', 'Z2', SCHEMA, 'note')
    model.put('README', 'B15', 'Open Oregon Credit Quote to price a proposed withdrawal with both credits.', 'report_caption')
