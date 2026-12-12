"""Keep the workbook's state quote within one candidate calculation."""

from dataclasses import fields
from functools import cache
from typing import Any
import re
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from openpyxl.formula.tokenizer import Tokenizer

from oregon_state_quote import OregonWorksheetInputs
from risk_engine.state_quote import CONTRACT, StateQuoteResult
import model_plan
import state_quote_slots
import state_rules
import state_tax_table
import tax_policy


AMOUNTS = state_rules.YearAmounts('CA', 2)
MULTI = tax_policy.StateQuoteBuild(multi_state=True, amounts=AMOUNTS)
TABLE_CELL = re.compile(rf'{state_tax_table.SHEET}!\$([A-Z]+)\$\d+')


def cell(key: str) -> str:
    """Give each candidate field a distinct symbolic reference."""
    return f'Ref_{key}'


class StateQuoteContractTests(TestCase):
    def test_candidate_authoring_uses_the_versioned_state_quote(self) -> None:
        """Pass exact candidate references through the normal tax calculation."""
        state_fields = {'AS': '123', 'AT': '456', 'ClosingCaLoss': '789'}
        authored = tax_policy.state_quote_v1(tax_policy.StateQuoteInputs(cell, MULTI))
        with patch.object(tax_policy, 'state_quote_v1', return_value=authored | state_fields) as quote:
            formulas = tax_policy.candidate_formulas(cell, MULTI)

        quote.assert_called_once()
        request = quote.call_args.args[0]
        self.assertEqual(request.ref('OpeningCaLoss'), 'Ref_OpeningCaLoss')
        self.assertEqual(request.ref('AK'), 'Ref_AK')
        self.assertTrue(request.build.multi_state)
        self.assertEqual({key: formulas[key] for key in state_fields}, state_fields)
        self.assertIn('(Ref_AT)', formulas['AV'])

    def test_state_slots_read_the_selected_table_column(self) -> None:
        """Taxable income, tax and the exemption credit are one formula for every state, read from column H.

        No state code and no CHOOSE: FL and TX come out 0 and an unknown state #N/A through
        the table (proved in LibreOffice by test_risk_state_quote_dispatch_calc). Each reads
        the year's amounts, and the tax before credit reads the owner share from its column.
        """
        quote = tax_policy.state_quote_v1(tax_policy.StateQuoteInputs(cell, MULTI))

        self.assertEqual(set(quote), set(state_quote_slots.SLOTS.values()))
        for key in ('AS', 'AT', 'CaExemptionCredit', 'TaxBeforeCredit'):
            with self.subTest(key=key):
                self.assertNotIn('CHOOSE(', quote[key])
                self.assertNotIn('EXACT(', quote[key])
                self.assertLessEqual({match[1] for match in TABLE_CELL.finditer(quote[key])}, {state_tax_table.SELECTED})
                self.assertIn(AMOUNTS(state_rules.PRICED) if key != 'CaExemptionCredit' else AMOUNTS(state_rules.UNIT),
                              quote[key])
        self.assertIn('(Ref_CaExemptionCredit)', quote['AT'])
        self.assertIn('(Ref_AK)', quote['CaExemptionCredit'])
        self.assertEqual(quote['TaxBeforeCredit'].count('(Ref_StateOwnerShare)'), 10)
        self.assertNotIn('(Ref_StateOwnerShare)', tax_policy.candidate_formulas(cell, MULTI)['StateOwnerShare'])
        self.assertNotIn('StateOwnerShare', tax_policy.candidate_formulas(cell))

    def test_a_table_quote_needs_its_year_amounts(self) -> None:
        """A quote that reads the table without a year amounts block is refused, never priced inline."""
        with self.assertRaisesRegex(ValueError, 'year amounts block'):
            tax_policy.state_quote_v1(tax_policy.StateQuoteInputs(cell, tax_policy.StateQuoteBuild(True)))

    def test_only_agi_and_california_carry_stay_per_state(self) -> None:
        """State AGI picks California's or Missouri's own AGI, else the generic one; the carry is California's."""
        quote = tax_policy.state_quote_v1(tax_policy.StateQuoteInputs(cell, MULTI))
        index = f'{state_tax_table.SHEET}!${state_tax_table.INDEX_CELL[0]}${state_tax_table.INDEX_CELL[1:]}'
        for key in ('CaAgi', 'CaCapitalIncome', 'ClosingCaLoss'):
            with self.subTest(key=key):
                first, *entries = choose_arguments(quote[key])
                self.assertEqual(first, index)
                by_state = dict(zip(state_quote_slots.DISPATCH_ORDER, entries, strict=True))
                if key == 'CaAgi':
                    self.assertEqual(len({by_state[state] for state in ('FL', 'TX', 'KS', 'OR')}), 1)
                    self.assertEqual(len(set(entries)), 3)
                else:
                    self.assertEqual([by_state[state] for state in state_quote_slots.DISPATCH_ORDER[1:]], ['0'] * 5)
        self.assertIn('(Ref_AE)', quote['ClosingCaLoss'])
        self.assertIn('(Ref_OpeningCaLoss)', quote['ClosingCaLoss'])

    def test_a_build_with_its_own_index_reads_that_state_column(self) -> None:
        """A selector other than Inputs reads INDEX over the state columns, never the selected column H."""
        index = state_quote_slots.jurisdiction_index('A2')
        quote = tax_policy.state_quote_v1(tax_policy.StateQuoteInputs(cell, tax_policy.StateQuoteBuild(
            True, index=index, amounts=AMOUNTS)))
        for key, formula in quote.items():
            with self.subTest(key=key):
                self.assertNotIn(f'!${state_tax_table.SELECTED}$', formula)
                self.assertNotIn(f'${state_tax_table.INDEX_CELL[0]}${state_tax_table.INDEX_CELL[1:]}', formula)
        self.assertIn(f'INDEX({state_tax_table.SHEET}!$B$', quote['TaxBeforeCredit'])
        amounts = tax_policy.year_amounts(cell, tax_policy.StateQuoteBuild(True, index=index), AMOUNTS)
        self.assertTrue(all(f'!${state_tax_table.SELECTED}$' not in formula for formula in amounts.values()))
        self.assertIn(f'INDEX({state_tax_table.SHEET}!$B$', amounts[state_rules.STANDARD])
        self.assertEqual(choose_arguments(quote['CaAgi'])[0], index)

    def test_every_multi_state_build_writes_the_table(self) -> None:
        """The slots read the table, so a multi-state build without the shared quote still writes it."""
        for shared in (False, True):
            written: dict[tuple[str, str], object] = {}

            def put(sheet: str, address: str, value: object, style: str) -> None:
                """Keep each authored cell."""
                written[sheet, address] = value

            flags = dict(with_state_filing=True, with_state_catalog=True, with_oregon_preview=True) if shared else {}
            tax_policy.configure_workbook_state_policy(put, with_single_filing_profile=True,
                                                      with_multi_state_policy=True, with_shared_quote=shared, **flags)
            with self.subTest(shared=shared):
                self.assertIn((state_tax_table.SHEET, state_tax_table.INDEX_CELL), written)
                rows = state_tax_table.row_numbers()
                self.assertIn((state_tax_table.SHEET, f'{state_tax_table.SELECTED}{rows["Surtax rate"]}'), written)

    def test_states_without_a_quote_are_named(self) -> None:
        """Every dispatch state now has a quote, so no state is named as unquoted."""
        self.assertEqual(tax_policy.unquoted_states(MULTI), ())
        self.assertEqual(tax_policy.unquoted_states(tax_policy.StateQuoteBuild()), ())

    def test_the_index_matches_case_and_refuses_unknown_states(self) -> None:
        """The index uses EXACT for every listed state and ends in #N/A, never in a zero-tax state."""
        index = state_quote_slots.jurisdiction_index('S')
        for position, state in enumerate(state_quote_slots.DISPATCH_ORDER, 1):
            self.assertIn(f'IF(EXACT(S,"{state}"),{position},', index)
        self.assertTrue(index.endswith('NA()' + ')' * len(state_quote_slots.DISPATCH_ORDER)))
        self.assertNotIn('MATCH', index)

    def test_slots_and_python_result_fields_are_one_list(self) -> None:
        """Every Python result field is a workbook slot or is named as posted elsewhere."""
        python = {field.name for field in fields(StateQuoteResult)}
        self.assertEqual(python, set(state_quote_slots.SLOTS) | set(state_quote_slots.NOT_SLOTTED))
        self.assertFalse(set(state_quote_slots.SLOTS) & set(state_quote_slots.NOT_SLOTTED))
        self.assertEqual(state_quote_slots.CONTRACT, CONTRACT)

    def test_a_different_selector_needs_its_own_index(self) -> None:
        """A row-level Oregon selector cannot silently dispatch on the Inputs jurisdiction."""
        oregon = OregonWorksheetInputs(2027, 'EXACT(A2,"OR")', lambda address: f'Schedule!{address}')
        with self.assertRaisesRegex(ValueError, 'needs its own state quote index'):
            tax_policy.state_quote_v1(tax_policy.StateQuoteInputs(cell, tax_policy.StateQuoteBuild(True, oregon=oregon)))
        quote = tax_policy.state_quote_v1(tax_policy.StateQuoteInputs(cell, tax_policy.StateQuoteBuild(
            True, oregon=oregon, index=state_quote_slots.jurisdiction_index('A2'))))
        self.assertTrue(quote['AT'].startswith('CHOOSE(IF(EXACT(A2,"CA"),1,'))

    def test_every_quoted_state_comes_from_the_registry(self) -> None:
        """In a preview build the registry is where a state joins the dispatch; its entry lands in its slot."""
        self.assertLessEqual(set(tax_policy.STATE_ENTRIES), set(state_quote_slots.DISPATCH_ORDER) - {'CA'})

        def priced(build: tax_policy.StateQuoteBuild, ref: object, p: object, single: str) -> dict[str, str]:
            """A stand-in quote that prices only income tax."""
            return {'AT': '7'}

        with patch.dict(tax_policy.STATE_ENTRIES, {'TX': priced}):
            quote = tax_policy.state_quote_v1(tax_policy.StateQuoteInputs(cell, tax_policy.StateQuoteBuild(
                True, kansas=kansas_facts())))
        for key, formula in quote.items():
            with self.subTest(key=key):
                by_state = dict(zip(state_quote_slots.DISPATCH_ORDER, choose_arguments(formula)[1:], strict=True))
                self.assertEqual(by_state['TX'], '7' if key == 'AT' else '0')

    def test_kansas_facts_fill_only_the_kansas_slots(self) -> None:
        """A build with Kansas facts prices KS taxable income and tax; other states keep their entries."""
        build = tax_policy.StateQuoteBuild(True, kansas=kansas_facts())
        quote = tax_policy.state_quote_v1(tax_policy.StateQuoteInputs(cell, build))
        california = tax_policy.state_quote_v1(tax_policy.StateQuoteInputs(cell))

        def p(key: str) -> str:
            """Resolve a key as the quote does."""
            return f'({cell(key)})'

        others = {code: entry(build, cell, p, f'{p("F")}="Single"')
                  for code, entry in tax_policy.STATE_ENTRIES.items() if code != 'KS'}
        for key in quote:
            with self.subTest(key=key):
                with_kansas = dict(zip(state_quote_slots.DISPATCH_ORDER, choose_arguments(quote[key])[1:], strict=True))
                self.assertEqual(with_kansas['KS'] != '0', key in ('AS', 'AT'))
                expected = {'CA': california[key], 'FL': '0', 'TX': '0'} | {
                    code: (formulas or {}).get(key, '0') for code, formulas in others.items()}
                self.assertEqual({code: entry for code, entry in with_kansas.items() if code != 'KS'}, expected)

    def test_long_or_deep_formulas_are_refused(self) -> None:
        """The compiler stops at 6,000 characters or 64 nested levels, below Excel's limits."""
        state_quote_slots.check_formula_limits('AT', '1+' * 2_999 + '1')
        with self.assertRaisesRegex(ValueError, '6,001 characters'):
            state_quote_slots.check_formula_limits('AT', '1+' * 3_000 + '1')
        state_quote_slots.check_formula_limits('AT', 'ABS(' * 64 + '1' + ')' * 64)
        with self.assertRaisesRegex(ValueError, 'nests 65 levels'):
            state_quote_slots.check_formula_limits('AT', 'ABS(' * 65 + '1' + ')' * 65)

    def test_the_written_cell_formula_is_checked(self) -> None:
        """The limits apply to each candidate cell as written, after its probe and stage guards.

        A table-read quote's return steps are held to 1,500 characters and the year's amounts
        to 400; the compiler applies the check in every build mode.
        """
        checked, _ = release_compile()
        self.assertIn('AT', {key for key, _, _ in checked})
        self.assertEqual({key for key, _, _ in checked if key in state_rules.AMOUNTS}, set(state_rules.AMOUNTS))
        for key, formula, limit in checked:
            with self.subTest(key=key):
                self.assertTrue(formula.startswith('=IF('), formula[:80])
                if key in state_rules.AMOUNTS:
                    self.assertEqual(limit, state_quote_slots.MAX_AMOUNT_LENGTH)
                    continue
                self.assertIn('ROW()<>', formula)
                # A step reads the year amounts (column CD) exactly where its quote reads the table.
                table = key in state_quote_slots.STEP_KEYS and '$CD$' in formula
                self.assertEqual(limit, state_quote_slots.MAX_STEP_LENGTH if table else 6_000)
        self.assertIn(state_quote_slots.MAX_STEP_LENGTH, {limit for _, _, limit in checked})
        with self.assertRaisesRegex(ValueError, '1,501 characters'):
            state_quote_slots.check_formula_limits('AT', '1+' * 750 + '1', state_quote_slots.MAX_STEP_LENGTH)

    def test_release_state_slots_hold_no_state_amounts(self) -> None:
        """Every table-read state slot the release compiles holds only 0, 1, 2, 100 and years.

        California's capital carry slots are left out: they keep the federal capital loss
        limit. Preview builds (Kansas or Oregon worksheet facts) keep their own entries.
        """
        _, quotes = release_compile()
        self.assertTrue(quotes)
        number = re.compile(r'(?<![A-Za-z_$\d.])\d+(\.\d+)?([Ee][+-]?\d+)?')
        reference = re.compile(r"('[^']+'|[A-Za-z_]+)!\$?[A-Z]{1,3}\$?\d+(:\$?[A-Z]{1,3}\$?\d+)?")
        literals = {(key, match[0]) for quote in quotes for key in ('CaAgi', 'AS', 'AT', 'CaExemptionCredit')
                    for match in number.finditer(reference.sub('', quote[key]))}
        for key, literal in literals:
            with self.subTest(key=key, literal=literal):
                value = float(literal)
                self.assertTrue(value in (0, 1, 2, 100) or (value.is_integer() and 2000 <= value <= 2200))


@cache
def release_compile() -> tuple[list[tuple[str, str, int]], list[dict[str, str]]]:
    """Compile the release plan once; return each checked candidate formula and each table-read quote."""
    checked: list[tuple[str, str, int]] = []
    quotes: list[dict[str, str]] = []
    limits, table_quote = state_quote_slots.check_formula_limits, tax_policy._table_quote

    def record(key: str, formula: str, limit: int = state_quote_slots.MAX_FORMULA_LENGTH) -> None:
        """Keep each checked formula and its limit, then apply the real limits."""
        checked.append((key, formula, limit))
        limits(key, formula, limit)

    def kept(*args: Any) -> dict[str, str]:
        """Keep each table-read quote as authored."""
        quote = table_quote(*args)
        quotes.append(dict(quote))  # The caller pops the slots it places.
        return quote

    root = Path(__file__).resolve().parents[1]
    with TemporaryDirectory(prefix='state-quote-limits-') as folder:
        argv = ['model_plan.py', '--test-ordered-six-state-retirement-native-source',
                str(root / 'workbook' / 'build-template.xlsx'), str(Path(folder) / 'plan.json')]
        with (patch.object(sys, 'argv', argv), patch.object(state_quote_slots, 'check_formula_limits', record),
              patch.object(tax_policy, '_table_quote', kept)):
            model_plan.main()
    return checked, quotes


def kansas_facts() -> tax_policy.KansasWorksheetInputs:
    """Symbolic Kansas worksheet facts for a preview build."""
    return tax_policy.KansasWorksheetInputs(
        jurisdiction=tax_policy._STATE, policy_version='PV', full_year_residence='R', standard_deduction='SD',
        matching_capital_basis='B', supported_items='S', exempt_retirement='ER', us_obligation_interest='US',
        non_kansas_municipal_interest='MU', kpers_contributions='KP', planning_year=2027, with_state_columns=True)


def choose_arguments(formula: str) -> list[str]:
    """Split a top-level CHOOSE call into its arguments."""
    tokens = Tokenizer('=' + formula).items
    if tokens[0].value != 'CHOOSE(' or tokens[-1].value != ')':
        raise AssertionError(f'Not a CHOOSE slot: {formula[:80]}')
    arguments, current, depth = [], '', 0
    for token in tokens[1:-1]:
        if token.subtype == 'OPEN':
            depth += 1
        elif token.subtype == 'CLOSE':
            depth -= 1
        if depth == 0 and token.type == 'SEP' and token.subtype == 'ARG':
            arguments.append(current)
            current = ''
        else:
            current += token.value
    return [*arguments, current]
