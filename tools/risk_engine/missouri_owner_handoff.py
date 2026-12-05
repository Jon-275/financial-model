"""Reconcile owned income for a Missouri estimate to one federal calculation.

Missouri's combined-return worksheet assigns each federal income category to
the filer who earned or owns it. It assigns taxable Social Security based on
each filer's share of gross benefits. Account ownership, net federal capital
amounts and the other income amounts are supplied by the caller for that draw.

https://dor.mo.gov/forms/MO-1040%20Instructions_2025.pdf (MO-1040 line 1 worksheet and MO-A Part 3)
https://revisor.mo.gov/main/OneSection.aspx?section=143.031
"""

from dataclasses import dataclass, replace
from math import fsum, isclose, isfinite

from state_policy import FLORIDA_POLICY
from .missouri_tax import MissouriOwner
from .tax import TaxInputs, TaxResult, TaxTables


@dataclass(frozen=True, slots=True, kw_only=True)
class MissouriIncomeByOwner:
    """Owner amounts classified for the same federal calculation.

    Supply age on December 31 of the tax year for the Missouri benefit exemption.
    """

    age: int
    federal_ordinary_before_social_security: float
    federal_qualified_dividends: float
    federal_net_capital_gain: float
    gross_social_security: float
    qualified_public_pension: float = 0
    qualified_private_pension: float = 0
    other_state_additions: float = 0
    other_state_subtractions: float = 0
    social_security_disability: bool = False
    blind: bool = False

    def __post_init__(self) -> None:
        """Require finite amounts and distinguish an explicit zero from missing income."""
        for field, amount in (
            ('ordinary income', self.federal_ordinary_before_social_security),
            ('qualified dividends', self.federal_qualified_dividends),
            ('net capital gain or loss', self.federal_net_capital_gain),
            ('Social Security', self.gross_social_security),
        ):
            if type(amount) not in (float, int) or not isfinite(amount):
                raise ValueError(f'Missouri owner {field} must be a finite amount.')
        if self.federal_qualified_dividends < 0 or self.gross_social_security < 0:
            raise ValueError('Missouri owner qualified dividends and Social Security must be nonnegative.')


def price_missouri_owner_income(
    year: int, filing: str, tables: TaxTables, income: TaxInputs, owners: tuple[MissouriIncomeByOwner, ...],
    *, traditional_draw: float = 0, conversion: float = 0, realized_gain: float = 0,
) -> tuple[TaxResult, tuple[MissouriOwner, ...]]:
    """Price one federal candidate and allocate its income to each Missouri filer."""
    if type(year) is not int or year != 2026:
        raise ValueError('Missouri owner pricing uses the verified 2026 estimate year.')
    return _price_classified_owner_income(
        year, filing, tables, income, owners,
        traditional_draw=traditional_draw, conversion=conversion, realized_gain=realized_gain,
    )


def _price_classified_owner_income(
    year: int, filing: str, tables: TaxTables, income: TaxInputs, owners: tuple[MissouriIncomeByOwner, ...],
    *, traditional_draw: float, conversion: float, realized_gain: float, federal_index: float = 1,
    enhanced_senior_deduction: float = 0,
) -> tuple[TaxResult, tuple[MissouriOwner, ...]]:
    """Reconcile owner facts against the federal tables for one authorized nominal year."""
    if filing not in ('Single', 'MFJ'):
        raise ValueError('Missouri owner allocation requires Single or MFJ.')
    count = 1 if filing == 'Single' else 2
    if not isinstance(owners, tuple) or len(owners) != count or not all(
            isinstance(owner, MissouriIncomeByOwner) for owner in owners):
        raise ValueError(f'Missouri requires {count} owner income record{"s" if count == 2 else ""}.')
    if not isinstance(tables, TaxTables) or tables.state_policy != FLORIDA_POLICY:
        raise ValueError('Missouri owner pricing requires the federal-only tax tables.')
    if not isinstance(income, TaxInputs) or income.sdi != 0 or income.opening_ca_loss != 0:
        raise ValueError('Missouri owner pricing requires federal income facts and federal payroll.')
    if (any(type(amount) not in (int, float) or not isfinite(amount)
            for amount in (traditional_draw, conversion, realized_gain))
            or min(traditional_draw, conversion) < 0):
        raise ValueError('Missouri owner pricing requires valid withdrawals, conversions and signed gains.')
    if any(type(owner.blind) is not bool for owner in owners):
        raise ValueError('Missouri blindness eligibility must be true or false.')
    primary_age, spouse_age = owners[0].age, owners[1].age if count == 2 else 0
    federal_year = tables.for_year(year, 0, federal_index, filing, primary_age, spouse_age)
    blind_count = sum(owner.blind for owner in owners)
    if blind_count:
        # Federal age and blindness each use the same dated increment. Compare
        # with one age qualification toggled while holding filing and year fixed.
        has_senior_allowance = primary_age >= 65
        comparison = tables.for_year(year, 0, federal_index, filing, 64 if has_senior_allowance else 65, spouse_age)
        difference = comparison.federal_deduction - federal_year.federal_deduction
        increment = -difference if has_senior_allowance else difference
        deduction = federal_year.federal_deduction + blind_count * increment
        if increment < 0 or not isfinite(deduction):
            raise ValueError('Missouri requires a finite nonnegative federal blindness deduction increment.')
        federal_year = replace(federal_year, federal_deduction=deduction)
    if enhanced_senior_deduction:
        # Form 6251 lines 1a–2a add this regular-tax deduction back for AMT.
        federal_year = replace(federal_year, federal_deduction=federal_year.federal_deduction + enhanced_senior_deduction)
    federal = federal_year.evaluate(income, traditional_draw, conversion, realized_gain)
    return federal, _allocate_missouri_owner_income(federal, income, owners)


def _allocate_missouri_owner_income(
    federal: TaxResult, income: TaxInputs, owners: tuple[MissouriIncomeByOwner, ...],
) -> tuple[MissouriOwner, ...]:
    """Reconcile each owner’s shares to one complete federal candidate result."""
    for label, amounts, expected in (
        ('ordinary income', (p.federal_ordinary_before_social_security for p in owners), federal.ordinary_before_ss),
        ('qualified dividends', (p.federal_qualified_dividends for p in owners), income.qualified_dividends),
        ('capital income', (p.federal_net_capital_gain for p in owners), federal.federal_capital_income),
        ('Social Security', (p.gross_social_security for p in owners), income.social_security),
    ):
        if not isclose(fsum(amounts), expected, abs_tol=1e-7, rel_tol=0):
            raise ValueError(f'Missouri owner {label} must reconcile to the federal funding candidate.')
    if not 0 <= federal.taxable_ss <= income.social_security:
        raise ValueError('Missouri requires valid federal taxable Social Security.')

    taxable_ss = (federal.taxable_ss,)
    if len(owners) == 2:
        primary = federal.taxable_ss * (owners[0].gross_social_security / income.social_security) if income.social_security else 0
        taxable_ss = (primary, federal.taxable_ss - primary)
    allocated = tuple(MissouriOwner(
        age=owner.age,
        federal_agi=fsum((owner.federal_ordinary_before_social_security, owner.federal_qualified_dividends,
                         owner.federal_net_capital_gain, social)),
        federal_net_capital_gain=owner.federal_net_capital_gain,
        federal_taxable_social_security=social,
        qualified_public_pension=owner.qualified_public_pension,
        qualified_private_pension=owner.qualified_private_pension,
        other_state_additions=owner.other_state_additions,
        other_state_subtractions=owner.other_state_subtractions,
        social_security_disability=owner.social_security_disability,
        blind=owner.blind,
    ) for owner, social in zip(owners, taxable_ss, strict=True))
    if not isclose(fsum(owner.federal_agi for owner in allocated), federal.agi, abs_tol=1e-7, rel_tol=0):
        raise ValueError('Missouri owner federal AGI must reconcile to the federal funding candidate.')
    return allocated
