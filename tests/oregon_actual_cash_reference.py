"""Independently settle fictional Oregon cash without a compiled workbook mode."""

from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal

from oregon_dated_settlement import FORECAST
from risk_engine.funding import FundingInputs
from risk_engine.oregon_funding import OregonCandidatePricer
from risk_engine.oregon_ira_credit_funding import OregonIraFundingFacts, solve_oregon_ira_credit_funding
from risk_engine.oregon_marketplace import OregonMarketplaceCoverage
from risk_engine.tax import TaxInputs, TaxTables


def money(value: object) -> Decimal:
    """Represent the nominal fixture amount as a decimal."""
    return Decimal(str(value))


@dataclass(frozen=True, slots=True)
class Sample:
    """Use independent nominal figures and elected options for both tax years."""

    filing: str
    ages: tuple[int, int | None]
    owner: int
    brokerage: float
    ira: float
    yearly: tuple[tuple[float, float, float, float, int], ...]


def expected_years(
    tables: TaxTables, sample: Sample, *, first_year_inflation: float = .01,
    ira_returns: tuple[Decimal, Decimal] = (Decimal(0), Decimal(0)),
) -> Iterator[dict[int, str | float]]:
    """Independently price the fixture and carry its actual liabilities and balances."""
    joint = sample.filing == 'Joint'
    filing = 'MFJ' if joint else 'Single'
    basis, ira = map(money,(sample.brokerage,sample.ira))
    prior_tax = prior_cost = Decimal(0)
    for elapsed,(income,expenses,actual,benchmark,spouse_flag) in enumerate(sample.yearly):
        year = 2027+elapsed
        age = sample.ages[0]+elapsed
        spouse = sample.ages[1]+elapsed if joint else None
        inflation = first_year_inflation*elapsed
        fpl = (21_640 if joint else 15_960)*(1+inflation)
        federal = tables.for_year(year,0,1+inflation,filing,age,spouse or 0)
        pricer = OregonCandidatePricer(year=year,filing_status=filing,federal_tax=federal,income=TaxInputs(income),
            primary_age=age,spouse_age=spouse,aca_actual=actual,aca_benchmark=benchmark,aca_fpl=fpl,
            income_forecast=FORECAST if elapsed else None)
        cash = FundingInputs(cash_income=income,required_spending=float(money(expenses)+prior_cost),hsa_paid=0,
            opening_tax_payable=float(prior_tax),taxable_available=float(basis),traditional_available=float(ira),
            roth_available=0,mandatory=0,headroom=0,opening_traditional=float(ira),basis_ratio=1,
            requested_conversion=0,order=1,conversion_allowed=False,aca_actual=actual,aca_benchmark=benchmark,aca_fpl=fpl)
        coverage = OregonMarketplaceCoverage(year=year,primary_full_year=True,spouse_full_year=bool(spouse_flag))
        facts = OregonIraFundingFacts(traditional_owner=sample.owner,primary_year_end_age=age,
                                      spouse_year_end_age=spouse,nonpension_household_income=income)
        result = solve_oregon_ira_credit_funding(pricer,cash,facts,marketplace_coverage=coverage,
            first_year_inflation=inflation if elapsed else None)
        draw = result.funding
        available = money(income)+money(draw.taxable_draw)+money(draw.traditional_draw)+money(draw.tax.premium_credit)
        due_tax = prior_tax+money(draw.tax.tax_due)
        paid_tax = min(due_tax,available)
        old_paid = min(prior_cost,available-paid_tax)
        bills_paid = min(money(expenses),available-paid_tax-old_paid)
        residual = available-paid_tax-old_paid-bills_paid
        prior_tax = due_tax-paid_tax
        prior_cost = prior_cost-old_paid+money(expenses)-bills_paid
        basis += residual-money(draw.taxable_draw)
        ira = (ira-money(draw.traditional_draw))*(1+ira_returns[elapsed])
        amounts = {row:float(value) for row,value in (
            (6,year),(13,draw.tax.premium_credit),(14,result.retirement_credit.credit),(15,draw.tax.tax_due),
            (17,paid_tax),(19,old_paid),(20,expenses),(21,bills_paid),(22,prior_tax),(23,prior_cost),
            (30,draw.taxable_draw),(32,basis),(34,draw.traditional_draw),(35,ira),(36,draw.tax.oregon.income_tax),
        )}
        yield {5:'Funded' if draw.funded else 'Unfunded',**amounts}
