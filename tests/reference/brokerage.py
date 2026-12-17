"""One year of one pooled taxable brokerage account, priced exactly. Standard library only.

Written from the H2 design's equations and plan section D.6, not from the engine, so that
it cannot repeat an engine mistake. Arithmetic is exact: every amount is a Fraction, a
float is refused, and nothing is rounded.

The year, in order (the order matters to anyone repeating it in binary arithmetic):

    1. sale at the start of the year
         retained    = V - B
         basis sold  = K                 when B = V (the whole account is sold)
                     = B x (K / V)       otherwise: the ratio K / V first, then times B
         gain        = B - basis sold    (negative is a loss)
    2. income on what was kept, taxed this year, reinvested, never cash
         interest    = retained x interest yield
         dividends   = retained x dividend yield
    3. deposit, then one year of total return on retained plus deposit
         V'          = (retained + deposit) x (1 + r)
       r already includes the interest and dividends, so they are not added to V' again.
    4. basis
         K'          = K - basis sold + deposit + interest + dividends
       and if V' is zero, K' is set to zero and what was removed is named `basis_dropped`.
       A dropped basis is not a loss: a loss is realized only by a sale.
    5. loss carry (federal rule, one figure for all capital results of the year)
         net         = gain - opening loss carry
         net >= 0:   taxed gain = net, nothing used, nothing carried
         net <  0:   loss used against ordinary income = min(limit, -net)
                     loss carried forward               = -net - loss used

Conventions kept from the design and labelled here:
- The deposit earns the whole year's return but no taxed interest or dividends this year
  (plan decision D12, a known timing inconsistency kept on purpose).
- An opening account with no value has no basis. Opening basis without value is refused.

Refused inputs: a sale larger than the value is refused, because proceeds cannot exceed
what is held and the design's own identity (gain no more than the gain held) would fail.
The design writes `max(0, V - B)` and `B >= V`; a caller working in binary arithmetic
must bring a sale that exceeds the value by rounding back to the value before asking.

The loss limit is an input with the federal default of 3,000 (1,500 for married filing
separately). A state is a separate question: its opening carry can differ from the federal
one (another state's earlier years, a different basis), some states allow no carry or no
offset against ordinary income, and the federal offset is further limited by taxable
income. None of that is in the design, and none of it is here. To price a jurisdiction
with its own carry or limit, call `net_loss` with that jurisdiction's two figures.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

FEDERAL_LOSS_LIMIT = Fraction(3000)
ZERO = Fraction(0)
Exact = int | Fraction | Decimal | str


class Refusal(ValueError):
    """An impossible input. `name` says which rule refused it."""

    def __init__(self, name: str, detail: str) -> None:
        """Keep the rule's name and put it at the front of the message."""
        super().__init__(f'{name}: {detail}')
        self.name = name


class IdentityError(AssertionError):
    """A result that breaks one of the design's identities. `name` says which."""

    def __init__(self, name: str, detail: str) -> None:
        """Keep the identity's name and put it at the front of the message."""
        super().__init__(f'{name}: {detail}')
        self.name = name


@dataclass(frozen=True)
class Inputs:
    """The opening state and the year's events, all exact."""

    value: Fraction
    basis: Fraction
    sale: Fraction
    interest_yield: Fraction
    dividend_yield: Fraction
    total_return: Fraction
    deposit: Fraction
    loss_carry: Fraction
    loss_limit: Fraction


@dataclass(frozen=True)
class Result:
    """Everything the year produces, all exact."""

    retained: Fraction
    basis_sold: Fraction
    realized_gain: Fraction
    interest: Fraction
    dividends: Fraction
    closing_value: Fraction
    closing_basis: Fraction
    basis_dropped: Fraction
    taxed_gain: Fraction
    loss_used: Fraction
    loss_carried: Fraction


def exact(name: str, value: Exact) -> Fraction:
    """Convert a whole number, Fraction, Decimal or number text to a Fraction; refuse anything inexact."""
    if isinstance(value, bool) or not isinstance(value, (int, Fraction, Decimal, str)):
        raise Refusal('not_exact', f'{name} is a {type(value).__name__}; give an int, Fraction, Decimal or text')
    try:
        return Fraction(value)
    except (ValueError, OverflowError, ZeroDivisionError) as error:
        raise Refusal('not_exact', f'{name} = {value!r} is not a finite number') from error


def read(*, value: Exact, basis: Exact, sale: Exact, interest_yield: Exact, dividend_yield: Exact, total_return: Exact,
         deposit: Exact = 0, loss_carry: Exact = 0, loss_limit: Exact = FEDERAL_LOSS_LIMIT) -> Inputs:
    """Convert the inputs to exact fractions and refuse, by name, every impossible one."""
    given = Inputs(exact('value', value), exact('basis', basis), exact('sale', sale),
                   exact('interest_yield', interest_yield), exact('dividend_yield', dividend_yield),
                   exact('total_return', total_return), exact('deposit', deposit),
                   exact('loss_carry', loss_carry), exact('loss_limit', loss_limit))
    for name in ('value', 'basis', 'sale', 'deposit', 'loss_carry', 'loss_limit'):
        if getattr(given, name) < 0:
            raise Refusal(f'negative_{name}', f'{name} = {getattr(given, name)}')
    for name in ('interest_yield', 'dividend_yield'):
        if getattr(given, name) < 0:
            raise Refusal('negative_yield', f'{name} = {getattr(given, name)}')
    if given.total_return < -1:
        raise Refusal('return_below_total_loss', f'total_return = {given.total_return} would leave a negative value')
    if given.value == 0 and given.sale > 0:
        raise Refusal('sale_from_empty_account', f'sale = {given.sale} with no opening value')
    if given.value == 0 and given.basis > 0:
        raise Refusal('basis_without_value', f'basis = {given.basis} with no opening value')
    if given.sale > given.value:
        raise Refusal('sale_above_value', f'sale = {given.sale} is more than value = {given.value}')
    return given


def basis_sold(value: Fraction, basis: Fraction, sale: Fraction) -> Fraction:
    """Return the basis that leaves with the sale: all of it on a full sale, else sale x (basis / value)."""
    if sale >= value:
        return basis
    return sale * (basis / value)


def net_loss(gain: Fraction, loss_carry: Fraction, loss_limit: Fraction = FEDERAL_LOSS_LIMIT) -> tuple[Fraction, Fraction, Fraction]:
    """Net the year's gain against the opening carry; return (taxed gain, loss used, loss carried forward)."""
    net = gain - loss_carry
    if net >= 0:
        return net, ZERO, ZERO
    used = min(loss_limit, -net)
    return ZERO, used, -net - used


def transaction(given: Inputs) -> Result:
    """Price the year from checked inputs, in the order the module text states, and check every identity."""
    retained = given.value - given.sale
    sold = basis_sold(given.value, given.basis, given.sale)
    gain = given.sale - sold
    interest = retained * given.interest_yield
    dividends = retained * given.dividend_yield
    closing_value = (retained + given.deposit) * (1 + given.total_return)
    carried_basis = given.basis - sold + given.deposit + interest + dividends
    dropped = carried_basis if closing_value == 0 else ZERO
    taxed, used, carried = net_loss(gain, given.loss_carry, given.loss_limit)
    result = Result(retained, sold, gain, interest, dividends, closing_value, carried_basis - dropped, dropped, taxed, used, carried)
    check_all(given, result)
    return result


def year(*, value: Exact, basis: Exact, sale: Exact, interest_yield: Exact, dividend_yield: Exact, total_return: Exact,
         deposit: Exact = 0, loss_carry: Exact = 0, loss_limit: Exact = FEDERAL_LOSS_LIMIT) -> Result:
    """Price one year of the pooled account: read and refuse the inputs, then run the transaction."""
    return transaction(read(value=value, basis=basis, sale=sale, interest_yield=interest_yield, dividend_yield=dividend_yield,
                            total_return=total_return, deposit=deposit, loss_carry=loss_carry, loss_limit=loss_limit))


def chain(value: Exact, basis: Exact, loss_carry: Exact, years: Sequence[Mapping[str, Exact]]) -> list[Result]:
    """Price consecutive years: each year opens with the value, basis and loss carry the year before closed with.

    Each item of `years` holds the remaining inputs of `year` (sale, yields, return and, if
    wanted, deposit and loss_limit).
    """
    results: list[Result] = []
    for events in years:
        result = year(value=value, basis=basis, loss_carry=loss_carry, **events)
        value, basis, loss_carry = result.closing_value, result.closing_basis, result.loss_carried
        results.append(result)
    return results


def _require(holds: bool, name: str, detail: str) -> None:
    """Raise the named identity error unless the condition holds."""
    if not holds:
        raise IdentityError(name, detail)


def check_sale_split(given: Inputs, result: Result) -> None:
    """Sale and retained make up the opening value; gain and basis sold make up the sale; basis sold is within the basis."""
    name = 'sale_split'
    _require(result.retained >= 0 and result.retained + given.sale == given.value, name, 'retained + sale is not the opening value')
    _require(result.basis_sold + result.realized_gain == given.sale, name, 'basis sold + gain is not the sale')
    _require(0 <= result.basis_sold <= given.basis, name, 'basis sold is outside 0..basis')


def check_gain_within_held(given: Inputs, result: Result) -> None:
    """The realized gain lies between zero and the gain held: no more gain, and no more loss, than the account holds.

    The design writes this as `G <= gain held`. That wording is true only when the account
    holds a gain; for an account held at a loss the realized loss is the smaller in size.
    """
    held = given.value - given.basis
    _require(min(ZERO, held) <= result.realized_gain <= max(ZERO, held), 'gain_within_held',
             f'gain {result.realized_gain} is not between 0 and the gain held {held}')


def check_income_on_retained(given: Inputs, result: Result) -> None:
    """Interest and dividends are the yields on the retained amount only."""
    _require(result.interest == result.retained * given.interest_yield
             and result.dividends == result.retained * given.dividend_yield, 'income_on_retained', 'income is not yield x retained')


def check_no_sale_full_income(given: Inputs, result: Result) -> None:
    """With no sale the income is the full year's yield on the opening value, and no basis leaves and no gain arises."""
    if given.sale == 0:
        _require(result.interest == given.value * given.interest_yield and result.dividends == given.value * given.dividend_yield
                 and result.basis_sold == 0 and result.realized_gain == 0, 'no_sale_full_income', 'a year with no sale differs from the opening figures')


def check_full_sale_no_income(given: Inputs, result: Result) -> None:
    """A sale of the whole value leaves exactly zero income, and all the basis leaves with it."""
    if given.sale >= given.value:
        _require(result.interest == 0 and result.dividends == 0 and result.retained == 0 and result.basis_sold == given.basis,
                 'full_sale_no_income', 'a full sale left income, a retained amount or basis')


def check_empty_account(given: Inputs, result: Result) -> None:
    """An account with no opening value has no sale, no basis, no gain and no income."""
    if given.value == 0:
        _require(given.sale == 0 and given.basis == 0, 'empty_account', 'an empty account has a sale or a basis')
        _require(result.realized_gain == 0 and result.interest == 0 and result.dividends == 0, 'empty_account',
                 'an empty account produced a gain or income')


def check_closing_value(given: Inputs, result: Result) -> None:
    """The closing value is retained plus deposit, grown once by the total return, and is never negative."""
    _require(result.closing_value == (result.retained + given.deposit) * (1 + given.total_return) and result.closing_value >= 0,
             'closing_value', 'closing value is not (retained + deposit) x (1 + return)')


def check_basis_change(given: Inputs, result: Result) -> None:
    """Basis change equals deposit plus taxed income minus basis sold, less any basis dropped at zero value."""
    change = given.deposit + result.interest + result.dividends - result.basis_sold - result.basis_dropped
    _require(result.closing_basis - given.basis == change, 'basis_change',
             f'basis moved by {result.closing_basis - given.basis}, the events give {change}')
    _require(result.basis_dropped >= 0 and (result.basis_dropped == 0 or result.closing_value == 0), 'basis_change',
             'basis was dropped while the account still had value')


def check_closing_basis(given: Inputs, result: Result) -> None:
    """The closing basis is never negative, and is zero when the closing value is zero."""
    _require(result.closing_basis >= 0, 'closing_basis', f'closing basis {result.closing_basis} is negative')
    _require(result.closing_value != 0 or result.closing_basis == 0, 'closing_basis', 'basis remains with no closing value')


def check_loss_carry(given: Inputs, result: Result) -> None:
    """Taxed gain, loss used and loss carried account for the gain and the opening carry, within the limit."""
    name = 'loss_carry'
    _require(min(result.taxed_gain, result.loss_used, result.loss_carried) >= 0, name, 'a loss figure is negative')
    _require(result.taxed_gain - result.loss_used - result.loss_carried == result.realized_gain - given.loss_carry, name,
             'taxed gain - loss used - loss carried is not gain - opening carry')
    _require(result.loss_used <= given.loss_limit, name, 'more loss used than the limit')
    _require(result.taxed_gain == 0 or result.loss_used + result.loss_carried == 0, name, 'a gain is taxed while a loss is used or carried')
    _require(result.loss_carried == 0 or result.loss_used == given.loss_limit, name, 'a loss is carried before the limit is used')


IDENTITIES: tuple[Callable[[Inputs, Result], None], ...] = (
    check_sale_split, check_gain_within_held, check_income_on_retained, check_no_sale_full_income, check_full_sale_no_income,
    check_empty_account, check_closing_value, check_basis_change, check_closing_basis, check_loss_carry)


def check_all(given: Inputs, result: Result) -> None:
    """Run every identity; the first one that fails raises IdentityError with its name."""
    for identity in IDENTITIES:
        identity(given, result)
