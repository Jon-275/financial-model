"""One year of wage-funded cash for the supported 2026 California dependent filers."""

from dataclasses import dataclass
from decimal import Decimal

from .dependent_filing import (
    DependentIncomeTaxQuote, DependentWageReturn, UnsupportedDependentReturn, price_dependent_wages_2026,
)


_ZERO = Decimal(0)
_MAX_AMOUNT = Decimal('1000000000')
# SSA 2026 COLA fact sheet and IRS Topic 751.
_SOCIAL_SECURITY_WAGE_CAP = Decimal('184500')
_SOCIAL_SECURITY_RATE = Decimal('.062')
_MEDICARE_RATE = Decimal('.0145')
# IRS Form 8959 applies the same threshold to HOH and QSS.
_ADDITIONAL_MEDICARE_THRESHOLD = Decimal('200000')
_ADDITIONAL_MEDICARE_RATE = Decimal('.009')
# EDD 2026 contribution rates apply without an SDI wage cap.
_CALIFORNIA_SDI_RATE = Decimal('.013')


@dataclass(frozen=True, slots=True)
class DependentWageCash:
    """Record gross before-tax cash and each verified covered wage base.

    Other cash and other paycheck deductions must be zero. Put any after-tax
    health premiums in the health spending bucket, including premiums paid
    through payroll. Income tax withholding is a prepayment of the liability.
    """

    gross_cash_wages: Decimal
    social_security_wages: Decimal
    medicare_wages: Decimal
    california_sdi_wages: Decimal
    other_cash: Decimal
    other_payroll_deductions: Decimal


@dataclass(frozen=True, slots=True)
class DependentSpending:
    """Keep core, dependent, and actual household-paid health expenses separate."""

    core_household: Decimal
    dependent: Decimal
    health_premiums: Decimal
    categories_disjoint: bool
    excludes_income_and_payroll_tax: bool

    @property
    def total(self) -> Decimal:
        """Combine the three spending buckets before applying taxes."""
        return self.core_household + self.dependent + self.health_premiums


@dataclass(frozen=True, slots=True)
class DependentPayrollTax:
    """Keep the employee's statutory payroll obligations separate."""

    social_security: Decimal
    medicare: Decimal
    additional_medicare: Decimal
    california_sdi: Decimal

    @property
    def total(self) -> Decimal:
        """Combine federal employee payroll tax and California SDI."""
        return self.social_security + self.medicare + self.additional_medicare + self.california_sdi


@dataclass(frozen=True, slots=True)
class DependentCashLedger:
    """Show the liability and spending funded by gross wages in a single year."""

    income_tax: DependentIncomeTaxQuote
    wages: DependentWageCash
    spending: DependentSpending
    payroll: DependentPayrollTax

    @property
    def income_tax_due(self) -> Decimal:
        """Combine federal and California liabilities before prepayments."""
        return self.income_tax.federal_income_tax + self.income_tax.california_income_tax

    @property
    def cash_after_tax(self) -> Decimal:
        """Subtract income and employee payroll liabilities once from gross wages."""
        return self.wages.gross_cash_wages - self.income_tax_due - self.payroll.total

    @property
    def cash_margin(self) -> Decimal:
        """Return cash after both taxes and household spending."""
        return self.cash_after_tax - self.spending.total

    @property
    def shortfall(self) -> Decimal:
        """Identify the spending that wages cannot cover."""
        return max(_ZERO, -self.cash_margin)

    @property
    def surplus(self) -> Decimal:
        """Identify available cash after meeting the year's obligations."""
        return max(_ZERO, self.cash_margin)

    @property
    def cash_covered(self) -> bool:
        """Report whether gross wages cover all modeled obligations."""
        return self.cash_margin >= _ZERO


def fund_dependent_wages_2026(facts: DependentWageReturn, wages: DependentWageCash,
                             spending: DependentSpending) -> DependentCashLedger:
    """Price an eligible return and fund one year of cash obligations with wages."""
    quote = price_dependent_wages_2026(facts)
    bases = (wages.gross_cash_wages, wages.social_security_wages, wages.medicare_wages, wages.california_sdi_wages)
    amounts = (*bases, wages.other_cash, wages.other_payroll_deductions,
               spending.core_household, spending.dependent, spending.health_premiums)
    if any(not isinstance(amount, Decimal) or not amount.is_finite() or not _ZERO <= amount <= _MAX_AMOUNT
           for amount in amounts):
        raise UnsupportedDependentReturn('cash_amount', 'Enter finite Decimal cash amounts from $0 to $1 billion.')
    if any(base != facts.wages for base in bases):
        raise UnsupportedDependentReturn('wage_bases', 'Gross cash and each covered wage base must match taxable wages.')
    if wages.other_cash != _ZERO:
        raise UnsupportedDependentReturn('other_cash', 'Use wages as the sole source of household cash.')
    if wages.other_payroll_deductions != _ZERO:
        raise UnsupportedDependentReturn('payroll_deductions', 'This case excludes other paycheck deductions.')
    if spending.categories_disjoint is not True:
        raise UnsupportedDependentReturn('spending_overlap', 'Count each expense in one bucket, including health premiums.')
    if spending.excludes_income_and_payroll_tax is not True:
        raise UnsupportedDependentReturn('spending_taxes', 'Exclude income and payroll taxes from spending.')

    payroll = DependentPayrollTax(
        social_security=min(wages.social_security_wages, _SOCIAL_SECURITY_WAGE_CAP) * _SOCIAL_SECURITY_RATE,
        medicare=wages.medicare_wages * _MEDICARE_RATE,
        additional_medicare=max(_ZERO, wages.medicare_wages - _ADDITIONAL_MEDICARE_THRESHOLD) * _ADDITIONAL_MEDICARE_RATE,
        california_sdi=wages.california_sdi_wages * _CALIFORNIA_SDI_RATE,
    )
    return DependentCashLedger(quote, wages, spending, payroll)
