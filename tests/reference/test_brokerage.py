"""The brokerage reference against its frozen examples, its identities over a seeded grid, and its refusals.

Every expected figure of an example is typed in brokerage_examples.json from the hand
arithmetic in its `working` text, never computed by the code under test.
"""
from __future__ import annotations

import ast
import json
import random
import sys
import unittest
from collections import Counter
from dataclasses import fields, replace
from decimal import Decimal
from fractions import Fraction as F
from pathlib import Path
from typing import Any

import brokerage
from brokerage import IdentityError, Inputs, Refusal, Result

FOLDER = Path(__file__).resolve().parent
RECORD = json.loads((FOLDER / 'brokerage_examples.json').read_text(encoding='utf-8'))
EXAMPLES: list[dict[str, Any]] = RECORD['examples']
INPUT_FIELDS = [field.name for field in fields(Inputs)]
RESULT_FIELDS = [field.name for field in fields(Result)]
UNIT = F(1, 10**9)  # the planted error: a billionth of a dollar
GRID_SEED = 20261216
GRID_CASES = 6000


def differences(year: dict[str, Any]) -> list[str]:
    """Price one example year with the reference and list every expected field it does not reproduce."""
    result = brokerage.year(**year['inputs'])
    return [f'{name}: reference {getattr(result, name)}, typed {year["expected"][name]}'
            for name in RESULT_FIELDS if getattr(result, name) != F(year['expected'][name])]


def foreign_imports(source: str, siblings: set[str]) -> list[str]:
    """List every imported module in the source that is neither standard library nor a sibling module."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = ['.'] if node.level else [node.module or '.']
        else:
            continue
        found += [name for name in names if name.split('.')[0] not in sys.stdlib_module_names | siblings]
    return found


def grid_case(rng: random.Random) -> dict[str, F]:
    """Draw one possible set of inputs, mixing round amounts, cents, thirds and every edge of the sale."""
    value = rng.choice([F(0), F(1, 100), F(1000), F(15_000), F(100_000), F(1_000_000), F(rng.randrange(1, 10**9), 100)])
    basis = F(0) if value == 0 else rng.choice([F(0), value, value / 3, value * F(3, 2), F(rng.randrange(0, 10**9), 100)])
    sale = rng.choice([F(0), value, value, value / 3, value * rng.randrange(0, 1001) / 1000, min(value, F(1, 100))])
    return {
        'value': value, 'basis': basis, 'sale': sale,
        'interest_yield': rng.choice([F(0), F('0.01925'), F(rng.randrange(0, 800), 10_000)]),
        'dividend_yield': rng.choice([F(0), F('0.01085'), F(rng.randrange(0, 800), 10_000)]),
        'total_return': rng.choice([F(-1), F(0), F('0.06'), F(rng.randrange(-9_999, 5_000), 10_000)]),
        'deposit': rng.choice([F(0), F(0), F(5000), F(rng.randrange(0, 10**7), 100)]),
        'loss_carry': rng.choice([F(0), F(0), F(1000), F(17_000), F(rng.randrange(0, 10**8), 100)]),
        'loss_limit': rng.choice([F(3000), F(3000), F(1500), F(0)]),
    }


class ExampleTest(unittest.TestCase):
    def test_every_example_is_reproduced_field_by_field(self) -> None:
        years = 0
        for example in EXAMPLES:
            for index, year in enumerate(example['years'], start=1):
                with self.subTest(example=example['id'], year=index):
                    self.assertEqual(differences(year), [])
                    years += 1
        self.assertEqual((len(EXAMPLES), years), (26, 32))

    def test_a_planted_change_of_one_unit_in_any_expected_field_is_caught(self) -> None:
        year = EXAMPLES[4]['years'][0]
        for name in RESULT_FIELDS:
            with self.subTest(field=name):
                planted = {**year, 'expected': {**year['expected'], name: str(F(year['expected'][name]) + UNIT)}}
                found = differences(planted)
                self.assertEqual(len(found), 1, found)
                self.assertTrue(found[0].startswith(f'{name}: '), found)

    def test_every_year_states_all_inputs_all_results_and_its_working(self) -> None:
        self.assertEqual((RECORD['fields']['inputs'], RECORD['fields']['expected']), (INPUT_FIELDS, RESULT_FIELDS))
        self.assertEqual(len({example['id'] for example in EXAMPLES}), len(EXAMPLES))
        for example in EXAMPLES:
            for index, year in enumerate(example['years'], start=1):
                with self.subTest(example=example['id'], year=index):
                    self.assertEqual(list(year['inputs']), INPUT_FIELDS)
                    self.assertEqual(list(year['expected']), RESULT_FIELDS)
                    self.assertTrue(all(isinstance(text, str) for text in [*year['inputs'].values(), *year['expected'].values()]))
                    self.assertGreater(len(year['working']), 60)

    def test_each_chain_opens_with_what_the_year_before_closed_with_and_the_reference_chain_agrees(self) -> None:
        chains = [example for example in EXAMPLES if example['chain']]
        self.assertEqual([(example['id'], len(example['years'])) for example in chains],
                         [('full_sale_then_deposit', 2), ('three_years_deposit_partial_full', 3), ('carried_loss_used_over_four_years', 4)])
        for example in chains:
            years = example['years']
            for before, after in zip(years, years[1:]):
                opening = tuple(F(after['inputs'][name]) for name in ('value', 'basis', 'loss_carry'))
                closing = tuple(F(before['expected'][name]) for name in ('closing_value', 'closing_basis', 'loss_carried'))
                self.assertEqual(opening, closing, example['id'])
            first = years[0]['inputs']
            events = [{name: text for name, text in year['inputs'].items() if name not in ('value', 'basis', 'loss_carry')} for year in years]
            results = brokerage.chain(first['value'], first['basis'], first['loss_carry'], events)
            typed = [Result(**{name: F(year['expected'][name]) for name in RESULT_FIELDS}) for year in years]
            self.assertEqual(results, typed, example['id'])

    def test_the_nine_design_rows_and_every_required_shape_are_present(self) -> None:
        self.assertEqual(sorted({example['design_row'] for example in EXAMPLES if 'design_row' in example}), list(range(1, 10)))
        first = {example['id']: example['years'][0] for example in EXAMPLES}

        def number(example: str, group: str, name: str) -> F:
            """Return one typed figure of an example's first year."""
            return F(first[example][group][name])
        self.assertEqual(number('zero_basis', 'inputs', 'basis'), 0)
        self.assertGreater(number('basis_above_value_full_sale', 'inputs', 'basis'), number('basis_above_value_full_sale', 'inputs', 'value'))
        self.assertEqual(number('sale_of_one_cent', 'inputs', 'sale'), F(1, 100))
        self.assertEqual(number('at_cost_full_sale', 'inputs', 'sale'), number('at_cost_full_sale', 'inputs', 'value'))
        self.assertEqual((number('carry_larger_than_gain', 'inputs', 'interest_yield'), number('carry_larger_than_gain', 'inputs', 'dividend_yield')), (0, 0))
        self.assertGreater(number('total_loss_drops_basis', 'expected', 'basis_dropped'), 0)
        used = [F(year['expected']['loss_used']) for year in next(e for e in EXAMPLES if e['id'] == 'carried_loss_used_over_four_years')['years']]
        self.assertEqual(used, [3000, 3000, 3000, 1000])

    def test_design_figures_as_the_design_prints_them(self) -> None:
        # Typed here a second time from the design's H2-0 table, so a slip in the JSON cannot hide.
        row = {example['id']: brokerage.year(**example['years'][-1]['inputs']) for example in EXAMPLES}
        self.assertEqual((row['at_cost_no_sale'].interest, row['at_cost_no_sale'].dividends, row['at_cost_no_sale'].closing_basis), (19_250, 10_850, 1_030_100))
        self.assertEqual((row['at_cost_sale_400000'].interest, row['at_cost_sale_400000'].dividends, row['at_cost_sale_400000'].closing_basis), (11_550, 6_510, 618_060))
        self.assertEqual((row['at_cost_full_sale'].interest, row['at_cost_full_sale'].dividends), (0, 0))
        loss = row['loss_sale_basis_above_value']
        self.assertEqual((loss.realized_gain, loss.loss_used, loss.loss_carried, loss.interest, loss.dividends, loss.closing_basis),
                         (-20_000, 3_000, 17_000, 1_155, 651, 91_806))
        gain = row['gain_sale']
        self.assertEqual((gain.realized_gain, gain.interest, gain.dividends, gain.closing_basis), (60_000, 2_310, 1_302, 33_612))
        first = brokerage.year(**EXAMPLES[5]['years'][0]['inputs'])
        self.assertEqual((first.closing_value, first.closing_basis, row['full_sale_then_deposit'].interest), (5_300, 5_000, F('102.025')))
        # Plan D.6 prints the same interest to the cent: 102.025 shown as 102.03 (half up). The exact figure is the one kept.
        self.assertEqual(Decimal('102.025').quantize(Decimal('0.01'), rounding='ROUND_HALF_UP'), Decimal('102.03'))
        self.assertEqual((row['empty_account_deposit_only'].interest, row['empty_account_deposit_only'].dividends), (0, 0))
        self.assertEqual((row['order_2_sale_100000_of_500000'].interest, row['order_2_no_sale_of_500000'].interest), (7_700, 9_625))
        self.assertEqual((row['audit_liquidate_before_the_fix'].interest, row['audit_liquidate_before_the_fix'].dividends), (F('288.75'), F('162.75')))
        self.assertEqual((row['audit_liquidate_full_sale'].interest, row['audit_liquidate_full_sale'].dividends), (0, 0))


class IdentityGridTest(unittest.TestCase):
    def test_every_identity_holds_exactly_over_the_seeded_grid(self) -> None:
        rng = random.Random(GRID_SEED)
        shapes: Counter[str] = Counter()
        for index in range(GRID_CASES):
            raw = grid_case(rng)
            given = brokerage.read(**raw)
            result = brokerage.transaction(given)
            brokerage.check_all(given, result)
            # The task's identities again, written out here and not through the reference's own checkers.
            v, k, b = given.value, given.basis, given.sale
            income = result.interest + result.dividends
            context = f'case {index}: {raw}'
            self.assertEqual(result.closing_basis - k, given.deposit + income - result.basis_sold - result.basis_dropped, context)
            self.assertGreaterEqual(result.closing_basis, 0, context)
            if result.closing_value == 0:
                self.assertEqual(result.closing_basis, 0, context)
            else:
                self.assertEqual(result.basis_dropped, 0, context)
            self.assertLessEqual(abs(result.realized_gain), abs(v - k), context)
            self.assertGreaterEqual(result.realized_gain * (v - k), 0, context)
            if b == 0:
                self.assertEqual((result.interest, result.dividends), (v * given.interest_yield, v * given.dividend_yield), context)
            if b >= v:
                self.assertEqual((income, result.basis_sold), (0, k), context)
            self.assertEqual(result.taxed_gain - result.loss_used - result.loss_carried, result.realized_gain - given.loss_carry, context)
            self.assertLessEqual(result.loss_used, given.loss_limit, context)
            shapes.update(name for name, seen in {
                'empty account': v == 0, 'no sale': b == 0 and v > 0, 'partial sale': 0 < b < v, 'full sale': b == v and v > 0,
                'zero basis': k == 0 and v > 0, 'basis above value': k > v, 'realized loss': result.realized_gain < 0,
                'realized gain': result.realized_gain > 0, 'basis dropped': result.basis_dropped > 0,
                'closing value zero': result.closing_value == 0, 'loss used': result.loss_used > 0,
                'loss carried': result.loss_carried > 0, 'taxed gain reduced by carry': 0 < result.taxed_gain < result.realized_gain,
                'no yield': given.interest_yield == 0 and given.dividend_yield == 0, 'deposit': given.deposit > 0,
                'basis sold not a decimal': result.basis_sold.denominator % 3 == 0,
            }.items() if seen)
        thin = {name: count for name, count in shapes.items() if count < 50}
        self.assertEqual((len(shapes), thin), (16, {}), shapes)

    def test_the_grid_is_the_same_on_every_run(self) -> None:
        first, second = random.Random(GRID_SEED), random.Random(GRID_SEED)
        self.assertEqual([grid_case(first) for _ in range(200)], [grid_case(second) for _ in range(200)])


class PlantedIdentityTest(unittest.TestCase):
    """Each identity checker passes on a true result and fails, by its own name, on a planted wrong value."""

    def setUp(self) -> None:
        common = {'interest_yield': '0.01925', 'dividend_yield': '0.01085', 'total_return': '0.06'}
        self.partial = brokerage.read(value=200_000, basis=50_000, sale=80_000, **common)
        self.none = brokerage.read(value=200_000, basis=50_000, sale=0, **common)
        self.full = brokerage.read(value=200_000, basis=50_000, sale=200_000, **common)
        self.empty = brokerage.read(value=0, basis=0, sale=0, deposit=5000, **common)
        self.loss = brokerage.read(value=100_000, basis=150_000, sale=40_000, **common)
        self.wiped = brokerage.read(value=10_000, basis=8_000, sale=0, interest_yield='0.02', dividend_yield='0.01', total_return=-1)

    def fails(self, checker: Any, given: Inputs, name: str, **planted: F) -> None:
        """Show the checker passes on the true result and raises its own name once the planted fields replace true ones."""
        true = brokerage.transaction(given)
        checker(given, true)
        wrong = replace(true, **planted)
        self.assertNotEqual(wrong, true)
        with self.assertRaises(IdentityError) as caught:
            checker(given, wrong)
        self.assertEqual(caught.exception.name, name)
        with self.assertRaises(IdentityError):
            brokerage.check_all(given, wrong)

    def test_every_checker_has_a_planted_failure_here(self) -> None:
        tested = {'check_sale_split', 'check_gain_within_held', 'check_income_on_retained', 'check_no_sale_full_income',
                  'check_full_sale_no_income', 'check_empty_account', 'check_closing_value', 'check_basis_change',
                  'check_closing_basis', 'check_loss_carry'}
        self.assertEqual({checker.__name__ for checker in brokerage.IDENTITIES}, tested)
        self.assertEqual({name for name in vars(brokerage) if name.startswith('check_')}, tested | {'check_all'})
        for name in tested:
            self.assertTrue(hasattr(self, 'test_' + name.removeprefix('check_')), name)

    def test_sale_split(self) -> None:
        true = brokerage.transaction(self.partial)
        self.fails(brokerage.check_sale_split, self.partial, 'sale_split', retained=true.retained + UNIT)
        self.fails(brokerage.check_sale_split, self.partial, 'sale_split', realized_gain=true.realized_gain + UNIT)
        self.fails(brokerage.check_sale_split, self.partial, 'sale_split', basis_sold=F(50_000) + UNIT, realized_gain=F(30_000) - UNIT)

    def test_gain_within_held(self) -> None:
        # Gain held is 150,000; a loss is held in the second case (-50,000).
        self.fails(brokerage.check_gain_within_held, self.partial, 'gain_within_held', realized_gain=F(150_000) + UNIT)
        self.fails(brokerage.check_gain_within_held, self.partial, 'gain_within_held', realized_gain=-UNIT)
        self.fails(brokerage.check_gain_within_held, self.loss, 'gain_within_held', realized_gain=F(-50_000) - UNIT)
        self.fails(brokerage.check_gain_within_held, self.loss, 'gain_within_held', realized_gain=UNIT)

    def test_income_on_retained(self) -> None:
        true = brokerage.transaction(self.partial)
        self.fails(brokerage.check_income_on_retained, self.partial, 'income_on_retained', interest=true.interest + UNIT)
        self.fails(brokerage.check_income_on_retained, self.partial, 'income_on_retained', dividends=true.dividends - UNIT)
        # The v1.7.0 mistake: income on the whole opening value although 80,000 was sold.
        self.fails(brokerage.check_income_on_retained, self.partial, 'income_on_retained', interest=F(3850), dividends=F(2170))

    def test_no_sale_full_income(self) -> None:
        true = brokerage.transaction(self.none)
        self.assertEqual((true.interest, true.dividends), (3850, 2170))  # 200,000 x 0.01925 and x 0.01085
        self.fails(brokerage.check_no_sale_full_income, self.none, 'no_sale_full_income', interest=true.interest - UNIT)
        self.fails(brokerage.check_no_sale_full_income, self.none, 'no_sale_full_income', dividends=true.dividends + UNIT)
        self.fails(brokerage.check_no_sale_full_income, self.none, 'no_sale_full_income', basis_sold=UNIT)
        self.fails(brokerage.check_no_sale_full_income, self.none, 'no_sale_full_income', realized_gain=UNIT)

    def test_full_sale_no_income(self) -> None:
        self.fails(brokerage.check_full_sale_no_income, self.full, 'full_sale_no_income', interest=UNIT)
        self.fails(brokerage.check_full_sale_no_income, self.full, 'full_sale_no_income', dividends=UNIT)
        self.fails(brokerage.check_full_sale_no_income, self.full, 'full_sale_no_income', basis_sold=F(50_000) - UNIT)
        self.fails(brokerage.check_full_sale_no_income, self.full, 'full_sale_no_income', retained=UNIT)

    def test_empty_account(self) -> None:
        self.fails(brokerage.check_empty_account, self.empty, 'empty_account', interest=UNIT)
        self.fails(brokerage.check_empty_account, self.empty, 'empty_account', realized_gain=UNIT)
        true = brokerage.transaction(self.empty)
        for planted in (replace(self.empty, sale=UNIT), replace(self.empty, basis=UNIT)):
            with self.assertRaises(IdentityError) as caught:
                brokerage.check_empty_account(planted, true)
            self.assertEqual(caught.exception.name, 'empty_account')

    def test_closing_value(self) -> None:
        true = brokerage.transaction(self.partial)
        self.fails(brokerage.check_closing_value, self.partial, 'closing_value', closing_value=true.closing_value + UNIT)
        # Distributions added to the value a second time.
        self.fails(brokerage.check_closing_value, self.partial, 'closing_value', closing_value=true.closing_value + true.interest + true.dividends)

    def test_basis_change(self) -> None:
        true = brokerage.transaction(self.partial)
        self.fails(brokerage.check_basis_change, self.partial, 'basis_change', closing_basis=true.closing_basis + UNIT)
        self.fails(brokerage.check_basis_change, self.partial, 'basis_change', basis_sold=true.basis_sold - UNIT)
        # Basis dropped while value remains, with the closing basis lowered to match: the sum holds, the rule does not.
        self.fails(brokerage.check_basis_change, self.partial, 'basis_change', basis_dropped=UNIT, closing_basis=true.closing_basis - UNIT)

    def test_closing_basis(self) -> None:
        self.fails(brokerage.check_closing_basis, self.partial, 'closing_basis', closing_basis=-UNIT)
        wiped = brokerage.transaction(self.wiped)
        self.assertEqual((wiped.closing_value, wiped.closing_basis, wiped.basis_dropped), (0, 0, 8300))
        self.fails(brokerage.check_closing_basis, self.wiped, 'closing_basis', closing_basis=UNIT)

    def test_loss_carry(self) -> None:
        true = brokerage.transaction(self.loss)
        self.assertEqual((true.taxed_gain, true.loss_used, true.loss_carried), (0, 3000, 17_000))
        self.fails(brokerage.check_loss_carry, self.loss, 'loss_carry', loss_used=F(3000) + UNIT)
        self.fails(brokerage.check_loss_carry, self.loss, 'loss_carry', loss_carried=F(17_000) - UNIT)
        self.fails(brokerage.check_loss_carry, self.loss, 'loss_carry', loss_used=F(3000) + UNIT, loss_carried=F(17_000) - UNIT)
        self.fails(brokerage.check_loss_carry, self.loss, 'loss_carry', loss_used=F(3000) - UNIT, loss_carried=F(17_000) + UNIT)
        self.fails(brokerage.check_loss_carry, self.loss, 'loss_carry', taxed_gain=UNIT, loss_carried=F(17_000) + UNIT)
        self.fails(brokerage.check_loss_carry, self.loss, 'loss_carry', taxed_gain=-UNIT, loss_carried=F(17_000) - UNIT)


class RefusalTest(unittest.TestCase):
    GOOD = {'value': 100_000, 'basis': 60_000, 'sale': 10_000, 'interest_yield': '0.01925', 'dividend_yield': '0.01085', 'total_return': '0.06'}

    def refused(self, name: str, **changed: Any) -> None:
        """Show the changed input is refused under the given name."""
        with self.assertRaises(Refusal) as caught:
            brokerage.year(**{**self.GOOD, **changed})
        self.assertEqual(caught.exception.name, name)
        self.assertTrue(str(caught.exception).startswith(name + ': '))

    def test_the_unchanged_inputs_are_accepted(self) -> None:
        self.assertEqual(brokerage.year(**self.GOOD).basis_sold, 6000)  # 10,000 x (60,000 / 100,000)

    def test_each_impossible_input_is_refused_by_name(self) -> None:
        cases: list[tuple[str, dict[str, Any]]] = [
            ('negative_value', {'value': -1, 'basis': 0, 'sale': 0}),
            ('negative_basis', {'basis': '-0.01'}),
            ('negative_sale', {'sale': '-0.01'}),
            ('negative_deposit', {'deposit': -1}),
            ('negative_loss_carry', {'loss_carry': -1}),
            ('negative_loss_limit', {'loss_limit': -1}),
            ('negative_yield', {'interest_yield': '-0.0001'}),
            ('negative_yield', {'dividend_yield': '-0.0001'}),
            ('return_below_total_loss', {'total_return': '-1.0001'}),
            ('sale_from_empty_account', {'value': 0, 'basis': 0, 'sale': '0.01'}),
            ('basis_without_value', {'value': 0, 'basis': '0.01', 'sale': 0}),
            ('sale_above_value', {'sale': '100000.01'}),
        ]
        for name, changed in cases:
            with self.subTest(name=name, changed=changed):
                self.refused(name, **changed)
        self.assertEqual(len({name for name, _ in cases}), 11)

    def test_inexact_or_non_numeric_inputs_are_refused(self) -> None:
        for value in (100_000.0, 0.1, True, None, 'abc', '', '1/0', Decimal('NaN'), Decimal('Infinity'), [1]):
            for field in INPUT_FIELDS:
                with self.subTest(value=value, field=field):
                    self.refused('not_exact', **{field: value})

    def test_each_exact_kind_is_accepted_and_gives_the_same_result(self) -> None:
        expected = brokerage.year(**self.GOOD)
        for kind in (F, Decimal, str):
            with self.subTest(kind=kind.__name__):
                self.assertEqual(brokerage.year(**{name: kind(str(value)) for name, value in self.GOOD.items()}), expected)

    def test_the_edges_next_to_each_refusal_are_accepted(self) -> None:
        self.assertEqual(brokerage.year(**{**self.GOOD, 'sale': 100_000}).retained, 0)
        self.assertEqual(brokerage.year(**{**self.GOOD, 'total_return': -1}).closing_value, 0)
        self.assertEqual(brokerage.year(**{**self.GOOD, 'value': 0, 'basis': 0, 'sale': 0}).closing_value, 0)
        self.assertEqual(brokerage.year(**{**self.GOOD, 'loss_limit': 0, 'basis': 200_000}).loss_used, 0)


class LossCarryTest(unittest.TestCase):
    def test_net_loss_by_hand(self) -> None:
        # (gain, opening carry, limit) -> (taxed gain, loss used, loss carried)
        cases = {(60_000, 0, 3000): (60_000, 0, 0), (60_000, 17_000, 3000): (43_000, 0, 0), (2000, 17_000, 3000): (0, 3000, 12_000),
                 (-20_000, 0, 3000): (0, 3000, 17_000), (-1000, 0, 3000): (0, 1000, 0), (-1000, 2000, 3000): (0, 3000, 0),
                 (0, 0, 3000): (0, 0, 0), (-5000, 0, 1500): (0, 1500, 3500), (-5000, 0, 0): (0, 0, 5000), (5000, 5000, 3000): (0, 0, 0)}
        for (gain, carry, limit), expected in cases.items():
            with self.subTest(gain=gain, carry=carry, limit=limit):
                self.assertEqual(brokerage.net_loss(F(gain), F(carry), F(limit)), expected)
        self.assertEqual(brokerage.net_loss(F(-20_000), F(0)), (0, 3000, 17_000))
        self.assertEqual(brokerage.FEDERAL_LOSS_LIMIT, 3000)


class IndependenceTest(unittest.TestCase):
    def test_the_reference_imports_only_the_standard_library(self) -> None:
        siblings = {path.stem for path in FOLDER.glob('*.py')}
        source = (FOLDER / 'brokerage.py').read_text(encoding='utf-8')
        self.assertEqual(foreign_imports(source, siblings), [])
        imported = {node.module if isinstance(node, ast.ImportFrom) else alias.name
                    for node in ast.walk(ast.parse(source)) if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names}
        self.assertEqual(imported, {'__future__', 'collections.abc', 'dataclasses', 'decimal', 'fractions'})
        self.assertNotIn('float(', source)

    def test_a_planted_engine_import_is_caught(self) -> None:
        siblings = {'brokerage', 'law'}
        self.assertEqual(foreign_imports('import risk_engine.annual\n', siblings), ['risk_engine.annual'])
        self.assertEqual(foreign_imports('def late() -> None:\n    from risk_engine import quote\n', siblings), ['risk_engine'])
        self.assertEqual(foreign_imports('from . import funding\n', siblings), ['.'])
        self.assertEqual(foreign_imports('import law\nimport json\nfrom fractions import Fraction\n', siblings), [])


if __name__ == '__main__':
    unittest.main()
