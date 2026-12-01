"""Price restricted 2027 Missouri resident facts under a named forecast."""

from dataclasses import dataclass, field
from decimal import Decimal

from published_tax import FEDERAL_STANDARD_DEDUCTIONS_2027

from .missouri_bracket_forecast import MissouriBracketForecast
from .missouri_tax import MissouriOwner, MissouriTaxQuote, _estimate_owner_tax, _validated_owners


@dataclass(frozen=True, slots=True)
class Missouri2027TaxForecast:
    """Keep the tax estimate with its bracket and deduction source years."""

    brackets: MissouriBracketForecast
    tax: MissouriTaxQuote
    state_limits_basis_year: int = field(default=2026, init=False)
    standard_deduction_source_year: int = field(default=2027, init=False)


def estimate_missouri_2027_tax(
    brackets: MissouriBracketForecast, filing: str, owner: MissouriOwner,
    eligible_federal_tax: float, spouse: MissouriOwner | None = None,
) -> Missouri2027TaxForecast:
    """Use the published federal deduction and hold other modeled state limits at 2026.

    The caller supplies classified full-year resident owner income and federal
    income tax after the adjustments required on the Missouri return. Public
    pension and additional state adjustment amounts are outside this forecast.
    The result is a diagnostic state income-tax quote.
    """
    if not isinstance(brackets, MissouriBracketForecast):
        raise ValueError('Supply an explicit Missouri 2027 bracket forecast.')
    owners = _validated_owners(filing, owner, spouse, eligible_federal_tax)
    if any(person.qualified_public_pension for person in owners):
        raise ValueError('The Missouri 2027 forecast requires zero public pension income.')
    if any(person.other_state_additions or person.other_state_subtractions for person in owners):
        raise ValueError('The Missouri 2027 forecast does not price additional state adjustments.')

    def owner_tax(amount: float) -> float:
        """Apply the selected forecast chart before return-level rounding."""
        return float(brackets.tax_for_owner(Decimal(str(amount))))

    tax = _estimate_owner_tax(owners, eligible_federal_tax, FEDERAL_STANDARD_DEDUCTIONS_2027[filing], owner_tax)
    return Missouri2027TaxForecast(brackets, tax)
