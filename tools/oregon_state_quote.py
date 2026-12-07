"""Author the existing dated Oregon tax for one shared funding candidate."""

from collections.abc import Callable
from dataclasses import dataclass

from oregon_candidate_worksheet import candidate_formulas
from oregon_ira_credit_worksheet import CREDIT_KEY, candidate_credit


INTERMEDIATE_FIELDS = {
    'OregonDeduction': 'standard_deduction', 'OregonFederal': 'eligible_federal_tax',
    'OregonSubtraction': 'federal_subtraction', 'OregonGross': 'gross_oregon_tax',
    'OregonExemption': 'exemption_credit',
}


@dataclass(frozen=True, slots=True)
class OregonWorksheetInputs:
    """Resolve the Oregon selector and the admitted schedule for one year."""

    year: int
    active: str
    schedule: Callable[[str], str]
    marketplace: bool = False
    ira_credit: bool = False


def quote_fields(policy: OregonWorksheetInputs, ref: Callable[[str], str]) -> dict[str, str]:
    """Price state tax from the candidate's federal and healthcare inputs."""
    inputs = {
        'federal_agi': ref('AK'), 'federal_income_tax': ref('AN') + '+' + ref('AQ'),
        'filing': ref('F'), 'primary_age': ref('C'), 'spouse_age': ref('D'),
        'primary_blind': 'FALSE()', 'spouse_blind': 'FALSE()',
        # Federal AGI still controls the subtraction and exemption tiers.
        'oregon_agi': f'({ref("AK")})-({ref("AI")})', 'oregon_tax': ref('AT'), 'taxable_income': ref('AS'),
        'standard_deduction': ref('OregonDeduction'), 'eligible_federal_tax': ref('OregonFederal'),
        'federal_subtraction': ref('OregonSubtraction'), 'gross_oregon_tax': ref('OregonGross'),
        'exemption_credit': ref('OregonExemption'),
    }
    if policy.marketplace:
        inputs['allowable_aca'] = ref('PremiumCredit')
    quote = candidate_formulas(lambda key: inputs.get(key, '0'), validate=False, schedule_ref=policy.schedule)
    fields = {
        **{key: quote[field] for key, field in INTERMEDIATE_FIELDS.items()},
        'AS': quote['taxable_income'], 'AT': quote['oregon_tax'],
    }
    if policy.ira_credit:
        fields[CREDIT_KEY] = candidate_credit(policy.year, ref, quote['oregon_tax'])
        fields['AT'] = f'MAX(0,{quote["oregon_tax"]}-{ref(CREDIT_KEY)})'
    return fields
