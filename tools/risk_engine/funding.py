"""Annual draw search shared by deterministic and risk-path projections."""

from dataclasses import dataclass, replace
from decimal import Decimal
from math import isfinite

from . import drop_search
from .cash_precision import decimal_sum
from .funding_domain import CashQuote, FundingCutoff, Money, select_funding_cent
from .missouri_editable_tax import MissouriAtParFacts, MissouriAtParQuote
from .owned_brokerage import BrokerageOwnership, BrokerageSale
from .shared_state_quote import SharedStateQuote
from .state_quote import LegacyGrid
from .tax import TaxInputs, TaxResult, YearTax

# The workbook's drop rows per conversion pass (``funding_search.DROP_PROBES``).
DROP_PROBES = 8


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
    def __init__(self, tax: YearTax, income: TaxInputs, cash: FundingInputs) -> None:
        """Load the annual cash facts and build common withdrawal breakpoints."""
        if cash.brokerage_ownership is None:
            if cash.missouri_at_par is not None:
                raise ValueError('Confirm actual brokerage ownership for the Missouri calculation.')
            money_fields = ('cash_income', 'required_spending', 'hsa_paid', 'opening_tax_payable')
            if any(isinstance(getattr(cash, field), Decimal) for field in money_fields):
                # Pooled, unowned scenarios still use the released float convention.
                cash = replace(cash, **{field: float(getattr(cash, field)) for field in money_fields})
        self.tax = tax
        self.income = income
        self.cash = cash
        self.capacity = cash.taxable_available + cash.traditional_available + cash.roth_available
        room = max(0.0, cash.traditional_available - cash.mandatory)
        preferred = min(room, cash.headroom) if cash.order == 2 else 0.0
        self.broker_low = (cash.traditional_available if preferred >= room
                           else cash.mandatory + preferred)
        self.broker_high = self.broker_low + cash.taxable_available
        self.traditional_high = cash.traditional_available + cash.taxable_available
        self.gain_share = 1.0 - cash.basis_ratio
        self.aca = cash.aca_actual > 0 and cash.aca_benchmark > 0 and cash.aca_fpl > 0
        self.conversion = cash.conversion_allowed and cash.requested_conversion > 0 and cash.opening_traditional > 0
        self.ownership = cash.brokerage_ownership
        self.missouri_quote = self._check_owned_scope(self.ownership) if self.ownership is not None else None

    def _check_owned_scope(self, ownership: BrokerageOwnership) -> MissouriAtParQuote | None:
        """Certify that the restricted owner's fiscal inputs stay fixed or tax free."""
        cash, income, tax = self.cash, self.income, self.tax
        opening = ownership.pool
        if (cash.taxable_available, cash.opening_brokerage_basis) != (float(opening.value), float(opening.basis)):
            raise ValueError('Brokerage owners must reconcile to the opening market value and cost basis.')
        if cash.order != 1 or any((cash.traditional_available, cash.roth_available, cash.opening_traditional,
                                   cash.requested_conversion, cash.mandatory, cash.hsa_paid,
                                   cash.aca_actual, cash.aca_benchmark)):
            raise ValueError('This owned brokerage check requires brokerage-only funding without premium credits.')
        if any((income.qualified_dividends, income.investment_interest, income.tax_exempt_interest,
                income.social_security, income.hsa_contribution, income.payroll_tax,
                income.sdi, income.opening_ca_loss)):
            raise ValueError('This owned brokerage check requires zero benefits, payroll and brokerage yields.')
        filers = 1 if tax.filing_status == 'Single' else 2
        if tax.filing_status not in ('Single', 'MFJ') or len(ownership.accounts) != filers:
            raise ValueError('Confirm each active owner of the brokerage accounts.')
        if cash.missouri_at_par is not None:
            if not isinstance(cash.missouri_at_par, MissouriAtParFacts):
                raise ValueError('Supply the confirmed Missouri owner facts.')
            if income.opening_federal_loss or any(account.value != account.basis for account in ownership.accounts):
                raise ValueError('The Missouri quote preview requires each brokerage account at cost without loss carry.')
            # Every sale returns basis. Fixed ordinary income therefore prices
            # the same federal and state liability on the entire withdrawal interval.
            return cash.missouri_at_par.quote(tax, income)
        # With no other income and nonnegative basis, sale proceeds bound the
        # largest possible AGI and AMT income on this account over the whole range.
        deductions = min(tax.federal_deduction, tax._amt_exemption, tax._amt_phaseout, tax._niit_threshold)
        if (tax.state.charges_state_tax
                or opening.value > Decimal(str(deductions)) or income.ordinary_income):
            raise ValueError('This owned brokerage check requires a federal-only, tax-free funding range.')
        return None

    def _brokerage_sale(self, request: Money, proceeds: float) -> tuple[float, tuple[BrokerageSale, ...]]:
        """Derive the candidate's realized gain from the actual owned sale."""
        if self.ownership is None:
            return proceeds * self.gain_share, ()
        if not isinstance(request, Decimal):
            raise ValueError('An owned brokerage sale requires an exact decimal request.')
        sales = self.ownership.propose(request)
        return float(decimal_sum(*(sale.realized_gain for sale in sales))), sales

    def _draws(self, draw: float, convert: bool) -> tuple[float, float, float, float]:
        cash = self.cash
        taxable = (cash.taxable_available if draw >= self.broker_high
                   else min(cash.taxable_available, max(0.0, draw - self.broker_low)))
        if draw >= self.traditional_high:
            traditional = cash.traditional_available
        elif draw <= self.broker_high:
            traditional = min(max(draw, cash.mandatory), self.broker_low)
        else:
            traditional = min(cash.traditional_available, max(self.broker_low, draw - cash.taxable_available))
        roth = (cash.roth_available if draw >= self.capacity
                else min(cash.roth_available, max(0.0, draw - self.traditional_high)))
        conversion = 0.0
        if convert:
            conversion = min(max(0.0, cash.opening_traditional - traditional), cash.requested_conversion)
            if cash.order == 2:
                conversion = min(conversion, max(0.0, cash.headroom - max(0.0, traditional - cash.mandatory)))
        return taxable, traditional, roth, conversion

    def _credit(self, magi: float) -> float:
        cash = self.cash
        return self.tax.premium_credit(magi, cash.aca_actual, cash.aca_benchmark, cash.aca_fpl) if self.aca else 0.0

    def _margin(self, taxable: float, traditional: float, roth: float, tax: float, credit: float) -> Money:
        cash = self.cash
        return (
            cash.cash_income + (taxable + traditional + roth) - cash.required_spending + cash.hsa_paid
            - cash.opening_tax_payable - tax + credit
        )

    def _quote(self, draw: float, convert: bool) -> tuple[Money, float]:
        """Use the same candidate score for the legacy and certified searches."""
        quote = self._score(draw, convert)
        return quote.margin, quote.marketplace_magi

    def _cash_quote(
        self, draws: tuple[float, float, float], sales: tuple[BrokerageSale, ...],
        tax: Money, credit: float, magi: float, agi: float,
    ) -> CashQuote:
        """Score the exact owned proceeds or the released pooled cash calculation."""
        if sales:
            cash = self.cash
            receipts, required, hsa_paid, tax_payable = (
                Decimal(str(value)) for value in (
                    cash.cash_income, cash.required_spending, cash.hsa_paid, cash.opening_tax_payable,
                )
            )
            proceeds = decimal_sum(*(sale.proceeds for sale in sales))
            return CashQuote(decimal_sum(receipts, proceeds, required.copy_negate(), hsa_paid, tax_payable.copy_negate()),
                             Decimal(str(tax)), Decimal(str(credit)), magi, agi)
        return CashQuote(self._margin(*draws, 0, 0), tax, credit, magi, agi)

    def _score(self, draw: Money, convert: bool) -> CashQuote:
        """Evaluate taxes and eligibility for one withdrawal and conversion."""
        taxable, traditional, roth, conversion = self._draws(float(draw), convert)
        realized, sales = self._brokerage_sale(draw, taxable)
        if self.missouri_quote is not None:
            if any(sale.realized_gain for sale in sales):
                raise ValueError('An owned brokerage sale at cost cannot realize a gain or loss.')
            candidate = self.missouri_quote
            return self._cash_quote((taxable, traditional, roth), sales, candidate.total_tax,
                                    0., candidate.federal.aca_magi, candidate.federal.agi)
        tax, magi, federal_agi = self.tax.cash_tax_and_income(
            self.income, traditional, conversion, realized,
        )
        return self._cash_quote((taxable, traditional, roth), sales, tax, self._credit(magi), magi, federal_agi)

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
        nodes = set()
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
        grid[self.capacity] = self._quote(self.capacity, convert)[0]
        state_axis = drop_search.on_state_agi(self.tax.state)
        target = (drop_search.target(self.tax.state, self._axis(self.capacity, convert, state_axis))
                  if grid[self.capacity] < 0 else 0.0)
        if not self.aca and target <= 0:
            return grid
        structural = self._structural_nodes()
        magis = [magi_zero]
        for draw in structural[1:]:
            grid[draw], magi = self._quote(draw, convert)
            magis.append(magi)
        if self.aca:
            for draw in self._aca_nodes(structural, magis) - grid.keys():
                grid[draw] = self._quote(draw, convert)[0]
        if target > 0 and max(grid.values()) < 0:
            for draw in self._drop_probes(structural, target, convert, state_axis):
                grid[draw] = self._quote(draw, convert)[0]
        return grid

    def _axis(self, draw: float, convert: bool, state_axis: bool) -> float:
        """Return the candidate's AGI on the state's drop axis: state AGI or federal AGI."""
        taxable, traditional, _, conversion = self._draws(draw, convert)
        realized, _ = self._brokerage_sale(draw, taxable)
        result = self.tax.evaluate(self.income, traditional, conversion, realized)
        return result.california_agi if state_axis else result.agi

    def _drop_probes(self, structural: list[float], target: float, convert: bool, state_axis: bool) -> list[float]:
        """Return the workbook's drop rows: Illinois regula falsi on AGI from the last bracketing structural pair.

        The rows of ``funding_search.drop_search``, step by step, so both searches price the same draws.
        """
        axes = [self._axis(draw, convert, state_axis) for draw in structural]
        pairs = [j for j in range(len(structural) - 1)
                 if structural[j + 1] > structural[j] and axes[j] <= target < axes[j + 1]]
        if not pairs:
            return []
        j = pairs[-1]
        low, high = structural[j], structural[j + 1]
        f_low, f_high = axes[j] - target, axes[j + 1] - target
        draws: list[float] = []
        changes: list[float] = []
        for row in range(DROP_PROBES):
            if row:
                change = self._axis(draws[-1], convert, state_axis) - target
                twice = row > 1 and changes[-1] <= 0
                if change <= 0:
                    low, f_low, f_high = draws[-1], change, f_high * (0.5 if twice else 1)
                else:
                    high, f_high, f_low = draws[-1], change, f_low * (0.5 if row > 1 and not twice else 1)
                changes.append(change)
            draws.append((low * f_high - high * f_low) / (f_high - f_low))
        return draws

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

            def certified_selection(convert: bool) -> _Selection:
                """Search the complete certified cash domain for one conversion pass."""
                return _Selection(*select_funding_cent(
                    lambda draw: self._score(draw, convert), capacity, structural, cutoffs,
                    exhaustion_endpoints=owned_endpoints,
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
        """Record the final taxes, funding amounts and verified cash status."""
        taxable, traditional, roth, conversion = self._draws(float(selected.draw), convert)
        realized, sales = self._brokerage_sale(selected.draw, taxable)
        state_income = None
        exact_tax_due = None
        if self.missouri_quote is None:
            tax = self.tax.evaluate(self.income, traditional, conversion, realized)
            credit = self._credit(tax.aca_magi)
            total_tax = tax.total_tax
            if isinstance(self.tax.state, SharedStateQuote):
                state_income = (tax.california_taxable, tax.state_income_tax)
        else:
            candidate = self.missouri_quote
            tax, credit = candidate.federal, 0.
            exact_tax_due = total_tax = candidate.total_tax
            state_income = (candidate.state_taxable, candidate.state_due)
        posted = self._cash_quote((taxable, traditional, roth), sales, total_tax, credit, tax.aca_magi, tax.agi)
        margin = posted.margin
        if certified:
            scored = self._score(selected.draw, convert)
            if posted != scored or (margin >= 0) != selected.funded:
                raise ValueError('The settlement does not match the certified funding quote.')
            status = "Funded" if selected.funded else "Unfunded"
        elif selected.bisected and (selected.draw - selected.lower > 0.005 or margin < -0.005):
            status = "Check funding convergence"
        else:
            status = "Unfunded" if margin < -0.009999 else "Funded"
        return FundingResult(selected.draw, selected.lower, taxable, traditional, roth, conversion,
                             realized, credit, margin, tax, status, sales, state_income, exact_tax_due)


def solve_funding(
    year_tax: YearTax, tax_inputs: TaxInputs, funding_inputs: FundingInputs, *, exact: bool = False
) -> FundingResult:
    """Choose the first feasible interval, then refine the annual cash balance.

    A regular projection skips a conversion when its cash need is infeasible.
    Conversion comparisons pass ``exact=True`` to retain the requested policy.
    Eligible dated schedules select whole-cent requests and exact exhaustion.
    """
    return _FundingSearch(year_tax, tax_inputs, funding_inputs).solve(exact)
