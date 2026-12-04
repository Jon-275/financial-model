"""Settle later Missouri cash years from an authenticated owned IRA close."""

from dataclasses import dataclass, replace
from decimal import Decimal, localcontext
from fractions import Fraction
from pathlib import Path

from missouri_2033_joint import Missouri2033JointSettlement, settle_missouri_2033_joint
from missouri_market_path import (
    MissouriMarketCase, MissouriMarketClose, MissouriMarketPath, MissouriMarketResult, MissouriMarketYear, _Period, _cents,
    _close_market_year, _fund_path_year,
    price_missouri_market_path,
)
from missouri_market_trials import (
    MissouriMarketTrialWitness, MissouriMarketTrials, _MEDICAL_FLOORS,
    _baseline_reserves, _constant_path, _is_flexible, _living_cut, _price_verified_trial, _reserve,
    expected_missouri_retirement_stress,
)
from missouri_post_depletion import _indexed, _source_expenses
from missouri_retirement_medical import MissouriRetirementMedical, _whole_cash, require_zero_irmaa
from missouri_trial1_proof import _rate
from risk_engine.missouri_annual import MissouriAnnualOpening, MissouriOpeningOwner, pay_missouri_cash
from risk_engine.missouri_required_distribution import (
    MissouriOwnedIraPolicy, MissouriRequiredDistribution, read_missouri_required_distribution,
)
from risk_engine.missouri_tax_forecast import (
    Missouri2032JointPolicy, Missouri2033JointPolicy, MissouriIndexedYearPolicy, MissouriLaterJointPolicy,
    MissouriLaterSinglePolicy,
)
from risk_engine.paths import Guardrail


@dataclass(frozen=True, slots=True, kw_only=True)
class MissouriLaterCashInputs:
    """Keep the dated fiscal forecast, observed rates and actual healthcare costs."""

    rates: MissouriMarketYear
    policy: Missouri2032JointPolicy | Missouri2033JointPolicy | MissouriLaterJointPolicy | MissouriLaterSinglePolicy
    medical: tuple[MissouriRetirementMedical, ...]
    living_budget: Decimal
    requested_access: Decimal
    no_new_income_or_accounts: bool

    def __post_init__(self) -> None:
        """Keep both owners, the cash year and the inspected financial scope."""
        if (not isinstance(self.rates, MissouriMarketYear)
                or not isinstance(self.policy, (
                    Missouri2032JointPolicy, Missouri2033JointPolicy, MissouriLaterJointPolicy, MissouriLaterSinglePolicy,
                ))
                or self.rates.year != self.policy.year or self.no_new_income_or_accounts is not True):
            raise ValueError('Use matched dated Missouri forecasts, market rates and no new income or accounts.')
        _whole_cash(self.living_budget)
        _whole_cash(self.requested_access)
        owners = (1,) if isinstance(self.policy, MissouriLaterSinglePolicy) else (1, 2)
        if (type(self.medical) is not tuple
                or any(not isinstance(row, MissouriRetirementMedical) for row in self.medical)
                or tuple((row.owner_number, row.year) for row in self.medical)
                != tuple((owner, self.policy.year) for owner in owners)):
            raise ValueError('Supply dated full-year Medicare costs in actual filer order.')


@dataclass(frozen=True, slots=True)
class MissouriLaterCashYear:
    """Retain the actual income used for Medicare, minimum draw and closing ledger."""

    rates: MissouriMarketYear
    price_index: Decimal
    lookback_magi: Decimal
    dated_expenses: Decimal
    distribution: MissouriRequiredDistribution
    opening: MissouriAnnualOpening
    closing: MissouriAnnualOpening
    taxable_settlement: MissouriMarketClose | None
    living_cut: Decimal = Decimal(0)


@dataclass(frozen=True, slots=True)
class _LaterSource:
    """Retain the verified owner, schedule and dated expenses outside trial calculations."""

    case: MissouriMarketCase
    years: tuple[int, ...]
    distribution: MissouriOwnedIraPolicy
    expenses: tuple[Decimal, ...]


def _bind_later_source(
    source: Path, case: MissouriMarketCase, years: tuple[MissouriLaterCashInputs, ...], *,
    retirement_age: int | None = None,
) -> _LaterSource:
    """Authenticate the source once before pricing fixed and flexible paths."""
    dated = tuple(row.policy.year for row in years)
    distribution = read_missouri_required_distribution(
        source, source_sha256=case.identity.source_sha256, opening=case.opening,
        scenario_number=case.identity.scenario_number, traditional_owner=case.traditional_owner, regular_owned_ira=True,
    )
    expenses = _source_expenses(source, case, dated, zero_irmaa=True, retirement_age=retirement_age)
    return _LaterSource(case, dated, distribution, expenses)


def continue_missouri_later_ira(
    source: Path, case: MissouriMarketCase, prefix: Missouri2033JointSettlement,
    years: tuple[MissouriLaterCashInputs, ...],
) -> tuple[MissouriLaterCashYear, ...]:
    """Run a dated fixed-spending retirement path through depletion or age 105.

    The same owned IRA and two low-surcharge Medicare enrollees continue.
    The supplied market path begins after the verified 2033 fixed case.
    Every statutory draw comes from the actual previous nominal close.
    """
    if (not isinstance(case, MissouriMarketCase) or not isinstance(prefix, Missouri2033JointSettlement)
            or prefix.prefix.history.identity != case.identity):
        raise ValueError('Use the reviewed unshocked 2033 cash close for the same workbook and owners.')
    _require_years(years)
    if prefix != settle_missouri_2033_joint(
        source, case, prefix.prefix.policy, prefix.prefix.facts, prefix.policy, prefix.facts,
    ):
        raise ValueError('Carry the exact verified 2033 cash close into the later Missouri path.')
    return _continue_missouri_later_ira(source, case, prefix, years, baseline_inflation=Fraction(0))


def continue_missouri_later_single(
    source: Path, case: MissouriMarketCase, path: MissouriMarketPath, years: tuple[MissouriLaterCashInputs, ...],
    *, baseline_inflation: Fraction,
) -> tuple[MissouriLaterCashYear, ...]:
    """Continue the verified working Single plan into the same owner's retirement."""
    _require_single_case(case, years, baseline_inflation)
    history = price_missouri_market_path(case, path)
    bound = _bind_later_source(source, case, years, retirement_age=years[0].policy.age)
    return _settle_after_prefix(bound, history, years, baseline_inflation=baseline_inflation)


def continue_missouri_later_single_stress(
    source: Path, request: MissouriMarketTrials, years: tuple[MissouriLaterCashInputs, ...], *,
    trial_id: int, plan_end_age: int,
) -> tuple[MissouriLaterCashYear, ...]:
    """Settle a named market stress across the confirmed Single retirement calendar."""
    if not isinstance(request, MissouriMarketTrials):
        raise ValueError('Use the exact approved Missouri market request for retirement stresses.')
    fixed = request._fixed
    _require_single_case(fixed._case, years, Fraction(str(fixed._market.inflation)))
    if fixed._market.ages[-1] + 1 != fixed._market.retirement:
        raise ValueError('The Single retirement stresses must start at the confirmed retirement age.')
    return _settle_retirement_stress(source, request, years, trial_id=trial_id, plan_end_age=plan_end_age)


def continue_missouri_later_joint_stress(
    source: Path, request: MissouriMarketTrials, years: tuple[MissouriLaterCashInputs, ...], *,
    trial_id: int, plan_end_age: int,
) -> tuple[MissouriLaterCashYear, ...]:
    """Settle Joint stresses on the continuing owner calendar from 2032."""
    if not isinstance(request, MissouriMarketTrials):
        raise ValueError('Use the exact approved Missouri market request for retirement stresses.')
    _require_joint_case(request._fixed._case, years)
    return _settle_retirement_stress(source, request, years, trial_id=trial_id, plan_end_age=plan_end_age)


def _require_joint_case(case: MissouriMarketCase, years: tuple[MissouriLaterCashInputs, ...]) -> None:
    """Match both actual owners and the explicit early Medicare fiscal policies."""
    birth_years = tuple(case.opening.year - 1 - owner.age for owner in case.opening.owners)
    if (case.opening.filing != 'MFJ' or birth_years != (1964, 1963)
            or type(years) is not tuple or len(years) < 3
            or not all(isinstance(row, MissouriLaterCashInputs) for row in years)
            or not isinstance(years[0].policy, Missouri2032JointPolicy)
            or not isinstance(years[1].policy, Missouri2033JointPolicy)):
        raise ValueError('Use the reviewed Joint owners and both explicit 2032 and 2033 policies.')
    _require_years(years[2:])


def _settle_retirement_stress(
    source: Path, request: MissouriMarketTrials, years: tuple[MissouriLaterCashInputs, ...], *,
    trial_id: int, plan_end_age: int,
) -> tuple[MissouriLaterCashYear, ...]:
    """Extend the dated independent quote and preserve the original flexible-spending basis."""
    tape = expected_missouri_retirement_stress(request, trial_id, plan_end_age)
    fixed = request._fixed
    case, market = fixed._case, fixed._market
    baseline_inflation = Fraction(str(market.inflation))
    start = len(market.ages)
    length = len(tape) - start
    if len(years) < length or market.ages[-1] + 1 < market.retirement:
        raise ValueError('Supply every later Missouri fiscal year starting in the confirmed retirement period.')
    settings = years[:length]
    bound = _bind_later_source(source, case, settings, retirement_age=market.retirement)
    witness = MissouriMarketTrialWitness(
        request.snapshot_sha256, trial_id, None, (), MissouriMarketPath(case.identity, tape[:start]),
    )
    flexible = _is_flexible(trial_id)
    reserves = _baseline_reserves(request) if flexible else ()
    history = _price_verified_trial(request, witness, reserves).result
    floor = _MEDICAL_FLOORS.get(trial_id, Decimal(0))
    dated = tuple(_dated_retirement_cash(row, rate, floor)
                  for row, rate in zip(settings, tape[start:], strict=True))
    planned = ()
    if flexible:
        prefix = price_missouri_market_path(case, _constant_path(request, market.baseline, market.inflation))
        planned_return, inflation = _rate(market.retirement_baseline[1]), _rate(market.inflation)
        base = tuple(replace(row, rates=MissouriMarketYear(row.policy.year, planned_return, inflation))
                     for row in settings)
        planned = _settle_after_prefix(bound, prefix, base, baseline_inflation=baseline_inflation)
    return _settle_after_prefix(bound, history, dated, baseline_inflation=baseline_inflation,
                                guardrail=request._guardrail if flexible else None, planned=planned)


def _dated_retirement_cash(
    row: MissouriLaterCashInputs, rate: MissouriMarketYear, floor: Decimal,
) -> MissouriLaterCashInputs:
    """Keep both dated owners and add any nominal stress reserve to current medical costs."""
    owner, *others = row.medical
    extra = max(Decimal(0), floor - sum(record.cash_cost.dollars for record in row.medical))
    medical = (replace(owner, other_healthcare=owner.other_healthcare + extra), *others)
    return replace(row, rates=rate, medical=medical)


def _require_single_case(
    case: MissouriMarketCase, years: tuple[MissouriLaterCashInputs, ...], baseline_inflation: Fraction,
) -> None:
    """Match the continuing Single tax policies to the authenticated owner."""
    _require_years(years, single=True)
    if (not isinstance(case, MissouriMarketCase) or case.opening.filing != 'Single' or case.traditional_owner != 1
            or not isinstance(baseline_inflation, Fraction) or not -1 < baseline_inflation <= 1):
        raise ValueError('Use the reviewed Single market case with one owned traditional IRA and a finite inflation basis.')
    birth_year = case.opening.year - 1 - case.opening.owners[0].age
    if any(row.policy.birth_year != birth_year for row in years):
        raise ValueError('Keep the Single owner birth year from the authenticated opening ledger.')


def _settle_after_prefix(
    source: _LaterSource, history: MissouriMarketResult,
    years: tuple[MissouriLaterCashInputs, ...], *, baseline_inflation: Fraction,
    guardrail: Guardrail | None = None, planned: tuple[MissouriLaterCashYear, ...] = (),
) -> tuple[MissouriLaterCashYear, ...]:
    """Use the final working-year close and its actual Medicare lookbacks."""
    previous, last = history.years[-2:]
    policy = source.case._periods[-1].policy
    return _settle_later_cash(
        source, last, policy, Decimal(str(previous.settlement.funding.quote.federal.agi)),
        years, baseline_inflation=baseline_inflation,
        guardrail=guardrail, planned=planned,
    )


def _require_years(years: tuple[MissouriLaterCashInputs, ...], *, single: bool = False) -> None:
    """Require every later fiscal and market date in order."""
    first, policy = (2032, MissouriLaterSinglePolicy) if single else (2034, MissouriLaterJointPolicy)
    if (type(years) is not tuple or not years or any(not isinstance(row, MissouriLaterCashInputs) for row in years)
            or any(not isinstance(row.policy, policy) for row in years)
            or tuple(row.policy.year for row in years) != tuple(range(first, first + len(years)))):
        raise ValueError(f'Supply consecutive dated Missouri cash years starting in {first} for the confirmed filing.')


def _continue_missouri_later_ira(
    source: Path, case: MissouriMarketCase, prefix: Missouri2033JointSettlement,
    years: tuple[MissouriLaterCashInputs, ...], *, baseline_inflation: Fraction,
    guardrail: Guardrail | None = None, planned: tuple[MissouriLaterCashYear, ...] = (),
) -> tuple[MissouriLaterCashYear, ...]:
    """Use the proved opening ledger and reprice each supplied later year."""
    _require_years(years)
    bound = _bind_later_source(source, case, years)
    return _settle_later_cash(
        bound, prefix.closing, prefix.policy, Decimal(str(prefix.prefix.annual.funding.quote.federal.agi)),
        years, baseline_inflation=baseline_inflation, guardrail=guardrail, planned=planned,
        require_worksheet_width=True,
    )


def _settle_later_cash(
    source: _LaterSource, last: MissouriMarketClose, prior_policy: MissouriIndexedYearPolicy,
    previous_magi: Decimal, years: tuple[MissouriLaterCashInputs, ...], *, baseline_inflation: Fraction,
    guardrail: Guardrail | None = None, planned: tuple[MissouriLaterCashYear, ...] = (),
    require_worksheet_width: bool = False,
) -> tuple[MissouriLaterCashYear, ...]:
    """Carry verified income, accounts and bills through the same market and owner calendar."""
    if tuple(row.rates.year for row in years) != source.years:
        raise ValueError('Use the fiscal years authenticated with the Missouri workbook source.')
    if guardrail is not None and tuple(row.rates.year for row in planned) != source.years:
        raise ValueError('Match every later flexible cash year to a dated planned reserve.')
    previous_index = prior_policy.federal_index
    for row in years:
        if row.policy.federal_index < previous_index or row.policy.state_chart != prior_policy.state_chart:
            raise ValueError('Use a nondecreasing federal forecast with the approved Missouri chart.')
        previous_index = row.policy.federal_index
    case = source.case
    owner = case.traditional_owner
    opening, price = last.closing, last.price_index
    magi = {
        last.rates.year - 1: previous_magi,
        last.rates.year: Decimal(str(last.settlement.funding.quote.federal.agi)),
    }
    results = []
    with localcontext() as precision:
        # Keep the full price product across the prefix and all later annual observations.
        precision.prec = 12 * (years[-1].rates.year - case.opening.year + 1) + 50
        for offset, (row, expense) in enumerate(zip(years, source.expenses, strict=True)):
            year = row.policy.year
            price *= 1 + row.rates.inflation
            lookback = magi[year - 2]
            require_zero_irmaa(lookback, Fraction(price), baseline_inflation, row.medical, filing=opening.filing)
            balance = opening.owners[owner - 1].balance
            access = min(balance, row.requested_access)
            minimum = source.distribution.requirement(opening, accessible_balance=access)
            ages = tuple(person.age + 1 for person in opening.owners)
            zero = Decimal(0)
            living = row.living_budget * price
            cut = (_living_cut(guardrail, True, _reserve(opening), _reserve(planned[offset].opening), living)
                   if guardrail is not None else zero)
            if balance:
                period = _Period(row.policy, ages, (zero,) * len(ages), zero, row.living_budget, expense,
                                 tuple(person.cash_cost.dollars for person in row.medical), access)
                funding = _fund_path_year(case, opening, period, price, living - cut, zero,
                                          minimum_draw_cents=minimum.minimum_draw_cents,
                                          require_worksheet_width=require_worksheet_width)
                taxable = _close_market_year(funding, row.rates, price, owner)
                closing = taxable.closing
                magi[year] = Decimal(str(funding.funding.quote.federal.agi))
            else:
                taxable = None
                bills = (_cents(living - cut) + _indexed(expense, Fraction(price)).dollars
                         + sum(person.cash_cost.dollars for person in row.medical))
                prepayment = MissouriAnnualOpening(
                    year=year + 1, filing=opening.filing, cash=opening.cash,
                    owners=tuple(MissouriOpeningOwner(person.owner_number, person.age + 1, zero) for person in opening.owners),
                )
                _, closing = pay_missouri_cash(opening, prepayment, zero, bills)
                magi[year] = zero
            results.append(MissouriLaterCashYear(row.rates, price, lookback, expense, minimum, opening, closing, taxable,
                                                _cents(living) - _cents(living - cut)))
            opening = closing
    return tuple(results)
