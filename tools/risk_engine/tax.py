"""Numeric equivalent of the workbook's annual candidate tax policy."""

from bisect import bisect_right
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from math import floor, isclose, isfinite
from typing import cast

from state_policy import (
    CALIFORNIA_POLICY, KANSAS_CANDIDATE_POLICY, KANSAS_PLANNING_POLICY, StatePolicy, resolve_engine_state_policy,
)

from .california_exemption import CaliforniaExemptionPolicy
from .cash_precision import decimal_product, decimal_sum
from .funding_domain import FundingCutoff
from .kansas_tax import KansasAgiInputs, KansasTaxQuote, KansasTaxYear, _price_kansas_year, resolve_kansas_year


@dataclass(frozen=True, slots=True)
class TaxInputs:
    """Ordinary income includes net wages and other income, before interest or draws."""

    ordinary_income: float
    qualified_dividends: float = 0.0
    investment_interest: float = 0.0
    tax_exempt_interest: float = 0.0
    social_security: float = 0.0
    hsa_contribution: float = 0.0
    payroll_tax: float = 0.0
    sdi: float = 0.0
    opening_federal_loss: float = 0.0
    opening_ca_loss: float = 0.0


@dataclass(frozen=True, slots=True, kw_only=True)
class KansasTaxInputs(TaxInputs):
    """Supply the classifications required to price a full-year Kansas candidate.

    Ordinary income includes W-2 taxable wages before tax withholding and
    taxable retirement income.
    Qualifying Kansas-exempt retirement is the amount already included there.
    Eligible U.S. obligation interest is part of investment interest. Non-Kansas
    municipal interest is part of federal tax-exempt interest. KPERS contributions
    are the employee amounts already excluded from federal ordinary income.
    This case covers standard deductions with no dependents or other tax
    adjustments, credits, local taxes or other-state income.
    """

    full_year_kansas_resident: bool
    standard_deduction: bool
    matches_federal_capital_basis: bool
    unsupported_items: tuple[str, ...]
    federal_taxable_kansas_exempt_retirement: float
    federal_taxable_us_obligation_interest: float
    federal_exempt_non_kansas_municipal_interest: float
    federal_excluded_kpers_contributions: float

    def __post_init__(self) -> None:
        """Reject unsupported cases and mismatched amounts before quoting draws."""
        if self.full_year_kansas_resident is not True:
            raise ValueError('The Kansas candidate requires full-year Kansas residency for all filers.')
        if self.standard_deduction is not True:
            raise ValueError('The Kansas candidate requires the standard deduction.')
        if self.matches_federal_capital_basis is not True:
            raise ValueError('The Kansas candidate requires matching federal and state capital basis and loss history.')
        if self.unsupported_items != ():
            raise ValueError('The Kansas candidate contains unsupported tax items.')
        for label, amount in (
            ('ordinary income', self.ordinary_income),
            ('qualified dividends', self.qualified_dividends),
            ('investment interest', self.investment_interest),
            ('tax-exempt interest', self.tax_exempt_interest),
            ('Social Security', self.social_security),
            ('HSA contribution', self.hsa_contribution),
            ('federal payroll', self.payroll_tax),
            ('federal opening loss', self.opening_federal_loss),
            ('Kansas-exempt retirement', self.federal_taxable_kansas_exempt_retirement),
            ('U.S. obligation interest', self.federal_taxable_us_obligation_interest),
            ('non-Kansas municipal interest', self.federal_exempt_non_kansas_municipal_interest),
            ('KPERS contributions', self.federal_excluded_kpers_contributions),
        ):
            if type(amount) not in (int, float) or not isfinite(amount) or amount < 0:
                raise ValueError(f'Kansas {label} must be a finite non-negative number.')
        if any(type(value) not in (int, float) or value != 0 for value in (self.sdi, self.opening_ca_loss)):
            raise ValueError('The Kansas candidate cannot include California charges or losses.')
        for label, subset, total in (
            ('Kansas-exempt retirement', self.federal_taxable_kansas_exempt_retirement, self.ordinary_income),
            ('U.S. obligation interest', self.federal_taxable_us_obligation_interest, self.investment_interest),
            ('non-Kansas municipal interest', self.federal_exempt_non_kansas_municipal_interest, self.tax_exempt_interest),
        ):
            if subset > total:
                raise ValueError(f'Kansas {label} cannot exceed its federal income category.')


@dataclass(frozen=True, slots=True)
class TaxResult:
    total_tax: float
    agi: float
    taxable_ss: float
    federal_loss: float
    ca_loss: float
    aca_magi: float
    ordinary_before_ss: float
    provisional_income: float
    ordinary_income: float
    ordinary_taxable: float
    federal_ordinary: float
    federal_gains: float
    niit: float
    amt: float
    california_taxable: float
    california_tax: float
    federal_capital_income: float
    ca_capital_income: float
    amt_taxable: float
    amt_preferential: float
    amt_tentative: float
    california_agi: float
    california_exemption_credit: float
    state_income_tax: float = 0.0
    kansas: KansasTaxQuote | None = None


@dataclass(frozen=True, slots=True)
class _Brackets:
    floors: tuple[float, ...]
    rates: tuple[float, ...]
    bases: tuple[float, ...]
    rate_steps: tuple[Decimal, ...] = field(compare=False, repr=False)

    @classmethod
    def from_slopes(cls, floors: tuple[float, ...], slopes: tuple[float, ...]) -> "_Brackets":
        """Accumulate the workbook's incremental slopes at the bracket floors."""
        if floors[0] != 0 or any(a > b for a, b in zip(floors, floors[1:])):
            raise ValueError("Tax bracket floors must start at zero and ascend.")
        # Exact funding needs the configured increments before float addition.
        rate_steps = tuple(Decimal(str(slope)) for slope in slopes)
        rates = [slopes[0]]
        bases = [0.0]
        for lo, hi, slope in zip(floors, floors[1:], slopes[1:]):
            bases.append(bases[-1] + (hi - lo) * rates[-1])
            rates.append(rates[-1] + slope)
        return cls(floors, tuple(rates), tuple(bases), rate_steps)

    def tax(self, amount: float) -> float:
        band = bisect_right(self.floors, amount) - 1
        return self.bases[band] + (amount - self.floors[band]) * self.rates[band]

    def decimal_tax(self, amount: Decimal, rates: tuple[Decimal, ...]) -> Decimal:
        """Price a validated exact rate chart without binary cumulative bases."""
        floors = tuple(Decimal(str(floor)) for floor in self.floors)
        band = bisect_right(floors, amount) - 1
        if band < 0:
            raise ValueError("Decimal taxable income is below the first bracket floor.")
        width = (decimal_sum(upper, lower.copy_negate())
                 for lower, upper in zip(floors[:band + 1], (*floors[1:band + 1], amount), strict=True))
        return decimal_sum(*(decimal_product(rate, part) for rate, part in zip(rates[:band + 1], width, strict=True)))


def _closing_loss(realized: float, opening: float, capital_income: float, agi: float, deduction: float) -> float:
    claim = max(0.0, -capital_income)
    used = min(claim, max(0.0, agi - deduction + claim))
    return max(0.0, opening - realized - used)


@dataclass(frozen=True, slots=True)
class YearTax:
    federal_deduction: float
    california_deduction: float
    loss_limit: float
    _ordinary: _Brackets
    _gains: _Brackets
    _california: _Brackets | None
    _ss_low: float
    _ss_high: float
    _ss_low_rate: float
    _ss_high_rate: float
    _niit_rate: float
    _niit_threshold: float
    _amt_exemption: float
    _amt_phaseout: float
    _amt_phaseout_rate: float
    _amt_threshold: float
    _amt_rate: float
    _amt_upper_rate: float
    _ca_surtax_threshold: float
    _ca_surtax_rate: float
    _ca_credit: float
    _ca_credit_count: int
    _ca_credit_threshold: float
    _ca_credit_reduction: float
    _ca_credit_step: float
    _payroll_wage_cap: float
    _payroll_ss_rate: float
    _payroll_medicare_rate: float
    _payroll_add_medicare_rate: float
    _payroll_add_medicare_threshold: float
    _sdi_rate: float | None
    _aca_bands: tuple[tuple[float, float, float, float], ...]
    _kansas_filers: tuple[KansasTaxYear, str, int, int | None] | None = None
    # Provenance does not change tax arithmetic, equality or hashing.
    tax_year: int | None = field(default=None, kw_only=True, compare=False, repr=False)
    filing_status: str | None = field(default=None, kw_only=True, compare=False, repr=False)
    senior_deduction_count: int | None = field(default=None, kw_only=True, compare=False, repr=False)
    california_exemption: CaliforniaExemptionPolicy | None = field(default=None, kw_only=True)

    def __post_init__(self) -> None:
        """Require the opt-in credit to match this California return year and filing status."""
        policy = self.california_exemption
        if policy is not None and (
            not isinstance(policy, CaliforniaExemptionPolicy) or self._california is None
            or policy.year != self.tax_year or policy.filing_status != self.filing_status
        ):
            raise ValueError('The California exemption policy must match the California year and filing status.')

    def payroll_taxes(self, primary_wages: float, spouse_wages: float) -> tuple[float, float]:
        """Federal payroll tax and any modeled employee state charge for this year's wages."""
        wages = primary_wages + spouse_wages
        ss_wages = min(primary_wages, self._payroll_wage_cap) + min(spouse_wages, self._payroll_wage_cap)
        payroll = (
            self._payroll_ss_rate * ss_wages
            + self._payroll_medicare_rate * wages
            + self._payroll_add_medicare_rate * max(0.0, wages - self._payroll_add_medicare_threshold)
        )
        return payroll, wages * self._sdi_rate if self._sdi_rate is not None else 0.0

    def premium_credit(self, magi: float, actual: float, benchmark: float, fpl: float) -> float:
        """ACA contribution bands, with inclusive 100% and 400% boundaries."""
        if actual <= 0 or benchmark <= 0 or fpl <= 0 or magi < fpl or magi > 4 * fpl:
            return 0.0
        ratio = magi / fpl
        if ratio < self._aca_bands[0][1]:
            rate = self._aca_bands[0][2]
        else:
            rate = self._aca_bands[-1][2]
            for start, end, low, high in self._aca_bands[1:-1]:
                if ratio < end:
                    rate = low + (ratio - start) * (high - low) / (end - start)
                    break
        return min(actual, max(0.0, benchmark - magi * rate))

    def _amt_rates(self, amount: float) -> float:
        return self._amt_rate * min(amount, self._amt_threshold) + self._amt_upper_rate * max(
            0.0, amount - self._amt_threshold
        )

    def evaluate(
        self, inputs: TaxInputs, traditional_draw: float, conversion: float, realized_gain: float
    ) -> TaxResult:
        return cast(TaxResult, self._candidate(inputs, traditional_draw, conversion, realized_gain, True))

    def cash_tax(
        self, inputs: TaxInputs, traditional_draw: float, conversion: float, realized_gain: float
    ) -> tuple[float, float]:
        """Return the current tax and ACA MAGI used for each funding trial."""
        tax, magi, _ = self.cash_tax_and_income(inputs, traditional_draw, conversion, realized_gain)
        return tax, magi

    def cash_tax_and_income(
        self, inputs: TaxInputs, traditional_draw: float, conversion: float, realized_gain: float,
    ) -> tuple[float, float, float]:
        """Return the candidate tax, Marketplace MAGI, and federal AGI without the final ledger."""
        return cast(
            tuple[float, float, float], self._candidate(inputs, traditional_draw, conversion, realized_gain, False),
        )

    def marketplace_magi_at_agi(self, federal_agi: float, inputs: TaxInputs) -> float:
        """Invert the taxable Social Security schedule to translate an AGI cutoff."""
        social, exempt = inputs.social_security, inputs.tax_exempt_interest
        if social <= 0 or self._ss_high_rate <= 0:
            return federal_agi + social + exempt
        # Provisional income plus taxable benefits equals AGI plus exempt
        # interest and half the benefits. That sum rises between these knots.
        target = federal_agi + exempt + .5 * social
        low, high = self._ss_low, self._ss_high
        plateau = min(high, low + social)
        lower_benefit = self._ss_low_rate * (plateau - low)
        capped_benefit = self._ss_high_rate * social
        cap = high + (capped_benefit - lower_benefit) / self._ss_high_rate
        prior_income, prior_sum = low, low
        if target <= low:
            return target + .5 * social
        for income, benefit in ((plateau, lower_benefit), (high, lower_benefit), (cap, capped_benefit)):
            total = income + benefit
            if target <= total:
                share = (target - prior_sum) / (total - prior_sum)
                return prior_income + share * (income - prior_income) + .5 * social
            prior_income, prior_sum = income, total
        return target - capped_benefit + .5 * social

    def funding_requirements(self, inputs: TaxInputs, *, marketplace: bool) -> tuple[FundingCutoff, ...] | None:
        """Supply dated state boundaries to the certified search when qualified."""
        policy = self.california_exemption
        if policy is None:
            return None
        assert self._california is not None
        rates = (
            *self._ordinary.rates, *self._gains.rates, *self._california.rates,
            self._niit_rate, self._amt_phaseout_rate, self._amt_rate, self._amt_upper_rate, self._ca_surtax_rate,
        )
        if (any(not isfinite(rate) or rate < 0 for rate in rates)
                or not 0 <= self._ss_low_rate <= self._ss_high_rate <= 1
                or not isfinite(self._ss_low) or not isfinite(self._ss_high) or self._ss_low > self._ss_high
                or any(left > right for left, right in zip(self._gains.rates, self._gains.rates[1:]))):
            raise ValueError('Certified funding requires monotone tax charts.')
        if marketplace:
            bands = self._aca_bands
            if (
                not bands or bands[0][:2] != (1, 1.33) or bands[-1][1] != 4
                or bands[0][2] != bands[0][3] or bands[-1][2] != bands[-1][3]
                or any(not 0 < low_ratio < high_ratio or not 0 <= low_rate <= high_rate or not isfinite(high_rate)
                       for low_ratio, high_ratio, low_rate, high_rate in bands)
                or any(a[1] != b[0] or a[3] > b[2] for a, b in zip(bands, bands[1:]))
            ):
                raise ValueError('Certified funding requires ordered Marketplace bands.')
        return tuple(FundingCutoff(float(agi), self.marketplace_magi_at_agi(float(agi), inputs), 'federal_agi')
                     for agi in policy.agi_cutoffs())

    def _candidate(
        self, inputs: TaxInputs, traditional_draw: float, conversion: float, realized_gain: float, detail: bool
    ) -> TaxResult | tuple[float, float, float]:
        kansas_filers = self._kansas_filers
        kansas_inputs = inputs if isinstance(inputs, KansasTaxInputs) else None
        if kansas_filers is not None:
            if kansas_inputs is None:
                raise ValueError('The Kansas policy requires explicit Kansas income facts.')
            if (any(type(value) not in (int, float) or not isfinite(value)
                    for value in (traditional_draw, conversion, realized_gain))
                    or min(traditional_draw, conversion) < 0):
                raise ValueError('The Kansas funding candidate requires finite gains and non-negative distributions.')
        elif kansas_inputs is not None:
            raise ValueError('Kansas income facts require the Kansas policy.')

        dividends = inputs.qualified_dividends
        social = inputs.social_security
        interest = inputs.investment_interest
        exempt = inputs.tax_exempt_interest
        ordinary_before_ss = inputs.ordinary_income + traditional_draw + conversion + interest
        fed_cap = max(-self.loss_limit, realized_gain - inputs.opening_federal_loss)
        provisional = ordinary_before_ss + fed_cap + dividends + exempt + 0.5 * social
        taxable_ss = min(
            self._ss_high_rate * social,
            min(
                self._ss_low_rate * min(max(0.0, provisional - self._ss_low), self._ss_high - self._ss_low),
                self._ss_low_rate * social,
            )
            + self._ss_high_rate * max(0.0, provisional - self._ss_high),
        ) if social else 0.0

        positive_gains = max(0.0, fed_cap)
        ordinary = ordinary_before_ss + taxable_ss + min(0.0, fed_cap)
        agi = ordinary + positive_gains + dividends
        deduction = self.federal_deduction
        ordinary_taxable = max(0.0, ordinary - deduction)
        federal_ordinary = self._ordinary.tax(ordinary_taxable) if ordinary_taxable else 0.0
        taxable = max(0.0, agi - deduction)
        gain_taxable = max(0.0, agi - deduction - ordinary_taxable)
        federal_gains = 0.0
        if gain_taxable:
            stacked = self._gains.tax(ordinary_taxable + gain_taxable) - self._gains.tax(ordinary_taxable)
            federal_gains = max(0.0, min(stacked, self._ordinary.tax(taxable) - federal_ordinary))

        niit = self._niit_rate * min(
            max(0.0, interest + dividends + fed_cap), max(0.0, agi - self._niit_threshold)
        ) if agi > self._niit_threshold else 0.0
        amt_taxable = max(
            0.0, agi - max(0.0, self._amt_exemption - self._amt_phaseout_rate * max(0.0, agi - self._amt_phaseout))
        )
        amt_preferential = min(amt_taxable, positive_gains + dividends)
        tentative = 0.0
        if amt_taxable:
            tentative = self._amt_rates(amt_taxable)
            if amt_preferential:
                stacked = self._gains.tax(ordinary_taxable + amt_preferential) - self._gains.tax(ordinary_taxable)
                tentative = min(tentative, self._amt_rates(amt_taxable - amt_preferential) + stacked)
        amt = max(0.0, tentative - federal_ordinary - federal_gains)

        ca_cap = ca_agi = ca_taxable = ca_credit = ca_tax = 0.0
        if self._california is not None:
            ca_cap = max(-self.loss_limit, realized_gain - inputs.opening_ca_loss)
            ca_agi = ordinary_before_ss + inputs.hsa_contribution + ca_cap + dividends
            ca_taxable = max(0.0, ca_agi - self.california_deduction)
            if self.california_exemption is None:
                ca_reduction = (
                    self._ca_credit_reduction * max(0.0, agi - self._ca_credit_threshold) / self._ca_credit_step
                )
                ca_credit = max(0.0, self._ca_credit - self._ca_credit_count * ca_reduction)
            else:
                ca_credit = float(sum(self.california_exemption.credit(Decimal(str(agi)))))
            ca_tax = max(
                0.0,
                self._california.tax(ca_taxable)
                + max(0.0, ca_taxable - self._ca_surtax_threshold) * self._ca_surtax_rate
                - ca_credit,
            ) if ca_taxable else 0.0

        state_payroll = inputs.sdi if self._sdi_rate is not None else 0.0
        kansas = None
        state_income_tax = ca_tax
        if kansas_filers is not None and kansas_inputs is not None:
            kansas_year, filing_status, primary_age, spouse_age = kansas_filers
            kansas = _price_kansas_year(kansas_year, filing_status, primary_age, spouse_age, KansasAgiInputs(
                federal_agi=agi,
                federal_taxable_social_security=taxable_ss,
                federal_taxable_kansas_exempt_retirement=kansas_inputs.federal_taxable_kansas_exempt_retirement,
                federal_taxable_us_obligation_interest=kansas_inputs.federal_taxable_us_obligation_interest,
                federal_exempt_non_kansas_municipal_interest=kansas_inputs.federal_exempt_non_kansas_municipal_interest,
                federal_excluded_kpers_contributions=kansas_inputs.federal_excluded_kpers_contributions,
            ))
            state_income_tax = kansas.income_tax
        total = federal_ordinary + federal_gains + niit + amt + inputs.payroll_tax + state_income_tax + state_payroll
        aca_magi = agi + social - taxable_ss + exempt
        if not detail:
            return total, aca_magi, agi
        ca_loss = (_closing_loss(realized_gain, inputs.opening_ca_loss, ca_cap, ca_agi, self.california_deduction)
                   if self._california is not None else 0.0)
        return TaxResult(
            total_tax=total,
            agi=agi,
            taxable_ss=taxable_ss,
            federal_loss=_closing_loss(realized_gain, inputs.opening_federal_loss, fed_cap, agi, deduction),
            ca_loss=ca_loss,
            aca_magi=aca_magi,
            ordinary_before_ss=ordinary_before_ss,
            provisional_income=provisional,
            ordinary_income=ordinary,
            ordinary_taxable=ordinary_taxable,
            federal_ordinary=federal_ordinary,
            federal_gains=federal_gains,
            niit=niit,
            amt=amt,
            california_taxable=ca_taxable,
            california_tax=ca_tax,
            federal_capital_income=fed_cap,
            ca_capital_income=ca_cap,
            amt_taxable=amt_taxable,
            amt_preferential=amt_preferential,
            amt_tentative=tentative,
            california_agi=ca_agi,
            california_exemption_credit=ca_credit,
            state_income_tax=state_income_tax,
            kansas=kansas,
        )


@dataclass(frozen=True, slots=True)
class TaxTables:
    """Read the same assumptions used by the saved Tax_Tables sheet."""

    _cells: Mapping[str, object]
    state_policy: StatePolicy = CALIFORNIA_POLICY

    def __post_init__(self) -> None:
        """Protect the policy version from a conflicting metadata record."""
        if not isinstance(self.state_policy, StatePolicy):
            raise ValueError('State tax policy metadata is invalid.')
        if self.state_policy.jurisdiction == KANSAS_CANDIDATE_POLICY.jurisdiction:
            supported = (KANSAS_PLANNING_POLICY if self.state_policy.version == KANSAS_PLANNING_POLICY.version
                         else KANSAS_CANDIDATE_POLICY)
        else:
            supported = resolve_engine_state_policy(self.state_policy.jurisdiction, self.state_policy.version)
        if self.state_policy != supported:
            raise ValueError('State tax policy metadata does not match its version.')

    @classmethod
    def from_cells(
        cls, cells: Mapping[str, object], *, state_policy: StatePolicy = CALIFORNIA_POLICY
    ) -> "TaxTables":
        """Copy the worksheet values and associate the validated state policy."""
        return cls(dict(cells), state_policy)

    def for_year(
        self, year: int, inflation: float, tax_index: float, filing_status: object, primary_age: int, spouse_age: int,
        *, california_exemption: CaliforniaExemptionPolicy | None = None,
    ) -> YearTax:
        """Price a supported return using the workbook's exact filing status code."""
        if not isinstance(filing_status, str) or filing_status not in ('MFJ', 'Single'):
            raise ValueError('Filing status must be MFJ or Single for the current tax model.')
        single = filing_status == 'Single'

        def num(cell: str) -> float:
            value = self._cells.get(cell)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
                raise ValueError(f"Tax_Tables!{cell} needs a finite numeric value.")
            return float(value)

        def b(row: int) -> float:
            return num(f"B{row}")

        published = b(219) == 1
        kansas_filers = None
        project_kansas = self.state_policy == KANSAS_PLANNING_POLICY
        if project_kansas or self.state_policy == KANSAS_CANDIDATE_POLICY:
            if not project_kansas and (type(year) is not int or year != 2027):
                raise ValueError('The Kansas candidate supports only tax year 2027.')
            kansas_year = resolve_kansas_year(year, project_nominal=project_kansas)
            if not published:
                raise ValueError('The Kansas candidate requires the published federal tables.')
            if (type(inflation) not in (int, float) or not isfinite(inflation) or inflation <= -1
                    or type(tax_index) not in (int, float) or not isfinite(tax_index)
                    or tax_index <= 0):
                raise ValueError('Kansas requires finite inflation and a positive federal tax index.')
            if not kansas_year.projected:
                confirmed_index = 1 if year == 2026 else 1 + inflation
                if not isclose(tax_index, confirmed_index, rel_tol=1e-12):
                    raise ValueError('The Kansas candidate requires the first projection year of the federal tables.')
            if type(primary_age) is not int or primary_age < 0:
                raise ValueError('The Kansas candidate requires a primary age in whole years.')
            if type(spouse_age) is not int or spouse_age < 0 or (single and spouse_age != 0):
                raise ValueError('The Kansas candidate requires a whole spouse age for Joint or zero for Single.')
            kansas_filers = (kansas_year, filing_status, primary_age, None if single else spouse_age)
        fed_published = published and year >= 2027
        ca_income_year = self.state_policy.published_income_year if self.state_policy == CALIFORNIA_POLICY else None
        sdi_year = self.state_policy.published_sdi_year
        ca_applies = self.state_policy == CALIFORNIA_POLICY
        ca_published = published and ca_income_year is not None and year >= ca_income_year
        if california_exemption is not None and year == 2026 and not ca_published:
            raise ValueError('The dated 2026 California exemption requires the published California schedule.')
        ca_factor = 1.0 if california_exemption is not None else tax_index
        sdi_published = published and sdi_year is not None and year >= sdi_year and 'B251' in self._cells
        fed_factor = tax_index / (1 + inflation) if fed_published else tax_index
        if kansas_filers is not None and not kansas_filers[0].projected:
            fed_factor = 1.0

        def fed(old: int, new: int) -> float:
            return b(new if fed_published else old) * fed_factor

        def ca(old: int, new: int) -> float:
            return b(new if ca_published else old) * ca_factor if ca_applies else 0.0

        def brackets(start: int, length: int, new: bool, factor: float) -> _Brackets:
            col = "E" if new else "C"
            rows = range(start, start + length)
            return _Brackets.from_slopes(
                tuple(num(f"{col}{row}") * factor for row in rows),
                tuple(num(f"D{row}") for row in rows),
            )

        seniors = int(primary_age >= 65) + int(not single and spouse_age >= 65)
        federal_deduction = fed(171, 232) + seniors * fed(172, 234) if single else (
            fed(23, 231) + seniors * fed(24, 233)
        )
        california_deduction = ca(178, 242) if single else ca(42, 241)
        ca_personal_credit = ca(179, 244) if single else ca(43, 243)
        ca_credit_threshold = b(193 if single else 192) if ca_applies else 0.0
        if ca_published:
            ca_credit_threshold = floor(ca_credit_threshold * 1.034 + 0.5)
        ca_credit_threshold *= ca_factor
        aca_first = 221 if year >= 2027 else 204
        aca_bands = tuple(
            (num(f"A{r}"), num(f"B{r}"), num(f"C{r}"), num(f"D{r}"))
            for r in range(aca_first, aca_first + 6)
        )

        return YearTax(
            federal_deduction=federal_deduction,
            california_deduction=california_deduction,
            loss_limit=b(190),
            _ordinary=brackets(144 if single else 6, 7, fed_published, fed_factor),
            _gains=brackets(154 if single else 17, 3, fed_published, fed_factor),
            _california=brackets(160 if single else 30, 9, ca_published, ca_factor) if ca_applies else None,
            _ss_low=b(176 if single else 135),
            _ss_high=b(177 if single else 136),
            _ss_low_rate=b(137),
            _ss_high_rate=b(138),
            _niit_rate=b(74),
            _niit_threshold=b(173 if single else 75),
            _amt_exemption=fed(174, 236) if single else fed(80, 235),
            _amt_phaseout=fed(175, 238) if single else fed(81, 237),
            _amt_phaseout_rate=b(82),
            _amt_threshold=fed(85, 239),
            _amt_rate=b(83),
            _amt_upper_rate=b(84),
            _ca_surtax_threshold=b(45) if ca_applies else 0.0,
            _ca_surtax_rate=b(44) if ca_applies else 0.0,
            _ca_credit=ca_personal_credit + ca(179, 244) * seniors,
            _ca_credit_count=(1 if single else 2) + seniors if ca_applies else 0,
            _ca_credit_threshold=ca_credit_threshold,
            _ca_credit_reduction=b(195) if ca_applies else 0.0,
            _ca_credit_step=b(194) if ca_applies else 0.0,
            _payroll_wage_cap=fed(51, 240),
            _payroll_ss_rate=b(50),
            _payroll_medicare_rate=b(52),
            _payroll_add_medicare_rate=b(53),
            _payroll_add_medicare_threshold=b(191 if single else 54),
            _sdi_rate=b(251 if sdi_published else 46) if sdi_year is not None else None,
            _aca_bands=aca_bands,
            _kansas_filers=kansas_filers,
            tax_year=year if type(year) is int else None,
            filing_status=filing_status,
            senior_deduction_count=seniors,
            california_exemption=california_exemption,
        )
