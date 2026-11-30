"""Independent unrounded draw search for bounded ordinary Oregon income.

The supported math is monotone between structural and policy thresholds.
Cash and tax quotes use binary64. Sub-cent differences at a smooth root are
subject to the underlying floating arithmetic, as in the annual model.
"""

from dataclasses import dataclass
from functools import cache
from math import fsum, inf, isclose
from struct import pack, unpack

from .funding import FundingInputs, _FundingSearch
from .oregon_funding import OregonCandidatePricer, OregonFundingTax
from .oregon_guarded_search import (
    OregonGuardedFundingResult, _MAX_DOLLARS, _bounded, _first_true,
    _partition_candidate_intervals, _validate_marginal_rates, _validate_ordinary_inputs,
)
from .oregon_tax import OregonIncomeBasis, _income_chart


@dataclass(frozen=True, slots=True)
class _Trial:
    """Keep the withdrawal components and quote for one draw."""

    draws: tuple[float, float, float]
    tax: OregonFundingTax
    margin: float


def _rank(draw: float) -> int:
    """Map a finite nonnegative binary64 draw to its ordered rank."""
    return unpack('>Q', pack('>d', abs(draw)))[0]


def _draw(rank: int) -> float:
    """Recover a draw without changing its binary64 value."""
    return unpack('>d', pack('>Q', rank))[0]


def _validate(pricer: OregonCandidatePricer, cash: FundingInputs, aca_eligible: bool) -> None:
    """Require the same priced annual facts and a proved funding domain."""
    if not isinstance(pricer, OregonCandidatePricer):
        raise ValueError('Oregon funding needs the annual candidate pricer.')
    _validate_ordinary_inputs(pricer.income, cash, aca_eligible)
    if (pricer.aca_actual, pricer.aca_benchmark, pricer.aca_fpl) != (cash.aca_actual, cash.aca_benchmark, cash.aca_fpl):
        raise ValueError('Oregon candidate and funding must use matching ACA facts.')
    if pricer.oregon_income_additions or pricer.oregon_income_subtractions:
        raise ValueError('Oregon funding excludes separate state income adjustments.')

    ordinary = _bounded(pricer.income.ordinary_income, 'ordinary income')
    taxable = _bounded(cash.taxable_available, 'brokerage capacity')
    traditional = _bounded(cash.traditional_available, 'traditional capacity')
    roth = _bounded(cash.roth_available, 'Roth capacity')
    if _bounded(cash.mandatory, 'mandatory draw') > traditional:
        raise ValueError('Oregon funding mandatory draw exceeds traditional capacity.')
    if traditional > _bounded(cash.opening_traditional, 'opening traditional balance'):
        raise ValueError('Oregon funding traditional capacity exceeds the opening balance.')
    _bounded(cash.headroom, 'traditional headroom')
    ratio = _bounded(cash.basis_ratio, 'brokerage basis ratio')
    if taxable and ratio != 1:
        raise ValueError('Oregon funding requires at-par brokerage.')
    if fsum((taxable, traditional, roth, ordinary)) > _MAX_DOLLARS:
        raise ValueError('Oregon funding combined income and draw capacity exceed the supported amount.')
    _validate_marginal_rates(pricer.federal_tax, aca_eligible)


def solve_oregon_funding_real(
    pricer: OregonCandidatePricer, cash: FundingInputs, *, aca_eligible: bool = False,
) -> OregonGuardedFundingResult:
    """Choose a funded draw in the earliest feasible regime or the best shortfall.

    Cash and account amounts keep their original precision. Confirm the
    household's ACA eligibility apart from modeled income before opting in.
    Federal and Oregon tax plus lost premium credit rise by at most .849 per
    dollar of draw within any regime after the mandatory draw plateau.
    """
    _validate(pricer, cash, aca_eligible)
    search = _FundingSearch(pricer.federal_tax, pricer.income, cash)
    joint = pricer.filing_status == 'MFJ'
    forecast = pricer.income_forecast
    if forecast is None:
        chart = _income_chart(joint, OregonIncomeBasis.LEGISLATIVE_REVENUE_2026)
    else:
        chart = forecast.joint_chart if joint else forecast.single_chart

    @cache
    def price(rank: int) -> _Trial:
        """Use the same draw for account balances, candidate tax and ACA cash."""
        requested = _draw(rank)
        taxable, traditional, roth, _ = search._draws(requested, False)
        draws = taxable, traditional, roth
        if not isclose(fsum(draws), max(requested, cash.mandatory), rel_tol=0, abs_tol=1e-8):
            raise ArithmeticError('Oregon funding draw did not conserve cash.')
        tax = pricer.price(traditional_draw=traditional, conversion=0, realized_gain=0)
        margin = fsum((cash.cash_income, *draws, cash.hsa_paid, tax.premium_credit,
                       -cash.required_spending, -cash.opening_tax_payable, -tax.tax_due))
        return _Trial(draws, tax, margin)

    chosen = 0
    if price(0).margin < 0 and search.capacity > 0:
        structural = {_rank(value) for value in search._structural_nodes()}
        structural.add(_rank(cash.mandatory))
        points = _partition_candidate_intervals(
            structural, _rank(search.capacity), lambda rank: price(rank).tax, joint,
            cash.aca_fpl if aca_eligible else 0, tuple(upper for upper, _, _, _ in chart if upper != inf),
        )
        chosen = max(points, key=lambda rank: (price(rank).margin, -rank))
        if price(chosen).margin >= 0:
            # Consecutive ranks retain both sides even when two thresholds are
            # closer than a fixed epsilon. Refine the first funded interval.
            first = next(index for index, rank in enumerate(points) if price(rank).margin >= 0)
            selected = _first_true(points[first - 1], points[first], lambda rank: price(rank).margin >= 0)
            if selected is None:
                raise ArithmeticError('The Oregon funding search lost its funded endpoint.')
            chosen = selected

    trial = price(chosen)
    return OregonGuardedFundingResult(_draw(chosen), *trial.draws, trial.tax, trial.margin, trial.margin >= 0)
