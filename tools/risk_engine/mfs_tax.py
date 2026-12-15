"""Price one 2026 California MFS return from the bounded owner allocation."""

from bisect import bisect_left
from dataclasses import dataclass
from decimal import Decimal as D

from state_policy import CALIFORNIA_POLICIES

from .mfs_allocation import (
    LOSS_LIMIT, ZERO, BrokeragePool, FilingOwner, JurisdictionAmounts, MfsCashTrial, MfsHousehold, ReturnAllocation,
    ReturnObligation, UnsupportedMfsCase, _require_amount, evaluate_mfs_trial,
)


# IRS Rev. Proc. 2025-32 sections 4.01, 4.03, 4.10, 4.14.
FEDERAL_STANDARD = D('16100')
FEDERAL_ORDINARY_STEPS = (
    (ZERO, D('.10')),
    (D('12400'), D('.02')),
    (D('50400'), D('.10')),
    (D('105700'), D('.02')),
)
LONG_TERM_RATE = D('.15')
AMT_EXEMPTION = D('70100')
AMT_RATE = D('.26')

# FTB 2026 Schedule X and October 2026 indexed standard deduction and exemption.
CALIFORNIA_STANDARD = D('5900')
CALIFORNIA_CREDIT = D('158')
CALIFORNIA_BAND_FLOOR = D('75197')
CALIFORNIA_BAND_BASE = D('3310.88')
CALIFORNIA_BAND_RATE = D('.093')


@dataclass(frozen=True, slots=True)
class Mfs2026Return(ReturnObligation):
    """Expose the components behind the owner obligation used in household cash."""

    federal_agi: D
    california_agi: D
    federal_ordinary: D
    federal_preferential: D
    federal_tentative_amt: D
    federal_amt: D
    niit: D
    social_security: D
    medicare: D
    additional_medicare: D
    california_sdi: D

    @property
    def federal_regular(self) -> D:
        """Combine the ordinary and preferential regular federal liabilities."""
        return self.federal_ordinary + self.federal_preferential


def _capital_income(realized_gain: D, opening_loss: D) -> tuple[D, D]:
    """Return signed capital income and remaining owned capital loss."""
    net = realized_gain - opening_loss
    included = max(-LOSS_LIMIT, net)
    return included, included - net


def price_mfs_2026_return(allocation: ReturnAllocation) -> Mfs2026Return:
    """Price an allocation from the full-year California separate-return trial.

    Supported returns have standard deductions, wages and long-term brokerage
    gains with assigned carryovers. The planner uses continuous, unrounded
    bracket arithmetic. The bounded region excludes AMT phaseouts, California
    Schedule P adjustments and exemption limitations.
    """
    if type(allocation.tax_year) is not int or allocation.tax_year != 2026:
        raise UnsupportedMfsCase('tax_year', 'This return pricer supports only tax year 2026.')
    if allocation.state_policy not in CALIFORNIA_POLICIES.values():
        raise UnsupportedMfsCase('state_policy', 'This return pricer requires the supported California policy.')
    if type(allocation.age) is not int or not 25 <= allocation.age <= 64:
        raise UnsupportedMfsCase('age', 'This return pricer requires taxpayers age 25 through 64.')
    for label, amount in (
        ('Actual covered wages', allocation.actual_covered_wages),
        ('Allocated income tax wages', allocation.income_tax_wages),
        ('Federal realized gain', allocation.realized_gain.federal),
        ('California realized gain', allocation.realized_gain.california),
        ('Federal opening loss', allocation.opening_losses.federal),
        ('California opening loss', allocation.opening_losses.california),
    ):
        _require_amount(label, amount)

    federal_capital, closing_federal_loss = _capital_income(
        allocation.realized_gain.federal, allocation.opening_losses.federal,
    )
    california_capital, closing_california_loss = _capital_income(
        allocation.realized_gain.california, allocation.opening_losses.california,
    )
    wages = allocation.income_tax_wages
    federal_agi, california_agi = wages + federal_capital, wages + california_capital
    ordinary = wages + min(ZERO, federal_capital) - FEDERAL_STANDARD
    federal_taxable, california_taxable = federal_agi - FEDERAL_STANDARD, california_agi - CALIFORNIA_STANDARD
    if (ordinary <= D('50400') or federal_taxable < D('100000') or california_taxable <= D('100000')
            or max(federal_agi, california_agi) > D('150000')):
        raise UnsupportedMfsCase(
            'income_range', 'This 2026 case requires federal ordinary taxable income over $50,400, federal total '
            'taxable income of at least $100,000, California taxable income over $100,000, '
            'and both adjusted gross incomes at or below $150,000.',
        )

    gain = max(ZERO, federal_capital)
    federal_ordinary = sum((rate * max(ZERO, ordinary - floor) for floor, rate in FEDERAL_ORDINARY_STEPS), ZERO)
    federal_preferential = gain * LONG_TERM_RATE
    regular = federal_ordinary + federal_preferential

    # Form 6251 Part III. The capped preferential base uses the regular
    # ordinary taxable amount to select its bracket, which is always 15% here.
    amt_base = federal_agi - AMT_EXEMPTION
    amt_gain = min(amt_base, gain)
    tentative_amt = amt_base * AMT_RATE - amt_gain * (AMT_RATE - LONG_TERM_RATE)
    amt = max(ZERO, tentative_amt - regular)
    # Form 8960. MAGI equals AGI in this case.
    niit = D('.038') * min(gain, max(ZERO, federal_agi - D('125000')))
    california_tax = CALIFORNIA_BAND_BASE + (california_taxable - CALIFORNIA_BAND_FLOOR) * CALIFORNIA_BAND_RATE

    # SSA contribution base, IRS Form 8959 and EDD 2026 payroll rates.
    actual_wages = allocation.actual_covered_wages
    social_security = min(D('184500'), actual_wages) * D('.062')
    medicare = actual_wages * D('.0145')
    additional_medicare = max(ZERO, actual_wages - D('125000')) * D('.009')
    california_sdi = actual_wages * D('.013')
    return Mfs2026Return(
        allocation=allocation,
        federal_income_tax=regular + amt + niit,
        california_income_tax=california_tax - CALIFORNIA_CREDIT,
        employee_payroll=social_security + medicare + additional_medicare + california_sdi,
        closing_losses=JurisdictionAmounts(closing_federal_loss, closing_california_loss),
        federal_agi=federal_agi,
        california_agi=california_agi,
        federal_ordinary=federal_ordinary,
        federal_preferential=federal_preferential,
        federal_tentative_amt=tentative_amt,
        federal_amt=amt,
        niit=niit,
        social_security=social_security,
        medicare=medicare,
        additional_medicare=additional_medicare,
        california_sdi=california_sdi,
    )


def fund_mfs_2026(household: MfsHousehold, owners: tuple[FilingOwner, FilingOwner], pool: BrokeragePool,
                  spending: D, *, max_draw: int) -> MfsCashTrial:
    """Return the smallest feasible whole-dollar draw or the shortfall at the limit."""
    _require_amount('Brokerage market value', pool.value)
    if type(max_draw) is not int or not ZERO <= max_draw <= pool.value:
        raise UnsupportedMfsCase('draw_limit', 'Enter a whole-dollar limit within the available brokerage balance.')

    def quote(amount: int) -> MfsCashTrial:
        """Price every trial from the same opening ownership and loss ledgers."""
        return evaluate_mfs_trial(household, owners, pool, D(amount), spending, price_mfs_2026_return)

    opening = quote(0)
    if opening.cash_covered or max_draw == 0:
        return opening
    limit = quote(max_draw)
    if not limit.cash_covered:
        return limit
    # In this price band, basis release is proportional, payroll is fixed and the
    # combined marginal income tax on sale proceeds is below one dollar per dollar.
    choices = range(1, max_draw)
    first = bisect_left(choices, True, key=lambda amount: quote(amount).cash_covered)
    return quote(choices[first]) if first < len(choices) else limit
