"""The plain catalog runner admits every state of the shared state tax table and no other."""

import json
import re
import unittest
from pathlib import Path
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
from unittest.mock import patch

from filing_risk_identity import FilingRiskIdentity
from package_macro import SOURCE
from risk_engine import scenario
from risk_engine.scenario import ScenarioError, require_engine_state
import state_catalog
from state_filing import BATCH_STATUS_FORMULA
from state_policy_runner import state_policy_runner_source
import state_tax_table
import tax_policy
from test_native_filing_risk_worksheet import WorksheetPlan


ROOT = Path(__file__).resolve().parents[1]


def runner() -> str:
    """Return the plain catalog runner as package_macro builds it for the release."""
    return state_policy_runner_source(SOURCE.read_text(encoding='ascii'), with_state_catalog=True)


def constant(code: str, name: str) -> str:
    """Read one generated VBA constant's literal text."""
    found = re.search(rf'^Private Const {name} As (?:String|Long) = "?(.*?)"?$', code, re.MULTILINE)
    if found is None:
        raise AssertionError(f'{name} is not declared.')
    return found.group(1).replace('""', '"')


def tables() -> dict[str, object]:
    """Author the catalog's Tax_Tables cells: its markers and the shared state tax table."""
    plan = WorksheetPlan()
    tax_policy.configure_workbook_state_policy(plan.put, with_single_filing_profile=True, with_multi_state_policy=True,
                                               with_state_filing=True, with_state_catalog=True)
    return dict(plan.cells['Tax_Tables'])


class TableRunner:
    """Follow the runner's catalog checks over authored cells, as its VBA does."""

    def __init__(self, code: str, cells: dict[str, object]) -> None:
        """Read the constants the runner was generated with."""
        self.cells = cells
        self.count = int(constant(code, 'STATE_CATALOG_COUNT'))
        self.head = constant(code, 'STATE_CATALOG_HEAD')
        self.header = int(constant(code, 'STATE_TABLE_HEADER_ROW'))
        self.versions = int(constant(code, 'STATE_TABLE_VERSION_ROW'))
        first = int(constant(code, 'STATE_TABLE_FIRST_COLUMN'))
        self.columns = [chr(ord('A') + first - 1 + offset) for offset in range(self.count)]
        self.literals = re.findall(r'RequireStateLiteral tables\.Range\("(\w+)"\), "([^"]*)", STATE_CATALOG_ERROR', code)

    def require_catalog(self) -> None:
        """RequireStateCatalog: literal markers, the count and the joined table header."""
        for address, value in self.literals:
            if self.cells.get(address) != value:
                raise ValueError(f'Tax_Tables!{address}')
        if self.cells.get(state_catalog.COUNT_CELL) != self.count:
            raise ValueError('count')
        codes = [self.cells.get(f'{column}{self.header}') for column in self.columns]
        versions = [self.cells.get(f'{column}{self.versions}') for column in self.columns]
        if not all(isinstance(value, str) and value and not value.startswith('=') for value in (*codes, *versions)):
            raise ValueError('table text')
        if self.cells.get(state_catalog.STATES_CELL) != ','.join(codes):
            raise ValueError('states')

    def admits(self, jurisdiction: object) -> bool:
        """TableState: the selected code names one header cell exactly."""
        return any(isinstance(jurisdiction, str) and jurisdiction == self.cells.get(f'{column}{self.header}')
                   for column in self.columns)

    def suffix(self, jurisdiction: str) -> str:
        """StateCatalogSuffix: the record tail built from the table header and version row."""
        tail = ''.join(f't{self.cells[f"{column}{self.header}"]}|t{self.cells[f"{column}{self.versions}"]}|'
                       for column in self.columns)
        return f't{jurisdiction}|t{state_catalog.WORKBOOK_SCHEMA}|{self.head}{tail}'


class TableStateRunnerTests(unittest.TestCase):
    def setUp(self) -> None:
        """Build the runner and the authored table once per test."""
        self.code = runner()
        self.cells = tables()
        self.runner = TableRunner(self.code, self.cells)

    def test_runner_admits_each_table_state_with_the_record_the_workbook_writes(self) -> None:
        """Each of the six states passes the runner's checks and matches the Python record tail."""
        self.runner.require_catalog()
        identity = FilingRiskIdentity(1, 'Single', None, None, None, None)
        self.assertEqual(self.runner.count, len(state_tax_table.STATES))
        for state in state_tax_table.STATES:
            with self.subTest(state=state):
                self.assertTrue(self.runner.admits(state))
                self.assertTrue(identity.state_catalog_context_suffix(state).endswith(self.runner.suffix(state)))

    def test_runner_refuses_an_unknown_state_and_a_drifted_table(self) -> None:
        """A code outside the table header is refused, and the list cannot disagree with the header."""
        for unknown in ('NV', 'ks', 'CA ', '', None, 6):
            with self.subTest(unknown=unknown):
                self.assertFalse(self.runner.admits(unknown))
        for address, value in ((state_catalog.STATES_CELL, 'CA,FL,TX'), (state_catalog.COUNT_CELL, 3),
                               ('B270', 'state-policy-catalog-v1'), (state_tax_table.code_cell('MO'), '=G999'),
                               (state_tax_table.version_cell('OR'), None)):
            with self.subTest(address=address):
                changed = TableRunner(self.code, {**self.cells, address: value})
                with self.assertRaises(ValueError):
                    changed.require_catalog()

    def test_runner_names_no_state_and_uses_the_shared_batch_gate(self) -> None:
        """No state code, receipt sheet or per-state gate is written into the plain runner."""
        for name in ('"TX"', '"KS"', '"OR"', '"MO"', 'Receipt', 'STATE_TEXAS_JURISDICTION'):
            self.assertNotIn(name, self.code)
        self.assertEqual(constant(self.code, 'STATE_FILING_BATCH_GATE'), BATCH_STATUS_FORMULA)
        policy = self.code.split('Private Function ReadWorkbookStatePolicy', 1)[1].split('End Function', 1)[0]
        self.assertLess(policy.index('RequireStateCatalog tables'), policy.index('TableState(tables, jurisdiction)'))
        self.assertEqual(self.code.count('StateCatalogSuffix(book.Worksheets("Tax_Tables"), jurisdiction)'), 2)


class PythonReaderStateTests(unittest.TestCase):
    """The Python reader admits only the table states its annual model can price."""

    def test_reader_refuses_states_priced_by_the_workbook_alone(self) -> None:
        """Kansas, Oregon and Missouri stop at the state input with a desktop Excel message."""
        for policy in state_tax_table.TABLE_POLICIES:
            with self.subTest(state=policy.jurisdiction):
                if policy.jurisdiction in ('CA', 'FL', 'TX'):
                    self.assertEqual(require_engine_state(policy, 'Inputs!B136'), policy)
                else:
                    with self.assertRaisesRegex(ScenarioError, r'^Inputs!B136: Python analysis prices CA, FL, TX only'):
                        require_engine_state(policy, 'Inputs!B136')


class _Cell:
    """A saved cell: its value and openpyxl data type."""

    def __init__(self, value: object = None) -> None:
        self.value = value
        self.data_type = 'n'


class _Sheet(dict):
    """A sheet whose unset cells are empty."""

    def __missing__(self, address: str) -> _Cell:
        """Return an empty cell."""
        return _Cell()


class _Book:
    """The few cells the reader checks before it resolves the state policy."""

    def __init__(self) -> None:
        cells = {
            'Risk_Data': {'Z2': state_catalog.PREVIEW_SCHEMA},
            'Roth_Access': {'AP4': 'Roth net transfer'}, 'Healthcare': {'AF4': 'Healthcare paid from cash'},
            'Cash_Flow': {'AC4': 'ACA premium credit', 'AR4': 'Opening unpaid spending'},
            'Checks': {'M4': 'Taxable basis reconciliation'}, 'Inputs': {'A129': 'Tax inputs', 'B4': 1},
            'Tax_Tables': {'A230': 'PUBLISHED TAX-YEAR AMOUNTS'}, 'Projection': {'CF4': 'Taxable basis added'},
        }
        self.sheets = {name: _Sheet({address: _Cell(value) for address, value in values.items()})
                       for name, values in cells.items()}
        self.sheetnames = list(self.sheets)

    def __getitem__(self, name: str) -> _Sheet:
        """Return a sheet by name."""
        return self.sheets[name]


class CatalogPreviewReaderTests(unittest.TestCase):
    """The catalog preview reader also refuses a state the Python model cannot price."""

    def test_preview_reader_refuses_states_priced_by_the_workbook_alone(self) -> None:
        """A preview loaded with allow_state_filing_preview stops at the state input for KS, OR and MO."""
        for policy in state_tax_table.TABLE_POLICIES[3:]:
            with self.subTest(state=policy.jurisdiction), \
                    patch.object(scenario, '_state_pilot_policy', return_value=policy):
                with self.assertRaisesRegex(ScenarioError, r'^Inputs!B136: Python analysis prices CA, FL, TX only'):
                    scenario._read(_Book(), _Book(), 'fixture', allow_state_filing_preview=True)


class StateColumnHeaderTests(unittest.TestCase):
    """The release's state tax columns are named for no one state."""

    def test_release_plan_state_tax_headers_are_state_neutral(self) -> None:
        """A Kansas, Oregon or Missouri plan must not show California headers over its state tax."""
        with TemporaryDirectory(prefix='state-headers-') as folder:
            plan = Path(folder) / 'plan.json'
            run([executable, str(ROOT / 'tools' / 'model_plan.py'), '--test-ordered-state-catalog-runtime',
                 str(ROOT / 'workbook' / 'build-template.xlsx'), str(plan)], check=True, capture_output=True, text=True)
            cells = json.loads(plan.read_text())['cells']
        for sheet in ('Projection', 'Trial_Projection'):
            with self.subTest(sheet=sheet):
                self.assertEqual((cells[sheet]['AS4'], cells[sheet]['AT4']), ('State taxable income', 'State income tax'))


if __name__ == '__main__':
    unittest.main()
