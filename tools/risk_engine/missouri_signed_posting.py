"""Post the one privately supported Missouri sale and separate year-end cash."""

from dataclasses import dataclass
from decimal import Decimal

from .missouri_signed_intervals import SignedGainDraw, _cash_before_draw, _quoted_margin
from .missouri_signed_quote import MissouriSignedGainPolicy
from .owned_brokerage import BrokeragePosting


_ZERO = Decimal(0)


@dataclass(frozen=True, slots=True)
class SignedGainPosting:
    """Preserve selected cash evidence and the distinct owner assets at year end."""

    draw: SignedGainDraw
    securities: BrokeragePosting
    cash_by_owner: tuple[Decimal, ...]

    @property
    def loss_carry(self) -> Decimal:
        """Keep the unused federal long-term loss separate from brokerage basis."""
        return self.draw.quote.loss_carry

    @property
    def shortfall(self) -> Decimal:
        """Retain any unpaid cash in the period without creating an asset."""
        return max(_ZERO, self.draw.margin.copy_negate())


def post_signed_gain_draw(
    policy: MissouriSignedGainPolicy, draw: SignedGainDraw, *,
    spendable_income: Decimal, bills: Decimal, security_return: float,
) -> SignedGainPosting:
    """Reprice the selected beginning sale and post retained securities and surplus."""
    before_draw = _cash_before_draw(policy, spendable_income, bills)
    if (not isinstance(draw, SignedGainDraw) or draw.policy != policy
            or (draw.spendable_income, draw.bills) != (spendable_income, bills)):
        raise ValueError('Select a new Missouri draw for the current owners, policy and cash inputs.')
    quote = policy.quote(draw.requested)
    margin = _quoted_margin(before_draw, draw.requested, quote)
    if draw.quote != quote or draw.margin != margin or draw.funded is not (margin >= 0):
        raise ValueError('The selected Missouri draw does not match the repriced sale and cash margin.')
    if type(security_return) not in (float, int):
        raise ValueError('Use a numeric market return for the retained securities.')
    ownership = policy.case.ownership
    securities = ownership.post(quote.sales, security_return, _ZERO)
    surplus = max(_ZERO, margin)
    cash = tuple(surplus if position == ownership.deposit_owner else _ZERO
                 for position in range(1, len(ownership.accounts) + 1))
    return SignedGainPosting(draw, securities, cash)
