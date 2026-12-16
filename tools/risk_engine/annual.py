"""Roll forward the workbook's cash and accounts under one market path."""

from bisect import bisect_right
from collections.abc import Mapping
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field, replace
from decimal import Decimal
from itertools import accumulate
from math import floor, isfinite
from types import MappingProxyType

from filing_profile import PROFILE_ROW
from irmaa_history import HISTORY, projected_return_status
from payroll_policy import PayrollReturnQuote
from state_policy import FLORIDA_POLICY
from .annual_payroll import AnnualPay
from .cash_precision import decimal_sum, owned_cash_tape
from .facts import OpeningFacts, PlanFacts, YearFacts, input_rows, law_cells, saved_budget_by_tier
from .funding import FundingInputs, solve_funding
from .funding_domain import Money
from .missouri_editable_tax import MISSOURI_OWNER_PREVIEW, MissouriAtParFacts
from .owned_brokerage import BrokerageOwnership, BrokeragePosting, BrokerageSale
from .plan_inputs import PlanInputs
from .scenario import Scenario, YearSnapshot, is_joint_plan_survivor
from roth_contributions import annual_limits, reduced_limit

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
    primary_wages: float = 0.0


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


@dataclass(frozen=True, slots=True)
class PathResult:
    years: tuple
    opening_balance: float

    @property
    def ending_balance_real(self):
        return self.years[-1].real_balance if self.years else self.opening_balance

    @property
    def first_failure_age(self):
        return next((row.age for row in self.years if row.nominal_shortfall >= SHORTFALL), None)

    @property
    def max_cash_shortfall(self):
        return max((row.real_shortfall for row in self.years), default=0.0)


@dataclass(frozen=True, slots=True)
class _CashSettlement:
    """Separate the draw's tax facts from all current tax due."""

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


class AnnualModel:
    """Cache scenario inputs that are independent of returns, once per run."""

    def __init__(
        self, scenario: Scenario, *, confirmed_payroll: Mapping[int, PayrollReturnQuote] | None = None,
    ) -> None:
        """Build the annual ledger and optionally bind dated payroll quotes for its working years."""
        self.scenario = scenario
        inputs, tax = scenario.inputs, scenario.tax
        self.inputs = inputs
        self.tables = self._tax_tables(scenario)
        self.owner = int(inputs[97]) - 1
        self.detailed_health = inputs[101] == 1
        self.retirement_age = int(inputs[10])
        self.opening_year = int(scenario.opening_projection['B'])
        self.opening_age = int(inputs[8])
        self.sepp_start = max(1, self.retirement_age - self.opening_age)
        self.sepp_owner_age = int(inputs[8 + self.owner]) + self.sepp_start
        self.surcharges = tuple(tax[f'E{row}'] for row in range(89, 95))
        self.irmaa_single = tuple(tax[f'B{row}'] for row in range(182, 188))
        self.irmaa_joint = tuple(tax[f'B{row}'] for row in range(89, 95))
        self.rmd_divisors = (27.4, *(tax[f'B{row}'] for row in range(99, 132)),
                             *(tax[f'H{row}'] for row in range(99, 114)))
        self._opening: OpeningFacts | None = None
        self._bind(tuple(self._period(row) for row in scenario.years), confirmed_payroll)

    def _bind(self, periods: tuple['Period', ...],
              confirmed_payroll: Mapping[int, PayrollReturnQuote] | None) -> None:
        """Keep the plan's periods and bind dated payroll quotes to its working years."""
        self.periods = periods
        self.confirmed_payroll: dict[int, AnnualPay] = {}
        if confirmed_payroll is not None:
            working_years = {period.sheet.year: period for period in self.periods if period.working}
            if confirmed_payroll.keys() != working_years.keys():
                raise ValueError('Confirm dated payroll for every working year.')
            self.confirmed_payroll = {
                year: AnnualPay.from_quote(quote, working_years[year], self.scenario.state_policy.jurisdiction)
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
        model built from a saved scenario. The tax table and the calculated ``Inputs`` rows
        are computed from ``inputs`` at saved precision; the inflation rate the policy step
        prices with is ``inputs.values[14]``.
        """
        model = cls.__new__(cls)
        model._from_facts(_scenario_of(inputs, facts), inputs, facts, confirmed_payroll)
        return model

    def _from_facts(self, scenario: Scenario, inputs: PlanInputs, facts: PlanFacts,
                    confirmed_payroll: Mapping[int, PayrollReturnQuote] | None) -> None:
        """Set the model up from a scenario without saved rows and the plan's facts."""
        self.scenario = scenario
        values, tax = scenario.inputs, scenario.tax
        self.inputs = values
        self.tables = self._tax_tables(scenario)
        self.owner = int(values[97]) - 1
        self.detailed_health = values[101] == 1
        self.retirement_age = int(values[10])
        self.opening_year = facts.opening.year
        self.opening_age = int(values[8])
        self.sepp_start = max(1, self.retirement_age - self.opening_age)
        self.sepp_owner_age = int(values[8 + self.owner]) + self.sepp_start
        self.surcharges = tuple(tax[f'E{row}'] for row in range(89, 95))
        self.irmaa_single = tuple(tax[f'B{row}'] for row in range(182, 188))
        self.irmaa_joint = tuple(tax[f'B{row}'] for row in range(89, 95))
        self.rmd_divisors = (27.4, *(tax[f'B{row}'] for row in range(99, 132)),
                             *(tax[f'H{row}'] for row in range(99, 114)))
        self._opening = facts.opening
        self._bind(tuple(self._period_of(year) for year in facts.years), confirmed_payroll)
        tiers = {year.year: costs for year in facts.years if (costs := saved_budget_by_tier(inputs, year)) is not None}
        if tiers and scenario.brokerage_ownership is None:
            self._settle_saved_budgets(tiers)

    def _settle_saved_budgets(self, tiers: Mapping[int, tuple[tuple[float, float], ...]]) -> None:
        """Give each simple-budget year the healthcare cost v1.7.0 read, on every market path.

        The saved budget cell included the year's Medicare surcharge and the engine subtracted
        the saved surcharge again, so the cost's last bits follow the surcharge tier of the
        saved plan: the plan on its base returns. That tier comes from running the plan here,
        again until it no longer changes. This goes when ``saved_precision`` goes.
        """
        for _ in range(4):
            state, periods = self._opening_state(), []
            for position, (period, rates) in enumerate(zip(self.periods, self.baseline_returns), 1):
                if position == self.sepp_start:
                    state.sepp_balance = state.traditional
                costs = tiers.get(period.sheet.year)
                if costs is not None:
                    cost = costs[self._legacy_tier(state, period)][0]
                    period = replace(period, medical=cost, qualified_medical=cost)
                periods.append(period)
                self._advance(state, period, rates, 0, False)
            if tuple(periods) == self.periods:
                return
            self.periods = tuple(periods)
        raise ValueError('The saved healthcare budget did not settle on one surcharge tier a year.')

    def _period_of(self, year: YearFacts) -> 'Period':
        """Bind one year's tax quote and payroll taxes to its facts."""
        year_tax = self.tables.for_year(year.year, self.inputs[14], year.tax_index, year.filing_status,
                                        year.age, year.spouse_age)
        payroll, sdi = year_tax.payroll_taxes(year.primary_wages, year.spouse_wages)
        # The market stresses still read these three amounts by their v1.7.0 cell.
        sheet = YearSnapshot(5 + year.step, year.year,
                             MappingProxyType({'BT': year.primary_wages, 'BU': year.spouse_wages}),
                             MappingProxyType({}), MappingProxyType({'K': year.long_term_care}), MappingProxyType({}))
        return Period(
            sheet, year_tax, year.age, year.spouse_age, year.owner_age, year.working, year.filing_status,
            year.survivor, year.has_spouse, year.cpi, year.tax_index, year.baseline, year.wages, year.deferral,
            year.hsa_contribution, year.match, year.social_security, year.other_income, year.exempt, payroll, sdi,
            year.cash_income, year.core_spending, year.flexible_base, year.one_off, year.medical,
            year.qualified_medical, year.medicare_count, year.surcharge_qualifies, year.legacy_irmaa_count,
            year.irmaa_single, year.aca, year.roth_target, year.savings_capacity, year.roth_phaseout,
            year.savings_share, year.rmd_divisor, year.sepp_window, year.primary_wages)

    def _tax_tables(self, scenario: Scenario) -> TaxTables:
        """Use the workbook's registered tax policy in the usual annual path."""
        if scenario.state_policy == MISSOURI_OWNER_PREVIEW:
            facts = scenario.missouri_at_par
            if not isinstance(facts, MissouriAtParFacts) or scenario.brokerage_ownership is None:
                raise ValueError('Supply confirmed Missouri income and brokerage ownership for the preview.')
            if (tuple(row.year for row in scenario.years) != (facts.year,)
                    or scenario.opening_projection['B'] != facts.year - 1):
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
        """Run the released withdrawal search and retain its current tax liability."""
        facts = self.scenario.missouri_at_par
        if facts is not None:
            ages = (period.age,) if period.filing_status == 'Single' else (period.age, period.spouse_age)
            if tuple(owner.age for owner in facts.owners) != ages:
                raise ValueError('Confirm the actual Missouri owner ages for the year being priced.')
            if any((period.wages, period.deferral, period.hsa_contribution, period.match)):
                raise ValueError('The Missouri brokerage preview requires retired, ordinary nonpayroll income.')
            cash = replace(cash, missouri_at_par=facts)
        funding = solve_funding(period.year_tax, income, cash)
        if funding.status == 'Check funding convergence':
            raise ValueError(f'Funding search did not converge for {period.sheet.year}.')
        return _CashSettlement(
            (funding.taxable_draw, funding.traditional_draw, funding.roth_draw),
            funding.tax, funding.total_tax, funding.premium_credit, funding.conversion, funding.realized_gain,
            state_income=funding.state_income, brokerage_sales=funding.brokerage_sales,
        )

    def _payroll_for_period(self, period: Period) -> AnnualPay | None:
        """Use the confirmed payroll amounts for this year, when present."""
        return self.confirmed_payroll.get(period.sheet.year)

    def _opening_state(self):
        ownership = self.scenario.brokerage_ownership
        opening = self._opening
        if opening is not None:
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
        p, r = self.scenario.opening_projection, self.scenario.opening_roth
        lookback = ((self.inputs[122], self.inputs[123]) if self.detailed_health
                    else (p['AK'] + p['AG'],) * 2)
        if ownership is not None and any((p['BE'], p['BG'], *(r[c] for c in ('AI', 'AJ', 'AK', 'AL')))):
            raise ValueError('The owned brokerage check requires zero opening retirement and HSA balances.')
        workplace_years = None
        if self.confirmed_payroll:
            first, second = (int(self.inputs[row]) for row in (93, 94))
            workplace_years = (first or (None if r['AK'] else 0), second or (None if r['AL'] else 0))
        return State(p['BC'], p['BD'], p['BE'], p['BG'],
                     tuple(r[c] for c in ('AI', 'AJ', 'AK', 'AL')),
                     (r['AC'], r['AD']), (r['AE'], r['AF']), (r['AG'], r['AH']),
                     (int(r['N']), int(r['O'])), p['BW'], p['BY'], lookback,
                     brokerage_ownership=ownership, first_workplace_roth_year=workplace_years)

    def _period(self, row):
        i, p, h = self.inputs, row.projection, row.health
        age, spouse_age = int(p['C']), int(p['D'])
        owner_age = (age, spouse_age)[self.owner]
        working, filing_status = p['E'] == 'Working', p['F']
        year_tax = self.tables.for_year(row.year, i[14], p['H'], filing_status, age, spouse_age)
        single_filer = filing_status == 'Single'
        primary_only = i.get(PROFILE_ROW) == 'Single'
        survivor = not primary_only and is_joint_plan_survivor(int(p['A']), age, i[54])
        has_spouse = not (primary_only or survivor)
        baseline = self.scenario.account_returns(retired=not working)
        fixed = i[38] * (1 if row.year < i[39] else i[40] / 12 if row.year == i[39] else 0)
        fixed *= i[56] if survivor else 1
        wages, deferral, hsa_contribution, match = (p[c] for c in ('I', 'J', 'K', 'L'))
        ss, other, exempt = (p[c] for c in ('N', 'O', 'AG'))
        payroll, sdi = year_tax.payroll_taxes(p['BT'], p['BU'])
        cash_income = wages - deferral - hsa_contribution + ss + other * i[86] + exempt * i[89]
        if self.detailed_health:
            medicare_count = int(h['W'] + h['X'])
            return_status = projected_return_status(i, int(p['A'])) if HISTORY[0].status in i else h['Z']
            irmaa_single = return_status == 'Single'
            medical = sum(h[c] for c in 'FGHIJK')
            owner_alive = i[121] == 1 or has_spouse
            surcharge_qualifies = not working and owner_alive and (age if i[121] == 1 else spouse_age) >= 65
            qualified = 0
            if not working and owner_alive:
                qualified = h['H'] + h['I'] + h['K'] * i[124]
                qualified += (h['F'] if h['D'] == 'COBRA' else 0)
                qualified += (h['G'] if h['E'] == 'COBRA' else 0)
                if surcharge_qualifies:
                    medical_index = (1 + i.get(132, i[14])) ** p['A']
                    qualified += (h['W'] * i[108] + h['X'] * i[109]) * medical_index
            legacy_irmaa_count = 0
        else:
            medicare_count = 0
            irmaa_single = single_filer
            legacy_irmaa_count = (1 + int(has_spouse and spouse_age >= 65)) if age >= 65 else 0
            if 130 in i:
                legacy_irmaa_count = int(not working) * (int(age >= 65) + int(has_spouse and spouse_age >= 65))
            medical = p['AY'] if working else h['P'] - h['L']
            qualified, surcharge_qualifies = (medical, True) if not working else (0, False)
        divisor = (self.rmd_divisors[min(owner_age, 120) - 72]
                   if owner_age >= max(72, i[67]) else 0)
        sepp = (i[68] == 1 and not working and self.sepp_owner_age < 60
                and owner_age < max(60, self.sepp_owner_age + 5))
        limits = annual_limits(self.scenario.tax, row.year, p['H'], i[14], single_filer)
        if limits is None:
            limit, catchup = (self.scenario.tax[c] * p['G'] for c in ('B61', 'B62'))
            roth_phaseout = None
        else:
            limit, catchup, low, high = limits
            roth_phaseout = (low, high)
        return Period(
            row, year_tax, age, spouse_age, owner_age, working, filing_status, survivor, has_spouse,
            p['G'], p['H'], baseline,
            wages, deferral, hsa_contribution, match, ss, other, exempt, payroll, sdi, cash_income,
            p['AW'], max(0, p['AW'] - fixed), p['AX'], medical, qualified, medicare_count,
            surcharge_qualifies, legacy_irmaa_count, irmaa_single, (h['M'], h['N'], h['O']),
            i[35] * p['G'] if working else 0,
            (limit + (catchup if age >= 50 else 0),
             limit + (catchup if spouse_age >= 50 else 0) if has_spouse else 0), roth_phaseout,
            i[91] if has_spouse else 1, divisor, sepp, p['BT'],
        )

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
                     else max(1, index / (1 + self.inputs[14])))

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
                rows.append(self._advance(state, period, rates, cut, audit))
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
            for value in others:
                first += value
            return first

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
        interest, dividends = state.taxable * i[65 + offset], state.taxable * i[63 + offset]
        basis_ratio = state.basis / state.taxable if state.taxable > 0 else 0
        sepp = min(state.traditional, state.sepp_balance * i[69]) if p.sepp_window else 0
        rmd = state.traditional / p.rmd_divisor if p.rmd_divisor else 0
        mandatory = min(state.traditional, max(sepp, rmd))
        headroom = max(0, i[49] * p.cpi + p.year_tax.federal_deduction
                       - (mandatory + p.other_income + interest + 0.85 * p.social_security))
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
            ordinary_income=taxable_wages + p.other_income, qualified_dividends=dividends,
            investment_interest=interest, tax_exempt_interest=p.exempt, social_security=p.social_security,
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
            mandatory=mandatory, headroom=headroom, opening_traditional=state.traditional,
            basis_ratio=basis_ratio, requested_conversion=i[47] * p.cpi, order=int(i[48]),
            conversion_allowed=not p.working and sepp == 0 and p.owner_age <= i[50],
            aca_actual=p.aca[0], aca_benchmark=p.aca[1], aca_fpl=p.aca[2],
            opening_brokerage_basis=state.basis,
            brokerage_ownership=ownership,
        ))
        tax = funding.tax
        draws = funding.draws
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
            retained = max(0.0, opening_taxable - draws[0])
            removal = (min(state.basis, draws[0] * basis_ratio)
                       if funding.brokerage_basis_removed is None else funding.brokerage_basis_removed)
            reinvested_income = dividends + interest
            if self.scenario.retained_investment_basis:
                if not retained:
                    removal = state.basis
                reinvested_income *= retained / opening_taxable if opening_taxable else 0.0
            state.taxable = (retained + deposit) * (1 + rates[0])
            basis_addition = deposit + reinvested_income if state.taxable > 0 else 0
            state.basis = max(0, state.basis - removal) + basis_addition if state.taxable > 0 else 0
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
                          float(shortfall), cut / p.cpi, checks, brokerage, state.brokerage_cash_by_owner)


def _scenario_of(inputs: PlanInputs, facts: PlanFacts) -> Scenario:
    """Describe a plan built from facts in the shape the engine reads: inputs, tax table and settings.

    It holds no saved row. The calculated ``Inputs`` rows and the tax table's formula cells
    are computed from the entered values, and the plan length follows the facts.
    """
    values = {**inputs.values, **input_rows(inputs)}
    values[70] = len(facts.years) + 1
    values[53] = int(values[8]) + len(facts.years)
    risk = inputs.risk
    empty: Mapping[str, object] = MappingProxyType({})
    return Scenario(
        selected=int(values[4]), inputs=MappingProxyType(values), tax=MappingProxyType(law_cells(inputs)),
        allocation=inputs.allocation, sequence=MappingProxyType({5: risk.stress_years, **dict(zip((6, 7, 8), risk.guardrail))}),
        stress_returns=risk.stress_returns, return_basis=risk.return_basis, opening_projection=empty,
        opening_cash=empty, opening_health=empty, opening_roth=empty, years=(), digest=inputs.digest,
        workbook_sha256='', retained_investment_basis=inputs.conventions.retained_basis,
        state_policy=inputs.state_policy, state_filing=PROFILE_ROW in inputs.values)


def reconcile(model, base, *, tolerance=SHORTFALL):
    """Compare independently rolled results with the saved annual calculation."""
    discrepancies = []
    comparisons = 0
    max_delta = 0
    for source, result in zip(model.scenario.years, base.years, strict=True):
        for sheet, expected in (
            ('Projection', source.projection), ('Cash_Flow', source.cash),
            ('Healthcare', source.health), ('Roth_Access', source.roth),
        ):
            for column, calculated in result.audit[sheet].items():
                saved = expected[column]
                comparisons += 1
                delta = abs(calculated - saved)
                max_delta = max(max_delta, delta)
                if delta > tolerance:
                    discrepancies.append(f'{sheet}!{column}{source.row}')
    if discrepancies:
        samples = '\n  '.join(discrepancies[:8])
        raise ValueError(f'No-shock reconciliation failed for {len(discrepancies)} values.\n  {samples}')
    return {'years': len(base.years), 'values_compared': comparisons, 'max_difference': max_delta,
            'tolerance_dollars': tolerance}
