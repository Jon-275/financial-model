"""Resolve dated Oregon assumptions for active and stress projection years."""

from dataclasses import dataclass, field
from decimal import Decimal
from hashlib import sha256
import json

from .oregon_indexed_forecast import OregonIndexedIncomeForecast
from .oregon_tax import (
    OregonIncomeBasis, OregonPayrollForecast, _EMPLOYEE_PAYROLL_RULES, _PAID_LEAVE_MAX_RATE,
    _PAID_LEAVE_TOTAL_RATE, _STATEWIDE_TRANSIT_RATE, _amount,
)
from .tax import YearTax


_SCHEMA = 'oregon-policy-calendar-v1'
_BASE_YEAR = 2027
_NOMINAL_INCOME_SOURCE_YEAR = 2026
_NOMINAL_INCOME_SOURCE = 'https://www.oregonlegislature.gov/lro/Documents/Basic%20Facts%202026.pdf'
_PAYROLL_SOURCES = (
    'https://www.oregon.gov/employ/Businesses/Pages/Current-Tax-Rate.aspx',
    'https://www.oregon.gov/DCBS/reports/cost/Documents/3256-WCD-DO-rate-postcard-notice-2027.pdf',
)
_TRANSIT_SOURCE = 'https://www.oregon.gov/dor/programs/businesses/pages/statewide-transit-tax.aspx'


def _source(value: str | None, label: str) -> str:
    """Require a nonempty source or a description of the planning assumption."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'Oregon {label} requires an explicit source or assumption.')
    return value.strip()


def _decimal_text(value: Decimal) -> str:
    """Canonicalize an index without rounding it to the active Decimal precision."""
    text = format(value, 'f')
    return text.rstrip('0').rstrip('.') if '.' in text else text


@dataclass(frozen=True, slots=True, kw_only=True)
class OregonCalendarYear:
    """Record the source and inputs for one Oregon tax year.

    Use only the year for the reviewed 2027 basis. From 2028 onward, supply a
    September–August CPI-U average, a Paid Leave rate as a fraction of wages,
    and a total assessment in dollars per hour before the employee share.
    The source note can describe an assumption when actual rates are unknown.
    """

    year: int
    cpi_u_average: Decimal | None = None
    cpi_observed_through_year: int | None = None
    cpi_source: str | None = None
    paid_leave_total_rate: float | None = None
    statewide_hours_rate: float | None = None
    payroll_source: str | None = None
    payroll_source_year: int | None = None
    income_forecast: OregonIndexedIncomeForecast | None = field(init=False, default=None)

    def __post_init__(self) -> None:
        """Validate dates and compile the future state income schedule once."""
        if type(self.year) is not int or self.year < _BASE_YEAR:
            raise ValueError('An Oregon policy year must be 2027 or later.')
        if self.year == _BASE_YEAR:
            assumptions = (self.cpi_u_average, self.cpi_observed_through_year, self.cpi_source,
                           self.paid_leave_total_rate, self.statewide_hours_rate,
                           self.payroll_source, self.payroll_source_year)
            if any(value is not None for value in assumptions):
                raise ValueError('Oregon 2027 uses the reviewed nominal income basis and published payroll rates.')
            return

        if not isinstance(self.cpi_u_average, Decimal):
            raise ValueError('An Oregon CPI-U forecast requires an explicit Decimal average.')
        if type(self.cpi_observed_through_year) is not int:
            raise ValueError('An Oregon CPI-U forecast requires the observation year.')
        forecast = OregonIndexedIncomeForecast(year=self.year, observed_through_year=self.cpi_observed_through_year,
                                               cpi_u_average=self.cpi_u_average)
        cpi_source = _source(self.cpi_source, 'CPI provenance')
        payroll_source = _source(self.payroll_source, 'payroll provenance')
        if type(self.payroll_source_year) is not int or not 1 <= self.payroll_source_year < self.year:
            raise ValueError('The Oregon payroll source year must precede the forecast tax year.')
        paid_leave = _amount(self.paid_leave_total_rate, 'Paid Leave total rate')
        if paid_leave > _PAID_LEAVE_MAX_RATE:
            raise ValueError('Oregon Paid Leave total rate must be at most 1% of subject wages.')
        hours = _amount(self.statewide_hours_rate, 'statewide hours assessment rate')

        object.__setattr__(self, 'income_forecast', forecast)
        object.__setattr__(self, 'cpi_source', cpi_source)
        object.__setattr__(self, 'payroll_source', payroll_source)
        object.__setattr__(self, 'paid_leave_total_rate', paid_leave or 0.0)
        object.__setattr__(self, 'statewide_hours_rate', hours or 0.0)

    @property
    def income_basis(self) -> OregonIncomeBasis:
        """Name the reviewed nominal or indexed state income basis."""
        return (OregonIncomeBasis.LEGISLATIVE_REVENUE_2026 if self.income_forecast is None
                else OregonIncomeBasis.STATUTORY_INDEX_FORECAST)

    def receipt(self) -> dict[str, object]:
        """Describe the annual assumptions using plain JSON values."""
        payroll: dict[str, object] = {'statewide_transit_rate': _STATEWIDE_TRANSIT_RATE,
                                      'statewide_transit_source': _TRANSIT_SOURCE}
        income: dict[str, object] = {'basis': self.income_basis.value, 'is_forecast': True}
        if self.income_forecast is None:
            income.update(source=_NOMINAL_INCOME_SOURCE, source_year=_NOMINAL_INCOME_SOURCE_YEAR)
            cap, hours = _EMPLOYEE_PAYROLL_RULES[_BASE_YEAR]
            payroll.update(basis='published', source_year=_BASE_YEAR, sources=list(_PAYROLL_SOURCES),
                           paid_leave_total_rate=_PAID_LEAVE_TOTAL_RATE, statewide_hours_rate=hours,
                           cap_basis='published-federal-oasdi', oasdi_wage_cap=cap)
        else:
            forecast = self.income_forecast
            income.update(source=self.cpi_source, observed_through_year=forecast.observed_through_year,
                          cpi_u_average=_decimal_text(forecast.cpi_u_average), formula_version=forecast.formula_version)
            payroll.update(basis='forecast', source_year=self.payroll_source_year, sources=[self.payroll_source],
                           paid_leave_total_rate=self.paid_leave_total_rate, statewide_hours_rate=self.statewide_hours_rate,
                           cap_basis='same-year-federal-oasdi')
        return {'year': self.year, 'income': income, 'payroll': payroll}


@dataclass(frozen=True, slots=True, kw_only=True)
class OregonYearPolicy:
    """Resolved inputs for the existing Oregon income and payroll quote functions.

    For indexed years, the income basis identifies the forecast for reporting.
    Pass the income forecast itself when calculating an indexed quote.
    """

    year: int
    income_basis: OregonIncomeBasis
    income_forecast: OregonIndexedIncomeForecast | None
    payroll_forecast: OregonPayrollForecast | None


@dataclass(frozen=True, slots=True, kw_only=True)
class OregonPolicyCalendar:
    """Hold a contiguous sequence of immutable policy records from 2027."""

    years: tuple[OregonCalendarYear, ...]

    def __post_init__(self) -> None:
        """Reject duplicate, omitted or misordered dates before use."""
        if not isinstance(self.years, tuple) or not self.years or any(
            not isinstance(record, OregonCalendarYear) or record.year != year
            for year, record in enumerate(self.years, _BASE_YEAR)
        ):
            raise ValueError('Oregon policy years must be contiguous and ordered from 2027.')

    def require_coverage(self, first_year: int, last_year: int, *, stress_through_year: int | None = None) -> None:
        """Require each active and optionally extended stress year, inclusive."""
        through = last_year if stress_through_year is None else stress_through_year
        if any(type(year) is not int for year in (first_year, last_year, through)) or not first_year <= last_year <= through:
            raise ValueError('Oregon active and stress years must be ordered integers.')
        if first_year < _BASE_YEAR or through > self.years[-1].year:
            raise ValueError(f'The Oregon policy calendar does not cover {first_year} through {through}.')

    def for_year(self, year: int, *, federal_tax: YearTax) -> OregonYearPolicy:
        """Resolve the state policy using that year's federal payroll wage cap."""
        self.require_coverage(year, year)
        if not isinstance(federal_tax, YearTax) or type(federal_tax.tax_year) is not int or federal_tax.tax_year != year:
            raise ValueError('Oregon needs a federal tax calculation for the same tax year.')
        record = self.years[year - _BASE_YEAR]
        payroll = None
        if record.income_forecast is None:
            if federal_tax._payroll_wage_cap != _EMPLOYEE_PAYROLL_RULES[_BASE_YEAR][0]:
                raise ValueError('Oregon 2027 needs the published federal payroll wage cap.')
        else:
            leave, hours = record.paid_leave_total_rate, record.statewide_hours_rate
            if leave is None or hours is None:
                raise ValueError('The Oregon annual policy is missing payroll assumptions.')
            payroll = OregonPayrollForecast(year=year, federal_tax=federal_tax, paid_leave_total_rate=leave,
                                            statewide_hours_rate=hours)
        return OregonYearPolicy(year=year, income_basis=record.income_basis, income_forecast=record.income_forecast,
                                payroll_forecast=payroll)

    def receipt(self) -> dict[str, object]:
        """Return the deterministic inputs for workbook authoring and audit."""
        return {'schema': _SCHEMA, 'years': [record.receipt() for record in self.years]}

    @property
    def identity(self) -> str:
        """Fingerprint the assumptions separately from the federal scenario."""
        payload = json.dumps(self.receipt(), sort_keys=True, separators=(',', ':'), allow_nan=False)
        return f'{_SCHEMA}:{sha256(payload.encode("utf-8")).hexdigest()}'
