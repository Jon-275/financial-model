"""Independently price common fixed selector 1 and author its gated worksheet check."""

from contextlib import closing
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from openpyxl import load_workbook

from author_model import author
from missouri_market_path import (
    MissouriMarketCase, MissouriMarketClose, MissouriMarketPath, MissouriMarketResult, MissouriMarketYear,
)
from missouri_worksheet import _FINE, _INDEXED_FEDERAL, _calculation_cells
from native_capture import CAPACITY
from package_model import paths, read, x
from published_tax import FEDERAL_STANDARD_DEDUCTIONS_2027
from risk_engine.missouri_bracket_forecast import MissouriBracketForecast
from risk_engine.missouri_tax_forecast import MissouriFundingBasis


RECEIPT = 'Missouri Trial Receipt'
CONTEXT = 'Missouri Path Context'
LEDGER = 'Missouri Fixed Trial 1'
CALIBRATION = 'private-mo-fixed-trial-calibration-v1'
INSPECTION = 'private-mo-fixed-trial-inspection-v1'
_GRID = Decimal('.000000000001')
_ROW_COUNT = 5
REUSABLE = 'private-mo-reusable-fixed-trial-v1'
_SAMPLED_INPUTS = ('D', 'E', 'V', 'W', 'X', 'Y', 'Z')


NAMED = 'private-mo-named-fixed-trial-v1'
NAMED_LEDGER = 'Missouri Fixed Trial'
NAMED_SELECTOR = 'Risk_Trials!$B$3'
NAMED_RECEIPT_CODE = f'=IF(B5,{NAMED_SELECTOR},0)'
NAMED_LEDGER_CODE = f'=IF(\'{RECEIPT}\'!B9,{NAMED_SELECTOR},"")'
NAMED_SELECTOR_LINKS = (
    f'={NAMED_SELECTOR}',
    f'=IF(AND(Risk_Trials!B3>=1,Risk_Trials!B3<={2 * CAPACITY}),MOD(Risk_Trials!B3-1,{CAPACITY})+1,1)',
)


def _rate(value: object) -> Decimal:
    """Convert an actual numeric worksheet rate to the bridge's 12-place grid."""
    if type(value) not in (int, float):
        raise ValueError('Recalculate the real numeric rates on Market_Paths.')
    number = Decimal(str(value))
    if not number.is_finite() or not -1 <= number <= 1:
        raise ValueError('The selected market rate is outside the approved Missouri range.')
    return number.quantize(_GRID, rounding=ROUND_HALF_UP)


def read_common_missouri_trial1(
    case: MissouriMarketCase, calibrated: Path, aged_digest: str,
) -> MissouriMarketPath:
    """Read the actual cached path and verify the generator-only approval."""
    with closing(load_workbook(calibrated, read_only=True, data_only=True, keep_links=False)) as book:
        path, context, risk = (book[name] for name in ('Market_Paths', CONTEXT, 'Risk_Data'))
        identity = case.identity
        if (context['B2'].value != identity.source_sha256 or context['B3'].value != aged_digest
                or context['B4'].value != CALIBRATION or context['B5'].value is not True
                or context['B6'].value != identity.scenario_number
                or context['B7'].value != ('Single' if identity.filing == 'Single' else 'Joint')
                or context['B8'].value != 1 or path['B3'].value != 1 or path['D3'].value != 6
                or path['J3'].value != 'OK' or path['A6'].value != 2026
                or risk['Z2'].value != CALIBRATION or risk['Z6'].value is not None
                or book['Risk_Trials']['C7'].value != 0 or book['Trial_Inputs']['B70'].value != 0):
            raise ValueError('Use a recalculated fixed selector 1 calibration of the exact approved Missouri source.')
        rows = tuple(MissouriMarketYear(
            path[f'A{row}'].value, _rate(path[f'AB{row}'].value), _rate(path[f'F{row}'].value),
        ) for row in range(7, 7 + _ROW_COUNT))
    return MissouriMarketPath(identity, rows)


def _raw_path_formulas(
    payload: bytes, *, columns: tuple[str, ...] = ('A', 'F', 'AB'), opening: tuple[str, ...] = (),
    periods: int = _ROW_COUNT,
) -> dict[str, str]:
    """Capture the original common year and rate expressions for edit detection."""
    references = {f'{column}{row}' for column in columns for row in range(7, 7 + periods)} | set(opening)
    with ZipFile(BytesIO(payload)) as archive:
        market = read(archive, paths(archive)['Market_Paths'])
        raw = {cell.get('r'): cell.findtext(x('f')) for cell in market.iter(x('c')) if cell.get('r') in references}
    if set(raw) != references or any(not expression for expression in raw.values()):
        raise ValueError('The shared source lacks the reviewed common market expressions.')
    return {address: expression.replace(' ', '').replace(';', ',').replace("'", '').upper()
            for address, expression in raw.items()}


def _formula_identity(
    reference: str, stored: str, *, scalar_index: bool = False, leading_scalar_if: bool = False,
    sheets: tuple[str, ...] = ('INPUTS', 'RISK_SETTINGS', 'ASSET_ALLOCATION'),
) -> str:
    """Match original formula structure independently of common displayed separators."""
    actual = f'MID(_xlfn.FORMULATEXT({reference}),2,8192)'
    canonical = f'UPPER(SUBSTITUTE(SUBSTITUTE(SUBSTITUTE({actual}," ",""),";",","),"\'",""))'
    for sheet in sheets:
        canonical = f'SUBSTITUTE({canonical},"${sheet}.","{sheet}!")'
    if scalar_index:
        # Excel displays implicit intersection for the shared return's scalar INDEX lookups.
        canonical = f'SUBSTITUTE({canonical},"@INDEX(","INDEX(")'
    exact = f'EXACT({canonical},{stored})'
    if leading_scalar_if:
        # Two sampled-return formulas can return a scalar range lookup from a branch.
        return f'OR({exact},AND(LEFT({stored},3)="IF(",EXACT({canonical},"@"&{stored})))'
    return exact


def _sheet_names(year: int) -> tuple[str, str]:
    """Use separate internal sheets for the annual trial amounts and quotes."""
    return f'MO Trial {year} Inputs', f'MO Trial {year} Calc'


def _amount(ref: str, expected: Decimal | float | int, factor: int, tolerance: int = 0) -> str:
    """Compare exact cents or independently priced tax and cash at their fine precision."""
    rounded = int((Decimal(str(expected)) * factor).to_integral_value(rounding=ROUND_HALF_UP))
    return f'ABS({ref}-({rounded}))<={tolerance}' if tolerance else f'{ref}={rounded}'


def _annual(
    case: MissouriMarketCase, result: MissouriMarketClose, policy: MissouriFundingBasis, index: int,
    *, automatic_search: str | None = None,
) -> tuple[dict[str, object], dict[str, object], str]:
    """Independently reprice the captured owner draw, then check the entire closing."""
    annual = result.settlement
    year = result.rates.year
    entry_name, calc_name = _sheet_names(year)
    previous = _sheet_names(year - 1)[1] if index else None
    ref = f"'{entry_name}'!"
    raw = f"'{calc_name}'!"
    prior = f"'{previous}'!"
    price = f"'{RECEIPT}'!D{12 + index}"
    rate = f'ROUND(Market_Paths!AB{7 + index},12)'
    profile = 'Single' if annual.opening.filing == 'Single' else 'Joint'
    period = case._periods[index]
    quote = annual.funding.quote
    inputs: dict[str, object] = {
        'A1': f'Missouri fixed trial 1 · {year} cash assumptions',
        'B4': year, 'B5': profile, 'B7': case.traditional_owner, 'B16': period.payroll,
        'B17': f'={prior}B34/{_FINE}' if index else annual.opening.cash,
        'B18': f'={prior}B35/{_FINE}' if index else annual.opening.tax_payable,
        'B19': f'={prior}C35/{_FINE}' if index else annual.opening.bills_payable,
        'B20': f'=ROUND({period.spending:f}*{price},2)+ROUND({period.one_time:f}*{price},2)+SUM(B39:C39)',
        **{f'{col}{row}': 0 for col in 'BC' for row in (10, 11, 12, 13, 14, 39, 40)},
    }
    for col, owned, draw, cost in zip('BC'[:len(quote.draws)], annual.opening.owners, quote.draws, period.healthcare, strict=True):
        inputs.update({
            f'{col}10': owned.age, f'{col}11': draw.income.federal_ordinary_before_social_security,
            f'{col}12': f'={prior}{col}80/100' if index else owned.balance,
            f'{col}13': f'=MIN({col}12,{period.access:f})' if owned.owner_number == case.traditional_owner else 0,
            f'{col}14': Decimal(str(draw.withdrawal)), f'{col}39': cost, f'{col}40': int(draw.income.age >= 65),
        })
    chart = policy if isinstance(policy, MissouriBracketForecast) else policy.state_chart
    calc = _calculation_cells(
        chart, case_sheet=entry_name, opening_sheet=previous, age65_review=True,
        automatic=automatic_search is not None, search_sheet=automatic_search or '',
    )
    original = f"'{_sheet_names(2027)[1]}'!"
    federal_index = Decimal(1) if isinstance(policy, MissouriBracketForecast) else policy.federal_index
    if index:
        for address in _INDEXED_FEDERAL:
            calc[address] = f'=ROUND({original}{address}*{federal_index:f},0)'
    joint = f'{ref}B5="Joint"'
    aged = f'SUM({ref}B40:C40)'
    addition = {f'{col}71': int(Decimal(FEDERAL_STANDARD_DEDUCTIONS_2027[status][1] * 100) * federal_index)
                for col, status in zip('BC', ('MFJ', 'Single'), strict=True)}
    calc.update({
        'A1': f'Missouri fixed trial 1 · {year} cash and tax check',
        'B2': f'=IF(\'{RECEIPT}\'!B5,"Ready","Withheld")',
        'B9': f'=IF({joint},B42+B71*{aged},C42+C71*{ref}B40)',
        'B10': '=MAX(0,B8-B9-B72)', 'B72': f'={aged}*600000' if year == 2028 else 0,
        **addition,
        **{f'{col}80': f'=IF(B2="Ready",IF({ref}B7={owner},ROUND({col}39*(1+{rate}),0),{col}39),0)'
           for owner, col in enumerate('BC', 1)},
    })
    checks = [
        f'{raw}B2="Ready"', f'{raw}B37={year + 1}', f'{ref}B4={year}', f'EXACT({ref}B5,"{profile}")',
        f'{ref}B7={case.traditional_owner}', f'ROUND({ref}B20*100,0)={annual.bills_due_cents}',
        _amount(f'ROUND({ref}B16*1000000,0)', quote.federal_payroll_tax, 1_000_000),
    ]
    for col, owned, end, post, account, medical in zip(
        'BC'[:len(quote.draws)], annual.opening.owners, annual.next_opening.owners, result.closing.owners,
        quote.draws, period.healthcare, strict=True,
    ):
        checks.extend((
            _amount(f'{raw}{col}6', owned.balance, 100), _amount(f'{raw}{col}7', account.withdrawal, 100),
            _amount(f'{raw}{col}39', end.balance, 100), _amount(f'{raw}{col}80', post.balance, 100),
            _amount(f'ROUND({ref}{col}13*100,0)', account.accessible_balance, 100), f'{raw}{col}38={post.age}',
            _amount(f'ROUND({ref}{col}11*100,0)', account.income.federal_ordinary_before_social_security, 100),
            _amount(f'ROUND({ref}{col}39*100,0)', medical, 100), f'{ref}{col}40={int(account.income.age >= 65)}',
        ))
    for address, amount in (
        ('B26', quote.cash_tax_due), ('B30', annual.prior_tax_paid), ('B31', annual.current_tax_paid),
        ('B32', annual.prior_bills_paid), ('B33', annual.current_bills_paid),
        ('B34', result.closing.cash), ('B35', result.closing.tax_payable), ('C35', result.closing.bills_payable),
    ):
        checks.append(_amount(f'{raw}{address}', amount, _FINE, 1000))
    for address, amount, scale in (('B9', quote.missouri.tax.standard_deduction, 100),
                                   ('B72', quote.enhanced_senior_deduction, 100),
                                   ('B13', quote.eligible_federal_income_tax, 10_000)):
        checks.append(_amount(f'{raw}{address}', amount, scale))
    checks.append(_amount(f'SUM({raw}B25:C25)', quote.missouri.tax.total_tax, _FINE, 1000))
    checks.append(_amount(f'{ref}B17*{_FINE}', annual.opening.cash, _FINE, 1000))
    checks.append(_amount(f'{ref}B18*{_FINE}', annual.opening.tax_payable, _FINE, 1000))
    checks.append(_amount(f'{ref}B19*{_FINE}', annual.opening.bills_payable, _FINE, 1000))
    return inputs, calc, f'=IFERROR(AND({",".join(checks)}),FALSE())'


def _build_ledger(case: MissouriMarketCase) -> dict[str, object]:
    """Display the entire fixed trial only when the all-years check passes."""
    verified = f"'{RECEIPT}'!B9"
    active = f"'{CONTEXT}'!B5"
    cells: dict[str, object] = {
        'A1': 'Missouri fixed trial 1', 'A2': 'Private reviewed path for 2027–2031.',
        'A3': f'=IF({verified},"Verified fixed trial 1",IF({active},'
              '"Withheld. Reprice the changed path or restore its evidence.","Select the reviewed Missouri fixed trial 1."))',
        'A4': 'Select 0 to return to the plan. A changed assumption requires a new review.',
        'A5': 'Inflation adjusts spending first. Return applies to the remaining IRA after funding.',
    }
    titles = ('Year', 'Inflation', 'IRA return', 'Opening IRA', 'Withdrawal', 'Current tax', 'Bills paid',
              'Closing IRA', 'Closing cash', 'Unpaid tax', 'Unpaid bills')
    cells.update({f'{col}8': value for col, value in zip('ABCDEFGHIJK', titles, strict=True)})
    owner = 'BC'[case.traditional_owner - 1]
    for index in range(_ROW_COUNT):
        row = 9 + index
        calc = f"'{_sheet_names(2027 + index)[1]}'!"
        market = 'Market_Paths!'
        values = (f'{market}A{7 + index}', f'ROUND({market}F{7 + index},12)', f'ROUND({market}AB{7 + index},12)',
                  f'{calc}{owner}6/100', f'{calc}{owner}7/100', f'{calc}B26/{_FINE}',
                  f'SUM({calc}B32:B33)/{_FINE}', f'{calc}{owner}80/100',
                  f'{calc}B34/{_FINE}', f'{calc}B35/{_FINE}', f'{calc}C35/{_FINE}')
        for col, value in zip('ABCDEFGHIJK', values, strict=True):
            cells[f'{col}{row}'] = f'=IF({verified},{value},"")'
    return cells


def author_missouri_trial1(
    case: MissouriMarketCase, source: Path, aged: Path, calibrated: Path, output: Path,
) -> MissouriMarketResult:
    """Author the sealed donor for the approved private fixed-trial inspection mount."""
    if output.suffix != '.xlsx' or output.exists():
        raise ValueError('Use a separate new macro-free .xlsx for fixed trial evidence.')
    payload = source.read_bytes()
    digest, aged_digest = sha256(payload).hexdigest(), sha256(aged.read_bytes()).hexdigest()
    if digest != case.identity.source_sha256:
        raise ValueError('Use the exact approved shared source bytes for the trial evidence.')
    formulas = _raw_path_formulas(payload)
    from missouri_fixed_batch import verify_missouri_fixed_calibration

    result = verify_missouri_fixed_calibration(case, source, aged, calibrated, approved_aged_sha256=aged_digest)
    data: dict[str, object] = {
        'A1': 'Independent Missouri fixed path proof', 'A2': 'Shared source SHA-256', 'B2': digest,
        'A3': 'Aged donor SHA-256', 'B3': aged_digest, 'A4': 'Inspection stage', 'B4': INSPECTION,
        'A5': 'All path rows match', 'A8': 'Selector', 'B8': 1,
        'A9': 'All annual cash and tax results match', 'B9': '=AND(B5,I12:I16)',
        'A10': 'Path source controls and independently selected quote checks follow.',
        'A11': 'Year', 'B11': 'Inflation', 'C11': 'Net IRA return', 'D11': 'Price index',
        'E11': 'Market row match', 'F11': 'Year expression', 'G11': 'Inflation expression',
        'H11': 'Return expression', 'I11': 'Annual reconciliation',
    }
    context = f"'{CONTEXT}'!"
    identity = case.identity
    profile = 'Single' if identity.filing == 'Single' else 'Joint'
    data['B5'] = (f'=IFERROR(AND({context}B5,EXACT({context}B2,"{digest}"),EXACT({context}B3,"{aged_digest}"),'
                  f'EXACT({context}B4,"{INSPECTION}"),EXACT(B2,"{digest}"),EXACT(B3,"{aged_digest}"),EXACT(B4,"{INSPECTION}"),'
                  f'{context}B6={identity.scenario_number},EXACT({context}B7,"{profile}"),{context}B8=1,'
                  'Market_Paths!B3=1,Market_Paths!D3=6,Market_Paths!J3="OK",E12:E16),FALSE())')
    sheets = {RECEIPT: data, LEDGER: _build_ledger(case)}
    for index, (item, period) in enumerate(zip(result.years, case._periods, strict=True)):
        row, source_row = 12 + index, 7 + index
        values = item.rates
        refs = tuple(f'Market_Paths!{col}{source_row}' for col in ('A', 'F', 'AB'))
        structure = ','.join(_formula_identity(ref, f'{dest}{row}', scalar_index=dest == 'H')
                             for ref, dest in zip(refs, 'FGH', strict=True))
        previous = '1' if not index else f'D{row - 1}'
        data.update({
            f'A{row}': values.year, f'B{row}': values.inflation, f'C{row}': values.traditional_return,
            f'D{row}': f'=IF(B5,{previous}*(1+ROUND({refs[1]},12)),0)',
            f'E{row}': (f'=IFERROR(AND(COUNT({",".join(refs)})=3,{refs[0]}={values.year},A{row}={values.year},'
                        f'ROUND({refs[1]},12)={values.inflation:f},B{row}={values.inflation:f},'
                        f'ROUND({refs[2]},12)={values.traditional_return:f},C{row}={values.traditional_return:f},'
                        f'{structure}),FALSE())'),
            **{f'{col}{row}': formulas[f'{src}{source_row}']
               for col, src in zip('FGH', ('A', 'F', 'AB'), strict=True)},
        })
        entries, calculation, check = _annual(case, item, period.policy, index)
        data[f'I{row}'] = check
        entry, calc = _sheet_names(values.year)
        sheets.update({entry: entries, calc: calculation})
    author({'order': list(sheets), 'cells': sheets, 'column_widths': {
        LEDGER: (12, 12, 12, 17, 17, 17, 17, 17, 17, 17, 17),
    }}, output)
    return result
