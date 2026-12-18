"""The cent oracle equals a sweep of every cent on fictional years with a credit band, and needs its cutoffs to.

Invariants checked here:

O1. On 300 seeded fictional years whose credit is paid only inside an income band (a floor
    owned from above, a cliff owned from below) and whose tax steps up at a threshold, the
    oracle returns the first paying cent of a sweep of every cent, or says no cent pays.
O2. With the cutoffs taken away the oracle misses the answer in some of those years: the
    cutoffs are what make O1 hold.
O3. The pass rule: the conversion pass first; without a conversion only when it pays nothing
    and the year is not a conversion comparison.
O4. A decimal amount (owned brokerage) is refused.
"""
from __future__ import annotations

import random
import unittest
from dataclasses import dataclass
from decimal import Decimal

from cent_oracle import first_paying_cent, oracle
from legal_requests import first_paying

SEED = 20261216


@dataclass(frozen=True)
class Toy:
    """A fictional priced draw."""
    pre_tax_margin: float
    tax: float
    premium_credit: float
    marketplace_magi: float

    @property
    def margin(self) -> float:
        """Cash after tax."""
        return self.pre_tax_margin - self.tax + self.premium_credit


@dataclass(frozen=True)
class Band:
    """A cutoff on income; ``inclusive`` puts the cutoff itself on the higher side."""
    knot: float
    inclusive: bool
    magi_hint: float | None = None

    def is_higher(self, priced: Toy) -> bool:
        """Classify the priced draw by its income."""
        return priced.marketplace_magi >= self.knot if self.inclusive else priced.marketplace_magi > self.knot


@dataclass(frozen=True)
class Year:
    """One fictional year: income rises with the draw, a credit inside [floor, cliff], a tax step at ``step``."""
    need: float
    income: float
    share: float
    floor: float
    cliff: float
    credit: float
    step: float
    capacity: float

    def quote(self, draw: float) -> Toy:
        """Price one draw."""
        income = self.income + self.share * draw
        tax = 0.2 * income + (7.5 if income >= self.step else 0.0)
        credit = self.credit if self.floor <= income <= self.cliff else 0.0
        return Toy(draw - self.need, tax, credit, income)

    def cutoffs(self) -> tuple[Band, ...]:
        """The floor (owned from above), the cliff (owned from below) and the tax step (owned from above)."""
        return Band(self.floor, True), Band(self.cliff, False), Band(self.step, True)


def years() -> list[Year]:
    """Return 300 seeded years with the band and the step somewhere in the draw range."""
    rng = random.Random(SEED)
    found = []
    for _ in range(300):
        capacity = round(rng.uniform(50.0, 400.0), 2)
        income = rng.uniform(0.0, 100.0)
        share = rng.choice((0.25, 0.5, 1.0))
        floor = income + share * rng.uniform(0.0, capacity)
        cliff = floor + rng.uniform(1.0, 40.0)
        step = income + share * rng.uniform(0.0, capacity)
        credit = rng.uniform(5.0, 60.0)
        target = rng.uniform(0.0, capacity)
        need = round(target - 0.2 * (income + share * target) + rng.choice((0.0, credit, -10.0, 30.0)), 2)
        found.append(Year(need, income, share, floor, cliff, credit, step, capacity))
    return found


def sweep(year: Year) -> tuple[float, bool]:
    """Return the first paying cent of every cent, or (earliest best, False)."""
    draw, _, pays = first_paying(lambda amount: year.quote(amount).margin, 0.0, year.capacity)
    return draw, pays


class OracleTests(unittest.TestCase):
    """O1 to O4."""

    def test_the_oracle_equals_a_sweep_of_every_cent(self) -> None:
        """O1 and O2."""
        missed, funded = [], 0
        for number, year in enumerate(years()):
            expected = sweep(year)
            found = first_paying_cent(year.quote, year.capacity, (0.0,), year.cutoffs())
            self.assertEqual(found[2], expected[1], number)
            if expected[1]:
                funded += 1
                self.assertEqual(found[0], expected[0], number)
            bare = first_paying_cent(year.quote, year.capacity, (0.0,), ())
            if (bare[2], bare[0] if bare[2] else None) != (expected[1], expected[0] if expected[1] else None):
                missed.append(number)
        self.assertGreater(funded, 100)
        self.assertLess(funded, 300)
        self.assertTrue(missed, 'no year shows the search without cutoffs missing the first paying cent')

    def test_the_pass_rule(self) -> None:
        """O3: the conversion pass first, then without, unless the year is a conversion comparison."""
        paying = Year(0.0, 0.0, 1.0, 1e9, 2e9, 0.0, 1e9, 10.0)
        short = Year(100.0, 0.0, 1.0, 1e9, 2e9, 0.0, 1e9, 10.0)
        asked: list[bool] = []

        def quote_for(convert: bool) -> object:
            """Converting costs more than the draw can pay; without, the year pays at 0."""
            asked.append(convert)
            return (short if convert else paying).quote
        answer = oracle(quote_for, 10.0, (0.0,), (), conversion=True)
        self.assertEqual((answer.convert, answer.funded, answer.draw, asked), (False, True, 0.0, [True, False]))
        asked.clear()
        self.assertEqual(oracle(quote_for, 10.0, (0.0,), (), conversion=True, exact=True).convert, True)
        self.assertEqual(asked, [True])

    def test_decimals_are_refused(self) -> None:
        """O4."""
        with self.assertRaisesRegex(TypeError, 'Owned brokerage'):
            first_paying_cent(lambda draw: Toy(0.0, 0.0, 0.0, 0.0), Decimal('10.005'), (), ())


if __name__ == '__main__':
    unittest.main()
