"""Annual draw search shared by deterministic and risk-path projections."""

from dataclasses import dataclass
from decimal import Decimal
from math import isfinite

from .allocation import AllocationFacts, plain_draws
from .funding_domain import CashQuote, FundingCutoff, Money, select_funding_cent
from .missouri_editable_tax import MissouriAtParFacts, MissouriAtParQuote
from .owned_brokerage import BrokerageOwnership, BrokerageSale
from .quote import QuoteFacts, post, quote, quote_cash, quote_facts, tax_floor
from .state_quote import LegacyGrid
from .tax import TaxInputs, TaxResult, YearTax


@dataclass(frozen=True, slots=True)
class FundingInputs:
    """Annual cash need, account access, and the selected withdrawal policy."""

    cash_income: Money
    required_spending: Money
    hsa_paid: Money
    opening_tax_payable: Money
    taxable_available: float
    traditional_available: float
    roth_available: float
    mandatory: float
    headroom: float
    opening_traditional: float
    basis_ratio: float
    requested_conversion: float
    order: int
    conversion_allowed: bool
    aca_actual: float = 0.0
    aca_benchmark: float = 0.0
    aca_fpl: float = 0.0
    opening_brokerage_basis: float | None = None
    brokerage_ownership: BrokerageOwnership | None = None
    missouri_at_par: MissouriAtParFacts | None = None


@dataclass(frozen=True, slots=True)
class FundingResult:
    """The chosen draw of a year as its quote priced it.

    ``interest`` and ``dividends`` are the brokerage income the quote taxed for this draw, and
    ``brokerage_basis_sold`` the basis that left a pooled account with the sale (``None`` for
    owned accounts). The annual ledger books these numbers and computes none of its own.
    """

    requested_draw: Money
    lower_draw: Money
    taxable_draw: float
    traditional_draw: float
    roth_draw: float
    conversion: float
    realized_gain: float
    premium_credit: float
    margin: Money
    tax: TaxResult
    status: str
    brokerage_sales: tuple[BrokerageSale, ...] = ()
    state_income: tuple[Money, Money] | None = None
    exact_tax_due: Decimal | None = None
    interest: float = 0.0
    dividends: float = 0.0
    brokerage_basis_sold: float | None = None

    @property
    def total_tax(self) -> Money:
        """Include a separately quoted state liability in the amount actually due."""
        return self.tax.total_tax if self.exact_tax_due is None else self.exact_tax_due


@dataclass(frozen=True, slots=True)
class _Selection:
    """Draw, predecessor, and feasibility before posting the detailed quote."""

    draw: Money
    lower: Money
    funded: bool
    bisected: bool = False


class _FundingSearch:
    """Choose a year's draw from the year's frozen quote facts.

    Every price comes from ``quote_cash`` or ``quote``, which read the facts and nothing of
    the search; the search keeps no quote, so solving a year twice gives the same result.
    ``allocation`` is the facts' own draw split, held by name for ``_draws``.
    """

    __slots__ = ('facts', 'allocation')

    facts: QuoteFacts
    allocation: AllocationFacts

    def __init__(self, tax: YearTax, income: TaxInputs, cash: FundingInputs) -> None:
        """Build the year's quote facts once; the scope checks run there."""
        self.facts = quote_facts(tax, income, cash)
        self.allocation = self.facts.allocation

    @property
    def tax(self) -> YearTax:
        """The year's tax rules."""
        return self.facts.tax

    @property
    def income(self) -> TaxInputs:
        """The year's income before any draw."""
        return self.facts.income

    @property
    def cash(self) -> FundingInputs:
        """The year's cash facts as the quote prices them."""
        return self.facts.cash

    @property
    def capacity(self) -> float:
        """The largest total draw."""
        return self.facts.allocation.capacity

    @property
    def broker_low(self) -> float:
        """The draw at which brokerage sales start."""
        return self.facts.allocation.broker_low

    @property
    def broker_high(self) -> float:
        """The draw at which the brokerage account is used up."""
        return self.facts.allocation.broker_high

    @property
    def traditional_high(self) -> float:
        """The draw at which the traditional account is used up."""
        return self.facts.allocation.traditional_high

    @property
    def gain_share(self) -> float:
        """The share of pooled brokerage proceeds that is gain."""
        return 1.0 - self.facts.cash.basis_ratio

    @property
    def aca(self) -> bool:
        """Whether a premium credit can apply this year."""
        return self.facts.marketplace

    @property
    def conversion(self) -> bool:
        """Whether a conversion can apply this year."""
        return self.facts.conversion

    @property
    def ownership(self) -> BrokerageOwnership | None:
        """The owned brokerage accounts, when supplied."""
        return self.facts.ownership

    @property
    def missouri_quote(self) -> MissouriAtParQuote | None:
        """The fixed Missouri quote of an at-cost owned brokerage year."""
        return self.facts.missouri_quote

    def _draws(self, draw: float, convert: bool) -> tuple[float, float, float, float]:
        """Split a total draw across the accounts with the released arithmetic."""
        return plain_draws(self.allocation, draw, convert)

    def _quote(self, draw: float, convert: bool) -> tuple[float, float]:
        """Score one candidate of the grid search, whose cash amounts are scalar."""
        scored = self._score(draw, convert)
        margin = scored.margin
        if isinstance(margin, Decimal):
            raise TypeError('The grid search takes scalar cash amounts.')
        return margin, scored.marketplace_magi

    def _score(self, draw: Money, convert: bool) -> CashQuote:
        """Evaluate taxes and eligibility for one withdrawal and conversion."""
        return quote_cash(self.facts, draw, convert)

    def _structural_nodes(self) -> list[float]:
        cash = self.cash

        def draw_at_traditional(target: float) -> float:
            withdrawal = max(cash.mandatory, min(cash.traditional_available, target))
            return withdrawal if withdrawal <= self.broker_low else withdrawal + cash.taxable_available

        # Also partition capped conversions and the signed capital-loss line.
        loss_boundary = self.broker_low
        if self.gain_share:
            loss_boundary += max(0.0, min(
                cash.taxable_available, (self.income.opening_federal_loss - self.tax.loss_limit) / self.gain_share
            ))
        return sorted({
            0.0, self.broker_low, self.broker_high, self.traditional_high,
            self.capacity, draw_at_traditional(cash.opening_traditional - cash.requested_conversion),
            draw_at_traditional(cash.mandatory + cash.headroom - cash.requested_conversion),
            draw_at_traditional(cash.mandatory + cash.headroom), loss_boundary,
        })

    def _aca_nodes(self, structural: list[float], magis: list[float]) -> set[float]:
        nodes: set[float] = set()
        intervals = tuple(zip(structural, structural[1:], magis, magis[1:]))
        phases = ((0.0, self.broker_low), (self.broker_low, self.broker_high), (self.broker_high, self.capacity))
        fpl = self.cash.aca_fpl
        for low, high in phases:
            if high <= low:
                continue
            for cutoff, inclusive_upper in ((fpl, False), (1.33 * fpl, False), (4 * fpl, True)):
                for a, b, magi_a, magi_b in intervals:
                    if a < low or b > high:
                        continue
                    lower_magi, upper_magi = sorted((magi_a, magi_b))
                    # 400% belongs to the subsidized side of the upper cliff.
                    crosses = lower_magi <= cutoff < upper_magi if inclusive_upper else lower_magi < cutoff <= upper_magi
                    if crosses:
                        point = a + (cutoff - magi_a) * (b - a) / (magi_b - magi_a)
                        epsilon = max(0.00001, abs(point) * 2e-15)
                        nodes.update((max(low, point - epsilon), point, min(high, point + epsilon)))
                        # The workbook uses the first crossing within each phase.
                        break
        return nodes

    def _grid(self, convert: bool) -> dict[float, float]:
        margin_zero, magi_zero = self._quote(0.0, convert)
        grid = {0.0: margin_zero}
        if margin_zero >= 0 or self.capacity == 0:
            return grid
        if not self.aca:
            grid[self.capacity] = self._quote(self.capacity, convert)[0]
            return grid
        structural = self._structural_nodes()
        magis = [magi_zero]
        for draw in structural[1:]:
            grid[draw], magi = self._quote(draw, convert)
            magis.append(magi)
        for draw in self._aca_nodes(structural, magis) - grid.keys():
            grid[draw] = self._quote(draw, convert)[0]
        return grid

    def _credit_cutoffs(self) -> tuple[FundingCutoff, ...]:
        """Locate the common Marketplace changes on actual candidate income."""
        if not self.aca:
            return ()
        fpl = self.cash.aca_fpl
        return (
            FundingCutoff(fpl, fpl, 'marketplace_magi'),
            FundingCutoff(1.33, 1.33 * fpl, 'marketplace_magi', divisor=fpl),
            FundingCutoff(4 * fpl, 4 * fpl, 'marketplace_magi', inclusive=False),
        )

    def _check_certified_inputs(self) -> None:
        """Verify the input assumptions used to bound the candidate intervals."""
        cash, income = self.cash, self.income
        nonnegative = (
            cash.taxable_available, cash.traditional_available, cash.roth_available, cash.mandatory,
            cash.headroom, cash.opening_traditional, cash.basis_ratio, cash.requested_conversion,
            cash.aca_actual, cash.aca_benchmark, cash.aca_fpl, income.social_security, income.qualified_dividends,
            income.opening_federal_loss, income.opening_ca_loss,
        )
        finite = (
            self.capacity, cash.cash_income, cash.required_spending, cash.hsa_paid, cash.opening_tax_payable,
            income.ordinary_income, income.investment_interest, income.tax_exempt_interest, income.hsa_contribution,
            income.payroll_tax, income.sdi,
        )
        if (any(not isfinite(value) or value < 0 for value in nonnegative)
                or any(not isfinite(value) for value in finite) or cash.mandatory > cash.traditional_available
                or cash.order not in (1, 2)):
            raise ValueError('Certified funding requires finite cash and valid account and tax facts.')

    def _legacy_selection(self, convert: bool) -> _Selection:
        """Keep the released grid and bisection when no exact proof is available."""
        grid = self._grid(convert)
        upper = min((draw for draw, margin in grid.items() if margin >= 0), default=None)
        if upper is None:
            # A credit cliff can make a partial draw preferable to full capacity.
            best_margin = max(grid.values())
            upper = min(draw for draw, margin in grid.items() if margin >= best_margin - 1e-7)
            return _Selection(upper, 0.0, False)
        if upper == 0:
            return _Selection(0.0, 0.0, True)
        lower = max(draw for draw in grid if draw < upper)
        for _ in range(49):
            middle = (lower + upper) / 2
            if middle == lower or middle == upper:
                break
            if self._quote(middle, convert)[0] < 0:
                lower = middle
            else:
                upper = middle
        return _Selection(upper, lower, True, bisected=True)

    def solve(self, exact: bool) -> FundingResult:
        """Choose one conversion pass and settle using the supported search."""
        requirements = () if self.ownership is not None else self.tax.funding_requirements(self.income, marketplace=self.aca)
        certified = not isinstance(requirements, LegacyGrid)
        search = self._legacy_selection
        if not isinstance(requirements, LegacyGrid):
            self._check_certified_inputs()
            capacity = self.ownership.pool.value if self.ownership is not None else self.capacity
            owned_endpoints = (self.ownership.first_limit,) if self.ownership is not None else ()
            structural = ((*owned_endpoints, capacity) if owned_endpoints else
                          (*self._structural_nodes(), self.cash.mandatory))
            cutoffs = (*requirements, *self._credit_cutoffs())
            # A pooled sale with a yield moves the income one way and the gain the other (H2).
            moving = self.ownership is None and bool(self.income.investment_interest or self.income.qualified_dividends)

            def certified_selection(convert: bool) -> _Selection:
                """Search the complete certified cash domain for one conversion pass."""
                return _Selection(*select_funding_cent(
                    lambda draw: self._score(draw, convert), capacity, structural, cutoffs,
                    exhaustion_endpoints=owned_endpoints,
                    tax_floor=(lambda low, high: tax_floor(self.facts, low, high, convert)) if moving else None,
                ))

            search = certified_selection

        convert = self.conversion
        selected = search(convert)
        if not selected.funded and convert and not exact:
            convert = False
            selected = search(convert)
        return self._settle(selected, convert, certified=certified)

    def _settle(
        self, selected: _Selection, convert: bool, *, certified: bool,
    ) -> FundingResult:
        """Post the full quote of the selected draw with its verified cash status."""
        winner = quote(self.facts, selected.draw, convert)
        margin = winner.cash.margin
        if certified:
            scored = self._score(selected.draw, convert)
            if winner.cash != scored or (margin >= 0) != selected.funded:
                raise ValueError('The settlement does not match the certified funding quote.')
            status = "Funded" if selected.funded else "Unfunded"
        elif selected.bisected and (float(selected.draw) - float(selected.lower) > 0.005 or margin < -0.005):
            status = "Check funding convergence"
        else:
            status = "Unfunded" if margin < -0.009999 else "Funded"
        return post(winner, selected.lower, status)


def solve_funding(
    year_tax: YearTax, tax_inputs: TaxInputs, funding_inputs: FundingInputs, *, exact: bool = False
) -> FundingResult:
    """Choose the first feasible interval, then refine the annual cash balance.

    A regular projection skips a conversion when its cash need is infeasible.
    Conversion comparisons pass ``exact=True`` to retain the requested policy.
    Eligible dated schedules select whole-cent requests and exact exhaustion.
    """
    return _FundingSearch(year_tax, tax_inputs, funding_inputs).solve(exact)
