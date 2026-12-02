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


@dataclass(frozen=True, slots=True, kw_only=True)
class MissouriIndexedYearPolicy:
    """Name a forecast year and the published federal source behind its cumulative index."""

    state_chart: MissouriBracketForecast
    year: int
    federal_index: Decimal
    federal_source_year: int
    state_limits_basis_year: int = field(default=2026, init=False)

    def __post_init__(self) -> None:
        """Check the original state and federal sources and bounded federal index."""
        self._require_basis(Decimal('1.10'))

    def _require_basis(self, upper_index: Decimal) -> None:
        """Check the named source years and the interval allowed by this proof."""
        if not isinstance(self.state_chart, MissouriBracketForecast):
            raise ValueError('Supply the named 2027 Missouri chart forecast for the nominal state basis.')
        if type(self.year) is not int or self.year < 2028:
            raise ValueError('Supply a dated federal forecast after 2027.')
        if type(self.federal_source_year) is not int or self.federal_source_year != 2027:
            raise ValueError('The cumulative federal index requires the published 2027 source year.')
        index = self.federal_index
        if not isinstance(index, Decimal) or not index.is_finite() or not 1 <= index <= upper_index:
            raise ValueError(f'Supply a cumulative Decimal federal index from 1.00 to {upper_index}.')


@dataclass(frozen=True, slots=True)
class MissouriAgedYearPolicy(MissouriIndexedYearPolicy):
    """Opt into the restricted 2030 and 2031 aged continuation."""

    def __post_init__(self) -> None:
        """Keep the indexed source and check the separately reviewed cash years."""
        MissouriIndexedYearPolicy.__post_init__(self)
        if self.year not in (2030, 2031):
            raise ValueError('The aged forecast extension requires 2030 or 2031.')


@dataclass(frozen=True, slots=True, kw_only=True)
class Missouri2032JointPolicy(MissouriIndexedYearPolicy):
    """Name the separate forecast for the continuing retirement case at ages 68 and 69."""

    year: int = field(default=2032, init=False)

    def __post_init__(self) -> None:
        """Keep the original published federal source and a reviewed 2032 index."""
        self._require_basis(Decimal('1.20'))


@dataclass(frozen=True, slots=True, kw_only=True)
class Missouri2033JointPolicy(MissouriIndexedYearPolicy):
    """Opt in to the Joint age-69/70 taxable IRA settlement for 2033."""

    year: int = field(default=2033, init=False)

    def __post_init__(self) -> None:
        """Bind this year to the same published sources and bounded cumulative index."""
        self._require_basis(Decimal('1.20'))


@dataclass(frozen=True, slots=True, kw_only=True)
class MissouriLaterJointPolicy(MissouriIndexedYearPolicy):
    """Price the continuing Joint household from 2034 to primary age 105."""

    def __post_init__(self) -> None:
        """Use a dated forecast with enough room for long-run cumulative inflation."""
        self._require_basis(Decimal(8))
        if not 2034 <= self.year <= 2069:
            raise ValueError('Supply a Missouri Joint forecast from 2034 through 2069.')


@dataclass(frozen=True, slots=True, kw_only=True)
class MissouriLaterSinglePolicy(MissouriIndexedYearPolicy):
    """Price a continuing Single retiree with a known birth year and owned IRA."""

    birth_year: int

    def __post_init__(self) -> None:
        """Limit the forecast to a reviewed owner aged 65 through 105."""
        self._require_basis(Decimal(8))
        if (type(self.birth_year) is not int or self.birth_year < 1960
                or not 2032 <= self.year <= 2069 or not 65 <= self.age <= 105):
            raise ValueError('Supply the dated age-65 to age-105 forecast for a Missouri Single owner born from 1960.')

    @property
    def age(self) -> int:
        """Use the owner's age at the end of the tax year."""
        return self.year - self.birth_year


@dataclass(frozen=True, slots=True)
class MissouriIndexedYearTaxForecast:
    """Keep the actual cash year and the underlying dated assumptions with the quote."""

    forecast: MissouriIndexedYearPolicy
    tax: MissouriTaxQuote

    @property
    def tax_year(self) -> int:
        """Report the year settled rather than the federal source year."""
        return self.forecast.year


@dataclass(frozen=True, slots=True, kw_only=True)
class MissouriForecastCalendar:
    """Join each explicit future policy to the same 2027 published and forecast bases."""

    state_chart: MissouriBracketForecast
    forecast_years: tuple[MissouriIndexedYearPolicy, ...]

    def __post_init__(self) -> None:
        """Require reviewed policies for every year, in order, with one nominal chart."""
        if not isinstance(self.state_chart, MissouriBracketForecast):
            raise ValueError('Supply an explicit 2027 Missouri chart forecast.')
        if (not isinstance(self.forecast_years, tuple) or not self.forecast_years
                or any(not isinstance(policy, MissouriIndexedYearPolicy)
                       or isinstance(policy, (
                           MissouriAgedYearPolicy, Missouri2032JointPolicy, Missouri2033JointPolicy,
                           MissouriLaterJointPolicy, MissouriLaterSinglePolicy,
                       ))
                       for policy in self.forecast_years)):
            raise ValueError('Supply explicit future year policies for the Missouri forecast calendar.')
        prior = Decimal(1)
        for year, policy in enumerate(self.forecast_years, 2028):
            if policy.year != year:
                raise ValueError('Supply every forecast year from 2028 in order, with no gaps or duplicates.')
            if policy.state_chart != self.state_chart:
                raise ValueError('The forecast calendar must keep the same nominal 2027 Missouri chart.')
            if policy.federal_index < prior:
                raise ValueError('The cumulative federal index must stay flat or increase each year.')
            prior = policy.federal_index


MissouriIndexedForecast = Missouri2028PolicyForecast | Missouri2029PolicyForecast | MissouriIndexedYearPolicy
MissouriFundingBasis = MissouriBracketForecast | MissouriIndexedForecast


def _reviewed_senior_max_age(basis: MissouriFundingBasis) -> int:
    """Keep each later owner age tied to its separately dated forecast."""
    if isinstance(basis, MissouriLaterSinglePolicy):
        return basis.age
    if isinstance(basis, MissouriLaterJointPolicy):
        return basis.year - 1963
    if isinstance(basis, Missouri2033JointPolicy):
        return 70
    if isinstance(basis, Missouri2032JointPolicy):
        return 69
    return 68 if isinstance(basis, MissouriAgedYearPolicy) else 66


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
) -> Missouri2028TaxForecast | Missouri2029TaxForecast | MissouriIndexedYearTaxForecast:
    """Price the narrow dated settlement under a nominal state chart projection."""
    tax = _forecast_tax(
        forecast.state_chart, forecast.year, filing, owner, eligible_federal_tax, spouse, float(forecast.federal_index),
    )
    if isinstance(forecast, Missouri2028PolicyForecast):
        return Missouri2028TaxForecast(forecast, tax)
    if isinstance(forecast, Missouri2029PolicyForecast):
        return Missouri2029TaxForecast(forecast, tax)
    return MissouriIndexedYearTaxForecast(forecast, tax)
