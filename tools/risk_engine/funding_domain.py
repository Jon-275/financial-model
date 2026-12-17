"""The cash quote of one draw and the income cutoffs the released search located.

The certified cent search that lived here moved with the stage S3 funding search to a
test-side copy under ``tests`` when the interval walk replaced it (P-5).
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from .cash_precision import decimal_sum

Money = float | Decimal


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
class CashQuote:
    """Annual cash before tax, tax, premiums credited, and both income measures."""

    pre_tax_margin: Money
    tax: Money
    premium_credit: Money
    marketplace_magi: float
    federal_agi: float

    @property
    def margin(self) -> Money:
        """Use the same arithmetic as the final annual funding quote."""
        return _after_tax(self.pre_tax_margin, self.tax, self.premium_credit)


def _after_tax(pre_tax: Money, tax: Money, credit: Money) -> Money:
    """Keep the exact cash bound or use the released scalar arithmetic."""
    if isinstance(pre_tax, Decimal):
        return decimal_sum(pre_tax, Decimal(str(tax)).copy_negate(), Decimal(str(credit)))
    if isinstance(tax, Decimal) or isinstance(credit, Decimal):
        raise TypeError('A scalar cash amount cannot be combined with an exact tax or credit.')
    return pre_tax - tax + credit
