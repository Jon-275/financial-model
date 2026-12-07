"""Bind the exact one-year Missouri sale to the common annual cash ledger."""

from dataclasses import replace
from decimal import Decimal

from .annual import Period, _CashSettlement
from .cash_precision import decimal_sum
from .funding import FundingInputs
from .missouri_editable_tax import MISSOURI_OWNER_PREVIEW
from .missouri_signed_intervals import select_signed_gain_draw
from .missouri_signed_quote import MissouriSignedGainPolicy, SignedGainCase
from .native_annual import NativeAnnualModel
from .owned_brokerage import BrokerageAmounts
from .scenario import Scenario
from .tax import TaxInputs, TaxTables


class MissouriSignedAnnualModel(NativeAnnualModel):
    """Use one confirmed 2027 owner sale in the base and independent selected trial."""

    def __init__(self, scenario: Scenario, *, facts: SignedGainCase) -> None:
        """Require the reported opening holdings and dates to match the confirmed owners."""
        if not isinstance(facts, SignedGainCase) or scenario.state_policy != MISSOURI_OWNER_PREVIEW:
            raise ValueError('Use a private Missouri signed sale with confirmed owner facts.')
        opening = scenario.opening_projection
        if (facts.year != 2027 or tuple(row.year for row in scenario.years) != (facts.year,)
                or opening['B'] != 2026 or scenario.missouri_at_par is not None):
            raise ValueError('Use the single approved Missouri signed-sale year and its matching opening year.')
        if (not isinstance(facts.opening_pool, BrokerageAmounts) or scenario.brokerage_ownership != facts.ownership
                or tuple(Decimal(str(opening[cell])) for cell in ('BC', 'BD'))
                    != (facts.opening_pool.value, facts.opening_pool.basis)):
            raise ValueError('Match the Missouri opening brokerage value and basis to the current owners.')
        self.facts = facts
        super().__init__(scenario)

    def _tax_tables(self, scenario: Scenario) -> TaxTables:
        """Use the common indexed federal tables before quoting the Missouri state bill."""
        return self._missouri_federal_tables(scenario)

    def _fund(self, period: Period, income: TaxInputs, cash: FundingInputs) -> _CashSettlement:
        """Select and reprice the same exact owner proceeds before paying cash bills."""
        ages = (period.age, period.spouse_age) if period.has_spouse else (period.age,)
        if (period.sheet.year != self.facts.year or period.filing_status != self.facts.filing
                or ages != tuple(owner.age for owner in self.facts.owners) or period.working or period.survivor):
            raise ValueError('Match the confirmed Missouri year, filing status and retired owners.')
        ordinary = decimal_sum(*(owner.ordinary_income for owner in self.facts.owners))
        if (income != TaxInputs(income.ordinary_income) or Decimal(str(income.ordinary_income)) != ordinary
                or Decimal(str(cash.cash_income)) != ordinary):
            raise ValueError('Match the confirmed Missouri ordinary income and cash without other tax facts.')
        if (cash.brokerage_ownership != self.facts.ownership
                or any((period.wages, period.deferral, period.match, period.hsa_contribution,
                        cash.hsa_paid, cash.opening_tax_payable, cash.traditional_available, cash.roth_available,
                        cash.mandatory, cash.opening_traditional, cash.requested_conversion,
                        cash.aca_actual, cash.aca_benchmark, cash.aca_fpl))):
            raise ValueError('The confirmed Missouri sale excludes retirement draws, payroll and coverage credits.')

        policy = MissouriSignedGainPolicy(self.facts, period.year_tax)
        selection = select_signed_gain_draw(policy, ordinary, Decimal(str(cash.required_spending)))
        quote = selection.quote
        agi = float(decimal_sum(*quote.federal_agi_by_owner))
        realized = float(decimal_sum(*(sale.realized_gain for sale in quote.sales)))
        total = decimal_sum(quote.federal_tax, quote.state_tax)
        tax = replace(period.year_tax.evaluate(income, 0., 0., realized),
                      total_tax=float(total), agi=agi, aca_magi=agi, federal_loss=float(quote.loss_carry),
                      federal_ordinary=float(quote.federal_ordinary_tax), federal_gains=float(quote.federal_gain_tax),
                      federal_capital_income=float(quote.federal_capital_line), state_income_tax=float(quote.state_tax))
        return _CashSettlement(
            (float(selection.requested), 0., 0.), tax, total, 0., 0., realized,
            state_income=(decimal_sum(*quote.state_taxable_by_owner), quote.state_tax), brokerage_sales=quote.sales,
            hold_brokerage_cash=True,
        )
