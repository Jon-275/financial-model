"""Keep the workbook's state quote within one candidate calculation."""

from unittest import TestCase
from unittest.mock import patch

import tax_policy


def cell(key: str) -> str:
    """Give each candidate field a distinct symbolic reference."""
    return f'Ref_{key}'


class StateQuoteContractTests(TestCase):
    def test_candidate_authoring_uses_the_versioned_state_quote(self) -> None:
        """Pass exact candidate references through the normal tax calculation."""
        state_fields = {'AS': '123', 'AT': '456', 'ClosingCaLoss': '789'}
        authored = tax_policy.state_quote_v1(tax_policy.StateQuoteInputs(cell, with_multi_state_policy=True))
        with patch.object(tax_policy, 'state_quote_v1', return_value=authored | state_fields) as quote:
            formulas = tax_policy.candidate_formulas(cell, with_multi_state_policy=True)

        quote.assert_called_once()
        request = quote.call_args.args[0]
        self.assertEqual(request.ref('OpeningCaLoss'), 'Ref_OpeningCaLoss')
        self.assertEqual(request.ref('AK'), 'Ref_AK')
        self.assertTrue(request.with_multi_state_policy)
        self.assertEqual({key: formulas[key] for key in state_fields}, state_fields)
        self.assertIn('(Ref_AT)', formulas['AV'])

    def test_inactive_california_does_not_price_tax_or_carry(self) -> None:
        """Guard all California amounts in the common live workbook."""
        quote = tax_policy.state_quote_v1(tax_policy.StateQuoteInputs(cell, with_multi_state_policy=True))

        self.assertEqual(set(quote), {'AS', 'AT', 'CaCapitalIncome', 'ClosingCaLoss', 'CaAgi', 'CaExemptionCredit'})
        for key, formula in quote.items():
            with self.subTest(key=key):
                self.assertTrue(formula.startswith('IF(EXACT(Inputs!$B$136,"CA"),'))
                self.assertTrue(formula.endswith(',0)'))
        self.assertIn('(Ref_AE)', quote['ClosingCaLoss'])
        self.assertIn('(Ref_OpeningCaLoss)', quote['ClosingCaLoss'])
        self.assertIn('(Ref_AK)', quote['CaExemptionCredit'])
