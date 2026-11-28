"""Apply current eligibility rules to bounded California planning examples."""

from calendar import isleap
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction


@dataclass(frozen=True)
class HomeFacts:
    """Represent one calendar-year household with a supported dependent child."""

    year: int
    residency: str
    relationship: str
    dependent_confirmed: bool
    days_main_home: int
    home_cost: Decimal
    taxpayer_cost: Decimal
    marital_history: str
    spouse_death_year: int | None = None
    could_file_joint_in_death_year: bool | None = None


def eligibility(facts: HomeFacts) -> frozenset[str]:
    """Return verified elections from the narrow case, without choosing a return."""
    if type(facts.year) is not int or not 2025 <= facts.year <= 2029:
        raise ValueError('Use a year covered by the eligibility reference cases.')
    if facts.residency != 'full-year US and CA':
        raise ValueError('Use a full-year US and California resident.')
    if facts.relationship not in {'birth child', 'adopted child', 'stepchild'}:
        raise ValueError('Use a birth child, adopted child or stepchild.')
    if facts.dependent_confirmed is not True:
        raise ValueError('Confirm the child is an eligible dependent without special exceptions.')
    days = 365 + isleap(facts.year)
    if type(facts.days_main_home) is not int or not 0 <= facts.days_main_home <= days:
        raise ValueError('Enter the number of days the home counted as the child’s main home.')
    if any(not isinstance(cost, Decimal) or not cost.is_finite()
           for cost in (facts.home_cost, facts.taxpayer_cost)):
        raise ValueError('Use finite decimal home costs.')
    if not 0 < facts.home_cost or not 0 <= facts.taxpayer_cost <= facts.home_cost:
        raise ValueError('Use a positive total cost and a taxpayer share within it.')
    if facts.marital_history == 'never married':
        if facts.spouse_death_year is not None or facts.could_file_joint_in_death_year is not None:
            raise ValueError('Death-year facts conflict with a never-married taxpayer.')
    elif facts.marital_history == 'widowed and unmarried':
        if (type(facts.spouse_death_year) is not int or not 1900 <= facts.spouse_death_year <= facts.year
                or type(facts.could_file_joint_in_death_year) is not bool):
            raise ValueError('Enter the spouse’s death year and confirm death-year joint eligibility.')
        if facts.spouse_death_year == facts.year:
            return frozenset({'MFJ'} if facts.could_file_joint_in_death_year else ())
    else:
        raise ValueError('Use a never-married taxpayer or a survivor who remained unmarried.')
    if 2 * Fraction(facts.taxpayer_cost) <= Fraction(facts.home_cost):
        return frozenset()
    if (facts.spouse_death_year is not None and facts.year - facts.spouse_death_year <= 2
            and facts.could_file_joint_in_death_year and facts.days_main_home == days):
        return frozenset({'QSS'})
    if facts.days_main_home * 2 > days:
        return frozenset({'HOH'})
    return frozenset()
