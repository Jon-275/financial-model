"""Independent 2026 MFS quote for the synthetic filing-policy evidence.

This test support module estimates obligations before tax-return rounding.
Both taxpayers qualify for the standard deduction and personal exemption.
The profile has no other deductions, credits, tax or payroll wage adjustments,
separate AMT basis, or separately computed NIIT carryovers.
The income limits keep the case below California AMT and credit phaseouts.
See docs/development/filing-policy-evidence.md for the official tax sources.
"""

from dataclasses import dataclass
from decimal import Decimal as D


class UnsupportedQuoteCase(ValueError):
    """Give the caller a named boundary when the quote cannot be calculated."""

    def __init__(self, reason: str, message: str) -> None:
        """Preserve both a stable reason and the readable scope limit."""
        self.reason = reason
        super().__init__(message)


@dataclass(frozen=True)
class MfsFacts:
    """Attest the household and tax facts for the synthetic case."""

    tax_year: int
    domicile_and_residence: str
    married_and_cohabiting_full_year: bool
    wage_classification: str
    unsupported_tax_items: tuple[str, ...]


@dataclass(frozen=True)
class Owner:
    """Supply each spouse's election, actual wages and traced opening losses."""

    owner_id: str
    age: int
    federal_status: str
    california_status: str
    deductions: str
    actual_covered_wages: D
    federal_opening_loss: D
    california_opening_loss: D
    losses_attributed: bool


@dataclass(frozen=True)
class Brokerage:
    """Describe one community long-term pool with known proportional bases."""

    classification: str
    opening_value: D
    federal_adjusted_basis: D
    california_adjusted_basis: D


@dataclass(frozen=True)
class CapitalLedger:
    """Reconcile one owner's capital gain and loss in one jurisdiction."""

    allocated_gain: D
    opening_loss: D
    net_long_term_gain: D
    ordinary_loss_deduction: D
    closing_loss: D


@dataclass(frozen=True)
class SeparateReturn:
    """Separate an owner's allocated tax base from actual payroll obligations."""

    owner_id: str
    actual_covered_wages: D
    allocated_taxable_wages: D
    federal_capital: CapitalLedger
    california_capital: CapitalLedger
    federal_agi: D
    california_agi: D
    federal_regular: D
    federal_tentative_amt: D
    federal_amt: D
    niit: D
    california_regular: D
    social_security: D
    medicare: D
    additional_medicare: D
    california_sdi: D

    @property
    def tax_and_payroll(self) -> D:
        """Sum owner obligations before applying any payments or withholding."""
        return (self.federal_regular + self.federal_amt + self.niit + self.california_regular
                + self.social_security + self.medicare + self.additional_medicare + self.california_sdi)


@dataclass(frozen=True)
class MfsQuote:
    """Show two return ledgers and one household cash decision."""

    returns: tuple[SeparateReturn, SeparateReturn]
    brokerage_draw: D
    federal_basis_released: D
    california_basis_released: D
    federal_closing_basis: D
    california_closing_basis: D
    spending: D

    @property
    def tax_and_payroll(self) -> D:
        """Add the two owners' obligations once."""
        a, b = self.returns
        return a.tax_and_payroll + b.tax_and_payroll

    @property
    def cash_margin(self) -> D:
        """Use gross actual wages and sale proceeds in one cash ledger."""
        a, b = self.returns
        gross_cash = a.actual_covered_wages + b.actual_covered_wages + self.brokerage_draw
        return gross_cash - self.spending - self.tax_and_payroll

    @property
    def cash_covered(self) -> bool:
        """Classify the candidate before presentation rounding."""
        return self.cash_margin >= 0


def quote_mfs(facts: MfsFacts, owners: tuple[Owner, Owner], brokerage: Brokerage,
              draw: D, spending: D) -> MfsQuote:
    """Quote a trial draw without changing owner loss, basis or cash inputs."""
    _validate_facts(facts, owners, brokerage)
    for label, amount in (
        ('brokerage opening value', brokerage.opening_value),
        ('federal adjusted basis', brokerage.federal_adjusted_basis),
        ('California adjusted basis', brokerage.california_adjusted_basis),
        ('brokerage draw', draw),
        ('household spending', spending),
    ):
        _validate_amount(label, amount)
    if brokerage.opening_value == 0 or draw > brokerage.opening_value:
        raise UnsupportedQuoteCase('brokerage_draw', 'A trial requires a positive pool and a draw within its value.')
    if max(brokerage.federal_adjusted_basis, brokerage.california_adjusted_basis) > brokerage.opening_value:
        raise UnsupportedQuoteCase('brokerage_basis', 'An embedded brokerage loss is outside this case.')

    sold_fraction = draw / brokerage.opening_value
    federal_basis = brokerage.federal_adjusted_basis * sold_fraction
    california_basis = brokerage.california_adjusted_basis * sold_fraction
    federal_gain = (draw - federal_basis) / 2
    california_gain = (draw - california_basis) / 2

    owner_a, owner_b = owners
    allocated_wages = (owner_a.actual_covered_wages + owner_b.actual_covered_wages) / 2
    return MfsQuote(
        returns=(
            _separate_return(owner_a, allocated_wages, federal_gain, california_gain),
            _separate_return(owner_b, allocated_wages, federal_gain, california_gain),
        ),
        brokerage_draw=draw,
        federal_basis_released=federal_basis,
        california_basis_released=california_basis,
        federal_closing_basis=brokerage.federal_adjusted_basis - federal_basis,
        california_closing_basis=brokerage.california_adjusted_basis - california_basis,
        spending=spending,
    )


def _validate_facts(facts: MfsFacts, owners: tuple[Owner, Owner], brokerage: Brokerage) -> None:
    """Reject tax elections and ownership outside this documented fact pattern."""
    if facts.tax_year != 2026:
        raise UnsupportedQuoteCase('tax_year', 'The quote uses published 2026 values.')
    if facts.domicile_and_residence != 'full-year US and CA':
        raise UnsupportedQuoteCase(
            'residency', 'Both spouses must be full-year US and California tax residents and California domiciliaries.'
        )
    if facts.married_and_cohabiting_full_year is not True:
        raise UnsupportedQuoteCase('marriage', 'Both spouses must be legally married and cohabit the entire year.')
    if facts.wage_classification != 'community covered employee wages':
        raise UnsupportedQuoteCase('wage_classification', 'The case requires only community covered employee wages.')
    if facts.unsupported_tax_items != ():
        raise UnsupportedQuoteCase('tax_items', f'Other items outside the quote: {facts.unsupported_tax_items!r}.')
    if brokerage.classification != 'community long-term gain':
        raise UnsupportedQuoteCase('brokerage_classification', 'The quote requires a community long-term brokerage pool.')
    if len(owners) != 2 or any(
        not isinstance(owner.owner_id, str) or not owner.owner_id or owner.owner_id != owner.owner_id.strip()
        for owner in owners
    ):
        raise UnsupportedQuoteCase('owners', 'Two identified owners are required.')
    if owners[0].owner_id == owners[1].owner_id:
        raise UnsupportedQuoteCase('owners', 'Each return must have a distinct owner.')
    for owner in owners:
        if (owner.federal_status, owner.california_status) != ('MFS', 'MFS'):
            raise UnsupportedQuoteCase('filing_election', f'{owner.owner_id} must elect MFS in both jurisdictions.')
        if type(owner.age) is not int or not 25 <= owner.age <= 64:
            raise UnsupportedQuoteCase('owner_age', f'{owner.owner_id} must be age 25 to 64.')
        if owner.deductions != 'standard':
            raise UnsupportedQuoteCase('deductions', 'Both spouses must be eligible for and take the standard deduction.')
        if owner.losses_attributed is not True:
            raise UnsupportedQuoteCase('loss_ownership', f'{owner.owner_id} must have separate, evidenced losses.')
        _validate_amount('actual covered wages', owner.actual_covered_wages)
        _validate_amount('federal opening loss', owner.federal_opening_loss)
        _validate_amount('California opening loss', owner.california_opening_loss)


def _validate_amount(label: str, amount: D) -> None:
    """Accept bounded, finite, nonnegative Decimal fixture amounts."""
    if not isinstance(amount, D) or not amount.is_finite() or not 0 <= amount <= D('1000000000'):
        raise UnsupportedQuoteCase('amount', f'{label} must be a finite decimal from $0 to $1 billion.')


def _capital_ledger(allocated_gain: D, opening_loss: D) -> CapitalLedger:
    """Apply the MFS $1,500 deduction within one jurisdiction and owner."""
    net_gain = allocated_gain - opening_loss
    ordinary_deduction = min(D('1500'), max(D(0), -net_gain))
    return CapitalLedger(
        allocated_gain=allocated_gain,
        opening_loss=opening_loss,
        net_long_term_gain=max(D(0), net_gain),
        ordinary_loss_deduction=ordinary_deduction,
        closing_loss=max(D(0), -net_gain - ordinary_deduction),
    )


def _separate_return(owner: Owner, allocated_wages: D, federal_gain: D, california_gain: D) -> SeparateReturn:
    """Calculate the federal, California and employee payroll components."""
    federal = _capital_ledger(federal_gain, owner.federal_opening_loss)
    california = _capital_ledger(california_gain, owner.california_opening_loss)
    federal_ordinary_income = allocated_wages - federal.ordinary_loss_deduction
    federal_agi = federal_ordinary_income + federal.net_long_term_gain
    california_agi = allocated_wages - california.ordinary_loss_deduction + california.net_long_term_gain
    federal_ordinary_taxable = federal_ordinary_income - D('16100')
    california_taxable = california_agi - D('5900')
    if not (federal_ordinary_taxable > D('50400') and federal_agi - D('16100') >= D('100000')
            and federal_agi <= D('150000') and california_taxable > D('100000') and california_agi <= D('150000')):
        raise UnsupportedQuoteCase(
            'income_range',
            f'{owner.owner_id} is outside the case’s ordinary and California Schedule X income bands.',
        )

    # IRS Rev. Proc. 2025-32 §§ 4.01, 4.03 and 4.10; Form 6251 parts II and III.
    federal_ordinary = D('5800') + (min(federal_ordinary_taxable, D('105700')) - D('50400')) * D('.22')
    federal_ordinary += max(D(0), federal_ordinary_taxable - D('105700')) * D('.24')
    federal_preferential = federal.net_long_term_gain * D('.15')
    federal_regular = federal_ordinary + federal_preferential
    amt_taxable = federal_agi - D('70100')
    amt_gain = min(amt_taxable, federal.net_long_term_gain)
    tentative_amt = (amt_taxable - amt_gain) * D('.26') + amt_gain * D('.15')
    niit = min(federal.net_long_term_gain, max(D(0), federal_agi - D('125000'))) * D('.038')

    # FTB 2026 Schedule X and October 2026 credit amounts. The bounded case
    # has no California AMT preference items and is below the worksheet threshold.
    california_regular = D('3310.88') + (california_taxable - D('75197')) * D('.093') - D('158')
    actual_wages = owner.actual_covered_wages
    return SeparateReturn(
        owner_id=owner.owner_id,
        actual_covered_wages=actual_wages,
        allocated_taxable_wages=allocated_wages,
        federal_capital=federal,
        california_capital=california,
        federal_agi=federal_agi,
        california_agi=california_agi,
        federal_regular=federal_regular,
        federal_tentative_amt=tentative_amt,
        federal_amt=max(D(0), tentative_amt - federal_regular),
        niit=niit,
        california_regular=california_regular,
        social_security=min(actual_wages, D('184500')) * D('.062'),
        medicare=actual_wages * D('.0145'),
        additional_medicare=max(D(0), actual_wages - D('125000')) * D('.009'),
        california_sdi=actual_wages * D('.013'),
    )
