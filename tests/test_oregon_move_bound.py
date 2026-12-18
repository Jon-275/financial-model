"""Hold each Oregon base plan's moved years to the O6 bound of unit OR-1 (design ``design-oregon.md`` section 3).

States: S4c, Oregon priced on the v1.7.0 amounts (``or1_undone.lro_amounts``); OR1, Oregon
priced on the Department of Revenue anchors (``oregon_shared_quote.amounts``). Both are read
from the frozen record and the stage files (``precision_moves.at_stage``): no engine run for
the figures, no LibreOffice.

O6, for each year of an Oregon base plan whose Oregon income tax or funding request moved:

- where the request did not move, ``|d Oregon tax| <= 0.099 |d deduction| + filers |d credit|
  + 0.02 filers sum |d floor| + 0.099 |d cap| + 0.099 |d federal tax|``, each amount delta
  taken from the two anchor sets at the year's own tax index, the cap at the year's AGI tier;
- where the request moved, the year is named with the size of both moves and not bounded (the
  draw itself changes Oregon income).

The design bounds the years before compounding; this test holds every year whose request did
not move, compounded or not, and none breaks the bound. Price paths are not held to O6: their
moves are counted and named in the OR1 stage file only.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from typing import Any
from unittest import TestCase

import precision_moves as moves
import schedule_cases
from or1_undone import lro_amounts
from risk_engine.oregon_shared_quote import CAP_TIERS, amounts

# What the record holds today: nine Oregon base plans, 21 moved years held to the bound and 61 years whose request
# moved (the OR1 households' selection flips and requests moved under half a cent, together).
PLANS, HELD, REQUESTS_MOVED = 9, 21, 61


@dataclass(frozen=True)
class MovedYear:
    """One moved year of an Oregon plan: what moved and, where the request held, the O6 bound."""

    plan: str
    year: int
    tax_move: float
    request_move: float
    bound: float

    def text(self) -> str:
        """Name the year with the size of its moves."""
        return (f'{self.plan} {self.year}: Oregon tax {self.tax_move:+.6f}, request {self.request_move:+.2f}, '
                f'bound {self.bound:.6f}')


def number(stored: str) -> float:
    """Read a stored hex number."""
    return float.fromhex(stored)


def federal(year: Mapping[str, Any]) -> float:
    """Return a funding year's tax other than Oregon's: the federal tax the subtraction reads, with its own taxes."""
    return number(year['tax']['total_tax']) - number(year['tax']['state_income_tax'])


def bound(index: float, joint: bool, agi: float, federal_move: float) -> float:
    """Return O6's bound on a year's Oregon tax move at tax index ``index`` from the two anchor sets."""
    filers = 2 if joint else 1
    new, old = amounts(index), lro_amounts(index)
    deduction = (new.joint_deduction - old.joint_deduction) if joint else (new.single_deduction - old.single_deduction)
    tier = sum(agi >= limit * filers for limit in CAP_TIERS)
    return (0.099 * abs(deduction) + filers * abs(new.exemption_credit - old.exemption_credit)
            + 0.02 * filers * sum(abs(a - b) for a, b in zip(new.single_floors, old.single_floors, strict=True))
            + 0.099 * abs(new.caps[tier] - old.caps[tier]) + 0.099 * abs(federal_move))


def moved_years(plan: str, before: Mapping[str, Any], after: Mapping[str, Any]) -> list[MovedYear]:
    """Return each year of one plan whose Oregon tax or request moved, with its bound."""
    asked = schedule_cases.years(plan)
    found = []
    for position, (old, new) in enumerate(zip(before['funding'], after['funding'], strict=True)):
        tax_move = number(new['tax']['state_income_tax']) - number(old['tax']['state_income_tax'])
        request_move = number(new['requested_draw']) - number(old['requested_draw'])
        if tax_move == 0 and request_move == 0:
            continue
        state = asked[position].tax.state
        found.append(MovedYear(plan, asked[position].year, tax_move, request_move,
                               bound(state.tax_index, state.joint, number(new['tax']['agi']), federal(new) - federal(old))))
    return found


@cache
def every_moved_year() -> tuple[MovedYear, ...]:
    """Return the moved years of every Oregon base plan, S4c against OR1."""
    return tuple(year for plan in moves.oregon_plans()
                 for year in moved_years(plan, moves.at_stage('households', plan, 'S4c'),
                                         moves.at_stage('households', plan, 'OR1')))


def outside(years: tuple[MovedYear, ...]) -> list[str]:
    """Name each year whose request held and whose Oregon tax moved more than its bound."""
    return [year.text() for year in years if year.request_move == 0 and abs(year.tax_move) > year.bound]


class MoveBoundTests(TestCase):
    """O6 on the frozen record."""

    def test_every_year_whose_request_held_is_inside_the_bound(self) -> None:
        """21 years held, none outside; the 61 years whose request moved are named with their size."""
        years = every_moved_year()
        held = [year for year in years if year.request_move == 0]
        named = [year for year in years if year.request_move != 0]
        worst = max(held, key=lambda year: abs(year.tax_move) / year.bound)
        print(f'\nOregon O6: {len(moves.oregon_plans())} plans; {len(held)} moved years with the request held, '
              f'{len(outside(years))} outside the bound, worst share {abs(worst.tax_move) / worst.bound:.4f} '
              f'({worst.text()}); {len(named)} years whose request moved, not bounded')
        for year in named:
            print(f'  request moved: {year.text()}')
        self.assertEqual(len(moves.oregon_plans()), PLANS)
        self.assertEqual(outside(years), [])
        self.assertEqual((len(held), len(named)), (HELD, REQUESTS_MOVED))
        flips = moves.summary()['stages']['OR1']['households']
        self.assertEqual(len(named), flips['selection_flips']['count'] + flips['requests_moved']['count'])

    def test_the_first_moved_year_of_each_plan_is_named(self) -> None:
        """Each plan's first moved year is held to the bound or, where its request moved, named with its size."""
        firsts: dict[str, MovedYear] = {}
        for year in every_moved_year():
            firsts.setdefault(year.plan, year)
        self.assertEqual(set(firsts), set(moves.oregon_plans()))
        held = sorted(plan for plan, year in firsts.items() if year.request_move == 0)
        print('\nOregon O6 first moved years:\n' + '\n'.join(f'  {year.text()}' for year in firsts.values()))
        self.assertEqual(held, ['or-joint', 'or-single'])
        self.assertEqual(outside(tuple(firsts.values())), [])

    def test_a_planted_move_past_the_bound_is_named(self) -> None:
        """The checker refuses: one held year moved by its bound plus a cent is named."""
        years = list(every_moved_year())
        position = next(n for n, year in enumerate(years) if year.request_move == 0)
        planted = years[position]
        years[position] = MovedYear(planted.plan, planted.year, planted.bound + .01, 0.0, planted.bound)
        self.assertEqual(outside(tuple(years)), [years[position].text()])
