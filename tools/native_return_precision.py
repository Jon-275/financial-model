"""Calibrate the log return scale without losing small positive variance."""

from types import ModuleType


MARKER = 'market-log1p-atanh-v1'
MARKER_CELL = 'AT16'
CONTEXT_PREFIX = 'native-risk-private-six-state-source-log1p-v1|'
WRITER_MARKER = 'retirement-risk-private-six-state-writer-log1p-v1'
MARKET = 'Market_Paths'
_HEADERS = {'AT17':'Log input','AU17':'Series factor','AV17':'Log variance'}
_CUTOFF = '0.125'


def parameter_cells(asset: int) -> dict[str,str]:
    """Write the existing basis calibration using a stable nonnegative log input."""
    row = 18+asset
    mean, deviation = f'Asset_Allocation!$B${6+asset}',f'Asset_Allocation!$C${6+asset}'
    basis, variation = 'Risk_Settings!$B$9','Risk_Settings!$B$31'
    variance = f'({deviation}/(1+{mean})*{variation})^2'
    inputs = f'IF(AND(ISNUMBER({mean}),ISNUMBER({deviation}),ISNUMBER({variation})),'
    valid = f'{inputs}AND({mean}>-1,{deviation}>=0,{variation}>=0),FALSE())'
    x, factor, log = (f'{column}{row}' for column in ('AT','AU','AV'))
    # If u=x/(2+x) and x<=1/8, then u<=1/17. The omitted positive tail
    # is at most 2*u**15/(15*(1-u*u)), below 5e-20 over this branch.
    series = '1/13'
    for divisor in (11,9,7,5,3,1):
        term = '1' if divisor == 1 else f'1/{divisor}'
        series = f'{term}+{factor}*({series})'
    # x/(1+x/2) gives 2*u without halving a very small x first.
    log1p = f'IF({x}<={_CUTOFF},{x}/(1+{x}/2)*({series}),LN(1+{x}))'
    return {
        x:f'=IF({valid},{variance}/IF({basis}=1,0.5+SQRT(0.25+{variance}),1),"")',
        factor:f'=IF(ISNUMBER({x}),IF({x}<={_CUTOFF},({x}/(2+{x}))^2,0),"")',
        log:f'=IF(ISNUMBER({x}),{log1p},"")',
        f'AR{row}':f'=IF(ISNUMBER({log}),SQRT({log}),"Review asset returns")',
        f'AS{row}':f'=IF(ISNUMBER({log}),IF({basis}=1,0,-{log}/2),"Review asset returns")',
    }


def authored_cells() -> dict[str,str]:
    """Describe every literal and protected formula for the opt-in layout."""
    cells = {MARKER_CELL:MARKER,**_HEADERS}
    for asset in range(5):
        cells.update(parameter_cells(asset))
    return cells


def configure(model: ModuleType) -> None:
    """Install the exact helper cells after verifying the reserved area is unused."""
    cells = authored_cells()
    for address in cells:
        if not address.startswith(('AR','AS')) and address in model.cells[MARKET]:
            raise ValueError(f'{MARKET}!{address} is already used by the workbook.')
    for address,value in cells.items():
        style = 'header' if address in _HEADERS else 'decimal' if value.startswith('=') else 'note'
        model.put(MARKET,address,value,style)
