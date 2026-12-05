"""Keep typed owner cash arithmetic independent of the caller's Decimal context."""

from decimal import Context, Decimal, ROUND_DOWN, localcontext


_MAX_PRECISION = 1024


def _context(precision: int, *, rounding: str = ROUND_DOWN) -> Context:
    """Withhold a result if its exact inputs exceed the private verification range."""
    if precision > _MAX_PRECISION:
        raise ValueError('Owned brokerage exceeds the verified cash precision range.')
    return Context(prec=max(precision, 1), rounding=rounding)


def decimal_sum(*amounts: Decimal) -> Decimal:
    """Add finite decimals exactly at their full combined place width."""
    finite = tuple(amount for amount in amounts if amount)
    if not finite:
        return Decimal(0)
    integer_width = max(1, *(amount.adjusted() + 1 for amount in finite))
    fraction_width = max(0, *(-int(amount.as_tuple().exponent) for amount in finite))
    with localcontext(_context(integer_width + fraction_width + len(str(len(finite))))):
        return sum(finite, Decimal(0))


def decimal_product(first: Decimal, second: Decimal) -> Decimal:
    """Multiply finite typed amounts without dropping either input's digits."""
    digits = len(first.as_tuple().digits) + len(second.as_tuple().digits)
    if max(abs(first.adjusted()), abs(second.adjusted())) > _MAX_PRECISION:
        raise ValueError('Owned brokerage exceeds the verified cash precision range.')
    with localcontext(_context(digits)):
        return first * second


def partial_basis(proceeds: Decimal, basis: Decimal, value: Decimal) -> Decimal:
    """Allow repeating ratios with guard digits while reserving any retained basis."""
    product = decimal_product(proceeds, basis)
    precision = max(64, max(len(amount.as_tuple().digits) for amount in (proceeds, basis, value)) + 8)
    with localcontext(_context(precision)):
        return product / value
