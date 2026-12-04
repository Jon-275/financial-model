"""Build piecewise federal income and tax amounts for an annual draw range."""

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from typing import TypeAlias

from .missouri_editable_affine import ExactNumber
from .piecewise_affine import PiecewiseDollars
from .tax import YearTax, _Brackets


CurveInput: TypeAlias = PiecewiseDollars | ExactNumber


@dataclass(frozen=True, slots=True, kw_only=True)
class FederalCurveInputs:
    """Supply the classified federal candidate components before applying tax."""

    ordinary_income: CurveInput
    traditional_draw: CurveInput = 0
    conversion: CurveInput = 0
    realized_gain: CurveInput = 0
    qualified_dividends: CurveInput = 0
    investment_interest: CurveInput = 0
    tax_exempt_interest: CurveInput = 0
    social_security: CurveInput = 0
    payroll_tax: CurveInput = 0
    opening_federal_loss: CurveInput = 0


@dataclass(frozen=True, slots=True)
class FederalCandidateCurves:
    """Record federal amounts, taxable income, carried losses and Marketplace MAGI."""

    total_tax: PiecewiseDollars
    agi: PiecewiseDollars
    taxable_ss: PiecewiseDollars
    federal_loss: PiecewiseDollars
    aca_magi: PiecewiseDollars
    ordinary_before_ss: PiecewiseDollars
    provisional_income: PiecewiseDollars
    ordinary_income: PiecewiseDollars
    ordinary_taxable: PiecewiseDollars
    federal_ordinary: PiecewiseDollars
    federal_gains: PiecewiseDollars
    niit: PiecewiseDollars
    amt: PiecewiseDollars
    federal_capital_income: PiecewiseDollars
    amt_taxable: PiecewiseDollars
    amt_preferential: PiecewiseDollars
    amt_tentative: PiecewiseDollars
    payroll_tax: PiecewiseDollars
    regular_deduction: PiecewiseDollars
    enhanced_senior_deduction: PiecewiseDollars


def _configured(number: float) -> Decimal:
    """Take the configured schedule's decimal value before any curve arithmetic."""
    return Decimal(str(number))


def _price_brackets(taxable: PiecewiseDollars, chart: _Brackets) -> PiecewiseDollars:
    """Accumulate each marginal rate increment above its configured threshold."""
    income = taxable.maximum(0)
    rates = tuple(_configured(rate) for rate in chart.rates)
    priced = income.scaled(rates[0])
    for floor, previous, rate in zip(chart.floors[1:], rates, rates[1:]):
        if rate != previous:
            priced = priced + (income - _configured(floor)).maximum(0).scaled(rate - previous)
    return priced


def _stack_gains(ordinary_taxable: PiecewiseDollars, gains: PiecewiseDollars, chart: _Brackets) -> PiecewiseDollars:
    """Price preferential gains only after filling the configured brackets with ordinary income."""
    return _price_brackets(ordinary_taxable + gains, chart) - _price_brackets(ordinary_taxable, chart)


def _amt_rates(taxable: PiecewiseDollars, year: YearTax) -> PiecewiseDollars:
    """Apply both individual AMT rates and the dated top-bracket threshold."""
    threshold = _configured(year._amt_threshold)
    lower = taxable.minimum(threshold).scaled(_configured(year._amt_rate))
    upper = (taxable - threshold).maximum(0).scaled(_configured(year._amt_upper_rate))
    return lower + upper


def _taxable_social_security(provisional: PiecewiseDollars, social: PiecewiseDollars, year: YearTax) -> PiecewiseDollars:
    """Price the two provisional-income tiers and both benefit-share caps."""
    low, high = _configured(year._ss_low), _configured(year._ss_high)
    low_rate, high_rate = _configured(year._ss_low_rate), _configured(year._ss_high_rate)
    first = (provisional - low).maximum(0).minimum(high - low).scaled(low_rate).minimum(social.scaled(low_rate))
    second = (provisional - high).maximum(0).scaled(high_rate)
    return (first + second).minimum(social.scaled(high_rate))


def _enhanced_senior(agi: PiecewiseDollars, year: YearTax, count: int) -> PiecewiseDollars:
    """Apply Schedule 1-A's temporary federal deduction per eligible filer."""
    if count == 0 or year.tax_year not in (2025, 2026, 2027, 2028):
        return PiecewiseDollars.constant(agi.start, agi.stop, 0)
    start = 150_000 if year.filing_status == 'MFJ' else 75_000
    phaseout = (agi - start).maximum(0).scaled(Decimal('-.06'))
    return (phaseout + 6000).maximum(0).scaled(count)


def price_federal_curves(
    year: YearTax, inputs: FederalCurveInputs, *, start: int, stop: int, enhanced_senior_count: int = 0,
) -> FederalCandidateCurves:
    """Price the configured federal candidate on a complete cent grid.

    The caller supplies already classified cash components and the dated
    federal-only schedule. Calculations are rational once the configured
    schedule is read. The caller confirms enhanced senior eligibility. This
    calculation returns Marketplace MAGI before a separate credit calculation.
    """
    if (not isinstance(year, YearTax)
            or any(value is not None for value in (year._california, year._kansas_filers, year._sdi_rate))):
        raise ValueError('Use the configured federal-only annual tax schedule.')
    if not isinstance(inputs, FederalCurveInputs):
        raise ValueError('Supply classified federal income and tax facts.')
    if (type(enhanced_senior_count) is not int or not 0 <= enhanced_senior_count <= (year.senior_deduction_count or 0)
            or enhanced_senior_count and (year.tax_year is None or year.filing_status not in ('Single', 'MFJ'))):
        raise ValueError('Confirm the enhanced senior claim within the schedule’s filing status and age count.')

    def line(value: CurveInput, *, nonnegative: bool = False) -> PiecewiseDollars:
        """Place each classified amount on the same gross-draw cent grid."""
        curve = value if isinstance(value, PiecewiseDollars) else PiecewiseDollars.constant(start, stop, value)
        if (curve.start, curve.stop) != (start, stop):
            raise ValueError('All federal candidate amounts must use the same cent range.')
        if nonnegative and any(min(piece.amount.at(piece.start), piece.amount.at(piece.stop - 1)) < 0
                               for piece in curve.pieces):
            raise ValueError('Use nonnegative federal gains categories, benefits, distributions and balances where applicable.')
        return curve

    interest = line(inputs.investment_interest)
    dividend = line(inputs.qualified_dividends, nonnegative=True)
    social = line(inputs.social_security, nonnegative=True)
    exempt = line(inputs.tax_exempt_interest, nonnegative=True)
    payroll = line(inputs.payroll_tax, nonnegative=True)
    opening_loss = line(inputs.opening_federal_loss, nonnegative=True)
    realized = line(inputs.realized_gain)
    ordinary_before_ss = (line(inputs.ordinary_income) + line(inputs.traditional_draw, nonnegative=True)
                          + line(inputs.conversion, nonnegative=True) + interest)
    capital = (realized - opening_loss).maximum(-_configured(year.loss_limit))
    provisional = ordinary_before_ss + capital + dividend + exempt + social.scaled(Fraction(1, 2))
    taxable_ss = _taxable_social_security(provisional, social, year)
    ordinary = ordinary_before_ss + taxable_ss + capital.minimum(0)
    preference = capital.maximum(0) + dividend
    agi = ordinary + preference
    enhanced = _enhanced_senior(agi, year, enhanced_senior_count)
    deduction = enhanced + _configured(year.federal_deduction)
    ordinary_taxable = (ordinary - deduction).maximum(0)
    regular_taxable = (agi - deduction).maximum(0)
    gain_taxable = (agi - deduction - ordinary_taxable).maximum(0)
    ordinary_tax = _price_brackets(ordinary_taxable, year._ordinary)
    gains_tax = _stack_gains(ordinary_taxable, gain_taxable, year._gains)
    gains_tax = gains_tax.minimum(_price_brackets(regular_taxable, year._ordinary) - ordinary_tax).maximum(0)
    niit = ((interest + preference + capital.minimum(0)).maximum(0)
            .minimum((agi - _configured(year._niit_threshold)).maximum(0)).scaled(_configured(year._niit_rate)))

    phaseout = (agi - _configured(year._amt_phaseout)).maximum(0).scaled(-_configured(year._amt_phaseout_rate))
    exemption = (phaseout + _configured(year._amt_exemption)).maximum(0)
    amt_taxable = (agi - exemption).maximum(0)
    amt_preferential = amt_taxable.minimum(preference)
    amt_split = _amt_rates(amt_taxable - amt_preferential, year) + _stack_gains(ordinary_taxable, amt_preferential, year._gains)
    tentative = _amt_rates(amt_taxable, year).minimum(amt_split)
    amt = (tentative - ordinary_tax - gains_tax).maximum(0)

    claimed_loss = capital.minimum(0).scaled(-1)
    loss_used = claimed_loss.minimum((agi - deduction + claimed_loss).maximum(0))
    closing_loss = (opening_loss - realized - loss_used).maximum(0)
    total = ordinary_tax + gains_tax + niit + amt + payroll
    return FederalCandidateCurves(
        total_tax=total, agi=agi, taxable_ss=taxable_ss, federal_loss=closing_loss,
        aca_magi=agi + social - taxable_ss + exempt, ordinary_before_ss=ordinary_before_ss,
        provisional_income=provisional, ordinary_income=ordinary, ordinary_taxable=ordinary_taxable,
        federal_ordinary=ordinary_tax, federal_gains=gains_tax, niit=niit, amt=amt,
        federal_capital_income=capital, amt_taxable=amt_taxable, amt_preferential=amt_preferential,
        amt_tentative=tentative, payroll_tax=payroll, regular_deduction=deduction, enhanced_senior_deduction=enhanced,
    )
