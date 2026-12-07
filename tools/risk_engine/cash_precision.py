"""Keep typed owner cash arithmetic independent of the caller's Decimal context."""

from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Context, Decimal, DivisionByZero, Inexact, InvalidOperation, Overflow, ROUND_DOWN
from functools import reduce
from math import ulp
from sys import float_info


_MAX_CASH_YEARS = 125  # Ages 0 through 125, excluding the opening row.
_SOURCE_FRACTION_PLACES = -int(Decimal(str(ulp(0.))).as_tuple().exponent)
_SOURCE_WHOLE_PLACES = Decimal(str(float_info.max)).adjusted() + 1
# A finite ledger value times a finite growth factor can have both operands' whole
# places. The extra places cover cents conversion and the sum of annual cash terms.
_WORK_WHOLE_PLACES = 2 * _SOURCE_WHOLE_PLACES + 4
_MAX_CASH_WIDTH = _WORK_WHOLE_PLACES + (1 + _MAX_CASH_YEARS) * _SOURCE_FRACTION_PLACES
_BASIS_GUARD_DIGITS = 8
# Also allow one proportional-basis numerator whose two operands have cash width.
_MAX_OPERATION_WIDTH = 2 * _MAX_CASH_WIDTH + _BASIS_GUARD_DIGITS
_TAPE_CONTEXT: ContextVar[Context | None] = ContextVar('owned_cash_tape', default=None)


def _fraction_places(amount: Decimal) -> int:
    """Count the places required to retain an already finite amount."""
    return max(0, -int(amount.as_tuple().exponent)) if amount else 0


def _context(precision: int, *, exact: bool = True) -> Context:
    """Use enough places for the actual operands and trap loss of cash precision."""
    if precision > _MAX_OPERATION_WIDTH:
        raise ValueError('Owned brokerage exceeds the workbook arithmetic range.')
    traps = [InvalidOperation, DivisionByZero, Overflow]
    if exact:
        traps.append(Inexact)
    return Context(prec=max(precision, 1), rounding=ROUND_DOWN, traps=traps,
                   Emax=_MAX_OPERATION_WIDTH, Emin=-_MAX_OPERATION_WIDTH)


@contextmanager
def owned_cash_tape(returns: Sequence[float], openings: Iterable[Decimal]) -> Iterator[None]:
    """Prepare exact arithmetic once for a validated calendar and its brokerage returns."""
    if len(returns) > _MAX_CASH_YEARS:
        raise ValueError('Owned brokerage requires a projection of at most 125 cash years.')
    source_scale = max(_SOURCE_FRACTION_PLACES, max(map(_fraction_places, openings), default=0))
    # Owner and cash transfers only add or subtract. Each retained-balance growth
    # can add at most the places in 1 + the exact round-trip decimal return.
    scale = source_scale + sum(_fraction_places(Decimal(str(rate))) for rate in returns)
    token = _TAPE_CONTEXT.set(_context(_WORK_WHOLE_PLACES + scale))
    try:
        yield
    finally:
        _TAPE_CONTEXT.reset(token)


def decimal_sum(*amounts: Decimal) -> Decimal:
    """Add finite decimals exactly at their full combined place width."""
    nonzero = tuple(amount for amount in amounts if amount)
    if not nonzero:
        return Decimal(0)
    if len(nonzero) == 1:
        return nonzero[0]
    context = _TAPE_CONTEXT.get()
    if context is not None:
        try:
            return reduce(context.add, nonzero)
        except Inexact:
            # A derived basis ratio can carry more digits than the cash bound.
            # Retry at its exact operand width instead of accepting a rounded sum.
            pass
    integer_width = max(1, *(amount.adjusted() + 1 for amount in nonzero))
    fraction_width = max(map(_fraction_places, nonzero))
    context = _context(integer_width + fraction_width + len(str(len(nonzero))))
    return reduce(context.add, nonzero)


def decimal_product(first: Decimal, second: Decimal) -> Decimal:
    """Multiply finite typed amounts without dropping either input's digits."""
    if not first or not second:
        return Decimal(0)
    context = _TAPE_CONTEXT.get()
    if context is not None:
        try:
            return context.multiply(first, second)
        except Inexact:
            pass
    digits = len(first.as_tuple().digits) + len(second.as_tuple().digits)
    return _context(digits).multiply(first, second)


def partial_basis(proceeds: Decimal, basis: Decimal, value: Decimal) -> Decimal:
    """Allow repeating basis ratios separately from the exact proceeds ledger."""
    if not proceeds or not basis:
        return Decimal(0)
    product = decimal_product(proceeds, basis)
    digits = max(partial_basis_minimum_precision(basis, value), len(proceeds.as_tuple().digits) + _BASIS_GUARD_DIGITS)
    return _context(digits, exact=False).divide(product, value)


def partial_basis_minimum_precision(basis: Decimal, value: Decimal) -> int:
    """Return the division precision available for every draw on an opening position."""
    return max(64, max(len(basis.as_tuple().digits), len(value.as_tuple().digits)) + _BASIS_GUARD_DIGITS)
