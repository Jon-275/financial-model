"""Physical cell contract for the protected Missouri retirement receipt."""

RETIREMENT_VERSION = 'private-mo-live-retirement-trial-v1'
RETIREMENT_RECEIPT = 'Missouri Retirement Receipt'
CAPTURE_FIRST_COL = 11
CAPTURE_FIRST_ROW = 9
AUX_COLUMNS = ('Living costs after cut', 'One-time costs', 'Gross medical', 'IRA accessible')
BODY_COLUMNS = (
    'Trial ID', 'Random trial ID', 'Fiscal year', 'Inflation', 'Traditional return',
    *(f'RNG word {draw}' for draw in range(1, 7)),
    'Owner 1 opening age', 'Owner 2 opening age', 'Owner 1 opening IRA cents', 'Owner 2 opening IRA cents',
    'Owner 1 IRA draw cents', 'Owner 2 IRA draw cents', 'Owner 1 closing IRA cents', 'Owner 2 closing IRA cents',
    'Ordinary income cents', 'Current bills due cents', 'Living cost cut cents', 'Price index',
    'Opening cash', 'Opening tax due', 'Opening bills due', 'Federal income tax', 'Federal payroll tax',
    'Missouri owner 1 tax', 'Missouri owner 2 tax', 'Current tax due',
    'Prior tax paid', 'Current tax paid', 'Prior bills paid', 'Current bills paid',
    'Closing cash', 'Closing tax due', 'Closing bills due',
)
