"""Author the guarded, macro-free Kansas annual settlement preview."""

from collections.abc import Callable
from dataclasses import replace
from types import ModuleType
from typing import Literal

import funding_search
import input_order
import investment_results
import kansas_dated_savings_workbook
import kansas_market_receipt
import oregon_state_details
import state_catalog
import tax_policy
from example_inputs import BASE_SCENARIO
from input_record import SECOND_ROW
from state_policy import (
    KANSAS_BROKERAGE_FACTS_ROW, KANSAS_CANDIDATE_POLICY, KANSAS_DATED_PREVIEW_SCHEMA, KANSAS_HORIZON_PREVIEW_SCHEMA,
    KANSAS_INVESTED_SOCIAL_SECURITY_PREVIEW_SCHEMA,
    KANSAS_PLANNING_POLICY, KANSAS_POSITIVE_BROKERAGE_PREVIEW_SCHEMA,
    KANSAS_PREVIEW_INPUT_ROWS, KANSAS_PREVIEW_SCHEMA, KANSAS_RECEIPT_PREVIEW_SCHEMA, KANSAS_STRESS_PREVIEW_SCHEMA,
    KANSAS_SIGNED_BROKERAGE_PREVIEW_SCHEMA, KANSAS_TRIAL_PREVIEW_SCHEMA, KANSAS_VARIABLE_CPI_PREVIEW_SCHEMA,
    WORKBOOK_JURISDICTION_LABEL, WORKBOOK_JURISDICTION_ROW,
    WORKBOOK_STATE_POLICY_SCHEMA_CELL, WORKBOOK_STATE_POLICY_SELECTOR_FORMULA,
)

RESIDENCE, EXEMPT_RETIREMENT = KANSAS_PREVIEW_INPUT_ROWS
VERSION = 'B275'
UNAVAILABLE = 'Market risk and trials are unavailable in the Kansas annual preview.'
SAVED_UNAVAILABLE = 'Saved market results are unavailable in the Kansas trial preview.'
STATE = f'Inputs!$B${WORKBOOK_JURISDICTION_ROW}'
BASIS = 'Inputs!$B$51=Inputs!$B$25'
PLANNING_YEARS = {6: 2027, 7: 2028}
FIRST_CASH_ROW = 6
MAX_AGE = kansas_market_receipt.MAX_AGE
TRIAL_BASIS_COLUMNS = {'CI': 'CL', 'CJ': 'CM'}
Brokerage = Literal['positive', 'signed']


def facts(rows: tuple[int, int] = KANSAS_PREVIEW_INPUT_ROWS) -> tax_policy.KansasWorksheetInputs:
    """Supply explicit classifications to the shared Kansas candidate expression."""
    residence, exempt = rows
    return tax_policy.KansasWorksheetInputs(
        jurisdiction=STATE, policy_version='Tax_Tables!$B$275',
        full_year_residence=f'EXACT(Inputs!$B${residence},"Yes")',
        standard_deduction='TRUE()', matching_capital_basis=BASIS,
        supported_items='EXACT(Inputs!$B$129,"OK")', exempt_retirement=f'Inputs!$B${exempt}',
        us_obligation_interest='0', non_kansas_municipal_interest='0', kpers_contributions='0',
    )


def _nonnegative_gain(market: str, basis: str) -> str:
    """Require numeric nonnegative values and an opening account without an embedded loss."""
    return f'IF(COUNT({market},{basis})=2,AND(MIN({market},{basis})>=0,GESTEP({market},{basis})=1),FALSE())'


def _signed_basis(market: str, basis: str) -> str:
    """Keep adjusted basis through a decline and require zero basis after full sale."""
    return f'AND(COUNT({market},{basis})=2,MIN({market},{basis})>=0,OR({market}>0,{basis}=0))'


def planning_facts(*, annual_end: int | None = None, with_market_receipt: bool = False,
                   native: bool = False, brokerage: Brokerage | None = None,
                   rows: tuple[int, int] = KANSAS_PREVIEW_INPUT_ROWS,
                   invested: bool = False, trial: bool = False) -> dict[int, tax_policy.KansasWorksheetInputs]:
    """Bind the exemption to the same year and income window as the taxable pension."""
    base = facts(rows)
    basis_check = _signed_basis if brokerage == 'signed' else _nonnegative_gain
    dates = ({row: 2027 + row - FIRST_CASH_ROW for row in range(FIRST_CASH_ROW, annual_end + 1)}
             if annual_end is not None else PLANNING_YEARS)
    # Projection row 4 contains labels. Row 5 loads the opening balance and basis.
    planned = {
        row: replace(base, planning_year=year, with_state_columns=annual_end is not None,
                     policy_ref=kansas_market_receipt.policy_ref if with_market_receipt else None,
                     clear_dormant_check=native,
                     matching_capital_basis=(
                         basis_check(f'Projection!$BC${row-1}', f'Projection!$BD${row-1}')
                         if brokerage is not None else base.matching_capital_basis),
                     supported_items=(
                         f'AND({base.supported_items},ISNUMBER(Projection!$AT${row-1}))'
                         if brokerage is not None and row > FIRST_CASH_ROW else base.supported_items),
                     exempt_retirement=f'IF(AND(Projection!$C${row}>=Inputs!$B$87,'
                     f'Projection!$C${row}<=Inputs!$B$88),{base.exempt_retirement}*Projection!$G${row},0)')
        for row, year in dates.items()
    }
    if invested:
        if rows != state_catalog.KANSAS_CANONICAL_ROWS or annual_end is None or native:
            raise ValueError('Use the shared annual Kansas forecast for signed brokerage.')
        carry_column = funding_search.detail_column(funding_search.columns(tax_policy)['ClosingFedLoss'])
        for row, facts_for_year in planned.items():
            prior = row - 1
            loss = f'Projection!$BW${prior}'
            source = ('Inputs!$B$127' if row == FIRST_CASH_ROW
                      else f'Funding_Calc!${carry_column}${1 + (row - FIRST_CASH_ROW) * funding_search.ROWS}')
            settled = '' if row == FIRST_CASH_ROW else f',ISNUMBER(Projection!$AT${prior})'
            planned[row] = replace(
                facts_for_year, matching_capital_basis=_signed_basis(f'Projection!$BC${prior}', f'Projection!$BD${prior}'),
                supported_items=(f'AND({facts_for_year.supported_items},COUNT({loss},{source})=2,'
                                 f'{loss}={source}{settled},{basis_handoff(prior, trial=trial)})'),
            )
    return planned


def basis_handoff(prior: int, *, trial: bool = False) -> str:
    """Reconcile the next opening to the actual selected prior-year sale and cash."""
    def previous(column: str) -> str:
        """Read one amount from the already settled projection row."""
        return f'Projection!${column}${prior}'

    balance, basis = previous('BC'), previous('BD')
    if prior == FIRST_CASH_ROW - 1:
        return f'AND({balance}=Inputs!$B$25,{basis}=Inputs!$B$51)'
    opened_value, opened_basis = (f'Projection!${column}${prior-1}' for column in ('BC', 'BD'))
    sell, deposit, released, reinvested = map(previous, ('V', 'BB', 'CE', 'CF'))
    working, retired = (investment_results.reference(row) for row in (17, 18))
    net = f'IF({previous("E")}="Working",{working},{retired})'
    if trial:
        net = f'Market_Paths!$AA${prior+1}'
    remain = f'MAX(0,{opened_value}-{sell})'
    close_balance = f'MAX(0,{opened_value}-{sell}+{deposit})*(1+{net})'
    release = f'IF({sell}>={opened_value},{opened_basis},MIN({opened_basis},{sell}*({opened_basis}/{opened_value})))'
    cash_yield = f'IF({opened_value}>0,({previous("AF")}+{previous("AC")})*({remain}/{opened_value}),0)'
    added = f'IF({balance}>0,{deposit}+{cash_yield},0)'
    close_basis = f'IF({balance}>0,MAX(0,{opened_basis}-{released})+{reinvested},0)'
    pairs = ((balance, close_balance), (released, release), (reinvested, added), (basis, close_basis))
    return ('AND(' + ','.join(f'AND(ISNUMBER({value}),ABS({value}-({expected}))'
                             f'<=0.000000000001*MAX(1,{value},{expected}))' for value, expected in pairs) + ')')


def _invested_checks() -> tuple[tuple[str, str], ...]:
    """Validate the selected physical classification and supportable investment and claim facts."""
    basis = state_catalog.KANSAS_BASIS_ROW
    benefit, claim, carry = (f'INDEX(D{row}:F{row},1,B4)' for row in (44, 45, 127))
    literal_benefit, literal_claim, literal_carry = (
        'NOT(CHOOSE(B4,' + ','.join(f'_xlfn.ISFORMULA({col}{row})' for col in 'DEF') + '))'
        for row in (44, 45, 127)
    )
    def phase(rows: tuple[int, int, int]) -> str:
        """Require valid net return and nonnegative yields in an active investment phase."""
        net, dividends, interest = (investment_results.reference(row) for row in rows)
        return f'AND(COUNT({net},{dividends},{interest})=3,MIN({dividends},{interest})>=0,GESTEP(-1,{net})=0)'

    benefit_scope = (f'AND(COUNT({benefit})=1,B44>=0,{literal_benefit},'
                     f'IF(B44=0,TRUE(),AND(COUNT({claim})=1,{literal_claim},B45=INT(B45),'
                     'B45>=62,B45<=70,B45>MAX(B8,B10),OR(EXACT(B137,"Single"),B9+B45-B8>=62))))')
    limit = tax_policy.LOSS_LIMIT
    wage_input = 'INDEX(D13:F13,1,B4)'
    wage_formulas = ','.join(f'_xlfn.ISFORMULA({column}13)' for column in 'DEF')
    wage_scope = (f'IF(B8+1>=B10,TRUE(),AND(ISNUMBER({wage_input}),NOT(CHOOSE(B4,{wage_formulas})),'
                  f'ISNUMBER(B13),B13={wage_input},B13>=-1))')
    return (
        (wage_scope, 'Enter annual wage growth as a number of at least -100%'),
        (f'AND(EXACT(B{basis},"Yes"),{_shared_literal(basis)})', 'Confirm the Kansas brokerage tax facts on State Details'),
        (_signed_basis('B25', 'B51'), 'Enter a positive brokerage balance when adjusted basis remains'),
        (f'AND(OR(B8+1>=B10,{phase((17, 63, 65))}),OR(B53<B10,{phase((18, 64, 66))}))',
         'Use nonnegative yields and a net brokerage return above -100%'),
        (f'AND(COUNT({carry})=1,{literal_carry},B127>=0,ISNUMBER({limit}),'
         f'NOT(_xlfn.ISFORMULA({limit})),{limit}=3000)', 'Verify the federal loss carry and published deduction limit'),
        (benefit_scope, 'Enter annual retirement benefits starting after retirement at age 62 to 70'),
    )


def _brokerage_ok(end_age: str, *, prefix: str = '') -> str:
    """Require a cost-matched cash sleeve for every active employment phase."""
    working, retirement = (','.join(f'{investment_results.reference(row)}=0' for row in rows)
                           for rows in ((17, 63, 65), (18, 64, 66)))
    return (f'AND({prefix}B25={prefix}B51,OR({prefix}B8+1>={prefix}B10,AND({working})),'
            f'OR({end_age}<{prefix}B10,AND({retirement})))')


def horizon_age_check(end_age: str) -> str:
    """Require a cash year, no survivor transition and both filers within the stress scope."""
    return (f'AND({end_age}>Inputs!B8,{end_age}<={MAX_AGE},OR(Inputs!B137="Single",'
            f'AND(Inputs!B54>={end_age},Inputs!B9+{end_age}-Inputs!B8<={MAX_AGE})))')


def _social_security_scope() -> str:
    """Accept a literal annual retirement benefit with an eligible delayed claim."""
    benefit, claim = (f'INDEX(D{row}:F{row},1,B4)' for row in (44, 45))
    benefit_formulas, claim_formulas = (
        ','.join(f'_xlfn.ISFORMULA({column}{row})' for column in 'DEF') for row in (44, 45)
    )
    return (f'AND(COUNT({benefit})=1,B44>=0,NOT(CHOOSE(B4,{benefit_formulas})),'
            f'IF(B44=0,TRUE(),AND(COUNT({claim})=1,NOT(CHOOSE(B4,{claim_formulas})),'
            'B45=INT(B45),B45>=62,B45<=70,B45>MAX(B8,B10),'
            'OR(EXACT(B137,"Single"),B9+B45-B8>=62))))')


def _brokerage_checks(brokerage: Brokerage) -> tuple[tuple[str, str], ...]:
    """Require the confirmed shared basis and validate every active return phase."""
    row = KANSAS_BROKERAGE_FACTS_ROW
    entered = ','.join(f'_xlfn.ISFORMULA({col}{row})' for col in 'DEF')

    def phase(rows: tuple[int, int, int]) -> str:
        """Limit the positive model to basis preservation and the signed model to priced holdings."""
        net, dividends, interest = (investment_results.reference(row) for row in rows)
        total = f'({dividends}+{interest})'
        in_range = (f'GESTEP(-1,{net})=0' if brokerage == 'signed'
                    else f'OR(AND({total}=0,{net}=0),GESTEP({total},{net})=0)')
        return (f'IF(COUNT({net},{dividends},{interest})=3,'
                f'AND(MIN({dividends},{interest})>=0,{in_range}),FALSE())')

    basis_check = ((_signed_basis('B25', 'B51'), 'Enter a positive brokerage balance when adjusted basis remains')
                   if brokerage == 'signed' else
                   (_nonnegative_gain('B25', 'B51'), 'Keep opening basis at or below the brokerage balance'))
    rate_message = ('Use nonnegative yields and a net brokerage return above -100%' if brokerage == 'signed'
                    else 'Use nonnegative yields and a net return above reinvested yield, or zero for all three')
    # B53 is the plan end age. Rows after that age are blank in the annual preview.
    return (
        (f'AND(EXACT(B{row},"Yes"),NOT(CHOOSE(B4,{entered})))', 'Confirm the brokerage tax facts'),
        basis_check,
        (f'AND(OR(B8+1>=B10,{phase((17, 63, 65))}),OR(B53<B10,{phase((18, 64, 66))}))', rate_message),
    )


def _signed_carry_checks() -> tuple[tuple[str, str], ...]:
    """Validate the declared federal carry and bind the deduction limit to its published amount."""
    formulas = ','.join(f'_xlfn.ISFORMULA({col}127)' for col in 'DEF')
    limit = tax_policy.LOSS_LIMIT
    return (
        ('B128=0', 'Use zero California capital loss for a Kansas plan'),
        (f'AND(COUNT(INDEX(D127:F127,1,B4))=1,B127>=0,NOT(CHOOSE(B4,{formulas})))',
         'Enter a confirmed opening long-term loss, or zero'),
        (f'AND(ISNUMBER({limit}),{limit}=3000,NOT(_xlfn.ISFORMULA({limit})))',
         'Restore the published $3,000 federal limit'),
    )


def _scope(prior: str, *, dated: bool = False, full_horizon: bool = False, social_security: bool = False,
           brokerage: Brokerage | None = None, shared: bool = False, invested: bool = False,
           dated_savings: bool = False) -> str:
    """Withhold the annual workbook row until its declared cash facts qualify."""
    residence, exempt = state_catalog.KANSAS_CANONICAL_ROWS if shared else KANSAS_PREVIEW_INPUT_ROWS
    selected = _shared_entry(exempt) if shared else f'INDEX(D{exempt}:F{exempt},1,B4)'
    active_year_income = 'IF(AND(B53>=B87,B53<=B88),B52,0)'
    state_formula = ','.join(f'_xlfn.ISFORMULA({col}{WORKBOOK_JURISDICTION_ROW})' for col in 'DEF')
    residence_formula = ','.join(f'_xlfn.ISFORMULA({col}{residence})' for col in 'DEF')
    exemption_formula = ','.join(f'_xlfn.ISFORMULA({col}{exempt})' for col in 'DEF')
    residence_literal = (_shared_literal(residence) if shared
                         else f'NOT(CHOOSE(B4,{residence_formula}))')
    exemption_literal = (_shared_literal(exempt) if shared
                         else f'NOT(CHOOSE(B4,{exemption_formula}))')
    version = f'Tax_Tables!$B${VERSION[1:]}'
    zero_rows = (13, 27, *range(31, 36), 44, 46, 47, 101, 116, 117, 127, 128)
    income_rule = 'Use ordinary wages or taxable retirement with no Social Security, ACA, account contributions or loss carry'
    if social_security:
        zero_rows = tuple(row for row in zero_rows if row != 44)
        income_rule = 'Use ordinary wages or retirement income without ACA, account contributions or loss carry'
    if brokerage == 'signed':
        zero_rows = tuple(row for row in zero_rows if row not in (127, 128))
        income_rule = ('Use wages, retirement income and eligible benefits without ACA or account contributions'
                       if social_security else
                       'Use ordinary wages or taxable retirement without Social Security, ACA or account contributions')
    if invested:
        zero_rows = tuple(row for row in zero_rows if row not in (13, 44, 127))
        income_rule = 'Use wages and eligible income without account contributions, detailed healthcare or ACA'
    savings_check = ()
    if dated_savings:
        if not (dated and shared and invested):
            raise ValueError('Use the shared dated Kansas forecast for workplace contributions.')
        zero_rows = tuple(row for row in zero_rows if row not in (32, 33))
        income_rule = 'Use ordinary wages and eligible benefits without other contributions or detailed healthcare'
        savings_check = ((f'IF(OR(B32<>0,B33<>0),{kansas_dated_savings_workbook.BASE_READY},TRUE())',
                          'Confirm the dated Kansas savings and covered wages on State Details'),)
    zero = ','.join(f'B{row}=0' for row in (zero_rows if dated else sorted((*zero_rows, 14))))
    policy = KANSAS_PLANNING_POLICY if dated else KANSAS_CANDIDATE_POLICY
    timing = ('AND(B130=2026,B53=B8+2,Tax_Tables!$B$219=1)' if dated else
              'AND(B130=2026,B53=B8+1,Tax_Tables!$B$219=1)')
    period = 'two cash years' if dated else 'one cash year'
    spouse_end = 'B9+2' if dated else 'B9+1'
    cash_brokerage = 'AND(B25=B51,OR(B25=0,IF(B53<B10,AND(B63=0,B65=0),AND(B64=0,B66=0))))'
    if dated:
        cash_brokerage = _brokerage_ok('B53')
        active_year_income = 'IF(AND(B53>=B87,B8+1<=B88),B52,0)'
    owner_ages = f'AND(B53<B67,B53<=71,OR(B137="Single",AND({spouse_end}<=71,{spouse_end}<B67,B54>=B53)),B68=0)'
    owner_rule = 'Kansas preview excludes required distributions, SEPP and survivor years'
    if full_horizon:
        timing = f'AND(B130=2026,B53>B8,B53<={MAX_AGE},Tax_Tables!$B$219=1)'
        period = f'cash years through age {MAX_AGE}'
        owner_ages = f'AND(OR(B137="Single",AND(B9+B53-B8<={MAX_AGE},B54>=B53)),B68=0)'
        owner_rule = f'Keep both ages within {MAX_AGE} and use a plan without SEPP or survivor years'
    checks = (
        (f'AND(EXACT(B136,"KS"),NOT(CHOOSE(B4,{state_formula})),'
         f'EXACT({version},"{policy.version}"),NOT(_xlfn.ISFORMULA({version})))',
         'Select KS and use the approved Kansas tax table'),
        (timing, f'Use opening year 2026 and {period}'),
        (f'AND(EXACT(B{residence},"Yes"),{residence_literal})',
         'Confirm full-year Kansas residence'),
        *((('OR(B137="Single",COUNT(INDEX(D9:F9,1,B4))=1)', 'Enter your spouse’s age for a Joint plan'),)
          if dated else ()),
        (owner_ages, owner_rule),
        (f'AND({zero})', income_rule),
        *savings_check,
        *(((_social_security_scope(), 'Enter annual retirement benefits starting after retirement at age 62 to 70'),)
          if social_security else ()),
        *(_invested_checks() if invested else _brokerage_checks(brokerage) if brokerage is not None
          else ((cash_brokerage, 'Use brokerage at cost basis with zero investment income'),)),
        *(_signed_carry_checks() if brokerage == 'signed' else ()),
        (f'AND(COUNT({selected})=1,{exemption_literal},B{exempt}>=0,'
         f'B{exempt}<={active_year_income},'
         'OR(B52=0,B86=1))',
         'Classify Kansas-exempt retirement within the taxable cash retirement income'),
    )
    for condition, message in reversed(checks):
        prior = f'IF({condition},{prior},"{message}")'
    return f'=IFERROR({prior},"Check Kansas tax inputs")'


def _shared_entry_row(canonical: int) -> int:
    if canonical == state_catalog.KANSAS_BASIS_ROW:
        return state_catalog.KANSAS_BASIS_ENTRY
    return state_catalog.KANSAS_ENTRY_ROWS[state_catalog.KANSAS_CANONICAL_ROWS.index(canonical)]


def _shared_entry(canonical: int) -> str:
    """Find the selected Kansas entry in the shared editor."""
    visible = _shared_entry_row(canonical)
    return f'INDEX({oregon_state_details.reference(f"D{visible}")}:$F${visible},1,$B$4)'


def shared_fact_relay(canonical: int) -> str:
    """Return the locked formula that relays the active Kansas user entry."""
    raw = _shared_entry(canonical)
    return f'=IF(ISBLANK({raw}),"",{raw})'


def _shared_literal(canonical: int) -> str:
    """Require a literal scenario entry and its matching protected relay."""
    row = _shared_entry_row(canonical)
    shared = oregon_state_details.reference
    checks = ','.join(f'_xlfn.ISFORMULA({shared(f"{column}{row}")})' for column in 'DEF')
    raw = _shared_entry(canonical)
    return (f'AND(NOT(CHOOSE(B4,{checks})),_xlfn.ISFORMULA(B{canonical}),NOT(ISBLANK({raw})),'
            f'B{canonical}={raw})')


def configure_shared(m: ModuleType, *, invested: bool = False, dated_savings: bool = False) -> None:
    """Add Kansas facts and an active-state gate without changing neighboring policies."""
    if dated_savings and not invested:
        raise ValueError('Dated Kansas savings require the confirmed shared Kansas facts.')
    put = m.put
    sheet = oregon_state_details.SHEET
    put(sheet, 'A1', 'State details', 'report_title')
    put(sheet, 'A2', 'Enter details for the state and scenario you chose on Plan Inputs.', 'report_body')
    put(sheet, 'D3', '=IF(EXACT(Inputs!B136,"KS"),Inputs!B129,IF(EXACT(Inputs!B136,"OR"),Inputs!B147,'
        '"Choose OR or KS on Plan Inputs to use these entries."))', 'report_caption')
    put(sheet, 'A16', 'Kansas full-year residents', 'detail_band')
    entries = (
        ('Full-year residence', 'Choose Yes if every filer lives in Kansas throughout the plan.', 'input'),
        ('Exempt retirement income', 'Enter the part of taxable cash retirement income that Kansas exempts.',
         'decimal_input'),
    )
    rows = state_catalog.KANSAS_CANONICAL_ROWS
    if invested:
        rows += (state_catalog.KANSAS_BASIS_ROW,)
        entries += (('Confirm brokerage tax facts',
                     'Confirm long-term gains and losses, taxable yields, and matching tax basis and loss history.', 'input'),)
    for canonical, (label, note, style) in zip(rows, entries, strict=True):
        visible = _shared_entry_row(canonical)
        put(sheet, f'C{visible}', label, 'label')
        for column in 'DEF':
            put(sheet, f'{column}{visible}', '', style)
        put(sheet, f'G{visible}', note, 'report_caption')
        put('Inputs', f'B{canonical}', shared_fact_relay(canonical), 'input_active')
    prior = m.cells['Inputs']['B129'][1:]
    if invested:
        status = state_catalog.KANSAS_INVESTED_SCOPE_CELL
        scope = input_order.entry_checks(_scope('"OK"', dated=True, full_horizon=True, shared=True, invested=True,
                                                dated_savings=dated_savings)[1:])
        put('Inputs', status, f'=IF(EXACT(B136,"KS"),{scope},"")', 'note')
        check = f'IF(AND(_xlfn.ISFORMULA({status}),ISTEXT({status})),{status},"Check Kansas annual inputs")'
        ready = f'IF(EXACT(B136,"KS"),EXACT({check},"OK"),TRUE())'
        put('Inputs', 'B129', f'=IF({ready},{prior},{check})', 'note')
    else:
        scope = _scope(prior, dated=True, full_horizon=True, shared=True)[1:]
        put('Inputs', 'B129', f'=IF(EXACT(B136,"KS"),{scope},{prior})', 'note')
    put('Tax_Tables', 'A275', 'Kansas state tax policy version', 'label')
    put('Tax_Tables', VERSION, KANSAS_PLANNING_POLICY.version, 'note')
    put('Tax_Tables', 'D275', KANSAS_PLANNING_POLICY.income_source, 'note')
    active = f'EXACT({STATE},"KS")'
    year = KANSAS_PLANNING_POLICY.published_income_year
    put('Projection', 'CI4', 'Kansas tax basis', 'header')
    put('Projection', 'CJ4', 'Kansas tax source year', 'header')
    for row in range(FIRST_CASH_ROW, m.END + 1):
        show = f'AND({active},ISNUMBER(AT{row}))'
        put('Projection', f'CI{row}', m.active(row, f'IF({show},IF(B{row}={year},"Published","Nominal forecast"),"")'),
            'note')
        put('Projection', f'CJ{row}', m.active(row, f'IF({show},{year},"")'), 'whole')


def bind_shared_cash_scope(m: ModuleType) -> None:
    """Keep unpriced Kansas tax out of the final household cash ledger."""
    active = f'EXACT({STATE},"KS")'
    for row in range(FIRST_CASH_ROW, m.END + 1):
        ready = f'IF({active},ISNUMBER(Projection!AT{row}),TRUE())'
        for column, withheld in (('M', '""'), ('N', '""'), ('AM', '"Review"')):
            address = f'{column}{row}'
            settled = m.cells['Cash_Flow'][address][1:]
            m.put('Cash_Flow', address, m.active(row, f'IF({ready},{settled},{withheld})'))


def guard_shared_trial(m: ModuleType) -> None:
    """Keep Kansas trial inspection off until the shared contract prices it."""
    prior = m.cells['Market_Paths']['AL4'][1:]
    m.put('Market_Paths', 'AL4',
          f'=IF(EXACT({STATE},"KS"),IF(Inputs!B129="OK","Inspect the Kansas base projection in this preview.",'
          f'Inputs!B129),{prior})', 'report_caption')


def _trial_scope(residence: int, exempt: int, exact_facts_message: str) -> tuple[tuple[str, str], ...]:
    """Screen the same classification, owner ages and brokerage for either editor."""
    end = '$F$3'
    return (
        (f'AND(EXACT(Trial_Inputs!$B$136,"KS"),EXACT(Trial_Inputs!$B${residence},"Yes"),'
         f'ISNUMBER(Trial_Inputs!$B${exempt}),'
         f'Trial_Inputs!$B${exempt}=Inputs!$B${exempt})',
         exact_facts_message),
        (horizon_age_check(end), 'Check ages and survivor settings for this Kansas trial'),
        (_brokerage_ok(end, prefix='Inputs!'), 'Use brokerage at cost basis with zero investment income'),
    )


def configure_shared_trial(m: ModuleType, inspection: str, standard_codes: str, *, variable_cpi: bool = False) -> None:
    """Admit only Kansas trials whose live annual quote uses the existing Kansas facts."""
    inflation = ((kansas_market_receipt.CPI_MODE, 'Enter 0 or 1 for variable inflation') if variable_cpi else
                 (kansas_market_receipt.FIXED_INFLATION, 'Turn off variable inflation for Kansas trials'))
    checks = (
        (f'AND(ISNUMBER(B3),B3=INT(B3),{standard_codes})', 'Choose a listed Kansas trial'),
        inflation,
        *_trial_scope(*state_catalog.KANSAS_CANONICAL_ROWS, 'Check the Kansas residence and exempt retirement amounts'),
    )
    qualified = inspection[1:]
    for condition, reason in reversed(checks):
        qualified = f'IF({condition},{qualified},"{reason}")'
    prior = m.cells['Market_Paths']['AL4'][1:]
    m.put('Market_Paths', 'AL4',
          f'=IF(EXACT({STATE},"KS"),IFERROR(IF(Inputs!B129="OK",{qualified},Inputs!B129),'
          f'"Check Kansas trial inputs"),{prior})', 'report_caption')


def _examples(put: Callable[..., None], *, dated: bool = False, full_horizon: bool = False) -> None:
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
        example = BASE_SCENARIO | common | changes
        if dated:
            example[53] += 1
        if full_horizon:
            example.update({26: 500_000, 37: 35_000, 52: max(example[52], 45_000), 53: MAX_AGE})
        for address, value in example.items():
            put('Inputs', f'{column}{address}', value)
    if dated:
        put('Inputs', 'B131', 0)
        for column in 'BCDE':
            for row in range(6, 11):
                put('Asset_Allocation', f'{column}{row}', 0)


def _summary_assumptions(put: Callable[..., None]) -> None:
    """Keep the residence and pension classification visible on the report."""
    put('Summary', f'B{SECOND_ROW + 5}', '=IF(Inputs!$B$70=0,"Review the Kansas tax inputs.",'
        f'"Full-year Kansas residence • "&Inputs!$B${RESIDENCE}&"   |   Kansas-exempt retirement • "&'
        f'TEXT(Inputs!$B${EXEMPT_RETIREMENT},"$#,##0.00"))', 'report_caption')


def configure(m: ModuleType, *, dated: bool = False, full_horizon: bool = False,
              with_live_trial: bool = False, with_market_receipt: bool = False,
              with_standard_stresses: bool = False, social_security: bool = False,
              brokerage: Brokerage | None = None) -> None:
    """Bind the diagnostic input and report scope to the selected Kansas quote."""
    put = m.put
    schema = KANSAS_DATED_PREVIEW_SCHEMA if dated else KANSAS_PREVIEW_SCHEMA
    policy = KANSAS_PLANNING_POLICY if dated else KANSAS_CANDIDATE_POLICY
    years = '2027 and 2028' if dated else '2027'
    if full_horizon:
        schema, years = KANSAS_HORIZON_PREVIEW_SCHEMA, '2027 and the forecast years'
    if with_live_trial:
        schema = KANSAS_TRIAL_PREVIEW_SCHEMA
    if with_market_receipt:
        schema = KANSAS_STRESS_PREVIEW_SCHEMA if with_standard_stresses else KANSAS_RECEIPT_PREVIEW_SCHEMA
    for row, label, default, note in (
        (WORKBOOK_JURISDICTION_ROW, WORKBOOK_JURISDICTION_LABEL, 'KS',
         ('Kansas only in this projection.' if full_horizon else
          'Kansas only in this two-year preview.' if dated else 'Kansas only in this one-year preview.')),
        (RESIDENCE, 'Full-year Kansas residence', 'Yes',
         ('Confirm Kansas residence throughout the plan for every filer.' if full_horizon else
          'Confirm Kansas residence for every filer throughout both years.' if dated else
          'Select Yes only if every filer lived in Kansas for all of 2027.')),
        (EXEMPT_RETIREMENT, 'Kansas-exempt taxable retirement income', 0,
         ('Use opening-year dollars for benefits included in taxable retirement income.' if dated else
          'Included in federal taxable retirement income. Enter eligible Kansas-exempt benefits, such as KPERS.')),
    ):
        put('Inputs', f'A{row}', label, 'label')
        active = (WORKBOOK_STATE_POLICY_SELECTOR_FORMULA if row == WORKBOOK_JURISDICTION_ROW
                  else f'INDEX($D{row}:$F{row},1,$B$4)')
        put('Inputs', f'B{row}', f'={active}', 'input_active')
        for column in 'DEF':
            put('Inputs', f'{column}{row}', default, 'input' if row != EXEMPT_RETIREMENT else 'decimal_input')
        put('Inputs', f'G{row}', note, 'note')
    _examples(put, dated=dated, full_horizon=full_horizon)
    if brokerage is not None:
        schema = (KANSAS_SIGNED_BROKERAGE_PREVIEW_SCHEMA if brokerage == 'signed'
                  else KANSAS_POSITIVE_BROKERAGE_PREVIEW_SCHEMA)
        row = KANSAS_BROKERAGE_FACTS_ROW
        put('Inputs', f'A{row}', 'Confirm brokerage tax facts', 'label')
        put('Inputs', f'B{row}', f'=INDEX($D{row}:$F{row},1,$B$4)', 'input_active')
        for column in 'DEF':
            put('Inputs', f'{column}{row}', 'No', 'input')
        note = ('Confirm long-term gains and losses, taxable yields, and matching federal and Kansas basis and loss history.'
                if brokerage == 'signed'
                else 'Confirm long-term sales, fully taxable yields and the same basis for federal and Kansas tax.')
        put('Inputs', f'G{row}', note, 'note')
        if brokerage == 'signed':
            put('Inputs', 'G127', 'Enter unused long-term loss from the previous return, or zero.', 'note')
            if social_security:
                schema = KANSAS_INVESTED_SOCIAL_SECURITY_PREVIEW_SCHEMA
    prior = m.cells['Inputs']['B129'].removeprefix('=')
    if with_market_receipt:
        prior = f'IF({kansas_market_receipt.SHEET}!$B$3,{prior},"Restore the Kansas policy figures")'
    put('Inputs', 'B129', _scope(prior, dated=dated, full_horizon=full_horizon, social_security=social_security,
                                       brokerage=brokerage), 'note')
    if social_security:
        put('Inputs', 'A44', 'Social Security retirement benefit', 'label')
        put('Inputs', 'G44', 'Use the annual benefit in today’s dollars, before Medicare or tax withholding.', 'note')
        put('Inputs', 'G45', 'Use the primary age in the first full benefit year. Joint uses one start year.', 'note')
    put('Inputs', 'G129', 'This preview uses the standard deduction and assumes no dependents or credits.', 'note')
    put('Inputs', 'G52', 'Enter the full taxable cash retirement income, including any Kansas-exempt portion.', 'note')
    put('Inputs', 'A2', 'Choose a scenario in B4. Review Kansas and the household filing profile in rows 136–137.', 'report_body')
    input_tip = 'Open Projection to review both cash years.' if dated else 'Open Projection to review the 2027 cash year.'
    if full_horizon:
        input_tip = 'Open Projection to see the state tax basis for each cash year.'
    put('Inputs', 'A3', f'=IF(B70=0,\'Planning Metrics\'!$B$25,"{input_tip}")',
        'report_caption')
    put('Tax_Tables', 'A266', 'State tax workbook schema', 'note')
    put('Tax_Tables', WORKBOOK_STATE_POLICY_SCHEMA_CELL, schema, 'note')
    put('Tax_Tables', 'A275', 'Kansas state tax policy version', 'note')
    put('Tax_Tables', VERSION, policy.version, 'note')
    put('Tax_Tables', 'D275', policy.income_source, 'note')
    table_note = ('Kansas uses published 2027 amounts. The 2028 forecast holds those amounts and rates unchanged.' if dated else
                  'The preview uses federal and Kansas schedules for 2027. See row 275 for the Kansas source.')
    if full_horizon:
        table_note = 'Kansas uses published 2027 amounts. Later forecasts hold those amounts and rates unchanged.'
    put('Tax_Tables', 'A2', table_note, 'report_caption')
    put('Projection', 'AS4', 'Kansas taxable income', 'header')
    put('Projection', 'AT4', 'Kansas income tax', 'header')
    cols = funding_search.columns(tax_policy, kansas_2027=not full_horizon)
    rows = range(FIRST_CASH_ROW, m.END + 1) if full_horizon else PLANNING_YEARS if dated else (FIRST_CASH_ROW,)
    for row in rows:
        put('Projection', f'AU{row}', m.active(row, '0'))
        if not full_horizon:
            for col, key in (('AS', 'KansasTaxable'), ('AT', 'KansasIncomeTax')):
                put('Projection', f'{col}{row}', m.active(row, m.fd(cols[key], m.group(row)+m.STEPS-1)))
    if dated:
        put('Projection', 'CI4', 'Kansas tax basis', 'header')
        put('Projection', 'CJ4', 'Kansas tax source year', 'header')
        for row in rows:
            basis = (f'IF(B{row}={policy.published_income_year},"Published","Nominal forecast")' if full_horizon else
                     '"Published"' if PLANNING_YEARS[row] == policy.published_income_year else '"Nominal forecast"')
            put('Projection', f'CI{row}', m.active(row, f'IF(ISNUMBER(AT{row}),{basis},"")'), 'note')
            put('Projection', f'CJ{row}', m.active(row, f'IF(ISNUMBER(AT{row}),{policy.published_income_year},"")'), 'whole')
            for col, withheld in (('M', '""'), ('N', '""'), ('AM', '"Review"')):
                address = f'{col}{row}'
                settled = m.cells['Cash_Flow'][address].removeprefix('=')
                put('Cash_Flow', address, m.active(row, f'IF(ISNUMBER(Projection!AT{row}),{settled},{withheld})'))
    scope = '2027 published • 2028 forecast' if dated else '2027'
    if full_horizon:
        scope = '2027 published • Later years use the Kansas nominal forecast'
    put('Summary', 'B6', f'=IF(Inputs!$B$70=0,"Kansas annual preview • {scope}",'
        f'"Kansas • {scope} • "&IF(Inputs!$B$137="Single","Single","Married filing jointly"))', 'report_caption')
    _summary_assumptions(put)
    for cell, value in {
        'B3': 'Kansas annual preview',
        'B5': ('Review published 2027 figures and later forecasts through the plan’s final year.' if full_horizon else
               'Review 2027 and a 2028 forecast for a fictional Kansas household.' if dated else
               'Review one 2027 cash year for a fictional Kansas household.'),
        'B8': 'Open Summary and Projection to review the Single wage example.',
        'B10': 'Try the Joint pension example',
        'B11': 'Choose scenario 2 in Inputs B4 to see how Kansas-exempt retirement income affects state tax.',
        'B14': 'Review annual cash and tax',
        'B15': f'Use Projection and Cash_Flow to see the income, tax and withdrawals for {years}.',
        'B19': 'Keep the .xlsx format. The preview calculates the annual case without macros.',
    }.items():
        put('README', cell, value)
    if brokerage is not None:
        put('README', 'B8', 'Confirm the brokerage tax facts in Inputs before viewing results.')
        detail = ('Projection shows gains, losses and federal loss carryover. Cash_Flow shows the effect on cash.'
                  if brokerage == 'signed' else
                  'Projection shows brokerage gains, taxable yields and basis. Cash_Flow shows which withdrawals pay bills.')
        if social_security:
            detail = 'Projection shows taxable benefits, gains, losses and loss carryover. Cash_Flow shows each settlement.'
        put('README', 'B15', detail)
    put('Summary', 'F13', 'Unavailable in the Kansas annual preview.', 'report_caption')
    if social_security:
        put('Summary', 'C38', 'The Kansas estimate subtracts the Social Security included in federal income.', 'note')
    else:
        put('Summary', 'C38', 'Federal and Kansas income tax, plus modeled federal payroll tax.', 'note')
    put('Income_Targeting', 'A2', 'Roth conversion comparisons are unavailable in the Kansas annual preview.')
    put('Income_Targeting', 'A3', '')
    put('Income_Targeting', 'B6', '=0')
    put('Income_Targeting', 'B7', 'Unavailable in Kansas preview')
    if not with_live_trial:
        put('Trial_Inputs', 'B70', '=0', 'whole')
        put('Market_Paths', 'AL3', UNAVAILABLE, 'report_caption')
        put('Market_Paths', 'AL4', UNAVAILABLE, 'report_caption')
        put('Risk_Data', 'Z1', 'invalid')
        put('Risk_Data', 'Z2', schema)


def configure_live_trial(m: ModuleType, inspection: str, *, with_market_receipt: bool = False,
                         standard_codes: str | None = None, native: bool = False,
                         variable_cpi: bool = False) -> None:
    """Guard the inspected paths and keep their results out of the saved batch."""
    put = m.put
    selector = ('OR(B3=0,B3=1,B3=2201,B3=2204)', 'Choose trial 1, 2201 or 2204 to inspect')
    volatility = ('AND(COUNT(Risk_Settings!$B$31:$B$32)=2,Risk_Settings!$B$31=0,Risk_Settings!$B$32=0)',
                  'Use zero market variation and turn off variable inflation')
    scenario = KANSAS_RECEIPT_PREVIEW_SCHEMA if with_market_receipt else KANSAS_TRIAL_PREVIEW_SCHEMA
    if standard_codes is not None:
        selector = (f'AND(ISNUMBER(B3),B3=INT(B3),{standard_codes})', 'Enter a listed trial number')
        volatility = (kansas_market_receipt.FIXED_INFLATION, 'Turn off variable inflation for Kansas trials')
        scenario = KANSAS_STRESS_PREVIEW_SCHEMA
    if variable_cpi:
        if not with_market_receipt or standard_codes is None:
            raise ValueError('Variable CPI requires the standard trial compiler and policy receipt.')
        volatility = (kansas_market_receipt.CPI_MODE, 'Enter 0 or 1 for variable inflation')
        scenario = KANSAS_VARIABLE_CPI_PREVIEW_SCHEMA
    checks = (selector, volatility, *_trial_scope(RESIDENCE, EXEMPT_RETIREMENT, 'Check Kansas facts for this trial'))
    gate = inspection.removeprefix('=')
    for condition, reason in reversed(checks):
        gate = f'IF({condition},{gate},"{reason}")'
    put('Market_Paths', 'AL4', f'=IFERROR(IF(Inputs!B129="OK",{gate},Inputs!B129),"Check Kansas trial inputs")',
        'report_caption')
    if not native:
        put('Market_Paths', 'AL3', SAVED_UNAVAILABLE, 'report_caption')
        put('Market_Paths', 'BB3', '', 'note')
        put('Risk_Data', 'Z1', 'invalid')
        put('Risk_Data', 'Z2', scenario)
    if standard_codes is None:
        put('Risk_Settings', 'B31', 0)
        put('Risk_Trials', 'A2', 'Use 1 for expected returns, 2201 for 4% inflation, or 2204 to age 105.', 'report_caption')
    else:
        put('Risk_Trials', 'A2', 'Choose a paired trial or a stress in 2001–2013, 2101–2113 or 2201–2207.', 'report_caption')
        put('Risk_Trials', 'A4', 'Brokerage stays at cost in every trial. Random paths use fixed inflation.', 'report_caption')
        put('Market_Paths', 'AA5', 'Cash brokerage return at cost', 'header')
    if variable_cpi:
        put('Risk_Trials', 'A4', 'Brokerage stays at cost. Use Risk_Settings B32 to vary inflation in paired paths.',
            'report_caption')
    if not native:
        put('Risk Results', 'B3', SAVED_UNAVAILABLE, 'report_caption')
    _summary_assumptions(put)
