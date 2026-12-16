"""Per-year facts of a plan, computed from entered inputs and law literals.

Interface only: unit P-2 writes the bodies. A fact is anything about a year that does not
depend on that year's withdrawal, tax, balances or returns.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .paths import AccountReturns
from .plan_inputs import PlanInputs


@dataclass(frozen=True, slots=True)
class Assumptions:
    """Plan-wide investment assumptions: account returns and brokerage yields by phase.

    Returns are in taxable, traditional, Roth and health savings account order. Yields are
    the qualified dividend yield and the interest yield of the brokerage account.
    """

    returns_working: AccountReturns
    returns_retired: AccountReturns
    yields_working: tuple[float, float]
    yields_retired: tuple[float, float]
    years: int


@dataclass(frozen=True, slots=True)
class OpeningFacts:
    """Balances and carried amounts at the start of the first plan year."""

    year: int
    taxable: float
    basis: float
    traditional: float
    hsa: float
    roth: tuple[float, float, float, float]
    regular: tuple[float, float]
    conversions: tuple[float, float]
    seasoned: tuple[float, float]
    first_ira_year: tuple[int, int]
    federal_loss: float
    state_loss: float
    irmaa_lookback: tuple[float, float]
    tax_payable: float


@dataclass(frozen=True, slots=True)
class YearFacts:
    """One plan year's facts: every field of ``annual.Period`` that is not a tax quote.

    ``Period.sheet``, ``year_tax``, ``payroll`` and ``sdi`` are absent: the policy step binds
    them in ``AnnualModel.from_facts``. ``household`` is ``Single``, ``Joint`` or ``Survivor``.
    """

    year: int
    step: int
    household: str
    age: int
    spouse_age: int
    owner_age: int
    working: bool
    filing_status: str
    survivor: bool
    has_spouse: bool
    cpi: float
    tax_index: float
    medical_index: float
    baseline: AccountReturns
    wages: float
    primary_wages: float
    spouse_wages: float
    deferral: float
    hsa_contribution: float
    match: float
    social_security: float
    other_income: float
    exempt: float
    cash_income: float
    core_spending: float
    fixed_spending: float
    flexible_base: float
    one_off: float
    medical: float
    qualified_medical: float
    long_term_care: float
    medicare_count: int
    surcharge_qualifies: bool
    legacy_irmaa_count: int
    irmaa_single: bool
    aca: tuple[float, float, float]
    roth_target: float
    savings_capacity: tuple[float, float]
    roth_phaseout: tuple[float, float] | None
    savings_share: float
    rmd_divisor: float
    sepp_window: bool


@dataclass(frozen=True, slots=True)
class PlanFacts:
    """The facts of a whole plan: assumptions, the opening position and each year in order."""

    assumptions: Assumptions
    opening: OpeningFacts
    years: tuple[YearFacts, ...]


def assumptions(inputs: PlanInputs, *, as_saved: bool = True) -> Assumptions:
    """Compute the account returns, yields and plan length from the allocation and inputs.

    ``as_saved`` passes each value v1.7.0 read from a saved cell through ``saved_precision``.
    """
    raise NotImplementedError('Unit P-2 writes the facts.')


def plan_facts(inputs: PlanInputs, inflation: Sequence[float] | None = None, *,
               end_age: int | None = None, as_saved: bool = True) -> PlanFacts:
    """Compute every year's facts; pure, so equal arguments give equal results.

    ``inflation`` is one rate a plan year; ``None`` means the entered rate in every year, and
    a path of the entered rate gives the same facts bit for bit. ``end_age`` replaces the
    entered last age (the longevity stresses), and the shared years do not change with it.

    ``as_saved`` passes each fact v1.7.0 read from a saved cell through ``saved_precision``,
    which is what keeps the first v1.8.0 engine change from moving a figure. ``False`` gives
    the unrounded values. The parameter goes when ``saved_precision`` is removed.
    """
    raise NotImplementedError('Unit P-2 writes the facts.')
