"""The shared native Kansas workbook names its state quote contract once, checks it and records it."""

from __future__ import annotations

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import model_plan
import state_quote_slots

ROOT = Path(__file__).resolve().parents[1]
OPTION = '--test-ordered-five-state-invested-native'
IDENTITY = f'Tax_Tables!$B${state_quote_slots.IDENTITY_CELL[1:]}'


class StateQuoteIdentityTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Compile the shared native Kansas plan once."""
        with TemporaryDirectory(prefix='state-quote-identity-') as folder:
            plan = Path(folder) / 'plan.json'
            argv = ['model_plan.py', OPTION, str(ROOT / 'workbook' / 'build-template.xlsx'), str(plan)]
            with patch.object(sys, 'argv', argv):
                model_plan.main()
            cls.cells = json.loads(plan.read_text())['cells']

    def test_the_contract_is_one_literal_cell(self) -> None:
        """Tax_Tables states the contract the candidate formulas were authored for."""
        tables = self.cells['Tax_Tables']
        self.assertEqual(tables[state_quote_slots.IDENTITY_LABEL_CELL], state_quote_slots.IDENTITY_LABEL)
        self.assertEqual(tables[state_quote_slots.IDENTITY_CELL], state_quote_slots.CONTRACT)

    def test_the_input_gate_refuses_another_contract(self) -> None:
        """Inputs!B129 stops the model unless the cell holds this contract as a literal."""
        gate = self.cells['Inputs']['B129']
        self.assertIn(f'NOT(_xlfn.ISFORMULA({IDENTITY}))', gate)
        self.assertIn(f'EXACT({IDENTITY},"{state_quote_slots.CONTRACT}")', gate)

    def test_the_assumption_record_includes_the_contract(self) -> None:
        """A market run captured under another contract no longer matches Market_Paths!BB3."""
        market = self.cells['Market_Paths']
        rows = [row for row in range(5, 1_000) if market.get(f'BA{row}') == state_quote_slots.IDENTITY_LABEL]
        self.assertEqual(len(rows), 1)
        self.assertIn(IDENTITY, market[f'BB{rows[0]}'])
        segment = next(row for row in range(5, 1_000)
                       if f'BC{rows[0]}' in market.get(f'BD{row}', '').lstrip('=').split('&'))
        self.assertIn(f'BD{segment}', market['BB3'])
