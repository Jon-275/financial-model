"""Reconcile the selected Kansas trial before it can enter market results."""

from types import ModuleType

import funding_search
from kansas_annual_preview import FIRST_CASH_ROW, basis_handoff
from native_risk import _rename
import tax_policy


CHECK_COLUMN = 'CP'
_SHEET = 'Trial_Projection'
_FUNDING = 'Trial_Funding_Calc'
_ACTIVE = 'EXACT(Inputs!$B$136,"KS")'
_SELECTED_FIELDS = {
    'V': 'V', 'W': 'W', 'Y': 'Y', 'AE': 'AE', 'AI': 'AI', 'AK': 'AK',
    'AS': 'AS', 'AT': 'AT', 'AV': 'AV', 'BV': 'FedCapitalIncome', 'BW': 'ClosingFedLoss',
}


def _matches_selection(row: int) -> str:
    """Compare settled cash and tax with the actual final candidate for this year."""
    final = 1 + (row - FIRST_CASH_ROW + 1) * funding_search.ROWS
    columns = funding_search.columns(tax_policy)
    pairs = [(f'{_SHEET}!${column}${row}',
              f'{_FUNDING}!${funding_search.detail_column(columns[field])}${final}')
             for column, field in _SELECTED_FIELDS.items()]
    refs = ','.join(cell for pair in pairs for cell in pair)
    matches = ','.join(f'{displayed}={selected}' for displayed, selected in pairs)
    return f'AND(COUNT({refs})={2*len(pairs)},{matches})'


def trial_check(row: int) -> str:
    """Point the fiscal receipt to the selected year's reconciliation."""
    ref = f'{_SHEET}!${CHECK_COLUMN}${row}'
    return f'AND(ISLOGICAL({ref}),{ref}=TRUE())'


def configure(model: ModuleType, last_row: int) -> None:
    """Attest only active Kansas rows after their existing opening and path checks."""
    model.put(_SHEET, f'{CHECK_COLUMN}4', 'Kansas selected settlement verified', 'header')
    for row in range(FIRST_CASH_ROW, last_row + 1):
        cell = f'{CHECK_COLUMN}{row}'
        if cell in model.cells[_SHEET]:
            raise ValueError(f'The Kansas selected settlement overlaps {_SHEET}!{cell}.')
        basis = _rename(basis_handoff(row, trial=True))
        opening_ok = f'AND(ISLOGICAL(CN{row}),ISLOGICAL(CO{row}),CN{row}=TRUE(),CO{row}=TRUE())'
        benefit = f'AND(ISNUMBER(N{row}),N{row}>=0,AI{row}>=0,AI{row}<=0.85*N{row})'
        settlement = f'AND({_matches_selection(row)},{basis},{benefit},BY{row}=0)'
        active = f'AND({_ACTIVE},{row}-4<=Trial_Inputs!$B$70)'
        model.put(_SHEET, cell, f'=IF({active},IFERROR(IF({opening_ok},{settlement},FALSE()),FALSE()),"")', 'note')
