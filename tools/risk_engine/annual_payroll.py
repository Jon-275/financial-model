"""Bind accepted payroll amounts to one independent annual cash ledger."""

from dataclasses import dataclass
from decimal import Context, Decimal, ROUND_HALF_UP
from typing import TYPE_CHECKING

from payroll_policy import PayrollReturnQuote

if TYPE_CHECKING:
    from .annual import Period


# Projected wages at or beyond this many dollars are refused: below it the wage match is one
# rule in both engines (a wage's cents are the whole number whose half-cent bounds hold it).
WAGE_LIMIT = 1e12


def _cents(value: float) -> int:
    """Round the workbook's annual synthetic wages to the payroll quote precision."""
    amount = Decimal(str(value))
    context = Context(prec=len(amount.as_tuple().digits), rounding=ROUND_HALF_UP)
    return int(context.to_integral_value(context.scaleb(amount, 2)))


@dataclass(frozen=True, slots=True)
class AnnualPay:
    """Cash and tax inputs, with deposits classified by account and owner."""

    pre_tax_cash: float
    federal_income: float
    federal_compensation: float
    california_addback: float
    federal_payroll_tax: float
    sdi: float
    traditional_deferral: float
    employer_match: float
    hsa_deposit: float
    workplace_roth: tuple[float, float]
    fixed_employer_cents_by_owner: tuple[int, ...] = ()

    @classmethod
    def from_quote(cls, quote: PayrollReturnQuote, period: 'Period', state: str,
                   wages: tuple[float, float]) -> 'AnnualPay':
        """Apply a published payroll quote only to the same return and earners.

        ``wages`` is the year's projected pay of the primary earner and of the spouse.
        """
        if state not in ('CA', 'FL', 'KS', 'TX'):
            raise ValueError('The annual payroll adapter requires a reviewed state.')
        if (quote.year != period.sheet.year or quote.filing_status != period.filing_status
                or (quote.primary.california_pit_wages_cents is not None) != (state == 'CA')):
            raise ValueError('Payroll must match the annual return year, filing status and state.')
        owners = (quote.primary,) if quote.spouse is None else (quote.primary, quote.spouse)
        ages = (period.age, period.spouse_age) if period.filing_status == 'MFJ' else (period.age,)
        if tuple(owner.age_at_year_end for owner in owners) != ages:
            raise ValueError('Payroll must match the confirmed year-end ages for each active owner.')
        if not all(abs(amount) < WAGE_LIMIT for amount in wages):
            raise ValueError('Payroll cannot be matched with projected wages of a trillion dollars or more.')
        observed = tuple(earner.gross_cash_wages_cents for earner in owners)
        expected = tuple(_cents(amount) for amount in wages)
        if observed + (0,) * (2 - len(observed)) != expected:
            raise ValueError('Payroll must match the projected wages for each earner.')
        contributions = [earner.workplace for earner in owners if earner.workplace is not None]
        if any(item.committed_additions_cents for item in contributions):
            raise ValueError('Payroll must classify existing committed contributions before posting them.')
        has_fixed_employer = any(item.fixed_employer_traditional_cents is not None for item in contributions)
        if has_fixed_employer and (quote.year != 2027 or state == 'CA'
                                   or any(earner.hsa is not None for earner in owners)
                                   or any(item.employee_roth_cents for item in contributions)):
            raise ValueError('Confirmed fixed employer deposits require a verified annual posting.')
        federal = sum(earner.federal_income_wages_cents for earner in owners)
        ordinary = federal - quote.federal_direct_hsa_deduction_cents
        california = sum(earner.california_pit_wages_cents or 0 for earner in owners)
        payroll, sdi = quote.federal_payroll_tax_cents, quote.california_sdi_cents
        by_owner = tuple((earner.workplace.employee_roth_cents if earner.workplace else 0) / 100 for earner in owners)
        fixed_by_owner = tuple((earner.workplace.fixed_employer_traditional_cents or 0) if earner.workplace else 0
                               for earner in owners) if has_fixed_employer else ()
        return cls(
            pre_tax_cash=(quote.net_cash_before_income_taxes_cents + payroll + sdi) / 100,
            federal_income=ordinary / 100,
            federal_compensation=federal / 100,
            california_addback=(california - ordinary) / 100 if state == 'CA' else 0,
            federal_payroll_tax=payroll / 100, sdi=sdi / 100,
            traditional_deferral=sum(item.employee_traditional_cents for item in contributions) / 100,
            employer_match=sum(item.employer_match_cents for item in contributions) / 100,
            hsa_deposit=sum(earner.hsa.account_contribution_cents for earner in owners if earner.hsa) / 100,
            workplace_roth=(by_owner[0], by_owner[1] if len(by_owner) == 2 else 0),
            fixed_employer_cents_by_owner=fixed_by_owner,
        )
