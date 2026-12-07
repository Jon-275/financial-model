"""Certify and select private 2027 Missouri signed brokerage draws without posting."""

from bisect import bisect_right
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal
from fractions import Fraction
from functools import cache

from .cash_precision import decimal_sum
from .funding_domain import CashQuote, Money, select_funding_cent
from .missouri_editable_affine import (
    AffineDollars, _ranges, affine_cut, missouri_agi_segments, missouri_chart_segments,
)
from .missouri_editable_tax import MISSOURI_PLAN_CHART
from .missouri_signed_quote import MissouriSignedGainPolicy, MissouriSignedGainQuote, _GAIN_RATES, _LOSS_LIMIT
from .missouri_tax import _federal_deduction_parameters


_ZERO = AffineDollars(0, 0)
_DRAW = AffineDollars(0, Fraction(1, 100))


@dataclass(frozen=True, slots=True)
class SignedTaxInterval:
    """Tax curves valid on each whole cent of a half-open interval."""

    start: int
    stop: int
    federal_tax: AffineDollars
    state_tax: AffineDollars


@dataclass(frozen=True, slots=True)
class SignedTaxCertificate:
    """A proof over the whole-cent grid and all legal fractional endpoints."""

    capacity: Decimal
    segments: tuple[SignedTaxInterval, ...]
    fractional_quotes: tuple[tuple[Decimal, MissouriSignedGainQuote], ...]

    @property
    def fractional_endpoints(self) -> tuple[Decimal, ...]:
        """Provide the distinct exact requests to the common selector."""
        return tuple(draw for draw, _ in self.fractional_quotes)


@dataclass(frozen=True, slots=True)
class SignedGainDraw:
    """Bind the selected proceeds and quote to the policy and distinct cash facts."""

    requested: Decimal
    previous: Decimal
    funded: bool
    margin: Decimal
    quote: MissouriSignedGainQuote
    policy: MissouriSignedGainPolicy = field(repr=False)
    spendable_income: Decimal
    bills: Decimal

    def __post_init__(self) -> None:
        """Keep every amount usable for exact repricing and posting."""
        amounts = (self.requested, self.previous, self.margin, self.spendable_income, self.bills)
        if not all(isinstance(amount, Decimal) and amount.is_finite() for amount in amounts):
            raise ValueError('Keep the selected Missouri draw and cash facts as exact decimal amounts.')


@dataclass(frozen=True, slots=True)
class _FederalInterval:
    """Carry the federal candidate and owner state adjustments on this cent range."""

    start: int
    stop: int
    federal_tax: AffineDollars
    federal_agi: tuple[AffineDollars, ...]
    state_adjustments: tuple[AffineDollars, ...]


def _cent_amount(cent: int) -> Decimal:
    """Represent a whole-cent request without ambient Decimal rounding."""
    return Decimal(f'{cent}e-2')


def _cash_before_draw(policy: MissouriSignedGainPolicy, spendable_income: Decimal, bills: Decimal) -> Decimal:
    """Require exactly the ordinary income and obligations admitted by the signed case."""
    if (not all(isinstance(amount, Decimal) and amount.is_finite() and amount >= 0
                for amount in (spendable_income, bills)) or spendable_income > policy._ordinary_income):
        raise ValueError('Confirm nonnegative exact spending and spendable ordinary income.')
    return decimal_sum(spendable_income, bills.copy_negate())


def _quoted_margin(before_draw: Decimal, requested: Decimal, quote: MissouriSignedGainQuote) -> Decimal:
    """Price the same exact cash margin during selection and final posting."""
    return decimal_sum(before_draw, requested, quote.federal_tax.copy_negate(), quote.state_tax.copy_negate())


def _sales_gain_ranges(
    policy: MissouriSignedGainPolicy, stop: int,
) -> Iterator[tuple[int, int, tuple[AffineDollars, ...]]]:
    """Split at first-owner exhaustion and apply each exact opening basis ratio."""
    ownership = policy.case.ownership
    first_limit = Fraction(ownership.first_limit)
    cut = affine_cut(0, stop, _DRAW, first_limit)
    for left, right in _ranges(0, stop, (cut,)):
        first = _DRAW if _DRAW.at(left) <= first_limit else AffineDollars(first_limit, 0)
        remaining = _DRAW - first
        gains = []
        for owner, account in enumerate(ownership.accounts, 1):
            proceeds = first if owner == ownership.first_owner else remaining
            ratio = 1 - Fraction(account.basis) / Fraction(account.value) if account.value else 0
            gains.append(proceeds.scaled(ratio))
        yield left, right, tuple(gains)


def _federal_chart(
    amount: AffineDollars, floors: Sequence[Fraction], rates: Sequence[Fraction], first_cent: int,
) -> AffineDollars:
    """Price one bracket segment after partitioning at every chart floor."""
    band = bisect_right(floors, amount.at(first_cent)) - 1
    base = sum((high - low) * rate for low, high, rate in zip(floors[:band], floors[1:band + 1], rates[:band], strict=True))
    return AffineDollars(base, 0) + (amount - AffineDollars(floors[band], 0)).scaled(rates[band])


def _federal_intervals(policy: MissouriSignedGainPolicy, stop: int) -> Iterator[_FederalInterval]:
    """Prove both federal alternatives and their minimum at every allowed cent."""
    ordinary = policy.year_tax._ordinary
    preferential = policy.year_tax._gains
    ordinary_floors = tuple(Fraction(str(value)) for value in ordinary.floors)
    gain_floors = tuple(Fraction(str(value)) for value in preferential.floors)
    ordinary_rates = tuple(map(Fraction, policy._ordinary_rates))
    gain_rates = tuple(map(Fraction, _GAIN_RATES))
    standard = AffineDollars(policy._standard, 0)
    owner_income = tuple(AffineDollars(owner.ordinary_income, 0) for owner in policy.case.owners)
    ordinary_income = sum(owner_income, start=_ZERO)
    loss_limit = -Fraction(_LOSS_LIMIT)
    for first, after, owner_gains in _sales_gain_ranges(policy, stop):
        if len(owner_gains) == 2 and any(min(gain.at(first), gain.at(after - 1)) < 0 for gain in owner_gains):
            raise ValueError('The approved signed-sale interval excludes losses for Joint owners.')
        signed_gain = sum(owner_gains, start=_ZERO)
        cuts = (affine_cut(first, after, signed_gain, threshold) for threshold in (loss_limit, 0))
        for left, right in _ranges(first, after, cuts):
            capital = signed_gain if signed_gain.at(left) > loss_limit else AffineDollars(loss_limit, 0)
            positive = capital if capital.at(left) > 0 else _ZERO
            recorded = (capital,) if len(owner_gains) == 1 else owner_gains
            excluded = (positive,) if len(owner_gains) == 1 else owner_gains
            federal_agi = tuple(income + gain for income, gain in zip(owner_income, recorded, strict=True))
            state_adjustments = tuple(gain.scaled(-1) for gain in excluded)
            ordinary_taxable = ordinary_income + (capital - positive) - standard
            if min(ordinary_taxable.at(left), ordinary_taxable.at(right - 1)) <= 0:
                raise ValueError('The approved signed-sale interval requires positive taxable ordinary income.')
            total_taxable = ordinary_taxable + positive
            floors = {*ordinary_floors[1:], *gain_floors[1:]}
            bands = (affine_cut(left, right, amount, floor, inclusive=True)
                     for amount in (ordinary_taxable, total_taxable) for floor in floors)
            for lower, upper in _ranges(left, right, bands):
                regular = _federal_chart(total_taxable, ordinary_floors, ordinary_rates, lower)
                preferred = (
                    _federal_chart(ordinary_taxable, ordinary_floors, ordinary_rates, lower)
                    + _federal_chart(total_taxable, gain_floors, gain_rates, lower)
                    - _federal_chart(ordinary_taxable, gain_floors, gain_rates, lower)
                )
                difference = regular - preferred
                crossover = affine_cut(lower, upper, difference, 0)
                for start, stop in _ranges(lower, upper, (crossover,)):
                    federal_tax = preferred if difference.at(start) > 0 else regular
                    yield _FederalInterval(start, stop, federal_tax, federal_agi, state_adjustments)


def _tax_segments(policy: MissouriSignedGainPolicy, stop: int) -> tuple[SignedTaxInterval, ...]:
    """Split Missouri deduction caps and owner chart bands within the federal ranges."""
    chart = MISSOURI_PLAN_CHART
    intervals = []
    for federal in _federal_intervals(policy, stop):
        state_ranges = missouri_agi_segments(
            federal.start, federal.stop, federal.federal_agi, adjustments=federal.state_adjustments,
        )
        for agi in state_ranges:
            rate, cap = _federal_deduction_parameters(agi.federal_deduction_band, len(agi.owner_agi) == 2)
            deduction = federal.federal_tax.scaled(Fraction(str(rate)))
            cutoff = affine_cut(agi.start, agi.stop, deduction, cap)
            base = sum(agi.owner_agi, start=_ZERO) - AffineDollars(policy._standard, 0)
            for start, end in _ranges(agi.start, agi.stop, (cutoff,)):
                allowed = AffineDollars(cap, 0) if deduction.at(start) > cap else deduction
                for part in missouri_chart_segments(replace(agi, start=start, stop=end), base - allowed, chart.upper_bounds):
                    liability = _ZERO
                    for amount, band in zip(part.owner_taxable, part.owner_bands, strict=True):
                        floor = chart.upper_bounds[band - 1] if band else 0
                        liability += AffineDollars(chart.base_tax[band], 0) + (
                            amount - AffineDollars(floor, 0)
                        ).scaled(chart.rates[band])
                    intervals.append(SignedTaxInterval(part.start, part.stop, federal.federal_tax, liability))
    return tuple(intervals)


def certify_signed_gain_tax(policy: MissouriSignedGainPolicy) -> SignedTaxCertificate:
    """Verify a complete analytical grid rather than infer a shape from point quotes."""
    capacity = policy.case.opening_pool.value
    stop = int(Fraction(capacity) * 100) + 1
    segments = _tax_segments(policy, stop)
    next_cent = 0
    for segment in segments:
        if segment.start != next_cent or not segment.start < segment.stop <= stop:
            raise ValueError('Signed-gain intervals must cover every whole cent exactly once.')
        next_cent = segment.stop
        for cent in {segment.start, segment.stop - 1}:
            actual = policy.quote(_cent_amount(cent))
            if (segment.federal_tax.at(cent) != Fraction(actual.federal_tax)
                    or segment.state_tax.at(cent) != Fraction(actual.state_tax)):
                raise ValueError('A signed-gain interval differs from the point quote.')
    if next_cent != stop:
        raise ValueError('Signed-gain intervals must cover every whole cent exactly once.')
    fractional = sorted({amount for amount in (policy.case.ownership.first_limit, capacity)
                         if (Fraction(amount) * 100).denominator != 1})
    return SignedTaxCertificate(capacity, segments, tuple((amount, policy.quote(amount)) for amount in fractional))


def select_signed_gain_draw(
    policy: MissouriSignedGainPolicy, spendable_income: Decimal, bills: Decimal,
) -> SignedGainDraw:
    """Use the common selector with exact intervals and a once-repriced result."""
    opening = _cash_before_draw(policy, spendable_income, bills)
    certificate = certify_signed_gain_tax(policy)
    fractional = dict(certificate.fractional_quotes)

    @cache
    def quote_draw(draw: Money) -> CashQuote:
        """Supply the common bounds without using approximate income to split the domain."""
        if not isinstance(draw, Decimal):
            raise ValueError('The signed-gain selector must preserve exact decimal requests.')
        price = fractional.get(draw) or policy.quote(draw)
        liability = decimal_sum(price.federal_tax, price.state_tax)
        agi = float(decimal_sum(*price.federal_agi_by_owner))
        return CashQuote(decimal_sum(opening, draw), liability, Decimal(0), agi, agi)

    structural = tuple(_cent_amount(segment.start - 1) for segment in certificate.segments[1:])
    requested, previous, funded = select_funding_cent(
        quote_draw, certificate.capacity, structural, (), exhaustion_endpoints=certificate.fractional_endpoints,
    )
    if not isinstance(requested, Decimal) or not isinstance(previous, Decimal):
        raise ValueError('The signed-gain selector returned an inexact decimal request.')
    quoted = policy.quote(requested)
    margin = _quoted_margin(opening, requested, quoted)
    if funded != (margin >= 0):
        raise ValueError('The selected signed-gain draw differs after repricing.')
    if funded and requested and (not 0 <= previous < requested or quote_draw(previous).margin >= 0):
        raise ValueError('The predecessor of the first funded signed-gain draw must be unfunded.')
    return SignedGainDraw(requested, previous, funded, margin, quoted, policy, spendable_income, bills)
