"""Author whole-cent wage targets from the shared plan inputs."""

from collections.abc import Callable


def first_year_wage_cents(inputs: Callable[[int], str]) -> tuple[str, str, str]:
    """Return the household, primary and spouse wage targets in whole cents."""
    age = f'({inputs(8)}+1)'
    joint = f'EXACT({inputs(137)},"Joint")'
    household = f'IF({age}<{inputs(10)},{inputs(12)}*(1+{inputs(13)})*100,0)'
    primary = f'{household}*IF(OR(NOT({joint}),{inputs(11)}=1),1,{inputs(126)})'
    return f'ROUND({household},0)', f'ROUND({primary},0)', f'ROUND({household}-{primary},0)'
