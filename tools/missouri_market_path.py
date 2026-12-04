"""Independently price one qualified five-year Missouri path."""

from collections.abc import Callable
from contextlib import closing
from dataclasses import asdict, dataclass, replace
from decimal import Decimal, ROUND_HALF_UP, localcontext
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

from openpyxl import load_workbook

from missouri_age65_binding import RETIREMENT_LAYOUT, SHARED_LAYOUT, read_shared_age65_layout
from missouri_age65_followup import Missouri2029Age65Facts
from missouri_age65_intervals import MissouriAge65DrawCertificate
from missouri_aged_horizon import MissouriAgedYearInputs, settle_missouri_aged_horizon
from missouri_ordered_intervals import _OrderedIntervalPricing, _ordered_interval_pricing
from missouri_worksheet import _LIMIT
from ordered_input_reader import OrderedInputWorkbook
from risk_engine.missouri_annual import MissouriAnnualOpening, MissouriAnnualSettlement, _settle_missouri_annual
from risk_engine.missouri_cash_intervals import MAX_CASH_CENTS
from risk_engine.missouri_funding import MissouriFundingInputs, MissouriOwnerDraw
from risk_engine.missouri_ordered_inputs import _expenses, _integer, _literal, _tables
from risk_engine.missouri_owner_handoff import MissouriIncomeByOwner
from risk_engine.missouri_tax_forecast import Missouri2029PolicyForecast, MissouriFundingBasis
from risk_engine.tax import TaxTables


_YEARS = (2027, 2028, 2029, 2030, 2031)
_CENT = Decimal('.01')
_RATE_GRID = Decimal('.000000000001')
_BALANCE_LIMIT = Decimal(1_000_000)


@dataclass(frozen=True, slots=True)
class MissouriMarketYear:
    """Name one cash year with net simple traditional return and annual inflation."""

    year: int
    traditional_return: Decimal
    inflation: Decimal

    def __post_init__(self) -> None:
        """Admit only reviewed finite annual rates and one calendar year per row."""
        rates = (self.traditional_return, self.inflation)
        if (type(self.year) is not int or any(not isinstance(rate, Decimal) or not rate.is_finite()
                                              or not -1 <= rate <= 1 or rate != rate.quantize(_RATE_GRID)
                                              for rate in rates)
                or self.inflation == -1):
            raise ValueError('Supply annual market rates in Decimal, at most 12 decimal places and between -1 and 1.'
                             ' Inflation must be greater than -1.')


@dataclass(frozen=True, slots=True)
class MissouriMarketIdentity:
    """Bind the exact source and reviewed annual assumptions to the chosen scenario."""

    source_sha256: str
    scenario_number: int
    filing: str
    assumptions_sha256: str


@dataclass(frozen=True, slots=True)
class MissouriMarketPath:
    """A typed set of annual rates for exactly the admitted planning horizon."""

    identity: MissouriMarketIdentity
    years: tuple[MissouriMarketYear, ...]

    def __post_init__(self) -> None:
        """Require the original five consecutive calendar years in order."""
        if (not isinstance(self.identity, MissouriMarketIdentity) or not isinstance(self.years, tuple)
                or any(not isinstance(row, MissouriMarketYear) for row in self.years)
                or tuple(row.year for row in self.years) != _YEARS):
            raise ValueError('Supply an approved case identity and one market row for each year from 2027 through 2031.')


@dataclass(frozen=True, slots=True)
class _Period:
    """Freeze each year's cash, age, access and tax assumptions outside the market path."""

    policy: MissouriFundingBasis
    year_end_ages: tuple[int, ...]
    wages: tuple[Decimal, ...]
    payroll: Decimal
    spending: Decimal
    one_time: Decimal
    healthcare: tuple[Decimal, ...]
    access: Decimal


@dataclass(frozen=True, slots=True)
class MissouriMarketCase:
    """Read the selected source once and reuse its verified assumptions across paths."""

    identity: MissouriMarketIdentity
    opening: MissouriAnnualOpening
    traditional_owner: int
    _periods: tuple[_Period, ...]
    _tables: TaxTables


@dataclass(frozen=True, slots=True)
class MissouriMarketClose:
    """Retain current funding and the account close after this year's net return."""

    rates: MissouriMarketYear
    price_index: Decimal
    settlement: MissouriAnnualSettlement
    closing: MissouriAnnualOpening


@dataclass(frozen=True, slots=True)
class MissouriMarketResult:
    """Retain a complete path on success with its exact case identity."""

    identity: MissouriMarketIdentity
    years: tuple[MissouriMarketClose, ...]

    @property
    def first_shortfall_year(self) -> int | None:
        """Report the first year with at least one cent of tax or bills unpaid."""
        return next((row.rates.year for row in self.years
                     if row.closing.tax_payable + row.closing.bills_payable >= _CENT), None)


def _market_assumptions_digest(
    source: str, scenario: int, filing: str, owner: int, periods: tuple[_Period, ...],
) -> str:
    """Bind the exact preparation facts independently of any sampled path."""
    key = json.dumps(
        {'source': source, 'scenario': scenario, 'filing': filing,
         'owner': owner, 'periods': [asdict(period) for period in periods]},
        sort_keys=True, separators=(',', ':'), default=str,
    )
    return sha256(key.encode()).hexdigest()


def prepare_missouri_market_case(
    source: Path, approved: MissouriAge65DrawCertificate, forecast_2029: Missouri2029PolicyForecast,
    facts_2029: Missouri2029Age65Facts, dated: tuple[MissouriAgedYearInputs, ...], *, access_2029: Decimal,
) -> MissouriMarketCase:
    """Freeze the existing approved case without importing any calculated path balance."""
    base = settle_missouri_aged_horizon(
        source, approved, forecast_2029, facts_2029, dated, access_2029=access_2029,
    )
    first = approved.review.first
    if first.layout_version in (SHARED_LAYOUT, RETIREMENT_LAYOUT):
        read_shared_age65_layout(source, retirement=first.layout_version == RETIREMENT_LAYOUT)
    payload = source.read_bytes()
    if sha256(payload).hexdigest() != first.source_sha256:
        raise ValueError('Use the exact approved Plan Inputs source for the Missouri path.')
    settlements = (first.settlement, base.review_2029.previous_2028, base.review_2029.annual_2029,
                   *(item.annual for item in base.later_years))
    initial = first.settlement.opening
    owner = first.traditional_owner
    initial_balance = initial.owners[owner - 1].balance
    policies = (approved.review.policy.state_chart, approved.review.policy, forecast_2029,
                *(item.policy for item in dated))
    access = (
        Decimal(str(first.settlement.funding.quote.draws[owner - 1].accessible_balance)),
        Decimal(approved.capacity_cents).scaleb(-2), min(access_2029, initial_balance),
        *(min(item.access, initial_balance) for item in dated),
    )
    healthcare = ((Decimal(0),) * len(initial.owners), tuple(o.cash_cost for o in approved.review.facts_2028.owners),
                  facts_2029.healthcare_by_owner, *(item.healthcare_by_owner for item in dated))
    with BytesIO(payload) as data, closing(load_workbook(data, read_only=True, keep_links=False)) as workbook:
        ordered = OrderedInputWorkbook(workbook, expected_layout=first.layout_version)
        col = 'DEF'[first.scenario_number - 1]
        through = _integer(_literal(ordered.inputs, f'{col}53', 'Plan through age'), 'Plan through age', 0, 125)
        if through != settlements[-1].next_opening.owners[0].age:
            raise ValueError('The reviewed market path ends in 2031. Use a Plan Inputs horizon that ends in 2031.')
        tables = _tables(ordered['Tax_Tables'])
        periods = []
        for settlement, policy, limit, health in zip(settlements, policies, access, healthcare, strict=True):
            dated_cost = _expenses(ordered.inputs, year=policy.year)
            quote = settlement.funding.quote
            base_spending = Decimal(settlement.bills_due_cents).scaleb(-2) - dated_cost - sum(health)
            periods.append(_Period(
                policy, tuple(draw.income.age for draw in quote.draws),
                tuple(Decimal(str(draw.income.federal_ordinary_before_social_security)) for draw in quote.draws),
                Decimal(str(quote.federal_payroll_tax)), base_spending, dated_cost, health, limit,
            ))
    dated_periods = tuple(periods)
    identity = MissouriMarketIdentity(first.source_sha256, first.scenario_number, initial.filing,
                                      _market_assumptions_digest(first.source_sha256, first.scenario_number,
                                                                 initial.filing, owner, dated_periods))
    return MissouriMarketCase(identity, initial, owner, dated_periods, tables)


def _cents(value: Decimal) -> Decimal:
    """Round only a price- or market-adjusted amount to cents, with ties up."""
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def _fund_path_year(
    case: MissouriMarketCase, opening: MissouriAnnualOpening, period: _Period, price: Decimal,
    living: Decimal | None = None, medical_reserve: Decimal = Decimal(0), *,
    minimum_draw_cents: int = 0, require_worksheet_width: bool = True,
) -> MissouriAnnualSettlement:
    """Reprice the scheduled cash and verify the reachable funding range."""
    access = min(opening.owners[case.traditional_owner - 1].balance, period.access)
    living_cost = period.spending * price if living is None else living
    bills = _cents(living_cost) + _cents(period.one_time * price) + sum(period.healthcare) + medical_reserve
    wages = sum(period.wages, Decimal(0))
    obligations = opening.tax_payable + opening.bills_payable + bills
    scope_error = f'The Missouri {opening.year} path exceeds the reviewed $75,000 cash or obligation width.'
    if require_worksheet_width and max(opening.cash + wages + access, obligations) > _LIMIT:
        raise ValueError(scope_error)
    draws = tuple(MissouriOwnerDraw(
        owner_number=owner.owner_number, opening_balance=float(owner.balance),
        accessible_balance=float(access) if owner.owner_number == case.traditional_owner else 0.0, withdrawal=0.0,
        income=MissouriIncomeByOwner(age=age, federal_ordinary_before_social_security=float(wage),
                                    federal_qualified_dividends=0, federal_net_capital_gain=0, gross_social_security=0),
    ) for owner, age, wage in zip(opening.owners, period.year_end_ages, period.wages, strict=True))
    senior = tuple(draw.owner_number for draw in draws if draw.income.age >= 65)
    income = MissouriFundingInputs(
        ordinary_income=float(wages), payroll_tax=float(period.payroll), full_year_missouri_resident=True,
        standard_deduction=True, unsupported_items=(), confirmed_senior_owners=senior,
    )
    annual = _settle_missouri_annual(
        period.policy, case._tables, opening, income, draws, first_owner=case.traditional_owner,
        bills_due_cents=int(bills.scaleb(2)), minimum_draw_cents=minimum_draw_cents,
    )
    if require_worksheet_width:
        _worksheet_path_pricing(period.policy, case._tables, annual, int(access.scaleb(2)), seniors=senior)
    return annual


def _worksheet_path_pricing(
    policy: MissouriFundingBasis, tables: TaxTables, annual: MissouriAnnualSettlement, access_cents: int, *,
    seniors: tuple[int, ...], split_cash: bool = False,
) -> _OrderedIntervalPricing:
    """Prove all authorized workbook values fit its integer arithmetic."""
    opening = annual.opening
    available = opening.cash + Decimal(annual.ordinary_income_cents + access_cents).scaleb(-2)
    due = opening.tax_payable + opening.bills_payable + Decimal(annual.bills_due_cents).scaleb(-2)
    width = MAX_CASH_CENTS // 100 if split_cash else _LIMIT
    problem = f'The Missouri {opening.year} path exceeds the reviewed ${width:,} cash or obligation width.'
    if max(available, due) > width:
        raise ValueError(problem)
    pricing = _ordered_interval_pricing(policy, tables, annual, access_cents, confirmed_senior_owners=seniors)
    largest_tax = max(pricing.quote(hi).cash_tax_due for _, hi in pricing.spans)
    if largest_tax > _LIMIT or largest_tax + due > width:
        raise ValueError(problem)
    return pricing


def _close_market_year(
    annual: MissouriAnnualSettlement, rates: MissouriMarketYear, price: Decimal, traditional_owner: int,
) -> MissouriMarketClose:
    """Apply the dated return only to the balance left after funding the year."""
    owners = tuple(
        replace(owner, balance=_cents(owner.balance * (1 + rates.traditional_return)))
        if owner.owner_number == traditional_owner else owner
        for owner in annual.next_opening.owners
    )
    if any(owner.balance > _BALANCE_LIMIT for owner in owners):
        raise ValueError(f'The Missouri {rates.year} path exceeds the reviewed $1 million closing IRA balance.')
    return MissouriMarketClose(rates, price, annual, replace(annual.next_opening, owners=owners))


def _price_missouri_market_path(
    case: MissouriMarketCase, path: MissouriMarketPath, *,
    living_cut: Callable[[int, MissouriAnnualOpening, Decimal], Decimal] | None = None,
    medical_reserves: tuple[Decimal, ...] | None = None,
) -> tuple[MissouriMarketResult, tuple[Decimal, ...]]:
    """Run the dated settlement and retain cents actually removed from living costs."""
    if not isinstance(case, MissouriMarketCase) or not isinstance(path, MissouriMarketPath) or path.identity != case.identity:
        raise ValueError('Use a path bound to the exact approved Missouri source, scenario and dated assumptions.')
    if medical_reserves is None:
        medical_reserves = (Decimal(0),) * len(_YEARS)
    if (type(medical_reserves) is not tuple or len(medical_reserves) != len(_YEARS)
            or any(not isinstance(reserve, Decimal) or not reserve.is_finite()
                   or not 0 <= reserve <= _LIMIT or reserve != _cents(reserve) for reserve in medical_reserves)):
        raise ValueError('Supply one nonnegative whole-cent Missouri medical reserve for each approved year.')
    opening, price, results, reductions = case.opening, Decimal(1), [], []
    with localcontext() as precision:
        precision.prec = 80
        for index, (period, rates) in enumerate(zip(case._periods, path.years, strict=True)):
            price *= 1 + rates.inflation
            living = period.spending * price
            cut = Decimal(0) if living_cut is None else living_cut(index, opening, living)
            if not isinstance(cut, Decimal) or not cut.is_finite() or not 0 <= cut <= living:
                raise ValueError(f'The Missouri {rates.year} living cost reduction is outside its available budget.')
            annual = _fund_path_year(case, opening, period, price, living - cut, medical_reserves[index])
            reductions.append(_cents(living) - _cents(living - cut))
            close = _close_market_year(annual, rates, price, case.traditional_owner)
            opening = close.closing
            results.append(close)
    return MissouriMarketResult(case.identity, tuple(results)), tuple(reductions)


def price_missouri_market_path(case: MissouriMarketCase, path: MissouriMarketPath) -> MissouriMarketResult:
    """Price a fixed scoped path, crediting returns after the year's cash settlement."""
    return _price_missouri_market_path(case, path)[0]
