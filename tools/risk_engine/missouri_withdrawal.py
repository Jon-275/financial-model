"""Price a taxable private retirement withdrawal for its Missouri owner.

The Missouri combined return assigns taxable IRA and pension income to the
recipient before computing each filer's share. A taxable distribution from
a private traditional IRA or 401(k) also enters that owner's private pension
calculation. This candidate uses the planner's 2026 federal model and the
published 2026 Missouri estimate. It assumes federal adjustments to the
Missouri deduction are zero.

https://dor.mo.gov/forms/MO-1040%20Instructions_2025.pdf (MO-1040 and MO-A Part 3)
https://revisor.mo.gov/main/OneSection.aspx?section=143.124
https://dor.mo.gov/forms/MO-1040ES_2026.pdf
"""

from dataclasses import dataclass, replace
from sys import float_info

from .missouri_owner_handoff import MissouriIncomeByOwner, price_missouri_owner_income
from .missouri_tax import MissouriOwner, MissouriTaxQuote, estimate_missouri_tax
from .tax import TaxInputs, TaxResult, TaxTables


@dataclass(frozen=True, slots=True)
class MissouriPrivateWithdrawalQuote:
    """Keep the proposed draw, its owner amounts and the combined liability."""

    account_owner: int
    traditional_draw: float
    traditional_remaining: float
    owners: tuple[MissouriOwner, ...]
    federal: TaxResult
    eligible_federal_income_tax: float
    missouri: MissouriTaxQuote

    @property
    def tax_due(self) -> float:
        """Combine current federal and Missouri tax, including federal payroll once."""
        return self.federal.total_tax + self.missouri.total_tax


def price_missouri_private_withdrawal(
    year: int, filing: str, tables: TaxTables, income: TaxInputs,
    owners: tuple[MissouriIncomeByOwner, ...], *,
    account_owner: int, traditional_available: float, traditional_draw: float, realized_gain: float = 0,
) -> MissouriPrivateWithdrawalQuote:
    """Price one 2026 draw from an accessible, fully taxable private account.

    Supply the owner facts before the proposed draw. Owner 1 is the primary
    filer and owner 2 is the spouse on a combined return. The caller supplies
    the accessible balance under its account-access rules, and supplies a
    draw that is free of an early-distribution penalty.
    Supply the signed realized amount for the same federal candidate if there
    is other capital income. The owner amounts must reconcile after federal
    loss rules.
    """
    if (not isinstance(owners, tuple) or type(account_owner) is not int
            or not 1 <= account_owner <= len(owners)
            or not isinstance(owners[account_owner - 1], MissouriIncomeByOwner)):
        raise ValueError('Choose the owner of the Missouri private retirement account.')
    if (any(type(value) not in (int, float) or not 0 <= value <= float_info.max
            for value in (traditional_available, traditional_draw))
            or traditional_draw > traditional_available):
        raise ValueError('The Missouri withdrawal must be within the finite accessible balance.')

    index = account_owner - 1
    owner = owners[index]
    opening_pension = owner.qualified_private_pension
    if type(opening_pension) not in (int, float) or not 0 <= opening_pension <= float_info.max:
        raise ValueError('Missouri requires a finite nonnegative opening private pension.')
    income_with_draw = replace(
        owner, federal_ordinary_before_social_security=owner.federal_ordinary_before_social_security + traditional_draw,
        qualified_private_pension=opening_pension + traditional_draw,
    )
    candidate_owners = (*owners[:index], income_with_draw, *owners[index + 1:])
    federal, allocated = price_missouri_owner_income(
        year, filing, tables, income, candidate_owners, traditional_draw=traditional_draw, realized_gain=realized_gain,
    )
    eligible = federal.federal_ordinary + federal.federal_gains + federal.amt
    missouri = estimate_missouri_tax(
        year, filing, allocated[0], eligible, allocated[1] if filing == 'MFJ' else None,
    )
    return MissouriPrivateWithdrawalQuote(account_owner, traditional_draw, traditional_available - traditional_draw,
                                          allocated, federal, eligible, missouri)
