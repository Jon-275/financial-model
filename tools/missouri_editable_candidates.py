"""Classify live projection and trial income for each Missouri funding candidate."""

from collections.abc import Callable

from missouri_editable_inputs import JOINT, active_fact
from missouri_editable_worksheet import quote_fields


def funding_fields(ref: Callable[[str], str]) -> dict[str, str]:
    """Use the same owner facts for base and market quotes.

    Annual references identify wages, benefits, deductions and portfolio income.
    Candidate references identify the draw, conversion, net federal capital line,
    taxable benefits and current premium credit. The caller writes these fields
    beside the existing federal candidate and controls when the settlement is ready.
    """
    joint = ref('MissouriJoint')
    account_primary = ref('MissouriPrimaryTraditional')
    brokerage = ref('MissouriBrokerageShare')
    other = ref('MissouriOtherShare')
    social = ref('MissouriSocialShare')
    draw = ref('MissouriTaxableDistribution')
    federal_capital = ref('FedCapitalIncome')
    primary_gain = ref('MissouriPrimaryGain')
    primary_social = ref('MissouriPrimarySocialTaxable')
    primary_ordinary = ref('MissouriPrimaryOrdinary')
    primary_other = ref('MissouriPrimaryOther')
    eligible_ira = ref('MissouriEligibleDistribution')
    fields = {
        'MissouriJoint': f'EXACT({ref("F")},"MFJ")',
        'MissouriPrimaryTraditional': f'OR(NOT({joint}),Inputs!$B$97=1)',
        'MissouriBrokerageShare': f'IF({joint},{active_fact("brokerage")},1)',
        'MissouriOtherShare': f'IF({joint},{active_fact("other")},1)',
        'MissouriSocialShare': f'IF({joint},{active_fact("social")},1)',
        'MissouriPrimaryOther': f'{ref("O")}*{other}',
        'MissouriTaxableDistribution': f'SUM({ref("W")},{ref("AA")})',
        'MissouriEligibleDistribution': f'IF({active_fact("ira_pension")}=1,{draw},0)',
        'MissouriPrimaryGain': f'{federal_capital}*{brokerage}',
        'MissouriSpouseGain': f'{federal_capital}-{primary_gain}',
        'MissouriPrimarySocialTaxable': f'{ref("AI")}*{social}',
        'MissouriSpouseSocialTaxable': f'{ref("AI")}-{primary_social}',
        'MissouriPrimaryOrdinary': (
            f'IF({joint},{ref("BT")},{ref("I")})-IF({account_primary},{ref("J")},0)'
            f'-IF(OR(NOT({joint}),Inputs!$B$121=1),{ref("K")},0)+IF({account_primary},{draw},0)'
            f'+{primary_other}+{ref("AC")}*{brokerage}'
        ),
        'MissouriPrimaryFederalAgi': f'SUM({primary_ordinary},{primary_gain},{primary_social})+{ref("AF")}*{brokerage}',
        'MissouriSpouseFederalAgi': f'{ref("AK")}-{ref("MissouriPrimaryFederalAgi")}',
        'MissouriPrimaryPrivatePension': (
            f'{primary_other}*{active_fact("primary_pension")}+IF({account_primary},{eligible_ira},0)'
        ),
        'MissouriSpousePrivatePension': (
            f'IF({joint},({ref("O")}-{primary_other})*{active_fact("spouse_pension")}'
            f'+IF({account_primary},0,{eligible_ira}),0)'
        ),
    }
    aliases = {
        'Year': ref('B'), 'Joint': joint, 'Standard': ref('AL'),
        'FederalTax': f'SUM({ref("AN")},{ref("AO")},{ref("AQ")})', 'PremiumCredit': ref('PremiumCredit'),
        'PrimaryAge': ref('C'), 'SpouseAge': f'IF({joint},{ref("D")},0)',
        'PrimaryAgi': ref('MissouriPrimaryFederalAgi'), 'SpouseAgi': ref('MissouriSpouseFederalAgi'),
        'PrimaryGain': primary_gain, 'SpouseGain': ref('MissouriSpouseGain'),
        'PrimarySocial': primary_social, 'SpouseSocial': ref('MissouriSpouseSocialTaxable'),
        # The plan models age-based retirement benefits and the listed
        # Missouri pension facts. It has no disability or other state adjustments.
        'PrimaryPublic': '0', 'SpousePublic': '0',
        'PrimarySocialDisability': 'FALSE()', 'SpouseSocialDisability': 'FALSE()',
        'PrimaryStateAdditions': '0', 'SpouseStateAdditions': '0',
        'PrimaryStateSubtractions': '0', 'SpouseStateSubtractions': '0',
        'PrimaryPrivate': ref('MissouriPrimaryPrivatePension'), 'SpousePrivate': ref('MissouriSpousePrivatePension'),
    }

    def tax_ref(key: str) -> str:
        """Bind the shared tax worksheet to this draw's classified owner facts."""
        return aliases[key] if key in aliases else ref(key)

    fields.update(quote_fields(tax_ref))
    # A Joint plan can switch to Single in the federal projection. The
    # original owner pension shares do not identify the survivor’s pension.
    annual_profile = ref('F')
    supported_profile = f'IF({JOINT},{joint},EXACT({annual_profile},"Single"))'
    for key in ('MissouriTaxable', 'MissouriTax'):
        fields[key] = f'IF({supported_profile},{fields[key]},NA())'
    return fields
