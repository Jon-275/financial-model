"""Hand-priced cash equations built only from law.json values. Standard library only.

Every equation states its arithmetic in its docstring so a person can check it on paper.
Amounts that are not law (income, spending, balances) are the fictional facts of a
recorded v1.7.0 audit case and are written in the equation that uses them.

Four amounts are not facts of a case at all. They are values read from cells of the v1.7.0
workbook, which that workbook computed, and they are taken here as given:
E5 uses interest 195 and qualified dividends 206.25 (claim/employed62);
E6 uses interest 288.75 and dividends 162.75 (age/all and edge/liquidate, Projection!AC6 and AF6).
The E6 pair are the figures finding H2 disputes (it would make both 0). The tax in E6 is 0
either way, because 451.50 and 0 are both under the 16,600 deduction, so 36,375 does not
depend on them. E5 does depend on its pair, so E5 is only as right as those two cells.

Arithmetic is exact: Fractions inside, Decimals out, and a result that does not terminate raises.
"""
from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal, Inexact, localcontext
from fractions import Fraction

from law import Law

D = Decimal


def _decimal(value: Fraction) -> Decimal:
    """Convert an exact fraction to a Decimal, raising decimal.Inexact if it does not terminate."""
    with localcontext() as context:
        context.prec = 60
        context.traps[Inexact] = True
        return Decimal(value.numerator) / Decimal(value.denominator)


def _f(value: Decimal | int | Fraction) -> Fraction:
    """Convert a Decimal or whole number to an exact fraction."""
    return Fraction(value)


def bracket_tax(amount: Fraction, floors: Sequence[Decimal], rates: Sequence[Decimal], start: Fraction = Fraction(0)) -> Fraction:
    """Tax the slice of income from `start` to `start + amount` at each bracket's rate.

    With start 0 this is the ordinary schedule. Gains and qualified dividends pass the
    ordinary taxable income as `start` because they stack above it.
    """
    if len(floors) != len(rates) or list(floors) != sorted(set(floors)):
        raise ValueError('bracket floors must be strictly ascending with one rate each')
    tops = [*map(_f, floors[1:]), None]
    total = Fraction(0)
    for floor, top, rate in zip(map(_f, floors), tops, rates):
        upper = start + amount if top is None else min(start + amount, top)
        total += _f(rate) * max(Fraction(0), upper - max(start, floor))
    return total


def deduction(law: Law, status: str, aged: int) -> Fraction:
    """Federal standard deduction plus the age-65 addition for `aged` qualifying people."""
    return _f(law.value(f'fed.standard_deduction.{status}')) + aged * _f(law.value(f'fed.additional_deduction_age65.{status}'))


def ordinary_tax(law: Law, status: str, taxable: Fraction) -> Fraction:
    """Federal ordinary income tax on taxable income for 'single' or 'mfj'."""
    return bracket_tax(taxable, law.values(f'fed.ordinary.floors.{status}'), law.values('fed.ordinary.rates'))


def e1_single_age_66(law: Law) -> Decimal:
    """E1. Single, age 66, 2027, ordinary income 60,000 (audit case edge/senior, Projection!AV6 4,700).

    deduction 16,600 + 2,100 = 18,700; taxable 60,000 - 18,700 = 41,300
    10% x 12,800 = 1,280.00; 12% x (41,300 - 12,800) = 3,420.00; tax = 4,700.00
    """
    return _decimal(ordinary_tax(law, 'single', Fraction(60_000) - deduction(law, 'single', 1)))


def e2_joint_both_65(law: Law) -> Decimal:
    """E2. Joint, both 65 or over, 2027, ordinary income 200,010 (edge/oregon and other/oregon: AV6 40,446.20 less AT6 15,413).

    deduction 33,200 + 2 x 1,700 = 36,600; taxable 200,010 - 36,600 = 163,410
    10% x 25,600 = 2,560.00; 12% x (104,050 - 25,600) = 9,414.00; 22% x (163,410 - 104,050) = 13,059.20
    tax = 25,033.20
    """
    return _decimal(ordinary_tax(law, 'mfj', Fraction(200_010) - deduction(law, 'mfj', 2)))


def e3_dividends_in_zero_band(law: Law) -> Decimal:
    """E3. Single under 65, 2027, interest 19,250 and qualified dividends 10,850 (other/large, AV6 265).

    deduction 16,600; ordinary taxable 19,250 - 16,600 = 2,650; 10% x 2,650 = 265.00
    dividends fill 2,650 to 13,500, below the 15% floor of 51,050, so they are taxed at 0%
    tax = 265.00
    """
    ordinary = Fraction(19_250) - deduction(law, 'single', 0)
    dividends = bracket_tax(Fraction(10_850), law.values('fed.gain.floors.single'), law.values('fed.gain.rates'), ordinary)
    return _decimal(ordinary_tax(law, 'single', ordinary) + dividends)


def e5_income_dividend_and_payroll_tax(law: Law) -> Decimal:
    """E5. Single, age 62, 2027, wages 95,000 with a 5,000 pre-tax deferral (claim/employed62, AV6 25,510.8375).

    Given, not derived here: 34,000 of the 40,000 benefit is taxable (the fixture for that rule is missing).
    Also given: interest 195 and qualified dividends 206.25 are v1.7.0 workbook cell values, not case facts.
    ordinary income 95,000 - 5,000 + 195 interest + 34,000 = 124,195; qualified dividends 206.25
    ordinary taxable 124,195 - 16,600 = 107,595
    1,280.00 + 12% x (52,025 - 12,800) = 4,707.00 + 22% x (107,595 - 52,025) = 12,225.40 -> 18,212.40
    dividends sit above the 15% floor of 51,050: 15% x 206.25 = 30.9375
    payroll: wages 95,000 are under the 192,300 base; (6.2% + 1.45%) x 95,000 = 7,267.50
    total = 18,212.40 + 30.9375 + 7,267.50 = 25,510.8375
    """
    wages = Fraction(95_000)
    ordinary = wages - 5_000 + 195 + 34_000 - deduction(law, 'single', 0)
    dividends = bracket_tax(Fraction('206.25'), law.values('fed.gain.floors.single'), law.values('fed.gain.rates'), ordinary)
    social_security = _f(law.value('payroll.social_security_rate.employee')) * min(wages, _f(law.value('ss.wage_base')))
    medicare = _f(law.value('payroll.medicare_rate.employee')) * wages
    return _decimal(ordinary_tax(law, 'single', ordinary) + dividends + social_security + medicare)


def e6_sources_less_uses(law: Law) -> Decimal:
    """E6. Single, age 36, retired, 2027 (age/all and edge/liquidate, Projection!Z6 36,375).

    uses: living 43,000 x 1.025 = 44,075.00; health 12,000 x 1.025 = 12,300.00
    tax: interest 288.75 + dividends 162.75 = 451.50, under the 16,600 deduction, so 0
    (288.75 and 162.75 are v1.7.0 workbook cell values that finding H2 disputes; at 0 and 0 the tax is also 0)
    sources: brokerage 15,000 + accessible Roth 5,000 = 20,000
    shortfall = 44,075 + 12,300 + 0 - 20,000 = 36,375.00
    """
    growth = Fraction('1.025')
    ordinary = max(Fraction(0), Fraction('288.75') - deduction(law, 'single', 0))
    room = deduction(law, 'single', 0) - Fraction('288.75')
    dividends = max(Fraction(0), Fraction('162.75') - max(Fraction(0), room))
    tax = ordinary_tax(law, 'single', ordinary) + bracket_tax(
        dividends, law.values('fed.gain.floors.single'), law.values('fed.gain.rates'), ordinary)
    return _decimal(43_000 * growth + 12_000 * growth + tax - 15_000 - 5_000)


def h3_taxes(law: Law, draw: Fraction) -> tuple[Fraction, Fraction]:
    """Federal and Oregon income tax in the H3 case: joint, both 65, ordinary income 199,250 plus a traditional draw.

    Oregon uses the 2026 amounts the repository records, which v1.7.0 applied to 2027 at zero inflation.
    This prices the model's own Oregon rule; it is not a statement of 2027 Oregon law.
    Oregon taxable = AGI - (5,820 + 2 x 1,000) - min(federal tax, 8,750); tax = 1,357 + 8.75% x (taxable - 22,800);
    less 2 x 263 exemption credit only when AGI is at or below 2 x 100,000.
    """
    agi = Fraction(199_250) + draw
    federal = ordinary_tax(law, 'mfj', agi - deduction(law, 'mfj', 2))
    if agi >= 2 * _f(law.value('or.federal_tax_subtraction.first_step_per_filer')):
        raise ValueError('the federal tax subtraction cap steps down at this income; only the first tier is fixtured')
    subtraction = min(federal, _f(law.value('or.federal_tax_subtraction.cap.first_tier')))
    taxable = agi - _f(law.value('or.standard_deduction.mfj')) - 2 * _f(law.value('or.age_or_blind_increase.mfj')) - subtraction
    uppers = [*map(_f, law.values('or.chart.upper_bounds.mfj')), None]
    lowers = [Fraction(0), *map(_f, law.values('or.chart.upper_bounds.mfj'))]
    rows = zip(uppers, lowers, law.values('or.chart.base_tax.mfj'), law.values('or.chart.rates'), strict=True)
    oregon = next(_f(base) + (taxable - lower) * _f(rate) for upper, lower, base, rate in rows if upper is None or taxable <= upper)
    if agi <= 2 * _f(law.value('or.exemption_credit.federal_agi_limit_per_filer')):
        oregon -= min(oregon, 2 * _f(law.value('or.exemption_credit')))
    return federal, oregon


def h3_margin(law: Law, draw: Decimal, spending: int = 160_063) -> Decimal:
    """Cash left after tax and spending in the H3 case: 199,250 + draw - federal tax - Oregon tax - spending.

    draw 0: federal 24,866.00, Oregon 1,357 + 8.75% x 159,880 - 526 = 14,820.50; margin = -499.50
    each dollar drawn keeps 1 - 0.22 - 0.0875 = 0.6925 while AGI stays at or below 200,000 (draw 750)
    draw 750: -499.50 + 0.6925 x 750 = +19.875; draw 750.01 loses the 526 credit: -506.118075
    draw 760: federal 25,033.20 (E2), Oregon 15,413.00, margin -499.20 (other/oregon, Projection!Z6 499.20)
    """
    federal, oregon = h3_taxes(law, _f(draw))
    return _decimal(Fraction(199_250) + _f(draw) - federal - oregon - spending)


def e8_zero_margin_draw(law: Law) -> tuple[Fraction, Fraction]:
    """E8. The draw that leaves exactly zero in the H3 case, and the tax at that draw (control/smaller, W6 721.2996).

    margin is -499.50 + 0.6925 x draw up to 750, so the root is 499.50 / 0.6925 = 199,800 / 277 = 721.2996...
    tax there = 24,866 + 14,820.50 + 0.3075 x 721.2996... = 39,908.2996...
    199,250 + 721.2996 - 39,908.2996 - 160,063 = 0
    """
    start = _f(h3_margin(law, D(0)))
    slope = _f(h3_margin(law, D(1))) - start
    root = -start / slope
    federal, oregon = h3_taxes(law, root)
    return root, federal + oregon
