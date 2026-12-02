"""Compile a standalone, portable proof of the split Missouri cash arithmetic."""

from collections.abc import Mapping
from pathlib import Path

from author_model import author
from risk_engine.missouri_exact_cash import CashAmount, ExactCashCase, ExactTaxQuote, FINE_PER_CENT, settle_quoted_draw


_QuoteCase = tuple[ExactCashCase, int, ExactTaxQuote]
_Cell = str | int
_Columns = tuple[str, str]


def _normalize(cents: str, fine: str) -> _Columns:
    """Carry or borrow only between the two bounded integer columns."""
    return f'{cents}+INT(({fine})/{FINE_PER_CENT})', f'MOD({fine},{FINE_PER_CENT})'


def _guard(cell: str, value: _Cell) -> str:
    """Require a literal amount or provenance field identical to the approved case."""
    formula = f'NOT(_xlfn.ISFORMULA({cell}))'
    if isinstance(value, str):
        return f'AND({formula},ISTEXT({cell}),EXACT({cell},"{value}"))'
    return f'AND({formula},ISNUMBER({cell}),{cell}={value})'


def _put_pair(cells: dict[str, _Cell], row: int, pair: _Columns, columns: _Columns = ('B', 'C')) -> None:
    """Expose both amount columns together only for the complete approved case."""
    for column, formula in zip(columns, pair, strict=True):
        cells[f'{column}{row}'] = f'=IF($B$2="Ready",{formula},"")'


def _sum_amounts(rows: tuple[int, ...]) -> _Columns:
    """Add same-column integers before normalizing the fine remainder."""
    return _normalize(*(('+'.join(f'{column}{row}' for row in rows)) for column in ('B', 'C')))


def _case_cells(case: ExactCashCase, draw_cents: int, quote: ExactTaxQuote) -> dict[str, _Cell]:
    """Author separate cash, authoritative basis and lexicographic payment arithmetic."""
    settle_quoted_draw(case, draw_cents, quote)
    literals: dict[str, _Cell] = {
        'B4': case.year, 'B5': case.owner_number, 'B6': case.filing, 'B7': case.policy_id, 'B8': case.sha256,
        'B9': quote.evidence_id, 'B22': quote.year, 'B23': quote.policy_id, 'B24': quote.draw_cents,
        'B25': case.tax_facts_sha256,
        'B26': quote.case_sha256,
    }
    cells: dict[str, _Cell] = {
        'A1': 'Missouri exact cash proof',
        'A2': 'Approved prepared cash and tax amounts',
        'A3': 'Fictional proof. Each remainder unit is $0.00000000001.',
        'A4': 'Cash year', 'A5': 'Traditional account owner', 'A6': 'Filing profile',
        'A7': 'Tax basis', 'A8': 'Opening facts SHA-256', 'A9': 'Reviewed quote evidence',
        'B10': 'Floor cents', 'C10': 'Remainder',
        'A22': 'Quoted cash year', 'A23': 'Quoted basis', 'A24': 'Quoted draw in cents',
        'A25': 'Upstream tax facts SHA-256',
        'A26': 'Quoted opening facts SHA-256',
        'A29': 'Cash settlement', 'B29': 'Floor cents', 'C29': 'Remainder',
        'E29': 'Cash remaining cents', 'F29': 'Remaining remainder',
        'A30': 'Available cash after draw', 'A31': 'Current tax due',
        'A40': 'Closing cash', 'A41': 'Closing traditional balance in cents', 'A42': 'All obligations paid',
        'A43': 'Closing unpaid tax', 'A44': 'Closing unpaid bills',
    }
    for row, label, amount in (
        (11, 'Opening cash', case.opening_cash),
        (12, 'Ordinary cash income', case.ordinary_cash),
        (13, 'Opening traditional balance', CashAmount(case.traditional_open_cents, 0)),
        (14, 'Accessible traditional balance', CashAmount(case.traditional_access_cents, 0)),
        (15, 'Proposed traditional draw', CashAmount(draw_cents, 0)),
        (16, 'Prior tax due', case.prior_tax),
        (17, 'Prior bills due', case.prior_bills),
        (18, 'Current bills due', case.current_bills),
        (19, 'Quoted federal tax', quote.federal),
        (20, 'Quoted state tax', quote.state),
        (21, 'Quoted federal payroll tax', quote.payroll),
    ):
        cells[f'A{row}'] = label
        literals[f'B{row}'], literals[f'C{row}'] = amount.cents, amount.remainder
    controls = ','.join(_guard(address, amount) for address, amount in literals.items())
    cells.update(literals)
    cells['B2'] = (f'=IFERROR(IF(AND({controls},B4=B22,EXACT(B7,B23),B15=B24,EXACT(B8,B26),'
                   'B15<=B14,B14<=B13),"Ready","Withheld"),"Withheld")')
    cells.update(cash_payment_cells())
    return cells


def cash_payment_cells() -> dict[str, _Cell]:
    """Compile the exact payment order and closing amounts from checked split inputs."""
    cells: dict[str, _Cell] = {}
    _put_pair(cells, 30, _sum_amounts((11, 12, 15)))
    _put_pair(cells, 31, _sum_amounts((19, 20, 21)))
    available = ('B30', 'C30')
    for row, (label, due) in enumerate(
        (('Prior tax', 16), ('Current tax', 31), ('Prior bills', 17), ('Current bills', 18)), 32,
    ):
        ac, ar = available
        dc, dr = f'B{due}', f'C{due}'
        less = f'OR({ac}<{dc},AND({ac}={dc},{ar}<{dr}))'
        paid = (f'IF({less},{ac},{dc})', f'IF({less},{ar},{dr})')
        cells[f'A{row}'] = f'{label} paid'
        cells[f'A{row + 4}'] = f'{label} unpaid'
        _put_pair(cells, row, paid)
        _put_pair(cells, row, _normalize(f'{ac}-B{row}', f'{ar}-C{row}'), ('E', 'F'))
        _put_pair(cells, row + 4, _normalize(f'{dc}-B{row}', f'{dr}-C{row}'))
        available = f'E{row}', f'F{row}'
    _put_pair(cells, 40, available)
    cells['B41'] = '=IF($B$2="Ready",B13-B15,"")'
    cells['B42'] = '=IF($B$2="Ready",SUM(B36:C39)=0,"")'
    _put_pair(cells, 43, _sum_amounts((36, 37)))
    _put_pair(cells, 44, _sum_amounts((38, 39)))
    return cells


def build_missouri_exact_cash_workbook(destination: Path, cases: Mapping[str, _QuoteCase]) -> None:
    """Build a macro-free proof with one ready-or-withheld sheet per authorized proposal."""
    if destination.suffix != '.xlsx' or destination.exists():
        raise ValueError('Use a new macro-free .xlsx destination for the Missouri exact cash proof.')
    if not cases or any(not name or len(name) > 31 or any(char in name for char in '[]:*?/\\') for name in cases):
        raise ValueError('Supply Excel sheet names for at least one independently authorized proposal.')
    if len({name.casefold() for name in cases}) != len(cases):
        raise ValueError('Excel sheet names must be unique regardless of case.')
    cells = {name: _case_cells(*proposal) for name, proposal in cases.items()}
    widths = (42, 26, 22, 3, 24, 24)
    author({'order': list(cells), 'cells': cells, 'column_widths': dict.fromkeys(cells, widths)}, destination)
