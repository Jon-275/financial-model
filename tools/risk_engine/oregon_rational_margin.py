"""Certify first-bracket Oregon Joint funding signs with rational tax."""

from collections.abc import Callable
from fractions import Fraction

from .oregon_funding import OregonCandidatePricer, OregonFundingTax
from .oregon_retirement_income_credit import _CREDIT_RATE, _income_and_pension_limits
from .oregon_signed_funding import _OREGON_PRECISION_BUFFER
from .oregon_tax import OregonIncomeBasis, _INCOME_SCHEDULES, _income_chart


_QuoteTax = Callable[[Fraction, Fraction, Fraction, OregonFundingTax], Fraction | None]


def bind_joint_margin_tax(
    pricer: OregonCandidatePricer, federal_index: Fraction | None, *, owner_eligible: bool,
) -> _QuoteTax | None:
    """Bind the narrow observed Joint cases to the reviewed annual tax data.

    The caller has already required ordinary income, an at-cost brokerage,
    one fully taxable IRA, dated ACA eligibility and no other income or
    deduction sources. Verify the published federal inputs used in this
    first-bracket proof. Require the reviewed state forecast in 2028.
    The pricer matches the federal senior count to both household ages.
    A zero count therefore excludes Oregon's age-based additional deduction.
    """
    year, fed = pricer.year, pricer.federal_tax
    if (pricer.filing_status != 'MFJ' or year not in (2027, 2028)
            or not isinstance(federal_index, Fraction) or not 0 < federal_index <= 2
            or year == 2027 and federal_index != 1
            or fed.senior_deduction_count != 0 or pricer.income.payroll_tax != 0 or not owner_eligible
            or _CREDIT_RATE != .09 or _income_and_pension_limits(True) != (30000, 15000)):
        return None
    factor = float(federal_index)
    if (fed.federal_deduction != 33200 * factor or fed._ordinary.rates[:1] != (.10,)
            or fed._ordinary.floors[:2] != (0., 25600 * factor)
            or (fed._amt_exemption, fed._amt_phaseout) != (144700 * factor, 1031900 * factor)):
        return None

    forecast = pricer.income_forecast
    if year == 2027:
        basis = OregonIncomeBasis.LEGISLATIVE_REVENUE_2026
        schedule, chart = _INCOME_SCHEDULES[basis], _income_chart(True, basis)
        deduction, lower, base, exemptions = 5820, 22800, 1357, 526
        if forecast is not None:
            return None
    else:
        if (forecast is None or forecast.observed_through_year != 2026 or forecast.cpi_u_average != 330
                or forecast.formula_version != 'oregon-indexed-liability-v1'):
            return None
        deduction, lower, base, exemptions = 6015, 23600, 1405, 544
        schedule, chart = forecast, forecast.joint_chart
    if ((schedule.joint_deduction, 2 * schedule.exemption_credit) != (deduction, exemptions)
            or chart[2:3] != ((250000, base, lower, .0875),)):
        return None

    def price(magi: Fraction, traditional: Fraction, aca: Fraction, displayed: OregonFundingTax) -> Fraction | None:
        """Reconcile rational tax only in the reviewed third state bracket."""
        federal_taxable = max(Fraction(0), magi - 33200 * federal_index)
        if federal_taxable >= 25600 * federal_index or magi >= 144700 * federal_index:
            return None
        federal = federal_taxable / 10
        # The exact ACA credit offsets federal tax for Oregon's subtraction.
        taxable = magi - deduction
        if not (aca > federal and lower < taxable < 250000 and magi <= 200000):
            return None
        # The Joint owner receives the full 9% rate on a draw below both caps.
        gross = base + (taxable - lower) * Fraction('0.0875')
        retirement_credit = traditional * Fraction('0.09')
        if (traditional > 15000 - max(Fraction(0), magi - 30000)
                or retirement_credit > gross - exemptions):
            return None
        state = gross - exemptions - retirement_credit
        # The exact ACA comparison proves zero subtraction. Converting federal
        # tax and ACA separately can leave a small positive amount in the quote.
        if (displayed.oregon.standard_deduction != deduction or displayed.oregon.exemption_credit != exemptions
                or not 0 <= displayed.oregon.federal_tax_subtraction <= _OREGON_PRECISION_BUFFER
                or abs(Fraction(displayed.federal.total_tax) - federal) > _OREGON_PRECISION_BUFFER
                or abs(Fraction(displayed.oregon.income_tax) - state) > _OREGON_PRECISION_BUFFER):
            raise ValueError(f'Oregon {year} rational margin tax does not reconcile to the reviewed quote.')
        return federal + state

    return price
