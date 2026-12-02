"""Price restricted Missouri resident facts under named annual forecasts."""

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
    tax_year: int = field(default=2027, init=False)


@dataclass(frozen=True, slots=True, kw_only=True)
class Missouri2028PolicyForecast:
    """Hold state chart values nominally and index the published 2027 federal schedule."""

    state_chart: MissouriBracketForecast
    federal_index: Decimal
    year: int = field(default=2028, init=False)
    state_limits_basis_year: int = field(default=2026, init=False)
    federal_source_year: int = field(default=2027, init=False)

    def __post_init__(self) -> None:
        """Keep the one admitted state basis and bound the dated federal forecast."""
        if not isinstance(self.state_chart, MissouriBracketForecast):
            raise ValueError('The 2028 Missouri forecast requires its explicit 2027 state chart basis.')
        index = self.federal_index
        if not isinstance(index, Decimal) or not index.is_finite() or not 1 <= index <= Decimal('1.10'):
            raise ValueError('Supply a Decimal 2028 federal index from 1.00 to 1.10.')


@dataclass(frozen=True, slots=True)
class Missouri2028TaxForecast:
    """Record the applied 2028 forecast separately from its source years."""

    forecast: Missouri2028PolicyForecast
    tax: MissouriTaxQuote
    tax_year: int = field(default=2028, init=False)


@dataclass(frozen=True, slots=True, kw_only=True)
class Missouri2029PolicyForecast:
    """Keep the same nominal state chart and require a new cumulative federal index."""

    prior: Missouri2028PolicyForecast
    federal_index: Decimal
    year: int = field(default=2029, init=False)
    state_limits_basis_year: int = field(default=2026, init=False)
    federal_source_year: int = field(default=2027, init=False)

    def __post_init__(self) -> None:
        """Require a continuous, explicitly bounded policy sequence."""
        if not isinstance(self.prior, Missouri2028PolicyForecast):
            raise ValueError('The 2029 Missouri forecast requires its explicit 2028 policy.')
        index = self.federal_index
        if (not isinstance(index, Decimal) or not index.is_finite()
                or not self.prior.federal_index <= index <= Decimal('1.10')):
            raise ValueError('Supply a 2029 federal index from the 2028 index through 1.10.')

    @property
    def state_chart(self) -> MissouriBracketForecast:
        """Carry the original named state chart without reindexing or changing its source."""
        return self.prior.state_chart


@dataclass(frozen=True, slots=True)
class Missouri2029TaxForecast:
    """Record the 2029 estimate and its separate federal and state sources."""

    forecast: Missouri2029PolicyForecast
    tax: MissouriTaxQuote
    tax_year: int = field(default=2029, init=False)


MissouriIndexedForecast = Missouri2028PolicyForecast | Missouri2029PolicyForecast
MissouriFundingBasis = MissouriBracketForecast | MissouriIndexedForecast


def _forecast_tax(
    brackets: MissouriBracketForecast, year: int, filing: str, owner: MissouriOwner,
    eligible_federal_tax: float, spouse: MissouriOwner | None, federal_index: float,
) -> MissouriTaxQuote:
    """Apply the same state allocation and nominal limits with the dated federal deduction."""
    owners = _validated_owners(filing, owner, spouse, eligible_federal_tax)
    if any(person.qualified_public_pension for person in owners):
        raise ValueError(f'The Missouri {year} forecast requires zero public pension income.')
    if any(person.other_state_additions or person.other_state_subtractions for person in owners):
        raise ValueError(f'The Missouri {year} forecast does not price additional state adjustments.')

    def owner_tax(amount: float) -> float:
        """Apply the selected forecast chart before return-level rounding."""
        return float(brackets.tax_for_owner(Decimal(str(amount))))

    base, additional = FEDERAL_STANDARD_DEDUCTIONS_2027[filing]
    return _estimate_owner_tax(owners, eligible_federal_tax, (base * federal_index, additional * federal_index), owner_tax)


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
    tax = _forecast_tax(brackets, 2027, filing, owner, eligible_federal_tax, spouse, 1)
    return Missouri2027TaxForecast(brackets, tax)


def _estimate_missouri_indexed_tax(
    forecast: MissouriIndexedForecast, filing: str, owner: MissouriOwner,
    eligible_federal_tax: float, spouse: MissouriOwner | None = None,
) -> Missouri2028TaxForecast | Missouri2029TaxForecast:
    """Price the narrow dated settlement under a nominal state chart projection."""
    tax = _forecast_tax(
        forecast.state_chart, forecast.year, filing, owner, eligible_federal_tax, spouse, float(forecast.federal_index),
    )
    if isinstance(forecast, Missouri2028PolicyForecast):
        return Missouri2028TaxForecast(forecast, tax)
    return Missouri2029TaxForecast(forecast, tax)
