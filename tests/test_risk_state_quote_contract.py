"""Keep the workbook's state quote within one candidate calculation."""

from dataclasses import fields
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
import tax_policy


MULTI = tax_policy.StateQuoteBuild(multi_state=True)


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

    def test_every_state_slot_dispatches_on_one_index(self) -> None:
        """Each state amount is CHOOSE(index, CA, FL, TX, KS, OR, MO); FL and TX are literal zeros.

        Kansas and Oregon need their facts: without them they are #N/A, never a zero tax.
        Missouri prices state AGI, taxable income and tax every year.
        """
        quote = tax_policy.state_quote_v1(tax_policy.StateQuoteInputs(cell, MULTI))

        self.assertEqual(set(quote), set(state_quote_slots.SLOTS.values()))
        for key, formula in quote.items():
            with self.subTest(key=key):
                index, *entries = choose_arguments(formula)
                self.assertEqual(index, tax_policy.STATE_INDEX)
                self.assertEqual(len(entries), len(state_quote_slots.DISPATCH_ORDER))
                by_state = dict(zip(state_quote_slots.DISPATCH_ORDER, entries, strict=True))
                self.assertEqual([by_state[state] for state in ('FL', 'TX')], ['0'] * 2)
                self.assertEqual([by_state[state] for state in ('KS', 'OR')], ['NA()'] * 2)
                self.assertEqual(by_state['MO'] == '0', key not in ('CaAgi', 'AS', 'AT'))
                self.assertNotIn('EXACT', by_state['CA'])
        self.assertIn('(Ref_AE)', quote['ClosingCaLoss'])
        self.assertIn('(Ref_OpeningCaLoss)', quote['ClosingCaLoss'])
        self.assertIn('(Ref_AK)', quote['CaExemptionCredit'])

    def test_states_without_a_quote_are_named(self) -> None:
        """Kansas and Oregon need their facts; a plain multi-state build names them as unquoted."""
        self.assertEqual(tax_policy.unquoted_states(MULTI), ('KS', 'OR'))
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
        """The registry is the one place a state joins the dispatch; its entry lands in that state's slot."""
        self.assertLessEqual(set(tax_policy.STATE_ENTRIES), set(state_quote_slots.DISPATCH_ORDER) - {'CA'})

        def priced(build: tax_policy.StateQuoteBuild, ref: object, p: object, single: str) -> dict[str, str]:
            """A stand-in quote that prices only income tax."""
            return {'AT': '7'}

        with patch.dict(tax_policy.STATE_ENTRIES, {'TX': priced}):
            quote = tax_policy.state_quote_v1(tax_policy.StateQuoteInputs(cell, MULTI))
        for key, formula in quote.items():
            with self.subTest(key=key):
                by_state = dict(zip(state_quote_slots.DISPATCH_ORDER, choose_arguments(formula)[1:], strict=True))
                self.assertEqual(by_state['TX'], '7' if key == 'AT' else '0')

    def test_kansas_facts_fill_only_the_kansas_slots(self) -> None:
        """A build with Kansas facts prices KS taxable income and tax; other states keep their entries."""
        kansas = tax_policy.KansasWorksheetInputs(
            jurisdiction=tax_policy._STATE, policy_version='PV', full_year_residence='R', standard_deduction='SD',
            matching_capital_basis='B', supported_items='S', exempt_retirement='ER', us_obligation_interest='US',
            non_kansas_municipal_interest='MU', kpers_contributions='KP', planning_year=2027, with_state_columns=True)
        plain = tax_policy.state_quote_v1(tax_policy.StateQuoteInputs(cell, MULTI))
        quote = tax_policy.state_quote_v1(tax_policy.StateQuoteInputs(
            cell, tax_policy.StateQuoteBuild(True, kansas=kansas)))
        for key in quote:
            with self.subTest(key=key):
                with_kansas = dict(zip(state_quote_slots.DISPATCH_ORDER, choose_arguments(quote[key])[1:], strict=True))
                without = dict(zip(state_quote_slots.DISPATCH_ORDER, choose_arguments(plain[key])[1:], strict=True))
                self.assertEqual(with_kansas['KS'] != '0', key in ('AS', 'AT'))
                self.assertEqual({k: v for k, v in with_kansas.items() if k != 'KS'},
                                 {k: v for k, v in without.items() if k != 'KS'})

    def test_long_or_deep_formulas_are_refused(self) -> None:
        """The compiler stops at 6,000 characters or 64 nested levels, below Excel's limits."""
        state_quote_slots.check_formula_limits('AT', '1+' * 2_999 + '1')
        with self.assertRaisesRegex(ValueError, '6,001 characters'):
            state_quote_slots.check_formula_limits('AT', '1+' * 3_000 + '1')
        state_quote_slots.check_formula_limits('AT', 'ABS(' * 64 + '1' + ')' * 64)
        with self.assertRaisesRegex(ValueError, 'nests 65 levels'):
            state_quote_slots.check_formula_limits('AT', 'ABS(' * 65 + '1' + ')' * 65)

    def test_the_written_cell_formula_is_checked(self) -> None:
        """The limits apply to each candidate cell as written, after its probe and stage guards."""
        checked: list[tuple[str, str]] = []
        limits = state_quote_slots.check_formula_limits

        def record(key: str, formula: str) -> None:
            """Keep each checked formula, then apply the real limits."""
            checked.append((key, formula))
            limits(key, formula)

        root = Path(__file__).resolve().parents[1]
        with TemporaryDirectory(prefix='state-quote-limits-') as folder:
            argv = ['model_plan.py', '--test-ordered-six-state-retirement-native-source',
                    str(root / 'workbook' / 'build-template.xlsx'), str(Path(folder) / 'plan.json')]
            with patch.object(sys, 'argv', argv), patch.object(state_quote_slots, 'check_formula_limits', record):
                model_plan.main()
        self.assertIn('AT', {key for key, _ in checked})
        for key, formula in checked:
            with self.subTest(key=key):
                self.assertTrue(formula.startswith('=IF('), formula[:80])
                self.assertIn('ROW()<>', formula)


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
