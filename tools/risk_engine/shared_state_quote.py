"""Kansas, Oregon and Missouri in the annual model, priced as the release workbook prices them.

The workbook prices these states in its shared candidate rows from the household's own
figures, with no state-only entries. The Python twins of those rows
(``kansas_shared_quote``, ``oregon_shared_quote`` and ``missouri_shared_quote``) are the
rules; this module hands them the candidate's federal facts through the state quote
contract. Oregon's employee payroll (transit tax and Paid Leave Oregon) is the
workbook's one state payroll line (``state_payroll``).
"""

from __future__ import annotations

from dataclasses import dataclass

from state_policy import KANSAS_SHARED_POLICY, MISSOURI_POLICY, OREGON_SHARED_POLICY, StatePolicy

from . import kansas_shared_quote, missouri_shared_quote, oregon_shared_quote
from .state_payroll import NO_PAYROLL, OREGON, PayrollRates, employee_payroll
from .state_quote import LegacyGrid, SearchBoundaries, StateQuoteRequest, StateQuoteResult


SHARED_POLICIES = (KANSAS_SHARED_POLICY, OREGON_SHARED_POLICY, MISSOURI_POLICY)


@dataclass(frozen=True, slots=True)
class SharedStateQuote:
    """One year of Kansas, Oregon or Missouri as the shared candidate rows price it."""

    policy: StatePolicy
    year: int
    joint: bool
    primary_age: int
    spouse_age: int
    tax_index: float
    inflation: float
    federal_deduction: float
    wage_base: float

    def __post_init__(self) -> None:
        """Accept only the three shared policies."""
        if self.policy not in SHARED_POLICIES:
            raise ValueError('A shared state quote needs the Kansas, Oregon or Missouri table policy.')

    @property
    def deduction(self) -> float:
        """Deductions are priced inside each state's rows, not exposed here."""
        return 0.0

    @property
    def charges_state_tax(self) -> bool:
        """Each of these states prices income tax."""
        return True

    @property
    def payroll_rates(self) -> PayrollRates:
        """Oregon charges employee payroll; Kansas and Missouri do not."""
        return OREGON if self.policy == OREGON_SHARED_POLICY else NO_PAYROLL

    def payroll(self, primary_wages: float, spouse_wages: float) -> float:
        """Return the employee state payroll on the two earners' wages."""
        return employee_payroll(self.payroll_rates, primary_wages, spouse_wages, self.wage_base)

    def price(self, request: StateQuoteRequest, *, detail: bool) -> StateQuoteResult:
        """Price the candidate's state AGI, taxable income and income tax."""
        if request.kansas is not None:
            raise ValueError('Kansas income facts require the Kansas candidate policy.')
        household = request.household
        if household is None:
            raise ValueError('The shared state rows need the household amounts.')
        if self.policy == KANSAS_SHARED_POLICY:
            kansas = kansas_shared_quote.price(kansas_shared_quote.KansasYearFacts(
                year=self.year, joint=self.joint, primary_age=self.primary_age, spouse_age=self.spouse_age,
                federal_agi=request.federal_agi, taxable_social_security=request.federal_taxable_social_security,
            ))
            agi, taxable, credit, tax = kansas.kansas_agi, kansas.taxable_income, 0.0, kansas.income_tax
        elif self.policy == OREGON_SHARED_POLICY:
            oregon = oregon_shared_quote.price(oregon_shared_quote.OregonYearFacts(
                year=self.year, joint=self.joint, primary_age=self.primary_age, spouse_age=self.spouse_age,
                tax_index=self.tax_index, federal_agi=request.federal_agi,
                taxable_social_security=request.federal_taxable_social_security,
                federal_tax=request.federal_tax_without_niit, premium_credit=request.premium_credit,
            ))
            agi, taxable, credit, tax = oregon.oregon_agi, oregon.taxable_income, oregon.exemption_credit, oregon.income_tax
        else:
            missouri = missouri_shared_quote.price(missouri_shared_quote.MissouriYearFacts(
                year=self.year, joint=self.joint, primary_age=self.primary_age, spouse_age=self.spouse_age,
                tax_index=self.tax_index, inflation=self.inflation, federal_agi=request.federal_agi,
                federal_capital_income=request.federal_capital_income,
                taxable_social_security=request.federal_taxable_social_security,
                wages=household.wages, primary_wages=household.primary_wages, deferrals=household.deferral,
                hsa=household.hsa_contribution, account_owner=household.account_owner,
                traditional_draw=request.traditional_draw, conversion=request.conversion,
                other_income=household.other_income, interest=request.interest,
                dividends=request.qualified_dividends, federal_income_tax=request.federal_tax_without_niit,
                premium_credit=request.premium_credit, standard_deduction=self.federal_deduction,
            ))
            agi = sum(missouri.owner_adjusted_gross_income)
            taxable, credit, tax = sum(missouri.owner_taxable_income), 0.0, missouri.total_tax
        return StateQuoteResult(agi, 0.0, taxable, credit, tax, request.sdi, 0.0, tax_before_credit=tax + credit)

    def search_boundaries(self) -> SearchBoundaries | LegacyGrid:
        """These states keep the released grid search, as the workbook does."""
        return LegacyGrid('the shared state rows are not yet admitted to the certified search')

    def chart_rates(self) -> tuple[float, ...]:
        """Rates are checked inside each state's own rules."""
        return ()
