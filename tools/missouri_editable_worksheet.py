"""Author a Missouri tax quote from the current worksheet funding candidate."""

from collections.abc import Callable
from risk_engine.missouri_editable_tax import MISSOURI_PLAN_CHART
from risk_engine.missouri_tax import (
    _BASE_TAX, _FEDERAL_DEDUCTION_BOUNDS, _FEDERAL_DEDUCTION_RATES, _PRIVATE_PENSION_CAP,
    _PRIVATE_PENSION_COMBINED_LIMIT, _PRIVATE_PENSION_SINGLE_LIMIT, _TAX_RATES, _UPPER_TAX_BOUNDS,
)


SHEET = 'Missouri_Policy'
VERSION = 'missouri-editable-policy-v1'
_POLICY = f"'{SHEET}'!"
OWNER_QUOTE_FIELDS = (
    'Age', 'Agi', 'Gain', 'Social', 'SocialDisability', 'StateAdditions', 'StateSubtractions', 'Public', 'Private',
)


def policy_cells() -> dict[str, str | float]:
    """Return shared amounts, rates and source years for both calculation lanes."""
    forecast = MISSOURI_PLAN_CHART
    cells = {
        'A2': 'Missouri income tax policy', 'B2': VERSION,
        'A6': 'Bracket year', 'B6': 2026, 'C6': forecast.year,
        'A7': 'Source', 'B7': 'https://dor.mo.gov/forms/MO-1040ES_2026.pdf',
        'C7': '2027 estimate from 2026 rates and CPI-U. Later years hold these amounts.',
        'A8': 'October 2025 CPI-U assumption', 'C8': float(forecast.assumed_october_2025_cpi),
        'A9': 'Upper limit', 'B9': 'Lower limit', 'C9': 'Base tax', 'D9': 'Rate',
        'E9': 'Forecast upper limit', 'F9': 'Forecast lower limit', 'G9': 'Forecast base tax', 'H9': 'Forecast rate',
        'J9': 'AGI through', 'K9': 'Federal tax deduction rate',
        'J16': 'Single federal tax deduction cap', 'K16': 5000,
        'J17': 'Joint federal tax deduction cap', 'K17': 10000,
        'J18': 'Single private pension deduction phaseout starts', 'K18': _PRIVATE_PENSION_SINGLE_LIMIT,
        'J19': 'Joint private pension deduction phaseout starts', 'K19': _PRIVATE_PENSION_COMBINED_LIMIT,
        'J20': 'Private pension deduction cap per owner', 'K20': _PRIVATE_PENSION_CAP,
        'J21': '2026 public pension deduction cap per owner', 'K21': 48_967,
        'J22': 'Social Security exemption starting age', 'K22': 62,
        'J23': 'Combined return instructions', 'K23': 'https://dor.mo.gov/forms/MO-1040%20Instructions_2025.pdf',
    }
    for start, bounds, base, rates in (
        ('ABCD', _UPPER_TAX_BOUNDS, _BASE_TAX, _TAX_RATES),
        ('EFGH', forecast.upper_bounds, forecast.base_tax, forecast.rates),
    ):
        for band, (lower, tax, rate) in enumerate(zip((0, *bounds), base, rates, strict=True)):
            row = 10 + band
            if band < len(bounds):
                cells[f'{start[0]}{row}'] = bounds[band]
            for col, value in zip(start[1:], (lower, tax, float(rate)), strict=True):
                cells[f'{col}{row}'] = value
    for band, rate in enumerate(_FEDERAL_DEDUCTION_RATES):
        row = 10 + band
        if band < len(_FEDERAL_DEDUCTION_BOUNDS):
            cells[f'J{row}'] = _FEDERAL_DEDUCTION_BOUNDS[band]
        cells[f'K{row}'] = rate
    return cells


def _band(amount: str, column: str) -> str:
    """Compare numeric amounts directly and retain inclusive bracket ceilings."""
    return f'SUMPRODUCT(--({_POLICY}${column}$10:${column}$16<{amount}))+1'


def _rate_tax(amount: str, band: str, columns: str) -> str:
    """Apply the worksheet chart's rounded base in the selected band."""
    lower, base, slope = [f'INDEX({_POLICY}${col}$10:${col}$17,{band})' for col in columns]
    return f'{base}+({amount}-{lower})*{slope}'


def quote_fields(ref: Callable[[str], str]) -> dict[str, str]:
    """Price one Single or Joint draw from the candidate's classified federal facts.

    Supply each field in OWNER_QUOTE_FIELDS for Primary and Spouse. Ages are whole years.
    Federal AGI includes the candidate draw and taxable Social Security. `SocialDisability`
    is a Boolean for each owner. `StateAdditions` and `StateSubtractions` are separate
    nonnegative amounts. A Single return supplies zeros and FALSE() for the spouse.
    Supply the applicable standard deduction and Chapter 1 tax including AMT before the net
    premium tax credit. Public pensions use the published 2026 policy. Intermediate keys
    are emitted in dependency order and use the same address mapper.
    """
    year, joint = ref('Year'), ref('Joint')
    published = f'{year}={_POLICY}$B$6'
    agi = ref('MissouriAgi')
    income = {
        'MissouriFederalAgi': f'SUM({ref("PrimaryAgi")},{ref("SpouseAgi")})',
        'MissouriNetGain': f'MAX(0,SUM({ref("PrimaryGain")},{ref("SpouseGain")}))',
        'MissouriPositiveGain': f'MAX(0,{ref("PrimaryGain")})+MAX(0,{ref("SpouseGain")})',
    }
    for owner in ('Primary', 'Spouse'):
        facts = {field: ref(f'{owner}{field}') for field in OWNER_QUOTE_FIELDS}
        positive_gain = f'MAX(0,{facts["Gain"]})'
        gain_adjustment = f'IF({ref("MissouriPositiveGain")}=0,0,{positive_gain}*{ref("MissouriNetGain")}/{ref("MissouriPositiveGain")})'
        income[f'Missouri{owner}Agi'] = (
            f'MAX(0,MIN({ref("MissouriFederalAgi")},{facts["Agi"]}))+{facts["StateAdditions"]}'
            f'-{facts["StateSubtractions"]}-{gain_adjustment}'
        )
        income[f'Missouri{owner}Social'] = (
            f'IF(OR({facts["Age"]}>={_POLICY}$K$22,{facts["SocialDisability"]}),{facts["Social"]},0)'
        )
    income.update({
        'MissouriAgi': f'SUM({ref("MissouriPrimaryAgi")},{ref("MissouriSpouseAgi")})',
        'MissouriFederalDeduction': (
            f'MIN(IF({joint},{_POLICY}$K$17,{_POLICY}$K$16),MAX(0,{ref("FederalTax")}-{ref("PremiumCredit")})'
            f'*INDEX({_POLICY}$K$10:$K$14,SUMPRODUCT(--({_POLICY}$J$10:$J$13<{agi}))+1))'
        ),
        'MissouriPrivateSubtraction': (
            f'MAX(0,MIN({_POLICY}$K$20,{ref("PrimaryPrivate")})+MIN({_POLICY}$K$20,{ref("SpousePrivate")})'
            f'-MAX(0,{agi}-SUM({ref("PrimarySocial")},{ref("SpouseSocial")})'
            f'-IF({joint},{_POLICY}$K$19,{_POLICY}$K$18)))'
        ),
    })
    income['MissouriPublicSubtraction'] = (
        f'MAX(0,MIN({_POLICY}$K$21,{ref("PrimaryPublic")})-{ref("MissouriPrimarySocial")})'
        f'+MAX(0,MIN({_POLICY}$K$21,{ref("SpousePublic")})-{ref("MissouriSpouseSocial")})'
    )
    taxable = ref('MissouriTaxable')
    income['MissouriTaxable'] = (
        f'MAX(0,{agi}-SUM({ref("MissouriPrimarySocial")},{ref("MissouriSpouseSocial")},'
        f'{ref("MissouriPrivateSubtraction")},{ref("MissouriPublicSubtraction")},{ref("MissouriFederalDeduction")},'
        f'{ref("Standard")}))'
    )
    income['MissouriPrimaryTaxable'] = (
        f'IF({joint},IF({agi}>0,{taxable}*MIN(100,MAX(0,ROUND(100*{ref("MissouriPrimaryAgi")}/{agi},0)))/100,0),{taxable})'
    )
    income['MissouriSpouseTaxable'] = f'{taxable}-{ref("MissouriPrimaryTaxable")}'
    for owner in ('Primary', 'Spouse'):
        amount, band = ref(f'Missouri{owner}Taxable'), ref(f'Missouri{owner}Band')
        income[f'Missouri{owner}Band'] = f'IF({published},{_band(amount, "A")},{_band(amount, "E")})'
        income[f'Missouri{owner}Tax'] = f'IF({published},{_rate_tax(amount, band, "BCD")},{_rate_tax(amount, band, "FGH")})'
    income['MissouriTax'] = f'SUM({ref("MissouriPrimaryTax")},{ref("MissouriSpouseTax")})'
    return income
