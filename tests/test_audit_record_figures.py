"""Price every Oregon figure the audit record quotes and find it in the record's text.

The decision and source text of the Oregon checks in ``tests/audit/v170_cases.json`` quote
draws, margins and taxes on two bases. Each one is computed here with
``tests/reference/cash.py`` on the basis the text names, at the spending the case itself
enters, and the sentence that states it must be in the record. A figure changed in the
record, or a changed fixture or equation, fails here.

- ``lro``: v1.7.0's basis, the Legislative Revenue Office figures.
- ``dor``: the Department of Revenue figures the owner chose on 2026-12-15.

None of these figures is a v1.8.0 value: all are before the senior-deduction fix (M1).
A figure with more than four decimals is quoted cut to four, not rounded (732.4909...).
"""
from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from decimal import ROUND_DOWN, Decimal
from fractions import Fraction
from pathlib import Path
from types import ModuleType
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / 'tests' / 'reference'
RECORD = ROOT / 'tests' / 'audit' / 'v170_cases.json'
ALLOWANCE = Decimal('-0.000000001')  # owner decision A8: paying means a cash margin of at least -1e-9
AVAILABLE = 760                      # the traditional balance of edge/oregon and other/oregon (Inputs D26)
SPENDING = 'D37'                     # the Inputs cell that holds a case's spending
BASIS_IDS = {'lro': ('or.lro.standard_deduction.mfj', 'or.lro.exemption_credit'),
             'dor': ('or.standard_deduction.mfj', 'or.exemption_credit')}
LRO_BASIS = "v1.7.0's Oregon basis, the Legislative Revenue Office figures"
DOR_BASIS = 'On the Department of Revenue basis the owner chose on 2026-12-15'
BEFORE_M1 = 'Both figures are before M1. They show the defect and neither is the v1.8.0 value.'


def _load(name: str) -> ModuleType:
    """Load one reference module under a private name, so no reference module name stays importable."""
    spec = importlib.util.spec_from_file_location(f'audit_figures_{name}', REFERENCE / f'{name}.py')
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def load_reference() -> tuple[ModuleType, Any]:
    """Return the cash equations and the law fixtures without putting tests/reference on the path.

    cash.py imports its sibling as ``law``. That name is bound only while cash.py is loaded,
    and whatever held it before is put back.
    """
    law = _load('law')
    held = sys.modules.get('law')
    sys.modules['law'] = law
    try:
        cash = _load('cash')
    finally:
        if held is None:
            del sys.modules['law']
        else:
            sys.modules['law'] = held
    return cash, law.load()


CASH, LAW = load_reference()
CASES = {entry['id']: entry for entry in json.loads(RECORD.read_text(encoding='utf-8'))['cases']}


def text(case: str, cell: str, field: str) -> str:
    """Return one text field of one recorded check of a Projection cell."""
    return str(next(item for item in CASES[case]['checks'] if item['cell'] == f'Projection!{cell}')[field])


def spending(case: str) -> int:
    """Return the spending a case enters."""
    return int(CASES[case]['inputs'][SPENDING])


def margin(case: str, draw: Decimal, basis: str) -> Decimal:
    """Cash left in a case after tax and spending at one draw, on one basis."""
    return CASH.h3_margin(LAW, draw, spending(case), basis=basis)


def smallest_paying(case: str, basis: str, per_dollar: int) -> Decimal:
    """Return the smallest paying draw up to the balance, in steps of 1 / per_dollar."""
    places = Decimal(1) / per_dollar
    for step in range(AVAILABLE * per_dollar + 1):
        draw = (Decimal(step) / per_dollar).quantize(places)
        if margin(case, draw, basis) >= ALLOWANCE:
            return draw
    raise AssertionError(f'{case}: no draw up to {AVAILABLE} pays on basis {basis}')


def signed(value: Decimal) -> str:
    """Write a margin with its sign and at least two decimals, as the record does (+0.07, -36.50, +0.2025)."""
    places = max(2, -int(value.normalize().as_tuple().exponent))
    return f'{value:+.{places}f}'


def plain(value: Decimal | Fraction | int, places: int = 0) -> str:
    """Write an amount with thousands separators, cut (not rounded) to a number of decimals."""
    number = Decimal(value.numerator) / Decimal(value.denominator) if isinstance(value, Fraction) else Decimal(value)
    return f'{number.quantize(Decimal(1).scaleb(-places), rounding=ROUND_DOWN):,}'


def basis_figures(basis: str) -> str:
    """Write a basis as the record does: its joint standard deduction and its exemption credit."""
    deduction, credit = (LAW.value(name) for name in BASIS_IDS[basis])
    return f'(deduction {plain(deduction)}, credit {plain(credit)})'


def tax(draw: Decimal | Fraction, basis: str) -> Fraction:
    """Federal plus Oregon income tax of the H3 case at one draw."""
    return sum(CASH.h3_taxes(LAW, Fraction(draw), basis), Fraction(0))


class Loading(unittest.TestCase):
    """The reference folder is read without weakening its isolation."""

    def test_no_reference_module_name_or_path_is_left_behind(self) -> None:
        self.assertNotIn('law', sys.modules)
        self.assertNotIn('cash', sys.modules)
        self.assertFalse([entry for entry in sys.path if Path(entry or '.').resolve() == REFERENCE])

    def test_the_cases_enter_the_spending_the_text_names(self) -> None:
        self.assertEqual({name: spending(name) for name in ('edge/oregon', 'other/oregon', 'control/smaller')},
                         {'edge/oregon': 159_600, 'other/oregon': 160_063, 'control/smaller': 160_063})
        self.assertEqual((basis_figures('lro'), basis_figures('dor')),
                         ('(deduction 5,820, credit 263)', '(deduction 5,800, credit 260)'))


class QuotedDraws(unittest.TestCase):
    """Each quoted draw is the smallest that pays, and each quoted margin is the margin at that draw."""

    def draws(self, case: str, basis: str) -> tuple[Decimal, Decimal]:
        """Return the smallest paying whole-dollar draw and its margin, after checking the dollar below fails."""
        dollars = smallest_paying(case, basis, 1)
        self.assertLess(margin(case, dollars - 1, basis), ALLOWANCE)
        return dollars, margin(case, dollars, basis)

    def test_edge_oregon_on_both_bases(self) -> None:
        """v1.7.0 basis: $53 (+0.2025), $52.71 in cents. Department of Revenue basis: $64 (+0.07)."""
        old, old_margin = self.draws('edge/oregon', 'lro')
        new, new_margin = self.draws('edge/oregon', 'dor')
        cents = smallest_paying('edge/oregon', 'lro', 100)
        none = margin('edge/oregon', Decimal(0), 'lro')
        kept = margin('edge/oregon', Decimal(1), 'lro') - none
        self.assertEqual((old, new, cents), (53, 64, Decimal('52.71')))
        for cell in ('W6', 'AV6'):
            with self.subTest(cell):
                decision = text('edge/oregon', cell, 'decision')
                for sentence in (
                        f"On v1.7.0's rules the smallest paying whole-dollar draw is ${old} (margin {signed(old_margin)});",
                        f'the cent-precision draw ${cents} is not a legal request '
                        f'(margin at no draw {signed(none)}, each dollar drawn keeps {kept};',
                        f'h3_margin at spending {plain(spending("edge/oregon"))};',
                        f"{LRO_BASIS} {basis_figures('lro')}.",
                        f"{DOR_BASIS} {basis_figures('dor')} the hand-priced smallest paying whole-dollar draw is "
                        f'${new} (margin {signed(new_margin)} at spending {plain(spending("edge/oregon"))};',
                        BEFORE_M1):
                    self.assertIn(sentence, decision)
        federal, oregon = CASH.h3_taxes(LAW, Fraction(0), 'lro')
        source = text('edge/oregon', 'Z6', 'source')
        for sentence in (
                f'margin at no draw 199,250 - {plain(federal, 2)} - {plain(oregon, 2)} - '
                f'{plain(spending("edge/oregon"))} = {signed(none).lstrip("+")};',
                f'each dollar drawn keeps 1 - 0.22 - 0.0875 = {kept} and {plain(-none, 2)} / {kept} = {cents};',
                f'a ${cents} draw leaves {signed(margin("edge/oregon", cents, "lro"))} '
                f'and a ${old} draw {signed(old_margin)}',
                f'and ${AVAILABLE} is available'):
            self.assertIn(sentence, source)
        self.assertEqual((-none / kept).quantize(Decimal('0.01')), cents)

    def test_other_oregon_on_both_bases(self) -> None:
        """v1.7.0 basis: $722 (+0.485), $721.30 in cents. Department of Revenue basis: $733 (+0.3525)."""
        old, old_margin = self.draws('other/oregon', 'lro')
        new, new_margin = self.draws('other/oregon', 'dor')
        cents = smallest_paying('other/oregon', 'lro', 100)
        self.assertEqual((old, new, cents), (722, 733, Decimal('721.30')))
        for cell in ('W6', 'AV6'):
            with self.subTest(cell):
                decision = text('other/oregon', cell, 'decision')
                for sentence in (
                        f"On v1.7.0's rules the smallest paying whole-dollar draw is ${old} (margin {signed(old_margin)});",
                        f'the cent-precision draw ${cents} is not a legal request',
                        f"{LRO_BASIS} {basis_figures('lro')}.",
                        f"{DOR_BASIS} {basis_figures('dor')} the hand-priced smallest paying whole-dollar draw is "
                        f'${new} (margin {signed(new_margin)} at spending {plain(spending("other/oregon"))};',
                        BEFORE_M1):
                    self.assertIn(sentence, decision)
        source = text('other/oregon', 'Z6', 'source')
        for sentence in (
                f'a $725 draw leaves {signed(margin("other/oregon", Decimal(725), "lro"))} after tax and spending '
                f'and ${AVAILABLE} is available',
                f'(${cents} leaves {signed(margin("other/oregon", cents, "lro"))}, ${old} leaves {signed(old_margin)})'):
            self.assertIn(sentence, source)

    def test_control_smaller_on_both_bases(self) -> None:
        """The v1.7.0 draw 721.2996 leaves exactly zero; whole dollars give $722, or $733 on the chosen basis."""
        case = 'control/smaller'
        old, _ = self.draws(case, 'lro')
        new, new_margin = self.draws(case, 'dor')
        (old_root, old_tax), (new_root, _) = (CASH.e8_zero_margin_draw(LAW, basis) for basis in ('lro', 'dor'))
        self.assertEqual((old, new), (722, 733))
        self.assertEqual(199_250 + old_root - old_tax - spending(case), 0)
        draw = text(case, 'W6', 'decision')
        for sentence in (
                f"On v1.7.0's rules the draw becomes ${old} (plan D.7);",
                f'the v1.7.0 draw {plain(old_root, 4)} balances the year to zero before M1 '
                f'(199,250 + {plain(old_root, 4)} - {plain(old_tax, 4)} - {plain(spending(case))} = 0)',
                f"{LRO_BASIS} {basis_figures('lro')}.",
                f"{DOR_BASIS} {basis_figures('dor')} the hand-priced smallest paying whole-dollar draw is ${new} "
                f'(margin {signed(new_margin)} at spending {plain(spending(case))}; '
                f'the draw that leaves exactly zero is {plain(new_root, 4)};',
                BEFORE_M1):
            self.assertIn(sentence, draw)
        self.assertEqual((plain(old_root, 4), plain(new_root, 4)), ('721.2996', '732.4909'))
        taxed = text(case, 'AV6', 'decision')
        for sentence in (
                f'Follows the selected draw: {plain(old_tax, 4)} at the v1.7.0 draw, before M1.',
                f"On v1.7.0's rules the draw becomes ${old} (plan D.7) and the tax at that draw is "
                f"{plain(tax(old, 'lro'), 4)} (tests/reference/cash.py h3_taxes, basis 'lro').",
                f"{LRO_BASIS} {basis_figures('lro')}.",
                f"{DOR_BASIS} {basis_figures('dor')} the hand-priced smallest paying whole-dollar draw is ${new} "
                f"and the tax at that draw is {plain(tax(new, 'dor'), 4)} (spending {plain(spending(case))}; "
                "tests/reference/cash.py h3_taxes, basis 'dor').",
                BEFORE_M1):
            self.assertIn(sentence, taxed)

    def test_no_figure_after_the_senior_deduction_fix_is_quoted(self) -> None:
        """Nothing in the record prices these cells after M1, so no such figure may appear, confirmed or not."""
        for case in ('edge/oregon', 'other/oregon', 'control/smaller'):
            for cell in ('W6', 'AV6'):
                with self.subTest(case, cell=cell):
                    decision = text(case, cell, 'decision')
                    self.assertTrue(decision.endswith('No value after M1 is recorded.'), decision[-120:])
                    self.assertNotIn('nconfirmed', decision)
                    self.assertNotIn('38,346', decision)
                    self.assertNotIn('after M1.', decision)


if __name__ == '__main__':
    unittest.main()
