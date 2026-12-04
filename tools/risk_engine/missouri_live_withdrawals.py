"""Represent the shared account draw order exactly on Missouri's cent grid."""

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from math import ceil, isfinite

from .funding import FundingInputs
from .missouri_editable_affine import AffineDollars
from .piecewise_affine import PiecewiseDollars


@dataclass(frozen=True, slots=True)
class MissouriWithdrawalCurves:
    """The withdrawals and taxable facts for one annual conversion policy."""

    brokerage: PiecewiseDollars
    traditional: PiecewiseDollars
    roth: PiecewiseDollars
    conversion: PiecewiseDollars
    realized_gain: PiecewiseDollars
    cash_before_current_tax: PiecewiseDollars


def _dollars(value: float) -> Fraction:
    """Convert a finite model number to its decimal-dollar meaning."""
    if type(value) not in (int, float) or not isfinite(value):
        raise ValueError('Enter a finite dollar amount for Missouri funding.')
    return Fraction(Decimal(str(value)))


def withdrawal_curves(cash: FundingInputs, *, allow_conversion: bool) -> MissouriWithdrawalCurves:
    """Apply the common retirement draw order, access limits and planned conversions.

    Allow the first cent above fractional capacity to represent full account
    depletion. The withdrawal from each account remains capped at its exact
    balance. Any required traditional distribution applies even at a zero
    discretionary request.
    """
    if type(allow_conversion) is not bool or type(cash.conversion_allowed) is not bool or cash.order not in (1, 2):
        raise ValueError('Use a supported withdrawal order and explicit conversion choice.')
    brokerage, traditional, roth, mandatory, headroom, conversion, opening, basis_ratio = (
        _dollars(amount) for amount in (cash.taxable_available, cash.traditional_available, cash.roth_available,
                                       cash.mandatory, cash.headroom, cash.requested_conversion,
                                       cash.opening_traditional, cash.basis_ratio)
    )
    if min(brokerage, traditional, roth, mandatory, headroom, conversion, opening, basis_ratio) < 0:
        raise ValueError('Missouri withdrawal balances and limits must be nonnegative.')
    if mandatory > traditional or traditional > opening:
        raise ValueError('Traditional access cannot exceed the opening balance or exclude the mandatory draw.')

    basis = brokerage * basis_ratio if cash.opening_brokerage_basis is None else _dollars(cash.opening_brokerage_basis)
    if basis < 0 or (brokerage == 0 and basis != 0):
        raise ValueError('Use a nonnegative cost basis with a positive taxable balance.')
    gross_capacity = brokerage + traditional + roth
    stop = ceil(gross_capacity * 100) + 1
    request = PiecewiseDollars.affine(0, stop, AffineDollars(0, Fraction(1, 100)))
    preferred = mandatory + min(traditional - mandatory, headroom) if cash.order == 2 else mandatory
    taxable_draw = (request - preferred).maximum(0).minimum(brokerage)
    traditional_draw = (request - taxable_draw).maximum(mandatory).minimum(traditional)
    roth_draw = (request - traditional - brokerage).maximum(0).minimum(roth)
    conversion_draw = PiecewiseDollars.constant(0, stop, 0)
    if allow_conversion and cash.conversion_allowed and conversion:
        conversion_draw = traditional_draw.scaled(-1) + opening
        conversion_draw = conversion_draw.maximum(0).minimum(conversion)
        if cash.order == 2:
            capacity = (traditional_draw - mandatory).maximum(0).scaled(-1) + headroom
            conversion_draw = conversion_draw.minimum(capacity.maximum(0))

    gain = taxable_draw.scaled((brokerage - basis) / brokerage if brokerage else 0)
    opening_cash, spending, hsa_paid, tax_due = (
        _dollars(amount) for amount in (cash.cash_income, cash.required_spending, cash.hsa_paid, cash.opening_tax_payable)
    )
    # The native request passes one cash balance, and its exact-cent
    # comparison uses the balance at Excel’s 15 significant decimal digits.
    # Canonicalize that operand before solving, while retaining sub-cent cash.
    before_draw = Fraction(Decimal(format(float(opening_cash - spending + hsa_paid - tax_due), '.15g')))
    cash_before_tax = taxable_draw + traditional_draw + roth_draw + before_draw
    return MissouriWithdrawalCurves(taxable_draw, traditional_draw, roth_draw, conversion_draw, gain, cash_before_tax)
