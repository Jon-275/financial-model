"""Price Missouri in the shared candidate rows, every year, from the household's own figures.

Missouri joins the state quote like Kansas: its entry fills the state AGI, taxable income
and income tax slots of one candidate. The other slots are declared zeros.

Rules (sources in ``risk_engine.missouri_tax``):

- Missouri AGI is federal AGI less the net capital gain subtraction. There are no other
  additions or subtractions in the shared model.
- Each owner subtracts their taxable Social Security at 62 or older. Traditional IRA
  draws, not conversions, are the private pension subtraction, capped per owner and
  phased out above the household limit. There is no public pension input.
- The federal tax deduction applies the AGI band rate to ordinary, capital gain and AMT
  tax less the premium tax credit, capped for Single and Joint returns.
- The standard deduction is the federal one, with the age amounts and without the
  separate senior deduction.
- A Joint return splits taxable income by the primary owner's whole-percent share of
  Missouri AGI and prices each part on the chart.

Owner allocation on a Joint return: wages follow the projection's owner wage split, and
401(k) deferrals and HSA contributions follow the same split. Traditional draws and
conversions belong to the account owner (Inputs B97). Social Security, other taxable
income, interest, dividends and capital income are split equally, as the Missouri
instructions direct for joint income.

Charts: 2027 uses the CPI forecast of the published 2026 chart. Later years index the
2027 chart by the workbook's modeled inflation, as the statute indexes the brackets.
Funding rows start in 2027; an earlier year gives #N/A rather than a guessed chart. The deduction bands, caps and pension limits are not indexed.
"""

from __future__ import annotations

from collections.abc import Callable

from risk_engine.missouri_bracket_forecast import MISSOURI_PLAN_CHART
from risk_engine.missouri_tax import (
    _FEDERAL_DEDUCTION_BOUNDS, _FEDERAL_DEDUCTION_RATES, _PRIVATE_PENSION_CAP,
    _PRIVATE_PENSION_COMBINED_LIMIT, _PRIVATE_PENSION_SINGLE_LIMIT,
)
from state_policy import MISSOURI_POLICY


VERSION = MISSOURI_POLICY.version
SOCIAL_SECURITY_AGE = 62
_SINGLE_DEDUCTION_CAP, _JOINT_DEDUCTION_CAP = 5_000, 10_000
_INFLATION = 'Inputs!$B$14'
_ACCOUNT_OWNER = 'Inputs!$B$97'


def _array(values: tuple[float, ...]) -> str:
    """Write an Excel array constant."""
    return '{' + ','.join(f'{value:g}' for value in values) + '}'


def chart_tax(amount: str, bounds: tuple[int, ...], base: tuple[int, ...], rates: tuple[float, ...]) -> str:
    """Price one owner's taxable amount on a chart with inclusive band ceilings."""
    band = f'(SUMPRODUCT(--({_array(bounds)}<{amount}))+1)'
    lower = f'INDEX({_array((0, *bounds))},{band})'
    return f'(INDEX({_array(base)},{band})+INDEX({_array(rates)},{band})*({amount}-{lower}))'


def owner_tax(amount: str, index: str, inflation: str = _INFLATION) -> str:
    """Price one owner on the 2027 chart, scaled by modeled inflation in later years."""
    chart = MISSOURI_PLAN_CHART
    forecast = (chart.upper_bounds, chart.base_tax, tuple(float(rate) for rate in chart.rates))
    scale = f'(({index})/(1+{inflation}))'
    return f'{scale}*{chart_tax(f"({amount})/{scale}", *forecast)}'


def _primary_federal(p: Callable[[str], str], account_owner: str) -> str:
    """Return the primary owner's share of federal AGI before the capital gain subtraction."""
    capital = p('FedCapitalIncome')
    wages = f'IF({p("I")}>0,{p("BT")}/{p("I")},0)'
    return (f'({p("BT")}-({p("J")}+{p("K")})*{wages}+IF({account_owner}=1,{p("W")}+{p("AA")},0)'
            f'+({p("O")}+{p("AC")}+{p("AF")}+{p("AI")}+{capital})/2)')


def _primary_agi(p: Callable[[str], str], account_owner: str) -> str:
    """Return the primary owner's Missouri AGI on a Joint return."""
    return f'MAX(0,MIN({p("AK")},{_primary_federal(p, account_owner)}))-MAX(0,{p("FedCapitalIncome")})/2'


def state_agi(p: Callable[[str], str], single: str, account_owner: str = _ACCOUNT_OWNER) -> str:
    """Return Missouri AGI: federal AGI less the capital gain subtraction, split by owner on a Joint return."""
    federal_agi, gain = p('AK'), f'MAX(0,{p("FedCapitalIncome")})'
    spouse = f'MAX(0,MIN({federal_agi},{federal_agi}-{_primary_federal(p, account_owner)}))-{gain}/2'
    return f'IF({single},MAX(0,{federal_agi})-{gain},{_primary_agi(p, account_owner)}+{spouse})'


def owner_share(p: Callable[[str], str], single: str, account_owner: str = _ACCOUNT_OWNER) -> str:
    """Return the primary owner's whole-percent share of Missouri AGI (100 on a Single return)."""
    agi = p('CaAgi')
    return f'IF({single},100,IF({agi}>0,MIN(100,MAX(0,ROUND(100*({_primary_agi(p, account_owner)})/{agi},0))),0))'


def quote_fields(p: Callable[[str], str], single: str, *, inflation: str = _INFLATION,
                 account_owner: str = _ACCOUNT_OWNER) -> dict[str, str]:
    """Return the Missouri state AGI, taxable income and income tax for one candidate.

    ``p`` resolves a candidate or projection key to a parenthesized reference, and
    ``single`` is the candidate's Single-filing test. ``inflation`` and ``account_owner``
    default to the Inputs cells.
    """
    agi = p('CaAgi')
    social = (f'IF({single},{p("AI")}*--({p("C")}>={SOCIAL_SECURITY_AGE}),'
              f'{p("AI")}/2*(--({p("C")}>={SOCIAL_SECURITY_AGE})+--({p("D")}>={SOCIAL_SECURITY_AGE})))')
    limit = f'IF({single},{_PRIVATE_PENSION_SINGLE_LIMIT},{_PRIVATE_PENSION_COMBINED_LIMIT})'
    private = f'MAX(0,MIN({_PRIVATE_PENSION_CAP},{p("W")})-MAX(0,{agi}-{p("AI")}-{limit}))'
    rate = f'INDEX({_array(_FEDERAL_DEDUCTION_RATES)},SUMPRODUCT(--({_array(_FEDERAL_DEDUCTION_BOUNDS)}<{agi}))+1)'
    federal_tax = f'MAX(0,{p("AN")}+{p("AO")}+{p("AQ")}-{p("PremiumCredit")})'
    deduction = f'MIN(IF({single},{_SINGLE_DEDUCTION_CAP},{_JOINT_DEDUCTION_CAP}),{federal_tax}*{rate})'
    taxable = p('AS')
    first = f'({taxable}*{owner_share(p, single, account_owner)}/100)'
    year, index = p('B'), p('H')
    return {
        'CaAgi': state_agi(p, single, account_owner),
        'AS': f'MAX(0,{agi}-{social}-{private}-{deduction}-{p("AL")})',
        'AT': (f'IF({year}<{MISSOURI_PLAN_CHART.year},NA(),'
               f'{owner_tax(first, index, inflation)}+{owner_tax(f"({taxable}-{first})", index, inflation)})'),
    }
