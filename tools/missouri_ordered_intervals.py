"""Certify tax intervals once and reselect a whole-cent draw when budgets change."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from decimal import Decimal
from functools import lru_cache
from itertools import pairwise

from missouri_worksheet import _FINE, _FIRST_CANDIDATE_ROW, _LIMIT, _candidate_cells, _search_cells
from risk_engine.missouri_annual import MissouriAnnualSettlement
from risk_engine.missouri_bracket_forecast import MissouriBracketForecast
from risk_engine.missouri_exact_cash import FINE_PER_CENT, MAX_COMPONENT_CENTS
from risk_engine.missouri_funding import MissouriFundingInputs, MissouriOwnerFundingQuote, _quote_missouri_forecast_owner_draws
from risk_engine.missouri_joint_cash import _joint_spans
from risk_engine.missouri_single_cash import _cash_spans
from risk_engine.missouri_tax_forecast import MissouriFundingBasis
from risk_engine.tax import TaxTables


Span = tuple[int, int]


@dataclass(frozen=True, slots=True)
class _OrderedIntervalPricing:
    """Keep the certified ranges with the exact pricing that produced them."""

    spans: tuple[Span, ...]
    quote: Callable[[int], MissouriOwnerFundingQuote]


def certify_ordered_intervals(
    basis: MissouriFundingBasis, tables: TaxTables, annual: MissouriAnnualSettlement, capacity: int,
) -> tuple[Span, ...]:
    """Cover the full authorized draw range for the ordered case's sole account owner."""
    return _ordered_interval_pricing(basis, tables, annual, capacity).spans


def _ordered_interval_pricing(
    basis: MissouriFundingBasis, tables: TaxTables, annual: MissouriAnnualSettlement, capacity: int,
    *, confirmed_senior_owners: tuple[int, ...] = (),
) -> _OrderedIntervalPricing:
    """Certify the known ordinary-income intervals with the caller's confirmed owners."""
    funding = annual.funding
    ordinary = Decimal(annual.ordinary_income_cents).scaleb(-2)
    if type(capacity) is not int or capacity < 0 or annual.ordinary_income_cents + capacity > _LIMIT * 100:
        raise ValueError('Income plus certified access must fit the $75,000 cash limit.')
    lower = annual.minimum_draw_cents
    if not 0 <= lower <= capacity:
        raise ValueError('The certified range must include the required draw.')
    if (capacity and annual.ordinary_income_cents
            or any(owner.accessible_balance and owner.owner_number != funding.first_owner for owner in funding.quote.draws)):
        raise ValueError('The certified ordered range requires one eligible retirement account and no wages while drawing.')
    income = MissouriFundingInputs(
        ordinary_income=float(ordinary), payroll_tax=funding.quote.federal_payroll_tax,
        full_year_missouri_resident=True, standard_deduction=True, unsupported_items=(),
        confirmed_senior_owners=confirmed_senior_owners,
    )
    draws = tuple(replace(owner, opening_balance=max(owner.opening_balance, capacity / 100)
                          if owner.owner_number == funding.first_owner else owner.opening_balance,
                          accessible_balance=capacity / 100 if owner.owner_number == funding.first_owner else 0,
                          withdrawal=0) for owner in funding.quote.draws)
    chart = basis if isinstance(basis, MissouriBracketForecast) else basis.state_chart
    filing = annual.opening.filing

    @lru_cache(maxsize=1024)
    def quote(cents: int) -> MissouriOwnerFundingQuote:
        """Use the same classified taxes as the independent interval solver."""
        actual = tuple(replace(draw, withdrawal=cents / 100) if draw.owner_number == funding.first_owner else draw
                       for draw in draws)
        return _quote_missouri_forecast_owner_draws(basis, filing, tables, income, actual)

    spans = (_cash_spans(chart, float(ordinary), capacity, quote) if filing == 'Single'
             else _joint_spans(chart, capacity, capacity, quote))
    # Isolate one cent on either side of an independent cut. Within this scope
    # a binary tie in state taxable income or rounded owner share can move a
    # cut by at most one cent relative to the worksheet's exact integer calculation.
    cuts = {lower, capacity + 1}
    for lo, hi in spans:
        cuts.update(cut for bound in (lo, hi) for cut in (bound - 1, bound, bound + 1)
                    if lower <= cut <= capacity + 1)
    spans = tuple((lo, hi - 1) for lo, hi in pairwise(sorted(cuts)))
    return _OrderedIntervalPricing(spans, quote)


def interval_search_cells(
    case_sheet: str, calculation_sheet: str, spans: tuple[Span, ...],
    *, age65_review: bool = False, split_obligations: bool = False, minimum_cents: str | None = None,
    verify_selected_minimum: bool = True,
) -> tuple[dict[str, object], dict[str, int]]:
    """Quote clipped endpoints and bisect only the earliest funded interval."""
    if minimum_cents is not None and not split_obligations:
        raise ValueError('A live minimum withdrawal requires the exact split-cash search.')
    first = _FIRST_CANDIDATE_ROW
    last = first + len(spans) - 1
    capacity = spans[-1][1]
    minimum = spans[0][0]
    case, basis = f"'{case_sheet}'!", f"'{calculation_sheet}'!"
    cells = _search_cells(case_sheet=case_sheet, calculation_sheet=calculation_sheet, max_cents=0)
    lower, upper = f'U{first}:U{last}', f'A{first}:A{last}'
    margins, funded = f'S{first}:S{last}', f'W{first}:W{last}'
    final = last + max(1, capacity.bit_length()) + 1
    cells.update({
        'A1': 'Certified withdrawal intervals',
        'A2': 'Quote each eligible interval end. Search within the first interval that covers the bills.',
        'B3': f'=IF({basis}B2<>"Ready",{basis}B2,IF(OR(B6<{minimum},B6>{capacity}),"Access exceeds the certified range",'
              f'IF(MAX(R{first}:R{last})+I6>{_LIMIT * _FINE},"Keep obligations within $75,000","Ready")))',
        'B4': f'=IF(B3<>"Ready","",IF(H4>0,U{final},INDEX({upper},I4)))',
        'H4': f'=IF(B3="Ready",IFERROR(MATCH(1,{funded},0),0),0)',
        'I4': f'=IF(B3="Ready",MATCH(MAX({margins}),{margins},0),0)',
        'B7': '=IF(B3<>"Ready","",IF(H4>0,"First funded draw","Least unpaid amount"))',
        'U8': 'First cent', 'V8': 'Last cent', 'W8': 'Funded',
    })
    controls: dict[str, int] = {}
    for row, (lo, hi) in enumerate(spans, first):
        controls[f'V{row}'] = hi
        if minimum_cents is None:
            controls[f'U{row}'] = lo
        else:
            controls[f'AB{row}'] = lo
            cells[f'U{row}'] = f'=IF(ISNUMBER($J$6),MAX($J$6,AB{row}),$B$6+1)'
        cells.update({
            f'A{row}': f'=MIN($B$6,V{row})',
            f'W{row}': f'=IF(AND(ISNUMBER(S{row}),S{row}>=0),1,0)',
            **_candidate_cells(row, case, basis, f'U{row}<=A{row}', age65_review=age65_review),
        })
    cells.update(controls)
    for row in range(last + 1, final):
        if row == last + 1:
            low, high = f'INDEX({lower},$H$4)', f'INDEX({upper},$H$4)'
        else:
            low = f'IF(S{row - 1}>=0,U{row - 1},A{row - 1}+1)'
            high = f'IF(S{row - 1}>=0,A{row - 1},V{row - 1})'
        cells.update({
            f'U{row}': f'=IF($H$4>0,{low},0)',
            f'V{row}': f'=IF($H$4>0,{high},0)',
            f'A{row}': f'=QUOTIENT(U{row}+V{row},2)',
            **_candidate_cells(row, case, basis, '$H$4>0', age65_review=age65_review),
        })
    cells.update({
        f'U{final}': f'=IF($H$4>0,IF(S{final - 1}>=0,U{final - 1},A{final - 1}+1),0)',
        f'A{final}': 'Selected first funded cent',
    })
    if age65_review:
        selected = final + 2
        cells.update({
            f'A{selected}': '=IF(B3="Ready",B4,0)',
            **_candidate_cells(selected, case, basis, '$B$3="Ready"', age65_review=True),
            'J4': f'=R{selected}', 'K4': f'=S{selected}',
            'J5': 'Selected tax (fine units)', 'K5': 'Selected margin (fine units)',
        })
    if split_obligations:
        _split_margins(cells, basis, first, last, final, selected if age65_review else None,
                       live_minimum=minimum_cents is not None, verify_selected_minimum=verify_selected_minimum)
    if minimum_cents is not None:
        cells['J6'] = '=' + minimum_cents
        cells['J7'] = 'Required withdrawal in cents'
        cells['AB8'] = 'Certified interval start'
        ready = str(cells['B3'])[1:]
        cells['B3'] = (f'=IFERROR(IF(AND(_xlfn.ISFORMULA(J6),ISNUMBER(J6),J6={minimum_cents},'
                       f'J6=INT(J6),J6>=0,J6<=B6),{ready},'
                       '"Review required withdrawal"),"Review required withdrawal")')
    return cells, controls


def _split_margins(
    cells: dict[str, object], basis: str, first: int, last: int, final: int, selected: int | None,
    *, live_minimum: bool = False, verify_selected_minimum: bool = True,
) -> None:
    """Rank wide obligations without combining whole cents and fractional cash."""
    scale = FINE_PER_CENT
    cents, rest, rank = f'S{first}:S{last}', f'X{first}:X{last}', f'Y{last}'
    limits = {'H6': MAX_COMPONENT_CENTS, 'I6': MAX_COMPONENT_CENTS, 'H7': scale - 1, 'I7': scale - 1}
    checks = ','.join(f'ISNUMBER({ref}),{ref}=INT({ref}),{ref}>=0,{ref}<={top}' for ref, top in limits.items())
    choice = f'IF(H4>0,U{final},INDEX(A{first}:A{last},I4))'
    eligible = (f'SUMPRODUCT(--(U{first}:U{last}<=A{first}:A{last}))' if live_minimum else
                f'COUNTIF(U{first}:U{last},"<="&B6)')
    check_bounds = live_minimum and verify_selected_minimum
    live_bounds = f'IF(I4>0,AND(ISNUMBER({choice}),{choice}>=J6,{choice}<=B6),FALSE()),' if check_bounds else ''
    quoted = (f'AND(B3="Ready",I4>0,{live_bounds}COUNT({cents})={eligible},'
              f'OR(H4=0,COUNT(S{last + 1}:S{final - 1})={final - last - 1}))')
    cells.update({
        'B3': (
            f'=IFERROR(IF({basis}B2<>"Ready",{basis}B2,IF(OR(B6<U{first},B6>V{last}),"Access exceeds the certified range",'
            f'IF(AND({checks}),"Ready","Review exact cash and obligations"))),"Review exact cash and obligations")'
        ),
        'H5': 'Opening cash, floor cents and remainder', 'H6': '', 'H7': '',
        'I5': 'Prior obligations and current bills, floor cents and remainder', 'I6': '', 'I7': '',
        f'S{first - 1}': 'Margin floor cents', f'X{first - 1}': 'Margin fractional units',
        f'Y{first - 1}': 'Best priced endpoint so far',
        'I4': f'=IF(B3="Ready",{rank},0)',
        'Z3': f'={quoted}',
        'B4': f'=IF(Z3,{choice},"")',
        'B7': '=IF(Z3,IF(H4>0,"First funded draw","Least unpaid amount"),"")',
    })
    for address in ('C4', 'D4', 'E4'):
        cells[address] = str(cells[address]).replace('B3="Ready"', 'Z3')
    rows = list(range(first, final))
    if selected is not None:
        rows.append(selected)
        repriced = (f'IF(H4>0,S{selected}>=0,AND(S{selected}=INDEX({cents},I4),'
                    f'X{selected}=INDEX({rest},I4)))')
        cells.update({
            'Z4': f'={quoted}',
            'Z3': f'=IFERROR(IF(Z4,AND(ISNUMBER(S{selected}),{repriced}),FALSE()),FALSE())',
            'J4': f'=IF(Z3,R{selected},"")', 'K4': f'=IF(Z3,S{selected},"")', 'L4': f'=IF(Z3,X{selected},"")',
            'K5': 'Selected margin floor cents', 'L5': 'Selected margin fractional units',
            f'A{selected}': f'=IF(Z4,{choice},0)',
        })
    for row in rows:
        payable = f'R{row}'
        gate = '$Z$4' if row == selected else '$B$3="Ready"'
        ready = (
            f'IFERROR(AND({gate},ISNUMBER({payable}),{payable}>=0,{payable}=INT({payable}),'
            f'{payable}<={_LIMIT * _FINE}),FALSE())'
        )
        fractions = f'$H$7-MOD({payable},{scale})-$I$7'
        cells[f'S{row}'] = f'=IF({ready},E{row}+$H$6-INT({payable}/{scale})-$I$6+INT(({fractions})/{scale}),"")'
        cells[f'X{row}'] = f'=IF({ready},MOD({fractions},{scale}),"")'
        if row > last:
            continue
        previous = '0' if row == first else f'Y{row - 1}'
        index = row - first + 1
        best_cents = f'INDEX($S${first}:$S${last},{previous})'
        best_rest = f'INDEX($X${first}:$X${last},{previous})'
        better = f'OR(S{row}>{best_cents},AND(S{row}={best_cents},X{row}>{best_rest}))'
        cells[f'Y{row}'] = f'=IF(NOT(ISNUMBER(S{row})),{previous},IF({previous}=0,{index},IF({better},{index},{previous})))'
