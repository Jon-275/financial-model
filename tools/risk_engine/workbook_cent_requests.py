"""TRANSITIONAL, deleted by unit K-5: the workbook's own request rule, to the cent.

The workbook's formulas still choose each year's draw to the cent; the engine walks whole
dollars of total draw (P-5, stage S4). Until the VBA engine writes the walk into the workbook
(unit K-5), ``annual.reconcile`` holds the workbook to this engine run under the workbook's
own request rule: the released grid and bisection, and the certified cent search (the search
of stage S3, "the walk undone"). Lead ruling of 2026-12-17, extending the owner ruling of
2026-12-16 (reconcile to the first sale).

Nothing else under ``tools`` may import this module, and ``annual.reconcile`` is its only
caller (``test_risk_reconcile_walk_undone.OnlyCallerTests``). No figure shown to a user
comes from it: ``run`` returns rows that ``reconcile`` compares and counts, and nothing more.

What is here: the search, moved unchanged from the engine of stage S3; the pieces of the
rest of ``tools`` that only the search used and that moved here with it (``FundingCutoff``,
``SearchBoundaries``, ``LegacyGrid``, ``search_boundaries``, ``funding_requirements``,
``tax_floor``); and ``run``, the one entry. Four pieces the search reads stay where their
private fields are and go with this module at K-5: ``YearTax.certify_federal_search``,
``tax.bad_rates``, the state quotes' ``chart_rates`` and ``YearTax.marketplace_magi_at_agi``;
``tax_floor`` reads the engine's own draw split (``quote._split``).
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from math import isfinite
from typing import Any, Literal

from . import annual
from . import quote as quote_rules
from .allocation import AllocationFacts, plain_draws
from .cash_precision import decimal_product
from .funding import FundingInputs, FundingResult
from .funding_domain import CashQuote, Money, _after_tax
from .missouri_editable_tax import MissouriAtParQuote
from .owned_brokerage import BrokerageOwnership
from .quote import QuoteFacts, post, quote, quote_cash, quote_facts
from .shared_state_quote import SharedStateQuote
from .state_quote import CaliforniaQuote, KansasQuote, NoStateIncomeTax
from .tax import TaxInputs, YearTax, bad_rates


@dataclass(frozen=True, slots=True)
class FundingCutoff:
    """An income threshold and a Marketplace MAGI hint used to locate it."""

    value: float
    magi_hint: float
    metric: Literal['federal_agi', 'marketplace_magi']
    inclusive: bool = True
    divisor: float = 1.0

    def is_higher(self, quote: 'CashQuote') -> bool:
        """Classify the actual quote using the rule's exact comparison."""
        income = getattr(quote, self.metric) / self.divisor
        return income >= self.value if self.inclusive else income > self.value


@dataclass(frozen=True, slots=True)
class SearchBoundaries:
    """Federal AGI values where the state charge steps; the certified search checks each side."""

    federal_agi: tuple[Decimal, ...]


@dataclass(frozen=True, slots=True)
class LegacyGrid:
    """Use the released grid-and-bisection search; ``reason`` says why no boundaries are certified."""

    reason: str


def search_boundaries(state: object) -> SearchBoundaries | LegacyGrid:
    """Return a state quote's dated steps for the certified search, or the released grid with its reason.

    The workbook searches the cents of a California year with a dated Form 540 exemption on
    both sides of each credit step; every other year keeps the released grid: a California
    forecast year, the no-tax states, Kansas and the shared state rows (Kansas, Oregon,
    Missouri). A state quote of any other kind is refused: the workbook has no rule for it.
    """
    if isinstance(state, CaliforniaQuote):
        if state.exemption is None:
            return LegacyGrid(f'the workbook search for {state.policy.version} does not test both sides of each credit step')
        return SearchBoundaries(state.exemption.agi_cutoffs())
    if isinstance(state, NoStateIncomeTax):
        return LegacyGrid('no-tax states are not yet admitted to the certified search')
    if isinstance(state, KansasQuote):
        return LegacyGrid('Kansas is not yet admitted to the certified search')
    if isinstance(state, SharedStateQuote):
        return LegacyGrid('the shared state rows are not yet admitted to the certified search')
    raise TypeError(f"The workbook's request rule has no search for a {type(state).__name__}.")


def funding_requirements(tax: YearTax, inputs: TaxInputs, *, marketplace: bool) -> tuple[FundingCutoff, ...] | LegacyGrid:
    """Supply the state's dated boundaries to the certified search, or name the released grid."""
    boundaries = search_boundaries(tax.state)
    if isinstance(boundaries, LegacyGrid):
        return boundaries
    if bad_rates(tax.state.chart_rates()):
        raise ValueError('Certified funding requires monotone tax charts.')
    tax.certify_federal_search(marketplace=marketplace)
    return tuple(FundingCutoff(float(agi), tax.marketplace_magi_at_agi(float(agi), inputs), 'federal_agi')
                 for agi in boundaries.federal_agi)


def tax_floor(facts: QuoteFacts, low: Money, high: Money, convert: bool) -> float:
    """Return a lower bound on the tax of every draw from ``low`` to ``high`` in a pooled year.

    The tax is a function of four amounts: the share of the account kept (which scales the
    interest, the dividends and the Kansas subset), the realized gain, the traditional draw and
    the conversion. Between two structural draws (account takeovers, conversion caps, the
    capital-loss line) each amount moves one way only. The floor prices the smaller end value
    of each amount, so it is at most the tax of any draw between exactly when the total tax
    never falls as one amount rises and the others stay (per-amount monotone total tax).
    That is the condition, and the certified charts' "no negative rate" alone does not give
    it: a state term that depends on the premium credit falls as income rises (Oregon
    subtracts federal tax less the credit, up to a cap; Missouri deducts federal tax net of
    the credit), because the credit falls. Total tax still rises in each amount while such a
    term moves by less than one dollar per dollar of credit and the federal marginal rate plus
    the credit's slope stays below one, the Social Security torpedo included. The floor's mixed ends can put its Marketplace income below
    both ends', so its credit may exceed the larger end credit; under the same condition its
    tax stays a lower bound. Since H2 the share falls while the gain rises, so the tax at
    either end is no such bound.

    The draw split is the engine's own (``quote._split``), read through the module so a
    stage engine that puts an older brokerage rule back prices the floor with it too.
    """
    if facts.ownership is not None:
        raise ValueError('An owned brokerage year has no yield to move, and no floor is needed.')
    ends = (quote_rules._split(facts, low, convert), quote_rules._split(facts, high, convert))
    kept = min(ends, key=lambda end: (end.interest, end.dividends))
    return facts.tax.cash_tax_and_income(facts.income, min(end.traditional for end in ends),
                                         min(end.conversion for end in ends), min(end.realized for end in ends),
                                         interest=kept.interest, dividends=kept.dividends, share=kept.share)[0]


def _last_cent(draw: Money) -> int:
    """Return the largest cent request within the supplied balance."""
    if isinstance(draw, Decimal):
        return int(decimal_product(draw, Decimal(100)))
    return int(Decimal(str(draw)) * 100)


def _first_changed_cent(
    quote: Callable[[int], CashQuote], left: int, right: int, cutoff: FundingCutoff,
) -> int | None:
    """Locate and reprice the first cent assigned to the other side of a cutoff."""
    start, stop = quote(left), quote(right)
    higher = cutoff.is_higher
    first_side = higher(start)
    if first_side == higher(stop):
        return None
    # MAGI is affine here. Federal AGI was translated back through the taxable
    # Social Security schedule. Verify the guess against the actual tax quote.
    delta = stop.marketplace_magi - start.marketplace_magi
    if delta:
        estimated = left + (cutoff.magi_hint - start.marketplace_magi) * (right - left) / delta
        guess = min(right, max(left + 1, round(estimated)))
        if higher(quote(guess)) == first_side:
            left = guess
        elif higher(quote(guess - 1)) == first_side:
            return guess
        else:
            right = guess - 1
    while right - left > 1:
        mid = (right + left) // 2
        if higher(quote(mid)) == first_side:
            left = mid
        else:
            right = mid
    return right


def _regions(
    quote: Callable[[int], CashQuote], capacity: int, structural: Iterable[Money], cutoffs: Iterable[FundingCutoff],
) -> Iterable[tuple[int, int]]:
    """Yield ordered, disjoint intervals with monotone tax, receipts, and premium credit."""
    starts = sorted({0, capacity + 1, *(
        _last_cent(draw) + 1 for draw in structural if draw >= 0 and _last_cent(draw) < capacity
    )})
    thresholds = tuple(cutoffs)
    for left, after in zip(starts, starts[1:]):
        right = after - 1
        fences = {left, after}
        for cutoff in thresholds:
            crossing = _first_changed_cent(quote, left, right, cutoff)
            if crossing is not None:
                fences.add(crossing)
        ordered = sorted(fences)
        yield from ((lo, end - 1) for lo, end in zip(ordered, ordered[1:]))


def _no_better(upper: Money, best_margin: Money, best_tick: int, low: int) -> bool:
    """Say whether an interval from ``low`` whose margin is at most ``upper`` can hold no better cent."""
    return upper < min(best_margin, 0) or upper == best_margin < 0 and best_tick <= low


def select_funding_cent(
    quote_draw: Callable[[Money], CashQuote], capacity: Money, structural: Iterable[Money],
    cutoffs: Iterable[FundingCutoff], *, exhaustion_endpoints: Iterable[Money] = (),
    tax_floor: Callable[[Money, Money], Money] | None = None,
) -> tuple[Money, Money, bool]:
    """Return the earliest funded cent or the earliest draw at the best cash margin.

    The search splits the cents into regions at the structural draws and at the first cent
    on the other side of each cutoff, then halves each region from the left, discarding an
    interval of cents only when an upper bound on its margin shows that no cent in it pays
    (or beats the best margin so far). The result is the first paying cent exactly when that
    bound is at least the margin of every cent of the interval. On a region:

    - drawn cash before tax never falls as the draw rises, so the last cent's bounds it;
    - the premium credit is monotone: Marketplace MAGI is affine in the draw between
      structural draws (the share of a sale kept is linear in the sale, so H2 keeps this),
      and between cutoffs the credit never rises with MAGI; the larger end credit bounds it;
    - the tax is at least the smaller end tax when it is monotone on the interval. Before
      brokerage income followed the sale (H2) one amount moved at a time, so it was. Since
      H2 the interest and dividends fall while the gain rises, and the tax can fall and then
      rise; the smaller end tax then bounds it only while the tax rises by no more than the
      cash drawn, which the certified charts do not promise. ``tax_floor(low, high)`` gives
      a bound that needs only per-amount monotone total tax (``quote.tax_floor`` states the
      condition, including a state term that depends on the premium credit, as Oregon's and
      Missouri's do, moving by less than one dollar per dollar of credit). It is asked only when the
      end bound alone would discard the interval, and the smaller of the two is used, so
      with the floor the search discards no interval it kept before. A caller whose amounts
      move one at a time passes ``None``.
    """
    def amount(cent: int) -> Money:
        """Keep cent and fractional liquidation requests distinct when using exact cash."""
        return Decimal(f'{cent}e-2') if isinstance(capacity, Decimal) else cent / 100

    def quote(cent: int) -> CashQuote:
        """Price a representable cent. A quote is a pure function of its draw, so none is remembered."""
        return quote_draw(amount(cent))

    best_tick, best_margin = 0, quote(0).margin
    if best_margin >= 0:
        return amount(0), amount(0), True

    partial = sorted({point for point in exhaustion_endpoints
                      if 0 < point < capacity and point != amount(_last_cent(point))})
    endpoint_margins = {point: quote_draw(point).margin for point in partial}
    first_funded = next((point for point in partial if endpoint_margins[point] >= 0), None)
    final_cent = _last_cent(capacity if first_funded is None else first_funded)

    def prior(draw: Money, lower_cent: int) -> Money:
        """Keep a permitted fractional endpoint in the lower-bound evidence."""
        return max((amount(lower_cent), *(point for point in partial if point < draw)))

    for left, right in _regions(quote, final_cent, structural, cutoffs):
        pending = [(left, right)]
        while pending:
            low, high = pending.pop()
            first, last = quote(low), quote(high)
            first_margin, last_margin = first.margin, last.margin
            if first_margin >= 0:
                return amount(low), prior(amount(low), low - 1), True
            for tick, margin in ((low, first_margin), (high, last_margin)):
                if (margin, -tick) > (best_margin, -best_tick):
                    best_tick, best_margin = tick, margin
            if low == high:
                continue
            credit = max(first.premium_credit, last.premium_credit)
            upper = _after_tax(last.pre_tax_margin, min(first.tax, last.tax), credit)
            if tax_floor is not None and _no_better(upper, best_margin, best_tick, low):
                upper = _after_tax(last.pre_tax_margin, min(first.tax, last.tax, tax_floor(amount(low), amount(high))),
                                   credit)
            if _no_better(upper, best_margin, best_tick, low):
                continue
            mid = (high + low) // 2
            pending.extend(((mid + 1, high), (low, mid)))

    if first_funded is not None:
        return first_funded, prior(first_funded, final_cent), True

    # Include exact exhaustion when one or more balances contain a fractional cent.
    best_draw = amount(best_tick)
    for point, margin in endpoint_margins.items():
        if margin > best_margin or margin == best_margin and point < best_draw:
            best_draw, best_margin = point, margin
    if capacity > amount(final_cent):
        final_margin = quote_draw(capacity).margin
        if final_margin >= 0:
            return capacity, prior(capacity, final_cent), True
        if final_margin > best_margin:
            return capacity, amount(0), False
    return best_draw, amount(0), False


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
        requirements = () if self.ownership is not None else funding_requirements(self.tax, self.income, marketplace=self.aca)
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
    """Choose the first feasible interval, then refine the annual cash balance (the stage S3 search)."""
    return _FundingSearch(year_tax, tax_inputs, funding_inputs).solve(exact)


@dataclass(frozen=True, slots=True)
class HeldRun:
    """The plan's years under the workbook's own request rule, and where that rule ended, if it did.

    ``years`` are the audited rows of every year the rule finished. When the rule could not
    finish a year, ``ended_year`` is that calendar year and ``ended_reason`` the rule's own
    words; ``years`` then stops before it. Otherwise both are ``None``.
    """

    years: tuple[annual.YearResult, ...]
    ended_year: int | None = None
    ended_reason: str | None = None


def request_to_the_cent(year_tax: YearTax, tax_inputs: TaxInputs, funding_inputs: FundingInputs) -> FundingResult:
    """Choose one year's request by the workbook's rule; a year the rule cannot finish ends the run, with its reason.

    The search refuses a year whose facts it cannot bound (``ValueError``), cannot mix exact
    and scalar cash (``TypeError``) and may overflow or divide by zero on amounts the walk
    handles (``ArithmeticError``); the released bisection can also end in
    "Check funding convergence". Each is the rule's own end, reported with its words, never a crash.
    """
    try:
        funding = solve_funding(year_tax, tax_inputs, funding_inputs)
    except (ValueError, TypeError, ArithmeticError) as error:
        raise annual.RequestRuleEnded(str(error)) from error
    if funding.status not in ('Funded', 'Unfunded'):
        raise annual.RequestRuleEnded(f'the search ended in {funding.status}')
    return funding


def run(model: Any, returns: Sequence[Any]) -> HeldRun:
    """Run the model's plan on ``returns`` with the workbook's request rule choosing each year's draw.

    The model is not changed: a shallow copy carries the rule (``AnnualModel._request_rule``),
    so every other run of ``model`` uses the walk. Everything but the request rule is this
    engine as it runs.
    """
    held = copy.copy(model)
    held._request_rule = request_to_the_cent
    try:
        return HeldRun(tuple(held.run(returns, audit=True).years))
    except annual.RequestRuleEnded as ended:
        return HeldRun(ended.written, ended.year, ended.reason)
