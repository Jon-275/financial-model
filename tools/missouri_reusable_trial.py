"""Compile a reusable fixed-selector Missouri trial with certified annual draw ranges."""

from contextlib import closing
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook

from author_model import author
from missouri_fixed_batch import _approved_donor
from missouri_market_path import (
    MissouriMarketCase, MissouriMarketClose, MissouriMarketPath, MissouriMarketYear,
    _market_assumptions_digest, price_missouri_market_path,
)
from missouri_market_source import _workbook_bytes
from missouri_ordered_intervals import _ordered_interval_pricing, interval_search_cells
from missouri_trial1_proof import (
    CONTEXT, LEDGER, RECEIPT, REUSABLE, _SAMPLED_INPUTS, _annual, _build_ledger, _formula_identity,
    _raw_path_formulas, _sheet_names,
)
from missouri_two_year_worksheet import _BASIS_CELLS
from missouri_worksheet import _FINE, _INDEXED_FEDERAL, _LIMIT, _PER_CENT, _calculation_cells
from native_capture import CAPACITY
from risk_engine.missouri_bracket_forecast import MissouriBracketForecast


NAMED = 'private-mo-named-fixed-trial-v1'
NAMED_LEDGER = 'Missouri Fixed Trial'
NAMED_SELECTOR = 'Risk_Trials!$B$3'
NAMED_RECEIPT_CODE = f'=IF(B5,{NAMED_SELECTOR},0)'
NAMED_LEDGER_CODE = f'=IF(\'{RECEIPT}\'!B9,{NAMED_SELECTOR},"")'
NAMED_SELECTOR_LINKS = (
    f'={NAMED_SELECTOR}',
    f'=IF(AND(Risk_Trials!B3>=1,Risk_Trials!B3<={2 * CAPACITY}),MOD(Risk_Trials!B3-1,{CAPACITY})+1,1)',
)


def _reconcile_settlement(case: MissouriMarketCase, index: int, checked: str) -> str:
    """Independently reconcile candidate tax, payment priority and owner closing."""
    year = 2027 + index
    entries, calculation = _sheet_names(year)
    ref, calc, search = f"'{entries}'!", f"'{calculation}'!", f"'MO Trial {year} Search'!"
    prior = f"'{_sheet_names(year - 1)[1]}'!" if index else ''
    cash, tax, bills = (f'{prior}B34', f'{prior}B35', f'{prior}C35') if index else ('0', '0', '0')
    current_bills = f'ROUND({ref}B20*100,0)*{_PER_CENT}'
    received = f'({cash}+ROUND(SUM({ref}B11:C11)*100,0)*{_PER_CENT}+{search}B4*{_PER_CENT})'
    taxes = f'({tax}+{search}J4)'
    after_tax = f'MAX(0,{received}-{taxes})'
    after_prior_bills = f'MAX(0,{after_tax}-{bills})'
    savings = {
        'B26': f'{search}J4', 'B27': received,
        'B30': f'MIN({received},{tax})', 'B31': f'MIN(MAX(0,{received}-{tax}),{search}J4)',
        'B32': f'MIN({after_tax},{bills})', 'B33': f'MIN({after_prior_bills},{current_bills})',
        'B34': f'MAX(0,{search}K4)', 'B35': f'MAX(0,{taxes}-{received})',
        'C35': f'MAX(0,{bills}+{current_bills}-{after_tax})',
    }
    checks = [f'{search}B3="Ready"', f'{search}AB3', checked, f'{calc}B37={year + 1}']
    checks.extend(f'{calc}{address}={expression}' for address, expression in savings.items())
    for owner, col in enumerate('BC', 1):
        selected = f'{search}{"D" if owner == 1 else "E"}4'
        asset = f'{calc}{col}6-{calc}{col}7'
        ending = f'ROUND(({asset})*(1+ROUND(Market_Paths!AB{7 + index},12)),0)' if owner == case.traditional_owner else asset
        checks.extend((f'{calc}{col}6=ROUND({ref}{col}12*100,0)', f'{calc}{col}7={selected}', f'{selected}>=0',
                       f'{calc}{col}39={asset}', f'{calc}{col}80={ending}',
                       f'{calc}{col}80>=0', f'{calc}{col}80<=100000000',
                       f'{calc}{col}7<=ROUND({ref}{col}13*100,0)'))
        if owner <= len(case.opening.owners):
            checks.append(f'{calc}{col}38={case._periods[index].year_end_ages[owner - 1]}')
    return f'=IFERROR(AND({",".join(checks)}),FALSE())'


def _price_receipt(row: int) -> tuple[str, str]:
    """Author the price and verify its current market recurrence independently."""
    previous = '1' if row == 12 else f'D{row - 1}'
    price = f'{previous}*(1+ROUND(Market_Paths!F{row - 5},12))'
    expression = f'IF(B5,{price},0)'
    current = f'D{row}'
    identity = _formula_identity(current, f'"{expression.upper()}"', sheets=('MARKET_PATHS',))
    return f'={expression}', f'AND(ISNUMBER({current}),{current}={price},{identity})'


def _year(
    case: MissouriMarketCase, base: MissouriMarketClose, index: int, price_check: str,
) -> tuple[dict[str, dict[str, object]], str, str]:
    """Bind the fiscal literals and reselect a draw against the actual prior-year carry."""
    year = base.rates.year
    names = (*_sheet_names(year), f'MO Trial {year} Search')
    entry_name, calc_name, search_name = names
    ref, raw, search_ref = (f"'{name}'!" for name in names)
    period = case._periods[index]
    basis = period.policy
    bracket = basis if isinstance(basis, MissouriBracketForecast) else basis.state_chart
    federal_index = Decimal(1) if isinstance(basis, MissouriBracketForecast) else basis.federal_index
    entry, calc, _ = _annual(case, base, basis, index, automatic_search=search_name)
    eligible = tuple(i + 1 for i, age in enumerate(period.year_end_ages) if age >= 65)
    capacity = int(period.access.scaleb(2))
    intervals = _ordered_interval_pricing(
        basis, case._tables, base.settlement, capacity, confirmed_senior_owners=eligible,
    ).spans
    search, anchors = interval_search_cells(entry_name, calc_name, intervals, age65_review=True)
    for owner, col in enumerate('BC', 1):
        selected = 'D' if owner == 1 else 'E'
        entry[f'{col}14'] = f'=IF({search_ref}B3="Ready",{search_ref}{selected}4/100,"")'
    for row in sorted({int(cell[1:]) for cell in anchors}):
        search[f'AA{row}'] = (f'=AND(NOT(_xlfn.ISFORMULA(U{row})),NOT(_xlfn.ISFORMULA(V{row})),'
                               f'U{row}={anchors[f"U{row}"]},V{row}={anchors[f"V{row}"]})')
    rows = [int(cell[1:]) for cell in anchors]
    search['AA3'] = f'=AND(AA{min(rows)}:AA{max(rows)})'
    # Recompute the selected cent separately so repricing an altered proposal cannot certify it.
    search['AB3'] = f'=IFERROR(AND(B3="Ready",ISNUMBER(B4),B4=({search["B4"][1:]})),FALSE())'
    prior = f"'{_sheet_names(year - 1)[1]}'!" if index else ''
    cash, tax, bills = (f'{prior}B34', f'{prior}B35', f'{prior}C35') if index else ('0', '0', '0')
    ready = f'{raw}B2="Ready"'
    search.update({
        'G6': f'=IF({ready},ROUND({ref}B16*1000000,0)*{_FINE // 1000000},0)',
        'H6': f'=IF({ready},{cash},0)',
        'I6': f'=IF({ready},{tax}+{bills}+ROUND({ref}B20*100,0)*{_PER_CENT},0)',
    })
    first_calc = _calculation_cells(bracket)
    facts = [price_check]
    for cell in _BASIS_CELLS:
        indexed = bool(index and cell in _INDEXED_FEDERAL)
        expected = (int((Decimal(first_calc[cell]) * federal_index).to_integral_value(rounding=ROUND_HALF_UP))
                    if indexed else first_calc[cell])
        check_type = f'_xlfn.ISFORMULA({raw}{cell})' if indexed else f'NOT(_xlfn.ISFORMULA({raw}{cell}))'
        facts.extend((f'{raw}{cell}={expected}', check_type))
    for col, place in zip('BC', (0, 1), strict=True):
        owns = place < len(period.wages)
        wage = period.wages[place] if owns else Decimal(0)
        health = period.healthcare[place] if owns else Decimal(0)
        age = period.year_end_ages[place] - 1 if owns else 0
        balance = f'{prior}{col}80/100' if index and owns else str(base.settlement.opening.owners[place].balance if owns else 0)
        access = f'MIN({ref}{col}12,{period.access:f})' if place + 1 == case.traditional_owner else '0'
        facts.extend((f'{ref}{col}10={age}', f'{ref}{col}11={wage:f}', f'{ref}{col}12={balance}',
                      f'{ref}{col}13={access}', f'{ref}{col}39={health:f}', f'{ref}{col}40={int(place + 1 in eligible)}',
                      f'{raw}{col}71={calc[f"{col}71"]}'))
    profile = 'Joint' if case.opening.filing == 'MFJ' else 'Single'
    receipt = f"'{RECEIPT}'!"
    row = 12 + index
    price = f'{receipt}D{row}'
    healthcare = sum(period.healthcare, Decimal(0))
    standard = (f'IF({ref}B5="Joint",{raw}B42+{raw}B71*SUM({ref}B40:C40),'
                f'{raw}C42+{raw}C71*{ref}B40)')
    facts.extend((
        f'{ref}B4={year}', f'EXACT({ref}B5,"{profile}")', f'{ref}B7={case.traditional_owner}',
        f'{ref}B16={period.payroll:f}', f'{raw}B9={standard}',
        f'{raw}B72={600000 * len(eligible) if year == 2028 else 0}',
        f'ROUND({ref}B17*{_FINE},0)={cash}', f'ROUND({ref}B18*{_FINE},0)={tax}',
        f'ROUND({ref}B19*{_FINE},0)={bills}',
        (f'ROUND({ref}B20*100,0)=ROUND((ROUND({period.spending:f}*{price},2)+'
         f'ROUND({period.one_time:f}*{price},2)+{healthcare:f})*100,0)'),
    ))
    prerequisite = f'{receipt}I{row - 1},' if index else ''
    available = f'{cash}+ROUND(SUM({ref}B11:C11,{ref}B13:C13)*100,0)*{_PER_CENT}'
    calc['B2'] = (f'=IFERROR(IF(AND({receipt}B5,{prerequisite}{receipt}J{row},{search_ref}AA3,'
                  f'{available}<={_LIMIT * _FINE}),"Ready","Review the dated inputs or reachable cash"),'
                  '"Review the dated inputs or reachable cash")')
    return {entry_name: entry, calc_name: calc, search_name: search}, _reconcile_settlement(case, index, f'{receipt}J{row}'), (
        f'=IFERROR(AND({",".join(facts)}),FALSE())')


def author_missouri_reusable_trial1(
    case: MissouriMarketCase, source: Path, aged: Path, output: Path, *, named: bool = False,
) -> None:
    """Author fiscal partitions without capturing any one market shock."""
    if output.suffix != '.xlsx' or output.exists():
        raise ValueError('Use a separate new macro-free .xlsx for the reusable trial proof.')
    payload, original_donor = _workbook_bytes(source), _workbook_bytes(aged)
    digest, aged_digest = sha256(payload).hexdigest(), sha256(original_donor).hexdigest()
    identity = case.identity
    if (digest != identity.source_sha256
            or _market_assumptions_digest(digest, identity.scenario_number, identity.filing,
                                          case.traditional_owner, case._periods) != identity.assumptions_sha256):
        raise ValueError('Use the exact approved shared source bytes and fiscal facts for the reusable trial.')
    _approved_donor(original_donor, case)
    formulas = _raw_path_formulas(payload, columns=('A', 'F', 'AB', *_SAMPLED_INPUTS), opening=('F6',))
    zeros = MissouriMarketPath(case.identity, tuple(MissouriMarketYear(year, Decimal(0), Decimal(0))
                                                     for year in range(2027, 2032)))
    base = price_missouri_market_path(case, zeros)
    context = f"'{CONTEXT}'!"
    profile = 'Joint' if case.identity.filing == 'MFJ' else 'Single'
    version, ledger_name, limit, selector = REUSABLE, LEDGER, 1, 'Market_Paths!B3=1'
    if named:
        with closing(load_workbook(BytesIO(payload), read_only=True, keep_links=False)) as workbook:
            count = workbook['Risk_Settings']['B29']
            value = count.value
            if (count.data_type != 'n' or type(value) not in (int, float) or not 1 <= value <= CAPACITY
                    or value != int(value)):
                raise ValueError('Supply a literal source trial count from 1 to 1,000 for named Missouri inspection.')
            limit = int(value)
            if tuple(workbook[tab]['B3'].value for tab in ('Market_Paths', 'Random_Numbers')) != NAMED_SELECTOR_LINKS:
                raise ValueError('Use the original common market and random selector formulas for named Missouri inspection.')
        version, ledger_name = NAMED, NAMED_LEDGER
        selector = (f'{context}B8={limit},B8={limit},Market_Paths!B3={NAMED_SELECTOR},'
                    f'Random_Numbers!B3={NAMED_SELECTOR}')
    data: dict[str, object] = {
        'A1': 'Private reusable Missouri fixed trial proof', 'A2': 'Shared source SHA-256', 'B2': digest,
        'A3': 'Aged donor SHA-256', 'B3': aged_digest, 'A4': 'Receipt version', 'B4': version,
        'A5': 'Actual common path rows valid',
        'B5': (f'=IFERROR(AND({context}B5,EXACT({context}B2,"{digest}"),EXACT({context}B3,"{aged_digest}"),'
               f'EXACT({context}B4,"{version}"),{context}B6={case.identity.scenario_number},EXACT({context}B7,"{profile}"),'
               f'EXACT(B2,"{digest}"),EXACT(B3,"{aged_digest}"),EXACT(B4,"{version}"),'
               f'{selector},Market_Paths!D3=6,Market_Paths!J3="OK",E12:E16,K12:K16,'
               f'ISNUMBER(Market_Paths!F6),Market_Paths!F6=Inputs!$B$14,'
               f'{_formula_identity("Market_Paths!F6", "S12")}),FALSE())'),
        'A8': 'Largest fixed trial' if named else 'Selector', 'B8': limit,
        'A9': 'All years reconcile', 'B9': '=AND(B5,I12:I16)',
        'A11': 'Fiscal year', 'D11': 'Price index', 'E11': 'Actual common rate links',
        'I11': 'Settlement reconciles', 'J11': 'Fiscal and annual facts',
        'K11': 'Stage and sampled inputs', 'S12': formulas['F6'],
    }
    ledger = _build_ledger(case)
    ledger.update({
        'A2': 'Private five-year fixed path from the current approved market settings.',
        'A3': (f'=IF(\'{RECEIPT}\'!B9,"Verified fixed trial 1",IF({context}B5,'
               '"Withheld. Review all five fiscal years and their current market inputs.",'
               '"Select the approved Missouri scenario and fixed trial 1."))'),
        'A4': 'Select 0 to return to the plan. The approved seed and variation fields can refresh this trial.',
    })
    widths = (12, 12, 12, 17, 17, 17, 17, 17, 17, 17, 17)
    if named:
        data.update({'A10': 'Selected fixed trial', 'B10': NAMED_RECEIPT_CODE})
        ledger.update({
            'A1': 'Missouri fixed trial',
            'A3': (f'=IF(\'{RECEIPT}\'!B9,"Verified fixed trial "&{NAMED_SELECTOR},'
                   f'IF({context}B5,"Withheld. Review the five fiscal years and current market inputs.",'
                   '"Select an approved Missouri fixed trial."))'),
            'A4': f'Enter a whole trial number from 1 to {limit:,} on Risk_Trials. Choose 0 to return to the plan.',
            'L8': 'Trial', **{f'L{row}': NAMED_LEDGER_CODE for row in range(9, 14)},
        })
        widths = (*widths, 12)
    sheets = {RECEIPT: data, ledger_name: ledger}
    for index, item in enumerate(base.years):
        row, source_row = 12 + index, 7 + index
        year = item.rates.year
        refs = tuple(f'Market_Paths!{col}{source_row}' for col in ('A', 'F', 'AB'))
        _, cpi, ira = refs
        structure = ','.join(_formula_identity(ref, f'{dest}{row}', scalar_index=dest == 'H')
                             for ref, dest in zip(refs, 'FGH', strict=True))
        dependencies = ','.join(
            _formula_identity(f'Market_Paths!{src}{source_row}', f'{dest}{row}', leading_scalar_if=src in ('V', 'W'))
            for dest, src in zip('LMNOPQR', _SAMPLED_INPUTS, strict=True)
        )
        price, price_check = _price_receipt(row)
        data.update({
            f'A{row}': year, f'D{row}': price,
            f'E{row}': (f'=IFERROR(AND(COUNT({",".join(refs)})=3,{refs[0]}={year},A{row}={year},'
                        f'{cpi}>-1,{cpi}<=1,ROUND({cpi},12)>-1,{ira}>=-1,{ira}<=1,{structure}),FALSE())'),
            **{f'{col}{row}': formulas[f'{src}{source_row}']
               for col, src in zip('FGH', ('A', 'F', 'AB'), strict=True)},
            f'K{row}': f'=IFERROR(AND({dependencies}),FALSE())',
            **{f'{dest}{row}': formulas[f'{src}{source_row}']
               for dest, src in zip('LMNOPQR', _SAMPLED_INPUTS, strict=True)},
        })
        annual, data[f'I{row}'], data[f'J{row}'] = _year(case, item, index, price_check)
        if named:
            entry, calc = _sheet_names(year)
            annual[entry]['A1'] = f'Missouri fixed trial · {year} cash assumptions'
            annual[calc]['A1'] = f'Missouri fixed trial · {year} cash and tax check'
        sheets.update(annual)
    author({'order': list(sheets), 'cells': sheets, 'column_widths': {ledger_name: widths}}, output)
