"""Author a guarded Excel tax and cash inspection of the reviewed Missouri 2032 close."""

from contextlib import closing
from dataclasses import dataclass, replace
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook

from author_model import author
from missouri_2032_joint import Missouri2032JointSettlement
from missouri_market_path import _worksheet_path_pricing
from missouri_market_source import _workbook_bytes
from missouri_exact_cash_workbook import _guard, _normalize, cash_payment_cells
from missouri_ordered_intervals import _ordered_interval_pricing, interval_search_cells
from missouri_trial1_proof import _formula_identity
from missouri_two_year_worksheet import _BASIS_CELLS
from missouri_worksheet import _INDEXED_FEDERAL, _LIMIT, _calculation_cells
from published_tax import FEDERAL_STANDARD_DEDUCTIONS_2027
from risk_engine.missouri_annual import MissouriAnnualSettlement
from risk_engine.missouri_exact_cash import CashAmount, FINE_PER_CENT, MAX_COMPONENT_CENTS, _DOLLAR_UNIT
from risk_engine.missouri_ordered_inputs import _tables
from risk_engine.missouri_tax_forecast import Missouri2032JointPolicy, Missouri2033JointPolicy, MissouriLaterJointPolicy, MissouriLaterSinglePolicy
from risk_engine.tax import TaxTables


CASE = 'Missouri 2032 Inputs'
TAX = 'Missouri 2032 Taxes'
SEARCH = 'Missouri 2032 Draw'
CASH = 'Missouri 2032 Cash'


@dataclass(frozen=True, slots=True)
class _JointCashInputs:
    """Inputs shared by the privately audited 2032 and 2033 worksheet layouts."""

    annual: MissouriAnnualSettlement
    policy: Missouri2032JointPolicy | Missouri2033JointPolicy | MissouriLaterJointPolicy | MissouriLaterSinglePolicy
    source_digest: str
    traditional_owner: int
    requested_access: Decimal
    living_spending: Decimal
    dated_expenses: Decimal
    medical: Decimal
    prior_magi: Decimal
    living_cut: Decimal
    price: float
    annual_return: float
    saved_sha256: str | None = None
    trial_id: int | None = None


@dataclass(frozen=True, slots=True)
class _LiveCashLinks:
    """Source expressions and qualification for an active Missouri retirement year."""

    inputs: dict[str, str]
    carry: dict[str, str]
    ready: str


def _matching_links(links: dict[str, str]) -> list[str]:
    """Verify the numeric live cells against their source formulas in the same sheet."""
    return [f'AND(_xlfn.ISFORMULA({cell}),ISNUMBER({cell}),{cell}=({formula[1:]}))'
            for cell, formula in links.items()]


def author_missouri_2032_cash(
    source: Path, proof: Missouri2032JointSettlement, tables: TaxTables, output: Path,
) -> None:
    """Reprice the next dated withdrawal and carry its cash and invested balance."""
    if output.suffix != '.xlsx' or output.exists():
        raise ValueError('Use a new macro-free 2032 workbook path.')
    sheets = cash_2032_sheets(source, proof, tables)
    author({'order': list(sheets), 'cells': sheets}, output)


def cash_2032_sheets(
    source: Path, proof: Missouri2032JointSettlement, tables: TaxTables,
) -> dict[str, dict[str, object]]:
    """Assemble the dated calculation sheets for a standalone or connected inspection."""
    if not isinstance(proof, Missouri2032JointSettlement):
        raise ValueError('Use a reviewed Missouri 2032 Joint case.')
    payload = _workbook_bytes(source)
    digest = sha256(payload).hexdigest()
    if digest != proof.history.identity.source_sha256:
        raise ValueError('Use the original source that provided the reviewed Missouri prior years.')
    with closing(load_workbook(BytesIO(payload), read_only=True, keep_links=False)) as original:
        if _tables(original['Tax_Tables']) != tables:
            raise ValueError('Use the original source federal tax tables for the reviewed cash years.')
    annual, facts, policy = proof.annual, proof.facts, proof.policy
    inputs = _JointCashInputs(
        annual, policy, digest, facts.traditional_owner, facts.requested_access, facts.living_spending,
        proof.dated_expenses, sum(proof.healthcare_by_owner, Decimal(0)), facts.prior_magi,
        Decimal(0), 1, 0,
    )
    return _joint_cash_sheets(inputs, tables, (CASE, TAX, SEARCH, CASH))


def _authored_formula(reference: str, expression: str, *sheets: str) -> str:
    """Verify the authored structure after normalizing workbook formula display."""
    expected = expression[1:].replace(' ', '').replace("'", '').replace('"', '""').upper()
    normalized_sheets = tuple(sheet.replace(' ', '').upper() for sheet in sheets)
    return _formula_identity(reference, f'"{expected}"', sheets=normalized_sheets)


def _joint_cash_sheets(
    inputs: _JointCashInputs, tables: TaxTables, sheets: tuple[str, str, str, str], *,
    evidence: dict[str, str | int | float] | None = None, input_links: dict[str, str] | None = None,
    prior_cash_links: dict[str, str] | None = None, prior_ready: str | None = None,
    live: _LiveCashLinks | None = None,
    prior_sheets: tuple[str, ...] = (), indexed_bills: tuple[int, int] | None = None,
) -> dict[str, dict[str, object]]:
    """Compile tax brackets, guarded withdrawal search and exact split payments."""
    case_sheet, tax_sheet, search_sheet, cash_sheet = sheets
    annual, policy = inputs.annual, inputs.policy
    opening = annual.opening
    joint = opening.filing == 'MFJ'
    profile = 'Joint' if joint else 'Single'
    year, owner = opening.year, inputs.traditional_owner
    evidence = evidence or {}
    input_links, prior_cash_links = input_links or {}, prior_cash_links or {}
    if live is not None:
        if prior_ready is not None or prior_cash_links:
            raise ValueError('Use one source for the Missouri retirement carry.')
        input_links = {**input_links, **live.inputs}
        prior_cash_links = live.carry
        prior_ready = live.ready
    balance = opening.owners[owner - 1].balance
    access = int(min(balance, inputs.requested_access).scaleb(2))
    owners = tuple(member.owner_number for member in opening.owners)
    spans = _worksheet_path_pricing(policy, tables, annual, access, seniors=owners, split_cash=True).spans
    required = None
    if 'B36' in input_links:
        # Chart breaks depend on the owner and the dated tax policy. Precompute
        # their full range, then clip it to this path's opening and required draw.
        ceiling = min(int(inputs.requested_access.scaleb(2)), _LIMIT * 100)
        spans = _ordered_interval_pricing(policy, tables, replace(annual, minimum_draw_cents=0), ceiling,
                                         confirmed_senior_owners=owners).spans
        required = f"'{case_sheet}'!B36"
    # Authenticate edited preview formulas. The native donor is authenticated as a whole before mount.
    search, span_inputs = interval_search_cells(case_sheet, tax_sheet, spans, age65_review=True,
                                               split_obligations=True, minimum_cents=required,
                                               verify_selected_minimum=live is None)

    entry: dict[str, object] = {
        'A1': f'Private Missouri {profile} {year} continuation', 'A2': 'Original source SHA-256', 'B2': inputs.source_digest,
        'A4': 'Cash year', 'B4': year, 'A5': 'Filing profile', 'B5': profile, 'A7': 'Traditional owner', 'B7': owner,
        'A16': 'Payroll tax', 'B16': 0, 'A20': 'Current bills',
        'A22': f'Reviewed {year - 2} MAGI in cents', 'B22': int(inputs.prior_magi.scaleb(2)),
        'A24': 'Living costs before inflation in cents', 'B24': int(inputs.living_spending.scaleb(2)),
        'A25': 'One-time expenses before inflation in cents', 'B25': int(inputs.dated_expenses.scaleb(2)),
        'A26': 'Nominal medical bills in cents', 'B26': int(inputs.medical.scaleb(2)),
        'A27': 'Living cost reduction in cents', 'B27': int(inputs.living_cut.scaleb(2)),
        'A28': 'Current price factor', 'B28': inputs.price,
        'A29': 'IRA return after withdrawal', 'B29': inputs.annual_return,
        'A30': 'Federal deduction and bracket index', 'B30': float(policy.federal_index),
    }
    if inputs.saved_sha256 is not None:
        entry.update({'A3': 'Reopened trial SHA-256', 'B3': inputs.saved_sha256,
                      'A23': 'Selected trial', 'B23': inputs.trial_id})
    entry.update(evidence)
    dollars: dict[str, object] = {}
    for col, member in zip('BC'[:len(owners)], opening.owners, strict=True):
        entry.update({f'{col}10': member.age, f'{col}11': 0, f'{col}40': 1})
        entry[f'{col}31'] = int(member.balance.scaleb(2))
        entry[f'{col}32'] = access if member.owner_number == owner else 0
        dollars.update({f'{col}12': f'={col}31/100', f'{col}13': f'={col}32/100'})
    if required is not None:
        owner_column = 'BC'[owner - 1]
        entry.update({'A39': 'Reviewed withdrawal limit in cents', 'B39': ceiling})
        input_links = {**input_links, f'{owner_column}32': f'=MIN({owner_column}31,$B$39)'}
    ref, tax, draw, cash = (f"'{name}'!" for name in sheets)
    approved = {cell: value for cell, value in entry.items() if cell[0] in 'BC'}
    identity = ','.join(
        (f'AND(_xlfn.ISFORMULA({ref}{cell}),ISNUMBER({ref}{cell}),ABS({ref}{cell}-{value})<=1E-14)'
         if cell == 'B28' else
         f'AND(_xlfn.ISFORMULA({ref}{cell}),ISNUMBER({ref}{cell}),{ref}{cell}={value})')
        if cell in input_links else
        _guard(f'{ref}{cell}', value) if isinstance(value, (str, int))
        else f'AND(NOT(_xlfn.ISFORMULA({ref}{cell})),ISNUMBER({ref}{cell}),{ref}{cell}={value})'
        for cell, value in approved.items()
        if (live is None or cell not in input_links)
        and (indexed_bills is None or cell != 'B28' or cell not in input_links)
    )
    if not joint:
        identity += ',' + ','.join(f'ISBLANK({ref}{cell})' for cell in ('C10', 'C11', 'C12', 'C13', 'C31', 'C32', 'C40'))
    entry.update(dollars)
    entry.update(input_links)
    current_bills = '=SUM(ROUND(B24*B28,0),ROUND(B25*B28,0),B26,-B27)/100'
    paid_bills = f'=ROUND({ref}B20*100,0)'
    if indexed_bills is not None:
        living, dated = indexed_bills
        if living + dated + entry['B26'] - entry['B27'] != annual.bills_due_cents:
            raise ValueError(f'The {year} indexed expense cents do not match the reviewed bills.')
        entry.update({'E24': 'Indexed living costs in cents', 'F24': living,
                      'E25': 'Indexed one-time costs in cents', 'F25': dated})
        current_bills = '=SUM(F24,F25,B26,-B27)/100'
        price_link = (
            f'ISNUMBER({ref}B28)', f'{ref}B28>0', _authored_formula(f'{ref}B28', input_links['B28'], *prior_sheets),
        ) if 'B28' in input_links else ()
        fixed_bills = (
            *price_link,
            _guard(f'{ref}F24', living), _guard(f'{ref}F25', dated),
            _authored_formula(f'{ref}B20', current_bills, case_sheet),
            _authored_formula(f'{cash}B18', paid_bills, case_sheet),
            f'ISNUMBER({cash}B18)', f'{cash}B18={annual.bills_due_cents}',
        )
        identity += ',' + ','.join(fixed_bills)
    entry['B20'] = current_bills
    if live is not None:
        verified = _matching_links(input_links | {'B20': current_bills})
        owned = 'BC'[owner - 1]
        verified.extend((
            f'{owned}31=INT({owned}31)', f'{owned}31>=0', f'{owned}31<=100000000',
            'B20>=0', f'B20<={MAX_COMPONENT_CENTS // 100}', 'B22=INT(B22)', 'B22>=0',
            'B26=INT(B26)', 'B26>=0', 'B27=INT(B27)', 'B27>=0',
            'B28>0', 'B29>=-1', 'B29<=1', 'B34>-1', 'B34<=1',
        ))
        entry['E4'] = f'=IFERROR(AND({",".join(verified)}),FALSE())'
        identity += f',{ref}E4'

    calc = _calculation_cells(policy.state_chart, case_sheet=case_sheet)
    tax_inputs = {cell: calc[cell] for cell in _INDEXED_FEDERAL}
    extra_deduction = FEDERAL_STANDARD_DEDUCTIONS_2027[opening.filing][1] * 100
    numerator, denominator = policy.federal_index.as_integer_ratio()
    if any(amount * numerator % denominator for amount in (*tax_inputs.values(), extra_deduction)):
        raise ValueError(f'The {year} federal index must leave all worksheet deductions and thresholds in whole cents.')
    calc.update({cell: f'=ROUND({value}*{ref}B30,0)' for cell, value in tax_inputs.items()})
    deduction_cell = 'B42' if joint else 'C42'
    calc['B9'] = f'={deduction_cell}+ROUND({extra_deduction}*{ref}B30,0)*{len(owners)}'
    calc['B72'] = 0
    calc['A1'] = f'{year} Missouri and federal cash taxes, forecast'
    # The independent payment sheet owns both the wide amounts and their precision.
    for row in range(27, 37):
        for col in 'ABC':
            calc.pop(f'{col}{row}', None)
    span_rows = sorted(int(cell[1:]) for cell in span_inputs if cell.startswith('V'))
    for row in span_rows:
        columns = ('AB', 'V') if required is not None else ('U', 'V')
        bounds = [_guard(f'{col}{row}', span_inputs[f'{col}{row}']) for col in columns]
        if live is None and required is not None:
            lower = f'U{row}'
            bound = f'AND({_authored_formula(lower, search[lower])},{lower}=MAX($J$6,AB{row}))'
            bounds.append(f'IFERROR({bound},FALSE())')
        search[f'AA{row}'] = f'=AND({",".join(bounds)})'
    anchors = f'AND({draw}AA{span_rows[0]}:AA{span_rows[-1]})'
    if live is not None:
        fiscal_links, scalar_checks = {}, []
        for address in (*_BASIS_CELLS, 'B9', 'B72'):
            value = calc[address]
            if isinstance(value, str) and value.startswith('='):
                fiscal_links[address] = value
            else:
                scalar_checks.append(_guard(address, value))
        fiscal = (*_matching_links(fiscal_links), *scalar_checks)
        for index, start in enumerate(range(0, len(fiscal), 14), 4):
            calc[f'M{index}'] = f'=IFERROR(AND({",".join(fiscal[start:start+14])}),FALSE())'
        anchors += f',AND(M4:M{index})'
    else:
        # Only check schedule inputs here. Derived taxes depend on the Ready result.
        checks = []
        for address in (*_BASIS_CELLS, 'B9', 'B72'):
            value = calc[address]
            if isinstance(value, str) and value.startswith('='):
                checks.append(_authored_formula(address, value, case_sheet))
            else:
                checks.append(_guard(address, value))
        for basis_row, start in enumerate(range(0, len(checks), 12), 4):
            calc[f'M{basis_row}'] = f'=IFERROR(AND({",".join(checks[start:start + 12])}),FALSE())'
        anchors += f',AND(M4:M{basis_row})'
    carry: dict[str, int] = {}
    for row, amount in ((11, opening.cash), (16, opening.tax_payable), (17, opening.bills_payable)):
        # Later cash uses the workbook's split integer grid. The first
        # Single opening was independently priced from the authenticated
        # working-year forecast, which quotes tax through binary64.
        linked = f'B{row}' in prior_cash_links
        if isinstance(policy, MissouriLaterSinglePolicy) and not linked:
            grid = amount.quantize(_DOLLAR_UNIT)
            if abs(grid - amount) > Decimal('.000000000001'):
                raise ValueError('The reviewed Single opening exceeds the cash quote precision for the workbook.')
            amount = grid
        precise = CashAmount.from_dollars(amount.quantize(_DOLLAR_UNIT) if linked else amount)
        carry.update({f'B{row}': precise.cents, f'C{row}': precise.remainder})
    carry_controls = ','.join(
        f'AND(_xlfn.ISFORMULA({cash}{cell}),ISNUMBER({cash}{cell}),{cash}{cell}={value})'
        if cell in prior_cash_links else _guard(f'{cash}{cell}', value)
        for cell, value in carry.items() if live is None or cell not in prior_cash_links
    )
    if live is not None:
        carry_controls = f'{cash}E4,{prior_ready}'
    elif prior_ready:
        carry_controls += ',' + prior_ready
    calc['B2'] = f'=IFERROR(IF(AND({identity},{anchors},{carry_controls}),"Ready","Withheld"),"Withheld")'
    entry['B14'] = f'=IF({draw}Z3,{draw}D4/100,0)'
    entry['C14'] = f'=IF({draw}Z3,{draw}E4/100,0)'
    due_cents, due_fine = _normalize(f'{cash}B16+{cash}B17+{cash}B18', f'{cash}C16+{cash}C17+{cash}C18')
    search.update({
        'H6': f'={cash}B11', 'H7': f'={cash}C11',
        'I6': '=' + due_cents, 'I7': '=' + due_fine,
    })
    payments = cash_payment_cells() | carry | {
        'A1': f'{year} payment order and closing cash',
        'B2': f'=IFERROR(IF(AND({draw}Z3,{tax}B26={draw}J4),"Ready","Withheld"),"Withheld")',
        'B12': 0, 'C12': 0, 'B13': f'=INDEX({ref}B31:C31,1,{ref}B7)',
        'B15': f'={draw}B4', 'C15': 0, 'B18': paid_bills, 'C18': 0,
        'B19': f'=INT({tax}B13/100)', 'C19': f'=MOD({tax}B13,100)*10000000',
        'B20': f'=INT(SUM({tax}B25:C25)/{FINE_PER_CENT})',
        'C20': f'=MOD(SUM({tax}B25:C25),{FINE_PER_CENT})', 'B21': 0, 'C21': 0,
        'A45': 'Traditional balance after current return in cents',
        'B45': f'=IF(B2="Ready",ROUND(B41*(1+{ref}B29),0),"")',
    }
    payments.update(prior_cash_links)
    if live is not None:
        matched = _matching_links(prior_cash_links)
        for row in (11, 16, 17):
            for column, limit in (('B', MAX_COMPONENT_CENTS), ('C', FINE_PER_CENT - 1)):
                cell = f'{column}{row}'
                matched.extend((f'{cell}=INT({cell})', f'{cell}>=0', f'{cell}<={limit}'))
        payments['E4'] = f'=IFERROR(AND({",".join(matched)}),FALSE())'
        # Exact cent rounding on the same 12-place grid as the independent market tape.
        # Separate the multiplier so every intermediate integer remains below 2^53.
        payments.update({
            'D45': f'=1000000000000+ROUND({ref}B29*1000000000000,0)',
            'E45': f'=IF({draw}Z3,QUOTIENT(D45,1000000)*(B13-B15),0)',
            'F45': f'=IF({draw}Z3,MOD(D45,1000000)*(B13-B15),0)',
            'G45': '=QUOTIENT(E45,1000000)+QUOTIENT(MOD(E45,1000000)*1000000+F45+500000000000,1000000000000)',
            'B45': '=IF(B2="Ready",G45,"")',
            'B2': (f'=IFERROR(IF(AND({draw}Z3,{tax}B26={draw}J4,ISNUMBER(G45),G45>=0,G45<=100000000),'
                   '"Ready","Withheld"),"Withheld")'),
        })
    return {case_sheet: entry, tax_sheet: calc, search_sheet: search, cash_sheet: payments}


def linked_cash_sheets(
    inputs: _JointCashInputs, tables: TaxTables, sheets: tuple[str, str, str, str], *,
    prior_sheets: tuple[str, str], evidence: dict[str, str | int | float],
    current_links: dict[str, str] | None = None, indexed_bills: tuple[int, int] | None = None,
) -> dict[str, dict[str, object]]:
    """Carry one year's actual owner balance, price and obligations into the next year."""
    prior_input, prior_cash = (f"'{name}'!" for name in prior_sheets)
    owner = 'BC'[inputs.traditional_owner - 1]
    prior_ready = f'EXACT({prior_cash}B2,"Ready")'
    return _joint_cash_sheets(
        inputs, tables, sheets, evidence=evidence, prior_ready=prior_ready,
        prior_sheets=prior_sheets, indexed_bills=indexed_bills,
        input_links={**(current_links or {}), f'{owner}31': f'=IF({prior_ready},{prior_cash}B45,0)',
                     'B28': f'=IF({prior_ready},{prior_input}B28*(1+B34),0)'},
        prior_cash_links={f'{col}{current}': f'=IF({prior_ready},{prior_cash}{col}{previous},0)'
                          for current, previous in ((11, 40), (16, 43), (17, 44)) for col in 'BC'},
    )
