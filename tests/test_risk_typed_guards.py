"""Hold the checks that keep scalar and exact cash apart and refuse a cell that holds no number.

Each check states in the code what the arithmetic already required: a float and a ``Decimal``
cannot be added, and a whole number cannot be read from an empty or text cell. None changes
a result; each makes the refusal explicit where the type of an amount is decided.
"""

from __future__ import annotations

from decimal import Decimal
from unittest import TestCase
from unittest.mock import patch

import native_bootstrap
import v170_price_path
import funding_s3
from risk_engine import annual, funding
from risk_engine.funding_domain import CashQuote, _after_tax


class GuardTests(TestCase):
    """What each check accepts and refuses."""

    def test_scalar_cash_takes_a_scalar_tax_and_credit(self) -> None:
        """A float margin is the released arithmetic; an exact tax or credit beside it is refused."""
        self.assertEqual(_after_tax(100.0, 30.0, 5.0), 100.0 - 30.0 + 5.0)
        self.assertEqual(_after_tax(Decimal('100'), 30.0, Decimal('5')), Decimal('75'))
        for tax, credit in ((Decimal('30'), 5.0), (30.0, Decimal('5'))):
            with self.assertRaises(TypeError):
                _after_tax(100.0, tax, credit)

    def test_the_grid_search_takes_scalar_margins(self) -> None:
        """A candidate of the grid search with an exact margin is refused; a scalar one is passed on."""
        search = object.__new__(funding_s3._FundingSearch)
        for margin, refused in ((Decimal('1'), True), (1.5, False)):
            scored = CashQuote(margin, 0.0 if not refused else Decimal(0), 0.0 if not refused else Decimal(0), 7.0, 8.0)
            with patch.object(funding_s3._FundingSearch, '_score', lambda *unused, scored=scored: scored):
                if refused:
                    with self.assertRaises(TypeError):
                        search._quote(0.0, False)
                else:
                    self.assertEqual(search._quote(0.0, False), (1.5, 7.0))

    def test_a_whole_number_is_read_only_from_a_number(self) -> None:
        """Text, an empty cell and a truth value are refused by both readers."""
        self.assertEqual((annual._whole(62), annual._whole(62.0), native_bootstrap._entered_number(.025)), (62, 62, .025))
        for value in ('62', None, True):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    annual._whole(value)
                with self.assertRaises(ValueError):
                    native_bootstrap._entered_number(value)

    def test_the_price_route_takes_numbers_only_and_leaves_them_unchanged(self) -> None:
        """The amount reader of the v1.7.0 ``price_path``, kept for the oracle, returns a number as it is and refuses the rest."""
        for value in (62, .025, -0.0):
            self.assertIs(v170_price_path._amount(value), value)
        for refused in ('62', None, True):
            with self.subTest(value=refused):
                with self.assertRaises(ValueError):
                    v170_price_path._amount(refused)
        self.assertEqual([v170_price_path._before_medicare(64, 65), v170_price_path._before_medicare(65, 65),
                          v170_price_path._before_medicare(90, 126)], [True, False, True])
