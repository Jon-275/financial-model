"""Roll forward the workbook's cash and accounts under one market path."""

from bisect import bisect_right
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from copy import copy
from dataclasses import dataclass, field, replace
from decimal import Decimal
from itertools import accumulate
from math import floor, isfinite
from types import MappingProxyType
from typing import Any

from cell_numbers import refuse_subnormal
from filing_profile import PROFILE_ROW
from payroll_policy import PayrollReturnQuote
from state_policy import FLORIDA_POLICY
from .annual_payroll import AnnualPay
from .cash_precision import decimal_sum, owned_cash_tape
from .facts import (
    OpeningFacts, PlanFacts, YearFacts, input_rows, law_cells, plan_facts, scenario_inputs,
)
from .funding import FundingInputs, FundingResult, solve_funding
from .funding_direct import Counters, WalkNeedsReview
from .funding_domain import Money
from .missouri_editable_tax import MISSOURI_OWNER_PREVIEW, MissouriAtParFacts
from .owned_brokerage import BrokerageOwnership, BrokeragePosting, BrokerageSale
from .plan_inputs import PlanInputs
from .quote import pooled_closing
from .scenario import Scenario, YearSnapshot
from roth_contributions import reduced_limit

from .shared_state_quote import SharedStateQuote
from .state_quote import SharedHousehold
from .tax import TaxInputs, TaxResult, TaxTables, YearTax

SHORTFALL = 0.01


def roth_layer_draws(draw: float, access: tuple[float, ...]) -> tuple[float, ...]:
    """Split a Roth draw across the access layers in order, as Roth_Access!U:X does.

    A layer pays its whole access once the draw covers the access through it, the same
    breakpoint rule the funding draws use. Subtracting the earlier layers from the draw
    can fall an ulp short and leave a residue that compounds to the end of the plan.
    """
    through = tuple(accumulate(access))
    return tuple(limit if draw >= covered else min(limit, max(0, draw - used))
                 for limit, used, covered in zip(access, (0,) + through, through))


@dataclass(slots=True)
class State:
    taxable: float
    basis: float
    traditional: float
    hsa: float
    roth: tuple
    regular: tuple
    conversions: tuple
    seasoned: tuple
    first_ira_year: tuple
    federal_loss: float
    ca_loss: float
    irmaa_magi: tuple
    payable: Money = 0
    spending_payable: Money = 0
    cumulative_unpaid_spending: Money = 0
    sepp_balance: float = 0
    conversion_history: list = field(default_factory=list)
    brokerage_ownership: BrokerageOwnership | None = None
    first_workplace_roth_year: tuple[int | None, int | None] | None = None
    brokerage_cash_by_owner: tuple[Decimal, ...] = ()

    @property
    def balance(self):
        invested = self.taxable + self.traditional + sum(self.roth) + self.hsa
        return invested + float(decimal_sum(*self.brokerage_cash_by_owner)) if self.brokerage_cash_by_owner else invested


@dataclass(frozen=True, slots=True)
class Period:
    sheet: YearSnapshot
    year_tax: YearTax
    age: int
    spouse_age: int
    owner_age: int
    working: bool
    filing_status: str
    survivor: bool
    has_spouse: bool
    cpi: float
    tax_index: float
    baseline: tuple
    wages: float
    deferral: float
    hsa_contribution: float
    match: float
    social_security: float
    other_income: float
    exempt: float
    payroll: float
    sdi: float
    cash_income: float
    core_spending: float
    flexible_base: float
    one_off: float
    medical: float
    qualified_medical: float
    medicare_count: int
    surcharge_qualifies: bool
    legacy_irmaa_count: int
    irmaa_single: bool
    aca: tuple
    roth_target: float
    savings_capacity: tuple
    roth_phaseout: tuple | None
    savings_share: float
    rmd_divisor: float
    sepp_window: bool
    primary_wages: float
    dating_rate: float


@dataclass(frozen=True, slots=True)
class YearResult:
    year: int
    age: int
    real_balance: float
    nominal_balance: float
    real_shortfall: float
    nominal_shortfall: float
    real_cut: float
    audit: dict | None = None
    brokerage: BrokeragePosting | None = None
    brokerage_cash_by_owner: tuple[Decimal, ...] = ()
    unfunded: bool = False
    walk: tuple[Counters, ...] = field(default=(), compare=False, repr=False)

    @property
    def short(self) -> bool:
        """Say whether the year counts as a shortfall: a cent or more unpaid, or an Unfunded year with any shortfall.

        An Unfunded year is short even when its shortfall is under a cent (owner decision of
        2026-12-17, item 4), so the status and the first shortfall age always agree.
        """
        return self.nominal_shortfall >= SHORTFALL or (self.unfunded and self.nominal_shortfall > 0)


@dataclass(frozen=True, slots=True)
class PathResult:
    years: tuple
    opening_balance: float

    @property
    def ending_balance_real(self):
        return self.years[-1].real_balance if self.years else self.opening_balance

    @property
    def first_failure_age(self):
        return next((row.age for row in self.years if row.short), None)

    @property
    def max_cash_shortfall(self):
        return max((row.real_shortfall for row in self.years), default=0.0)

    @property
    def walk(self) -> Counters:
        """Add up the funding walk's counters over every pass of every year of the path."""
        total = Counters()
        for row in self.years:
            for counters in row.walk:
                total.add(counters)
        return total


@dataclass(frozen=True, slots=True)
class _CashSettlement:
    """Separate the draw's tax facts from all current tax due.

    ``interest``, ``dividends`` and ``brokerage_basis_removed`` are the chosen quote's own
    brokerage amounts (``quote.pooled_sale``); the year books them as they are.
    """

    draws: tuple[float, float, float]
    tax: TaxResult
    current_tax: Money
    premium_credit: float
    conversion: float
    realized_gain: float
    brokerage_basis_removed: float | None = None
    state_income: tuple[Money, Money] | None = None
    brokerage_sales: tuple[BrokerageSale, ...] = ()
    hold_brokerage_cash: bool = False
    interest: float = 0.0
    dividends: float = 0.0
    unfunded: bool = False
    walk: tuple[Counters, ...] = ()


class YearNeedsReview(WalkNeedsReview):
    """A year the funding walk sent to review: the run stops there, holding the years before it.

    ``written`` holds the computed rows of the years before it, so an output can show them as
    the owner decided on 2026-12-17 (item 4: earlier years shown, later ones withheld with a
    message). No production output shows them yet: ``run_risk`` stops and saves nothing, which
    keeps any prior report. The workbook's base-plan runner (unit K-6, not yet built) will show
    them. No later year is computed.
    """

    def __init__(self, cause: WalkNeedsReview, year: int, written: tuple[YearResult, ...]) -> None:
        """Keep the walk's review, its year and the years before it."""
        super().__init__(cause.rule, cause.piece, cause.convert, cause.detail)
        self.year, self.written = year, written
        self.args = (f'{year} needs review: {cause}. The run stops at that year, after computing the '
                     f'{len(written)} years before it. No year of this run is shown or saved.',)


class RequestRuleEnded(ValueError):
    """TRANSITIONAL, deleted by unit K-5: the workbook's own request rule could not finish a year.

    Raised only by ``workbook_cent_requests`` while ``reconcile`` runs the plan under the
    workbook's rule. ``reason`` is the rule's own words; ``run`` adds the year and the rows
    of the years before it. A run with the walk never raises it.
    """

    def __init__(self, reason: str) -> None:
        """Keep the rule's reason; the year and the earlier rows are added where the year is known."""
        super().__init__(reason)
        self.reason = reason
        self.year: int | None = None
        self.written: tuple[YearResult, ...] = ()


class AnnualModel:
    """Cache scenario inputs that are independent of returns, once per run.

    Every fact of the plan comes from ``plan_facts``: the entered inputs and law literals,
    computed again. No calculated cell of a saved workbook is read to build or run the model.
    A loaded scenario keeps its saved rows only for ``reconcile`` to compare results with.
    """

    # TRANSITIONAL, deleted by unit K-5: the rule that chooses a year's request in place of the
    # walk. Only ``workbook_cent_requests.run`` sets it, on a copy of the model, for ``reconcile``.
    _request_rule: Callable[[YearTax, TaxInputs, FundingInputs], FundingResult] | None = None
    # The year whose funding question ``asked_in`` keeps, on a copy of the model; None on every
    # model that produces shown results. Keeping it changes nothing the run computes.
    _asked_year: int | None = None
    _asked: list[tuple['Period', TaxInputs, FundingInputs, FundingResult]]

    def __init__(
        self, scenario: Scenario, *, confirmed_payroll: Mapping[int, PayrollReturnQuote] | None = None,
        facts: PlanFacts | None = None,
    ) -> None:
        """Build the annual ledger of a loaded scenario from facts computed from its entered inputs.

        ``facts`` replaces the plan's own facts with those of another price path or a later
        last age of the same inputs. ``confirmed_payroll`` binds dated payroll quotes to the
        working years.
        """
        inputs = scenario_inputs(scenario)
        self._set_up(scenario, inputs, plan_facts(inputs) if facts is None else facts, confirmed_payroll)

    def _bind(self, periods: tuple['Period', ...], wages: Mapping[int, tuple[float, float]],
              confirmed_payroll: Mapping[int, PayrollReturnQuote] | None) -> None:
        """Keep the plan's periods and bind dated payroll quotes to its working years."""
        self.periods = periods
        self.confirmed_payroll: dict[int, AnnualPay] = {}
        if confirmed_payroll is not None:
            working_years = {period.sheet.year: period for period in self.periods if period.working}
            if confirmed_payroll.keys() != working_years.keys():
                raise ValueError('Confirm dated payroll for every working year.')
            self.confirmed_payroll = {
                year: AnnualPay.from_quote(quote, working_years[year], self.scenario.state_policy.jurisdiction,
                                           wages[year])
                for year, quote in confirmed_payroll.items()
            }
        self.ages = tuple(period.age for period in self.periods)
        self.baseline_returns = tuple(period.baseline for period in self.periods)

    @classmethod
    def from_facts(
        cls, inputs: PlanInputs, facts: PlanFacts, *,
        confirmed_payroll: Mapping[int, PayrollReturnQuote] | None = None,
    ) -> 'AnnualModel':
        """Build the annual ledger from computed facts; no calculated cell is read.

        The policy step binds each year's tax quote through ``TaxTables.for_year`` and turns
        the year's facts into a ``Period``. ``run`` and its results are the same as for a
        model built from a loaded scenario. The tax table and the calculated ``Inputs`` rows
        are computed from ``inputs`` at full precision; the inflation rate the policy step
        dates published tax amounts with is each year's ``dating_rate``.
        """
        model = cls.__new__(cls)
        model._set_up(_scenario_of(inputs), inputs, facts, confirmed_payroll)
        return model

    def _set_up(self, scenario: Scenario, inputs: PlanInputs, facts: PlanFacts,
                confirmed_payroll: Mapping[int, PayrollReturnQuote] | None) -> None:
        """Set the model up from the plan's entered inputs and facts.

        The model's ``Inputs`` rows and tax table are the entered values with the calculated
        ones computed beside them; ``scenario`` supplies only what is not a fact of a year:
        the policy, the ownership facts and, for ``reconcile``, any saved rows.
        """
        values = {**inputs.values, **input_rows(inputs)}
        values[70] = len(facts.years) + 1
        values[53] = _whole(values[8]) + len(facts.years)
        tax = law_cells(inputs)
        scenario = replace(scenario, inputs=MappingProxyType(values), tax=MappingProxyType(tax))
        self.scenario = scenario
        self.inputs: Mapping[int, Any] = scenario.inputs
        self.tables = self._tax_tables(scenario, tuple(year.year for year in facts.years), facts.opening.year)
        self.owner = _whole(values[97]) - 1
        self.detailed_health = values[101] == 1
        self.retirement_age = _whole(values[10])
        self.opening_year = facts.opening.year
        self.opening_age = _whole(values[8])
        self.sepp_start = max(1, self.retirement_age - self.opening_age)
        self.sepp_owner_age = _whole(values[8 + self.owner]) + self.sepp_start
        self.surcharges = tuple(tax[f'E{row}'] for row in range(89, 95))
        self.irmaa_single = tuple(tax[f'B{row}'] for row in range(182, 188))
        self.irmaa_joint = tuple(tax[f'B{row}'] for row in range(89, 95))
        self.rmd_divisors = (27.4, *(tax[f'B{row}'] for row in range(99, 132)),
                             *(tax[f'H{row}'] for row in range(99, 114)))
        self.plan_inputs = inputs
        self._opening = facts.opening
        self._bind(tuple(self._period_of(year) for year in facts.years),
                   {year.year: (year.primary_wages, year.spouse_wages) for year in facts.years}, confirmed_payroll)

    @property
    def opening_facts(self) -> OpeningFacts:
        """Return the balances and carried amounts the plan opens with."""
        return self._opening

    def _period_of(self, year: YearFacts) -> 'Period':
        """Bind one year's tax quote and payroll taxes to its facts."""
        year_tax = self.tables.for_year(year.year, year.dating_rate, year.tax_index, year.filing_status,
                                        year.age, year.spouse_age)
        payroll, sdi = year_tax.payroll_taxes(year.primary_wages, year.spouse_wages)
        # The year's wages and long-term care, filed under their v1.7.0 cells; they are computed facts.
        empty: Mapping[str, Any] = MappingProxyType({})
        sheet = YearSnapshot(5 + year.step, year.year,
                             MappingProxyType({'BT': year.primary_wages, 'BU': year.spouse_wages}),
                             empty, MappingProxyType({'K': year.long_term_care}), empty)
        return Period(
            sheet, year_tax, year.age, year.spouse_age, year.owner_age, year.working, year.filing_status,
            year.survivor, year.has_spouse, year.cpi, year.tax_index, year.baseline, year.wages, year.deferral,
            year.hsa_contribution, year.match, year.social_security, year.other_income, year.exempt, payroll, sdi,
            year.cash_income, year.core_spending, year.flexible_base, year.one_off, year.medical,
            year.qualified_medical, year.medicare_count, year.surcharge_qualifies, year.legacy_irmaa_count,
            year.irmaa_single, year.aca, year.roth_target, year.savings_capacity, year.roth_phaseout,
            year.savings_share, year.rmd_divisor, year.sepp_window, year.primary_wages, year.dating_rate)

    def _tax_tables(self, scenario: Scenario, years: tuple[int, ...], opening_year: int) -> TaxTables:
        """Use the workbook's registered tax policy in the usual annual path."""
        if scenario.state_policy == MISSOURI_OWNER_PREVIEW:
            facts = scenario.missouri_at_par
            if not isinstance(facts, MissouriAtParFacts) or scenario.brokerage_ownership is None:
                raise ValueError('Supply confirmed Missouri income and brokerage ownership for the preview.')
            if years != (facts.year,) or opening_year != facts.year - 1:
                raise ValueError('Use one Missouri cash year and its matching opening year.')
            return self._missouri_federal_tables(scenario)
        if scenario.missouri_at_par is not None:
            raise ValueError('Missouri owner facts require the Missouri preview policy.')
        return TaxTables.from_cells(scenario.tax, state_policy=scenario.state_policy)

    @staticmethod
    def _missouri_federal_tables(scenario: Scenario) -> TaxTables:
        """Read the shared dated federal schedule for a separately quoted Missouri bill."""
        if type(scenario.tax.get('B219')) not in (int, float) or scenario.tax['B219'] != 1:
            raise ValueError('Use the dated federal schedule for the Missouri estimate year.')
        return TaxTables.from_cells(scenario.tax, state_policy=FLORIDA_POLICY)

    def _fund(self, period: Period, income: TaxInputs, cash: FundingInputs) -> _CashSettlement:
        """Choose the year's draw by the funding walk and retain its current tax liability.

        TRANSITIONAL until unit K-5: ``_request_rule`` is None on every model that produces shown
        results; only the copy ``workbook_cent_requests.run`` makes for ``reconcile`` sets it, to
        the workbook's own request rule.
        """
        facts = self.scenario.missouri_at_par
        if facts is not None:
            ages = (period.age,) if period.filing_status == 'Single' else (period.age, period.spouse_age)
            if tuple(owner.age for owner in facts.owners) != ages:
                raise ValueError('Confirm the actual Missouri owner ages for the year being priced.')
            if any((period.wages, period.deferral, period.hsa_contribution, period.match)):
                raise ValueError('The Missouri brokerage preview requires retired, ordinary nonpayroll income.')
            cash = replace(cash, missouri_at_par=facts)
        funding = (self._request_rule or solve_funding)(period.year_tax, income, cash)
        if period.sheet.year == self._asked_year:
            self._asked.append((period, income, cash, funding))
        if funding.status not in ('Funded', 'Unfunded'):
            raise ValueError(f'Funding for {period.sheet.year} ended in {funding.status}.')
        return _CashSettlement(
            (funding.taxable_draw, funding.traditional_draw, funding.roth_draw),
            funding.tax, funding.total_tax, funding.premium_credit, funding.conversion, funding.realized_gain,
            brokerage_basis_removed=funding.brokerage_basis_sold,
            state_income=funding.state_income, brokerage_sales=funding.brokerage_sales,
            interest=funding.interest, dividends=funding.dividends, unfunded=funding.status == 'Unfunded',
            walk=funding.walk,
        )

    def asked_in(self, year: int, returns: Sequence[Any]) -> tuple[PathResult, Period, TaxInputs, FundingInputs,
                                                                    FundingResult]:
        """Run the plan on ``returns`` with its audit rows, on a copy, and return the run with year ``year``'s funding question.

        The question is the period, income and cash facts the run passed to the solver in that
        year, and the result it posted: the very objects, not rebuilt. The model itself is not
        changed; the run is the plan's own run of the path (the conversion comparison, P-6).
        """
        model = copy(self)
        model._asked_year, model._asked = year, []
        run = model.run(returns, audit=True)
        if len(model._asked) != 1:
            raise ValueError(f'The plan has no year {year} to compare.')
        return (run, *model._asked[0])

    def _payroll_for_period(self, period: Period) -> AnnualPay | None:
        """Use the confirmed payroll amounts for this year, when present."""
        return self.confirmed_payroll.get(period.sheet.year)

    def _opening_state(self) -> State:
        """Start a run from the plan's opening facts."""
        ownership = self.scenario.brokerage_ownership
        opening = self._opening
        if ownership is not None and any((opening.traditional, opening.hsa, *opening.roth)):
            raise ValueError('The owned brokerage check requires zero opening retirement and HSA balances.')
        workplace_years = None
        if self.confirmed_payroll:
            first, second = (int(self.inputs[row]) for row in (93, 94))
            workplace_years = (first or (None if opening.roth[2] else 0), second or (None if opening.roth[3] else 0))
        return State(opening.taxable, opening.basis, opening.traditional, opening.hsa, opening.roth,
                     opening.regular, opening.conversions, opening.seasoned, opening.first_ira_year,
                     opening.federal_loss, opening.state_loss, opening.irmaa_lookback,
                     payable=opening.tax_payable or 0, brokerage_ownership=ownership,
                     first_workplace_roth_year=workplace_years)

    def _legacy_tier(self, state: State, period: Period) -> int:
        """Return the Medicare surcharge tier of a simple-budget year from income two years back."""
        limits = self.irmaa_single if period.irmaa_single else self.irmaa_joint
        return max(0, bisect_right(limits, state.irmaa_magi[0] / period.tax_index) - 1)

    def _surcharge(self, state, period):
        magi, index = state.irmaa_magi[0], period.tax_index
        if not self.detailed_health:
            return self.surcharges[self._legacy_tier(state, period)] * index * period.legacy_irmaa_count
        if not period.medicare_count or magi < 0:
            return 0
        joint = 1 if period.irmaa_single else 2
        top_joint = 1 if period.irmaa_single else 1.5
        top_index = (1 if period.sheet.year <= 2027
                     else max(1, index / (1 + period.dating_rate)))

        def threshold(value, factor):
            return floor(value * factor / 1000 + 0.5) * 1000

        tier = sum(magi > threshold(value, index) * joint for value in self.irmaa_single[1:-1])
        tier += magi >= threshold(self.irmaa_single[-1], top_index) * top_joint
        return self.surcharges[tier] * index * period.medicare_count

    def _roth_access(self, state, period, year):
        ages = period.age, period.spouse_age
        matured = state.conversion_history[-5] if len(state.conversion_history) >= 5 else (0, 0)
        seasoned = tuple(
            state.conversions[j] if age >= 60
            else min(state.conversions[j], state.seasoned[j] + matured[j])
            for j, age in enumerate(ages)
        )
        ira = tuple(
            state.roth[j] if age >= 60 and 0 < state.first_ira_year[j] <= year - 5
            else min(state.roth[j], state.regular[j] + seasoned[j])
            for j, age in enumerate(ages)
        )
        i = self.inputs
        workplace_years = state.first_workplace_roth_year or (i[93], i[94])
        workplace = tuple(
            state.roth[j + 2] if max(60, i[95 + j]) <= age and i[95 + j] < 126
            and workplace_years[j] is not None and 0 < workplace_years[j] <= year - 5 else 0
            for j, age in enumerate(ages)
        )
        return seasoned, ira + workplace

    def planned_openings(self, baseline):
        return (baseline.opening_balance, *(row.nominal_balance for row in baseline.years))[:-1]

    def run(self, returns, *, guardrail=None, planned_openings=None, audit=False):
        if len(returns) != len(self.periods):
            raise ValueError('Market path does not cover the active projection years.')
        if guardrail is not None and (planned_openings is None or len(planned_openings) != len(returns)):
            raise ValueError('Guardrail requires a reconciled opening balance for each year.')
        state = self._opening_state()
        opening_balance = state.balance
        rows = []
        ownership = state.brokerage_ownership
        context: AbstractContextManager[None] = nullcontext()
        if ownership is not None:
            # The tape and annual projection must read the same return path.
            returns = tuple(returns)
            # The iteration below reports the year for any invalid return.
            tape = tuple(rates[0] for rates in returns if len(rates) == 4 and isfinite(rates[0]))
            openings = (amount for account in ownership.accounts for amount in (account.value, account.basis))
            context = owned_cash_tape(tape, openings)
        with context:
            for position, (period, rates) in enumerate(zip(self.periods, returns), 1):
                if len(rates) != 4 or any(rate < -1 or not isfinite(rate) for rate in rates):
                    raise ValueError(f'Invalid market return for {period.sheet.year}.')
                if position == self.sepp_start:
                    state.sepp_balance = state.traditional
                cut = 0 if guardrail is None else guardrail.reduction(
                    not period.working, state.balance, planned_openings[position - 1], period.flexible_base)
                try:
                    rows.append(self._advance(state, period, rates, cut, audit))
                except WalkNeedsReview as review:
                    raise YearNeedsReview(review, period.sheet.year, tuple(rows)) from review
                except RequestRuleEnded as ended:
                    ended.year, ended.written = period.sheet.year, tuple(rows)
                    raise
        return PathResult(tuple(rows), opening_balance)

    def _advance(self, state, period, rates, cut, audit):
        i, p = self.inputs, period
        year = p.sheet.year
        ownership = state.brokerage_ownership

        def amount(value: Money) -> Money:
            """Use exact cash for owned sale proceeds and normal scalar cash elsewhere."""
            return Decimal(str(value)) if ownership is not None and not isinstance(value, Decimal) else value

        def cash_sum(first: Money, *others: Money) -> Money:
            """Use the same payment order without rounding off an owned cash carry."""
            if ownership is not None:
                return decimal_sum(*(value if isinstance(value, Decimal) else Decimal(str(value))
                                     for value in (first, *others)))
            total = first
            for value in others:
                if isinstance(total, Decimal) or isinstance(value, Decimal):
                    raise TypeError('Scalar and exact cash amounts cannot be added without owned accounts.')
                total += value
            return total

        def reverse(value: Money) -> Money:
            """Subtract an owned amount without applying ambient precision."""
            return value.copy_negate() if isinstance(value, Decimal) else -value

        if ownership is not None:
            if p.working or p.survivor:
                raise ValueError('Use a retired Single or Joint plan with unchanged brokerage ownership.')
            if any(i[row] for row in (63, 64, 65, 66)):
                raise ValueError('The owned brokerage check requires zero investment yields.')
        surcharge = self._surcharge(state, p)
        healthcare = p.medical + (surcharge if self.detailed_health or not p.working else 0)
        qualified = min(healthcare, p.qualified_medical + (surcharge if p.surcharge_qualifies else 0))
        hsa_paid = min(state.hsa, qualified)
        current_required = cash_sum(p.core_spending, -cut, p.one_off, healthcare)
        opening_spending = amount(state.spending_payable)
        required = cash_sum(current_required, opening_spending)

        offset = 0 if p.working else 1
        # The income of a year with no brokerage sale. The quote scales it to what a sale leaves
        # invested; the year books the chosen quote's amounts, read back below.
        unsold_interest, unsold_dividends = state.taxable * i[65 + offset], state.taxable * i[63 + offset]
        basis_ratio = state.basis / state.taxable if state.taxable > 0 else 0
        sepp = min(state.traditional, state.sepp_balance * i[69]) if p.sepp_window else 0
        rmd = state.traditional / p.rmd_divisor if p.rmd_divisor else 0
        mandatory = min(state.traditional, max(sepp, rmd))
        # Bracket room is measured before any sale, a planning proxy (see ``quote``).
        headroom = max(0, i[49] * p.cpi + p.year_tax.federal_deduction
                       - (mandatory + p.other_income + unsold_interest + 0.85 * p.social_security))
        traditional_limit = mandatory if p.working or p.owner_age < 60 or sepp > 0 else state.traditional
        seasoned, access = self._roth_access(state, p, year)
        roth_limit = sum(access)
        pay = self._payroll_for_period(p)
        if pay is None:
            taxable_wages = net_wages = p.wages - p.deferral - p.hsa_contribution
            pre_tax_cash = p.cash_income
            payroll, sdi = p.payroll, p.sdi
            deferral, match = p.deferral, p.match
            hsa = ca_addback = p.hsa_contribution
            workplace_roth = (0.0, 0.0)
        else:
            taxable_wages, net_wages = pay.federal_income, pay.federal_compensation
            pre_tax_cash = pay.pre_tax_cash + p.social_security + p.other_income * i[86] + p.exempt * i[89]
            payroll, sdi = pay.federal_payroll_tax, pay.sdi
            deferral, match = pay.traditional_deferral, pay.employer_match
            hsa, ca_addback = pay.hsa_deposit, pay.california_addback
            workplace_roth = pay.workplace_roth
        taxes = TaxInputs(
            ordinary_income=taxable_wages + p.other_income, qualified_dividends=unsold_dividends,
            investment_interest=unsold_interest, tax_exempt_interest=p.exempt, social_security=p.social_security,
            hsa_contribution=ca_addback, payroll_tax=payroll, sdi=sdi,
            opening_federal_loss=state.federal_loss, opening_ca_loss=state.ca_loss,
            household=SharedHousehold(
                wages=p.wages, primary_wages=p.primary_wages, deferral=deferral, hsa_contribution=hsa,
                other_income=p.other_income, account_owner=self.owner + 1, marketplace=p.aca,
            ) if isinstance(p.year_tax.state, SharedStateQuote) else None,
        )
        opening_payable = amount(state.payable)
        opening_taxable = state.taxable
        funding = self._fund(p, taxes, FundingInputs(
            cash_income=pre_tax_cash, required_spending=required, hsa_paid=hsa_paid,
            opening_tax_payable=opening_payable, taxable_available=state.taxable,
            traditional_available=traditional_limit, roth_available=roth_limit,
            mandatory=mandatory, headroom=headroom, opening_traditional=state.traditional, roth_access=access,
            basis_ratio=basis_ratio, requested_conversion=i[47] * p.cpi, order=int(i[48]),
            conversion_allowed=not p.working and sepp == 0 and p.owner_age <= i[50],
            aca_actual=p.aca[0], aca_benchmark=p.aca[1], aca_fpl=p.aca[2],
            opening_brokerage_basis=state.basis,
            brokerage_ownership=ownership,
        ))
        tax = funding.tax
        draws = funding.draws
        interest, dividends = funding.interest, funding.dividends
        cash_income = cash_sum(pre_tax_cash, funding.premium_credit)
        withdrawn = (decimal_sum(*(sale.proceeds for sale in funding.brokerage_sales))
                     if ownership is not None else sum(draws))
        cash_available = cash_sum(cash_income, withdrawn)
        tax_due = cash_sum(opening_payable, funding.current_tax)
        paid_tax = min(tax_due, cash_available)
        state.payable = max(0, cash_sum(tax_due, reverse(paid_tax)))
        due_spending = cash_sum(required, -hsa_paid)
        paid_spending = min(due_spending, max(0, cash_sum(cash_available, reverse(paid_tax))))
        unpaid_spending = max(0, cash_sum(due_spending, reverse(paid_spending)))
        prior_spending_repaid = min(opening_spending, paid_spending)
        current_spending_paid = cash_sum(paid_spending, reverse(prior_spending_repaid))
        newly_unpaid_spending = max(0, cash_sum(current_required, -hsa_paid, reverse(current_spending_paid)))
        state.spending_payable = unpaid_spending
        state.cumulative_unpaid_spending = cash_sum(state.cumulative_unpaid_spending, newly_unpaid_spending)
        shortfall = cash_sum(state.payable, unpaid_spending)
        residual = max(0, cash_sum(cash_available, reverse(paid_tax), reverse(paid_spending)))
        roth_magi = tax.agi - funding.conversion
        capacity = tuple(reduced_limit(cap, roth_magi, p.roth_phaseout) if cap > 0 else 0
                         for cap in p.savings_capacity)
        savings_limit = 0
        if p.working and i[98] == 1:
            share = p.savings_share
            savings_limit = min(max(0, net_wages),
                                capacity[0] / share if share else p.roth_target,
                                capacity[1] / (1 - share) if share < 1 else p.roth_target)
        cash_roth_savings = min(amount(p.roth_target), amount(savings_limit), residual)
        deposit = max(0, cash_sum(residual, reverse(cash_roth_savings)))
        roth_savings = float(cash_roth_savings) if ownership is not None else cash_roth_savings

        brokerage = None
        if ownership is not None:
            if funding.hold_brokerage_cash:
                state.brokerage_cash_by_owner = ownership.cash_allocation(Decimal(str(deposit)))
                deposit = Decimal(0)
            brokerage = ownership.post(funding.brokerage_sales, rates[0], Decimal(str(deposit)))
            state.brokerage_ownership = replace(ownership, accounts=brokerage.closing)
            pool = state.brokerage_ownership.pool
            state.taxable, state.basis = float(pool.value), float(pool.basis)
            removal, basis_addition = float(decimal_sum(*(sale.basis_removed for sale in brokerage.sales))), deposit
        else:
            # The pooled transaction of the chosen quote: the basis sold and the taxed income are
            # the quote's own, so the basis grows by exactly the income that was taxed.
            if funding.brokerage_basis_removed is None:
                raise ValueError(f'The pooled brokerage sale of {year} has no quoted basis.')
            removal = funding.brokerage_basis_removed
            state.taxable, state.basis, basis_addition = pooled_closing(
                max(0.0, opening_taxable - draws[0]), state.basis, removal, deposit, interest, dividends, rates[0])
        fixed_employer = pay.fixed_employer_cents_by_owner if pay is not None else ()
        if fixed_employer:
            employer = match + sum(fixed_employer) / 100
            state.traditional = (max(0, state.traditional - draws[1] - funding.conversion) * (1 + rates[1])
                                 + deferral + employer)
        else:
            employer = match
            state.traditional = max(0, state.traditional + deferral + match - draws[1]
                                    - funding.conversion) * (1 + rates[1])
        state.hsa = max(0, state.hsa + hsa - hsa_paid) * (1 + rates[3])
        paid_roth = roth_layer_draws(draws[2], access)
        primary = roth_savings * p.savings_share
        saved = primary, roth_savings - primary
        converted = (funding.conversion, 0) if self.owner == 0 else (0, funding.conversion)
        used_conversion = tuple(max(0, paid_roth[j] - state.regular[j]) for j in range(2))
        state.roth = tuple(
            max(0, opening + saving + conversion - draw) * (1 + rates[2])
            for opening, saving, conversion, draw in zip(state.roth, saved + workplace_roth, converted + (0, 0), paid_roth)
        )
        if state.first_workplace_roth_year is not None:
            first, second = state.first_workplace_roth_year
            state.first_workplace_roth_year = (
                year if first == 0 and workplace_roth[0] else first,
                year if second == 0 and workplace_roth[1] else second,
            )
        first_ira_year = state.first_ira_year
        state.first_ira_year = tuple(first_ira_year[j] or (year if saved[j] + converted[j] > 0 else 0)
                                     for j in range(2))
        state.regular = tuple(max(0, state.regular[j] - paid_roth[j]) + saved[j] for j in range(2))
        state.conversions = tuple(max(0, state.conversions[j] - used_conversion[j]) + converted[j]
                                  for j in range(2))
        state.seasoned = tuple(max(0, seasoned[j] - used_conversion[j]) for j in range(2))
        state.conversion_history.append(converted)
        state.irmaa_magi = state.irmaa_magi[1], tax.agi + p.exempt
        state.federal_loss, state.ca_loss = tax.federal_loss, tax.ca_loss
        balance = state.balance
        if not all(isfinite(value) for value in (balance, state.basis, funding.current_tax, shortfall)):
            raise ValueError(f'Nonfinite account or cash calculation for {year}.')
        checks = None
        if audit:
            checks = {
                'Projection': {
                    'M': roth_savings, 'P': hsa_paid, 'R': sepp, 'S': rmd, 'T': mandatory, 'U': headroom,
                    'V': draws[0], 'W': draws[1], 'X': sum(access), 'Y': draws[2], 'Z': shortfall,
                    'AA': funding.conversion, 'AC': interest, 'AE': funding.realized_gain,
                    'AF': dividends, 'AI': tax.taxable_ss, 'AK': tax.agi, 'AL': p.year_tax.federal_deduction,
                    'AR': payroll, 'AU': sdi, 'AV': funding.current_tax, 'AZ': surcharge, 'BA': healthcare,
                    'BB': deposit, 'BC': state.taxable, 'BD': state.basis, 'BE': state.traditional,
                    'BF': sum(state.roth), 'BG': state.hsa, 'BH': balance,
                    'BJ': balance - state.traditional * i[61] - float(state.payable) - float(state.spending_payable),
                    'BL': tax.aca_magi, 'BN': balance / p.cpi, 'BW': state.federal_loss,
                    'BY': state.ca_loss, 'CE': removal, 'CF': basis_addition,
                },
                'Cash_Flow': {
                    'C': cash_income, 'D': required, 'E': hsa_paid, 'F': opening_payable,
                    'G': p.roth_target, 'H': opening_taxable,
                    'I': traditional_limit, 'J': roth_limit, 'M': funding.current_tax,
                    'N': paid_tax, 'O': state.payable, 'P': paid_spending, 'Q': unpaid_spending,
                    'R': roth_savings, 'S': p.roth_target - roth_savings, 'T': deposit,
                    'V': shortfall, 'X': savings_limit, 'Y': cash_available, 'AB': pre_tax_cash,
                    'AC': funding.premium_credit,
                    'AR': opening_spending, 'AS': prior_spending_repaid,
                    'AT': current_spending_paid, 'AU': newly_unpaid_spending,
                    'AV': state.cumulative_unpaid_spending,
                    'AW': cash_sum(opening_spending, newly_unpaid_spending, reverse(prior_spending_repaid),
                                   reverse(unpaid_spending)),
                },
                'Healthcare': {
                    'L': surcharge, 'P': healthcare, 'Q': qualified, 'R': funding.premium_credit,
                    'AC': tax.aca_magi, 'AE': hsa_paid,
                },
                'Roth_Access': dict(zip(
                    ('N', 'O', 'P', 'Q', 'R', 'S', 'U', 'V', 'W', 'X', 'Y', 'Z', 'AA', 'AB',
                     'AC', 'AD', 'AE', 'AF', 'AG', 'AH', 'AI', 'AJ', 'AK', 'AL', 'AN', 'AO'),
                    first_ira_year + access + paid_roth + saved + converted + state.regular
                    + state.conversions + state.seasoned + state.roth + capacity,
                )),
            }
            if pay is not None:
                checks['Projection'].update(J=deferral, K=hsa, L=employer)
            if funding.state_income is not None:
                checks['Projection']['AS'], checks['Projection']['AT'] = funding.state_income
            if isinstance(p.year_tax.state, SharedStateQuote):
                checks['Projection'].update(CC=tax.california_agi, CD=tax.california_exemption_credit)
            if ownership is not None:
                for values in checks.values():
                    for key, value in values.items():
                        if isinstance(value, Decimal):
                            values[key] = float(value)
        return YearResult(year, p.age, balance / p.cpi, balance, float(shortfall) / p.cpi,
                          float(shortfall), cut / p.cpi, checks, brokerage, state.brokerage_cash_by_owner,
                          funding.unfunded, funding.walk)


def _whole(value: object) -> int:
    """Return an entered whole number; a cell that holds no number is refused."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError('The plan needs a number in an entered cell that holds none.')
    return int(value)


def _scenario_of(inputs: PlanInputs) -> Scenario:
    """Describe a plan loaded as entered inputs in the shape the engine keeps: policy and settings, no saved row."""
    risk = inputs.risk
    empty: Mapping[str, Any] = MappingProxyType({})
    return Scenario(
        selected=_whole(inputs.values[4]), inputs=inputs.values, tax=inputs.law,
        allocation=inputs.allocation, sequence=MappingProxyType({5: risk.stress_years, **dict(zip((6, 7, 8), risk.guardrail))}),
        stress_returns=risk.stress_returns, return_basis=risk.return_basis, opening_projection=empty,
        opening_cash=empty, opening_health=empty, opening_roth=empty, years=(), digest=inputs.digest,
        workbook_sha256='', retained_investment_basis=inputs.conventions.retained_basis,
        state_policy=inputs.state_policy, state_filing=PROFILE_ROW in inputs.values, one_offs=inputs.one_offs,
        real_wage_growth=inputs.conventions.real_wage_growth, benefit_floor=inputs.conventions.benefit_floor)


def first_yielding_sale(projection_rows: Sequence[Mapping[str, Any]], tolerance: float = SHORTFALL) -> int | None:
    """Return the position of the first year that sells from the brokerage account while it pays a yield.

    The one definition, for the workbook's rows, the engine's audited rows and the movement
    counter: a year sells when its taxable withdrawal (``Projection!V``) is above
    ``tolerance``, and it pays a yield when its brokerage interest (``AC``) or qualified
    dividends (``AF``) are not zero. ``None`` when no year does.
    """
    for position, row in enumerate(projection_rows):
        if row['V'] > tolerance and (row['AC'] != 0 or row['AF'] != 0):
            return position
    return None


def compared_prefix(workbook_rows: Sequence[Mapping[str, Any]], engine_rows: Sequence[Mapping[str, Any]],
                    tolerance: float = SHORTFALL, years: Sequence[int] | None = None) -> tuple[int, int | None, int | None]:
    """Return how many leading years are held to the workbook, and each side's first yielding sale.

    Both sides are read by ``first_yielding_sale``. The years before the earlier of the two
    are held to the workbook; with no yielding sale on either side, every year is. The two
    sides may disagree only where H2 can explain it: H2 changes nothing in a year with no
    sale and every earlier year agreed, so at the earlier year the two taxable withdrawals
    (``projection.taxable_withdrawal``) must agree within ``tolerance`` (a draw straddling
    the tolerance, or a sale of the whole account that leaves the engine no income). Any other disagreement,
    such as an engine that sells years before the workbook, is refused, naming both years.
    ``years`` names the positions' calendar years in the message.
    """
    workbook_first = first_yielding_sale(workbook_rows, tolerance)
    engine_first = first_yielding_sale(engine_rows, tolerance)
    found = [position for position in (workbook_first, engine_first) if position is not None]
    if not found:
        return len(engine_rows), None, None
    first = min(found)
    gap = abs(workbook_rows[first]['V'] - engine_rows[first]['V'])
    if workbook_first != engine_first and not gap <= tolerance:
        def named(position: int | None) -> str:
            """Name a position by its calendar year when known."""
            if position is None:
                return 'no year'
            return str(years[position]) if years is not None else f'plan year {position + 1}'
        raise ValueError(
            f'The workbook first sells from the brokerage account with a yield in {named(workbook_first)} and the engine '
            f'in {named(engine_first)}, and their taxable withdrawals differ by {gap:,.3f} in {named(first)}: H2 '
            'changes nothing before a sale, so the two sides part for another reason.')
    return first, workbook_first, engine_first


def held_to_workbook(saved_years: Sequence[Any], held: Sequence[Any], shown: Sequence[Any], *,
                     tolerance: float = SHORTFALL, ended: tuple[int, str] | None = None) -> dict[str, Any]:
    """Hold the workbook's saved rows to ``held`` up to the first yielding sale, and count what ``shown`` moves.

    Three sets of rows of one plan on one return path:

    - ``saved_years``, the workbook's saved rows: formulas that choose each draw to the cent;
    - ``held``, this engine under the workbook's own request rule (``workbook_cent_requests``);
    - ``shown``, this engine as it runs (whole dollars of total draw), whose figures a user sees.

    The workbook is held to ``held`` and to nothing else. Every value of every year before
    the first brokerage sale with a nonzero yield must agree within ``tolerance``, or the run
    is refused (owner ruling of 2026-12-16; lead ruling of 2026-12-17). That year is read
    from the workbook's own sale column and from ``held`` by one test (``compared_prefix``).
    The years from it on are counted as known H2 differences. No difference between
    ``shown`` and either of the others refuses a run: what the walk moves is counted and
    named (values of ``shown`` against ``held``, the years, the first year, the largest and
    its cell), and so are the first shortfall ages of the workbook's rows (a cent or more
    unpaid in the cash sheet's shortfall column) and of ``shown``, and the values of ``shown`` that differ
    from the workbook.

    ``ended`` is the calendar year the workbook's rule could not finish and its reason;
    ``held`` then stops before that year. When the year lies in the years that must be held,
    the run is refused, naming the year and the reason; when it lies at or after the
    workbook's first yielding sale, the years before are held as usual and the years from it
    are counted as held to nothing and not measured.
    """
    saved_years, held, shown = tuple(saved_years), tuple(held), tuple(shown)
    if len(saved_years) != len(shown):
        raise ValueError('The run and the workbook do not hold the same plan years.')
    if len(held) != len(saved_years) if ended is None else (
            len(held) >= len(saved_years) or saved_years[len(held)].year != ended[0]):
        raise ValueError("The run under the workbook's own request rule does not hold the plan's years.")
    workbook_rows = [source.projection for source in saved_years]
    held_rows = [result.audit['Projection'] for result in held]
    calendar = [source.year for source in saved_years]
    workbook_first = first_yielding_sale(workbook_rows, tolerance)
    if ended is not None and first_yielding_sale(held_rows, tolerance) is None and (
            workbook_first is None or workbook_first >= len(held)):
        if workbook_first != len(held):
            raise ValueError(
                f"The run under the workbook's own request rule could not be completed: it ended in {ended[0]} "
                f'({ended[1]}), a year that must be held to the workbook, so nothing certifies the workbook there.')
        # The rule ended in the workbook's own first yielding sale year: every year before it is held.
        prefix, engine_first = len(held), None
    else:
        prefix, workbook_first, engine_first = compared_prefix(workbook_rows, held_rows, tolerance, calendar)
    first = None if workbook_first is None and engine_first is None else prefix
    discrepancies: list[str] = []
    comparisons = later = later_differing = 0
    max_delta = later_delta = 0.0
    walk_values = walk_differing = walk_years = unmeasured = 0
    walk_delta, walk_cell, walk_first = 0.0, None, None
    apart = shortfall_years = 0
    apart_delta = 0.0
    workbook_age = shown_age = None
    for position, (source, result) in enumerate(zip(saved_years, shown, strict=True)):
        workbook_short = source.cash['V'] >= tolerance
        shortfall_years += workbook_short != result.short
        if workbook_short and workbook_age is None:
            workbook_age = result.age
        if result.short and shown_age is None:
            shown_age = result.age
        cents = held[position].audit if position < len(held) else None
        moved = False
        for sheet, expected in (
            ('Projection', source.projection), ('Cash_Flow', source.cash),
            ('Healthcare', source.health), ('Roth_Access', source.roth),
        ):
            for column, calculated in result.audit[sheet].items():
                saved = expected[column]
                cell = f'{sheet}!{column}{source.row}'
                refuse_subnormal(f"The workbook's saved {cell}", saved)
                refuse_subnormal(f'The results shown {cell}', calculated)
                gap = abs(calculated - saved)
                apart += gap > tolerance
                apart_delta = max(apart_delta, gap)
                if cents is None:
                    unmeasured += 1
                    continue
                value = cents[sheet][column]
                refuse_subnormal(f"The run under the workbook's own requests {cell}", value)
                walk_values += 1
                step = abs(calculated - value)
                if step > tolerance:
                    walk_differing += 1
                    moved = True
                if step > walk_delta:
                    walk_delta, walk_cell = step, cell
                delta = abs(value - saved)
                if position >= prefix:
                    later += 1
                    later_differing += delta > tolerance
                    later_delta = max(later_delta, delta)
                    continue
                comparisons += 1
                max_delta = max(max_delta, delta)
                if delta > tolerance:
                    discrepancies.append(cell)
        walk_years += moved
        if moved and walk_first is None:
            walk_first = source.year
    if discrepancies:
        samples = '\n  '.join(discrepancies[:8])
        raise ValueError(f'No-shock reconciliation failed for {len(discrepancies)} values.\n  {samples}')

    def year_of(position: int | None) -> int | None:
        """Return a position's calendar year, or ``None``."""
        return None if position is None else saved_years[position].year

    return {'years': len(shown), 'values_compared': comparisons, 'max_difference': max_delta,
            'tolerance_dollars': tolerance, 'first_yielding_sale_year': year_of(first),
            'first_yielding_sale_years': {'workbook': year_of(workbook_first), 'engine': year_of(engine_first)},
            'years_reconciled': prefix, 'known_h2_years': len(held) - prefix, 'known_h2_values': later,
            'known_h2_values_differing': later_differing, 'known_h2_max_difference': later_delta,
            'held_to': 'cent requests',
            'known_walk_values': walk_values, 'known_walk_values_differing': walk_differing,
            'known_walk_years_differing': walk_years, 'known_walk_first_year': walk_first,
            'known_walk_max_difference': walk_delta if walk_differing else 0.0,
            'known_walk_largest_cell': walk_cell if walk_differing else None,
            'first_shortfall_ages': {'workbook': workbook_age, 'shown': shown_age},
            'shortfall_years_differing': shortfall_years,
            'shown_values_differing_from_workbook': apart, 'shown_max_difference_from_workbook': apart_delta,
            'request_rule_ended_year': None if ended is None else ended[0],
            'request_rule_ended_reason': None if ended is None else ended[1],
            'unmeasured_years': len(saved_years) - len(held), 'unmeasured_values': unmeasured}


def reconcile(model: Any, base: PathResult, returns: Sequence[Any] | None = None, *,
              tolerance: float = SHORTFALL) -> dict[str, Any]:
    """Hold the workbook's saved annual calculation to the engine, up to the first yielding sale.

    This is the one place the engine reads a workbook's saved annual rows: they are what the
    results are checked against, never what they are computed from.

    TRANSITIONAL until unit K-5 (lead ruling of 2026-12-17): the workbook's formulas choose
    each draw to the cent and the engine walks whole dollars of total draw, so the workbook
    is held to this engine under the workbook's own request rule
    (``workbook_cent_requests.run``, computed here, compared and dropped), with the
    first-yielding-sale rule of the owner ruling of 2026-12-16 unchanged
    (``held_to_workbook``). The receipt counts and names what the walk moves. The results a
    user sees are ``base``, the walk; no figure of the other run leaves this function.

    ``base`` must be this model's own run of ``returns`` (the model's baseline path when
    ``None``): it is run again here and any audited value that differs refuses the call, so a
    run of another plan, path or spending rule is never counted as "what the walk moves".
    """
    saved_years = tuple(model.scenario.years)
    if len(saved_years) != len(base.years):
        raise ValueError('The run and the workbook do not hold the same plan years.')
    path = model.baseline_returns if returns is None else returns
    if [row.audit for row in model.run(path, audit=True).years] != [row.audit for row in base.years]:
        raise ValueError("The run passed is not this plan's own run of the path it is reconciled on.")
    from . import workbook_cent_requests  # the one import of the transitional module: K-5 deletes both

    held = workbook_cent_requests.run(model, path)
    ended = None if held.ended_year is None or held.ended_reason is None else (held.ended_year, held.ended_reason)
    return held_to_workbook(saved_years, held.years, base.years, tolerance=tolerance, ended=ended)


def reconciled_line(receipt: Mapping[str, Any]) -> str:
    """Write what ``reconcile`` proved and what it reported, for a run's output and the risk report.

    A plan whose first plan year already sells with a yield compares no year with the workbook,
    and the line says so rather than that the reconciliation passed. The line always says
    which run the workbook was held to and what the results shown differ from it by, also
    when nothing differs; it names both first shortfall ages when the workbook's rows and the
    results shown differ in a shortfall year, and a request rule that ended early.
    """
    if receipt['years_reconciled'] == 0:
        line = ('No-shock reconciliation compared no year with the workbook: the first plan year sells from the '
                'brokerage account with a yield')
    else:
        line = (f'No-shock reconciliation passed for {receipt["years_reconciled"]} of {receipt["years"]} years '
                f'and {receipt["values_compared"]:,} values')
    if receipt['known_h2_years']:
        line += (f'; from the first brokerage sale with a yield in {receipt["first_yielding_sale_year"]}, '
                 f'{receipt["known_h2_years"]} years and {receipt["known_h2_values"]:,} values are reported as known '
                 f'H2 differences, not held to the workbook ({receipt["known_h2_values_differing"]:,} differ by more than '
                 f'{receipt["tolerance_dollars"]}, the largest by {receipt["known_h2_max_difference"]:.2f})')
    sides, ended = receipt['first_yielding_sale_years'], receipt['request_rule_ended_year']
    if sides['workbook'] != sides['engine'] and not (ended is not None and sides['engine'] is None):
        line += (f'; the workbook first sells with a yield in {sides["workbook"] or "no year"} and the engine under '
                 f"the workbook's own requests in {sides['engine'] or 'no year'}, so the years are compared up to the "
                 'earlier')
    line += "; the workbook is held to the engine run under the workbook's own requests to the cent, not to the results shown"
    if receipt['known_walk_values_differing']:
        line += (f': {receipt["known_walk_values_differing"]:,} of {receipt["known_walk_values"]:,} values of the '
                 f'results shown differ from that run by more than {receipt["tolerance_dollars"]}, in '
                 f'{receipt["known_walk_years_differing"]} years from {receipt["known_walk_first_year"]}, the largest '
                 f'by {receipt["known_walk_max_difference"]:.2f} at {receipt["known_walk_largest_cell"]}')
    else:
        line += (f', which differ from that run in none of {receipt["known_walk_values"]:,} values by more than '
                 f'{receipt["tolerance_dollars"]}')
    if ended is not None:
        line += (f'; that run ended in {ended} ({receipt["request_rule_ended_reason"]}), so '
                 f'{receipt["unmeasured_years"]} years and {receipt["unmeasured_values"]:,} values from {ended} are held '
                 'to nothing and not measured')
    ages = receipt['first_shortfall_ages']
    if ages['workbook'] != ages['shown'] or receipt['shortfall_years_differing']:
        line += (f"; the workbook's rows first show a shortfall at age {ages['workbook'] or 'none'} and the results "
                 f"shown at age {ages['shown'] or 'none'} ({receipt['shortfall_years_differing']} years differ in "
                 'shortfall state)')
    return line + '.'
