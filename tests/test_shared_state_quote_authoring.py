"""Trace a state quote through the normal base and market worksheet compiler."""

from contextlib import closing
from os import environ, pathsep
from pathlib import Path
import re
from subprocess import run
import sys
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from openpyxl import load_workbook
from openpyxl.workbook import Workbook

from funding_search import detail_column, oregon_columns
import model_plan
from shared_cash_native_source import RETIREMENT_SOURCE_ONLY, require_retirement_source_bytes
from state_quote_slots import jurisdiction_index
import tax_policy

if TYPE_CHECKING:
    from tax_policy import StateQuoteInputs


ROOT = Path(__file__).resolve().parents[1]
OPTION = '--test-ordered-six-state-retirement-native-source'
QUOTES = {'AS': ('AS', 'W'), 'AT': ('AT', 'X'), 'ClosingCaLoss': ('BY', 'AG')}
OREGON_FEDERAL = 'OregonFederal'


def compile_with_quote_probe() -> None:
    """Run the normal authoring entry point in an isolated compiler process."""
    quote = tax_policy.state_quote_v1

    def with_probe(inputs: 'StateQuoteInputs') -> dict[str, str]:
        """Mark the real quote with numeric no-ops that survive authoring."""
        formulas = quote(inputs)
        return formulas | {
            field: f'({formulas[field]})+N("shared-state-quote-v1:{field}")'
            for field in (*QUOTES, OREGON_FEDERAL) if field in formulas
        }

    with patch.object(tax_policy, 'state_quote_v1', with_probe):
        model_plan.main()


class SharedStateQuoteAuthoringTests(TestCase):
    def test_selected_base_and_trial_use_the_state_quote(self) -> None:
        """The packaged formulas consume the same quote and localize its inputs."""
        with TemporaryDirectory(prefix='shared-state-quote-') as directory:
            root = Path(directory)
            template = ROOT / 'workbook' / 'build-template.xlsx'
            plan, authored, ready = (root / name for name in ('plan.json', 'draft.xlsx', 'ready.xlsx'))
            environment = {**environ, 'PYTHONPATH': pathsep.join(str(ROOT / folder) for folder in ('tools', 'tests'))}
            for args in (
                ('-c', 'from test_shared_state_quote_authoring import compile_with_quote_probe; '
                 'compile_with_quote_probe()', OPTION, template, plan),
                (ROOT / 'tools' / 'author_model.py', plan, authored),
                (ROOT / 'tools' / 'package_model.py', template, plan, authored, ready),
            ):
                result = run([sys.executable, *map(str, args)], cwd=ROOT, env=environment,
                             capture_output=True, text=True, timeout=180)
                self.assertEqual(result.returncode, 0, result.stderr)

            require_retirement_source_bytes(ready.read_bytes())
            with ZipFile(ready) as archive:
                self.assertNotIn('xl/vbaProject.bin', archive.namelist())

            with closing(load_workbook(ready, read_only=True)) as workbook:
                self.assertEqual(workbook['Market_Paths']['AL3'].value, RETIREMENT_SOURCE_ONLY)
                for prefix in ('', 'Trial_'):
                    with self.subTest(route=prefix or 'base'):
                        self.assert_selected_quote(workbook, prefix)
                        self.assert_dated_oregon_quote(workbook, prefix)

    def assert_dated_oregon_quote(self, workbook: Workbook, prefix: str) -> None:
        """Trace the current Oregon federal subtraction into the same row's tax."""
        funding = workbook[f'{prefix}Funding_Calc']
        selected = model_plan.group(6) + model_plan.STEPS - 1
        # Resolve quote keys to physical columns, including the audit offset.
        columns = oregon_columns(tax_policy)
        federal_column = detail_column(columns[OREGON_FEDERAL])
        quote = funding[f'{federal_column}{selected}'].value
        self.assertIn(f'N("shared-state-quote-v1:{OREGON_FEDERAL}")', quote)
        self.assertIn('"OR"', quote)
        dependencies = (
            ('AT', 'OregonGross'), ('OregonGross', 'AS'),
            ('AS', 'OregonSubtraction'), ('OregonSubtraction', OREGON_FEDERAL),
        )
        for consumer, source in dependencies:
            with self.subTest(consumer=consumer, source=source):
                cell = f'{detail_column(columns[consumer])}{selected}'
                reference = f'{detail_column(columns[source])}{selected}'
                self.assertRegex(funding[cell].value, rf'\b{reference}\b')

    def assert_selected_quote(self, workbook: Workbook, prefix: str) -> None:
        """Trace the selected formulas, including the next-year carry reference."""
        funding = workbook[f'{prefix}Funding_Calc']
        projection = workbook[f'{prefix}Projection']
        selected = model_plan.group(6) + model_plan.STEPS - 1
        next_selected = model_plan.group(7) + model_plan.STEPS - 1
        for field, (projection_col, funding_col) in QUOTES.items():
            with self.subTest(quote=field):
                self.assertIn(f'{funding.title}!${funding_col}${selected}', projection[f'{projection_col}6'].value)
                self.assertIn(f'N("shared-state-quote-v1:{field}")', funding[f'{funding_col}{selected}'].value)

        self.assertIn(f'{funding.title}!$Y${selected}', projection['AV6'].value)
        total = funding[f'Y{selected}'].value
        self.assertRegex(total, rf'\bX{selected}\b')
        self.assertIn(f'{projection.title}!$AV$6', workbook[f'{prefix}Cash_Flow']['M6'].value)

        state_source = funding['BE3'].value.replace("'", '')
        self.assertEqual(state_source, f'={prefix}Inputs!$B$136')
        # Every quote slot matches the localized jurisdiction exactly and dispatches on it.
        for field, (_, funding_col) in QUOTES.items():
            with self.subTest(slot=field):
                self.assertIn(f'CHOOSE({jurisdiction_index("$BE$3")},', funding[f'{funding_col}{selected}'].value)
        carry = funding[f'AG{next_selected}'].value
        parameter_cells = {address.replace('$', '') for address in re.findall(r'\$BE\$\d+', carry)}
        inputs = {funding[address].value.replace("'", '') for address in parameter_cells}
        self.assertIn(f'={projection.title}!$BY$6', inputs)
