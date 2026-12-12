"""A quote that reads the shared state tax table refuses a plan without the whole table.

A missing or blank table cell reads as 0 in a spreadsheet, so a quote priced from an absent
or partial table would tax the selected state at 0 instead of failing. The compiler checks
the table before it writes the plan.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import state_tax_table
from state_tax_table import SHEET

ROOT = Path(__file__).resolve().parents[1]
# Compile one multi-state mode, whose quotes read the table, with the table writer switched off.
WITHOUT_TABLE = '''
import runpy, sys
import state_tax_table
state_tax_table.configure = lambda put: None
sys.argv = ['model_plan.py', *sys.argv[1:]]
runpy.run_path('tools/model_plan.py', run_name='__main__')
'''


def table() -> dict[str, dict[str, object]]:
    """Return the plan cells the table writer authors."""
    cells: dict[str, dict[str, object]] = {}

    def put(sheet: str, address: str, value: object, style: str) -> None:
        """Keep one authored cell."""
        del style
        cells.setdefault(sheet, {})[address] = value

    state_tax_table.configure(put)
    return cells


class StateTableRequiredTests(TestCase):
    def test_the_whole_table_is_accepted(self) -> None:
        """A plan holding every table cell as written passes."""
        state_tax_table.require(table())

    def test_a_missing_table_is_refused(self) -> None:
        """A plan without the table names how many of its cells are missing."""
        count = len(table()[SHEET])
        for cells in ({}, {SHEET: {}}):
            with self.subTest(cells=cells), self.assertRaisesRegex(ValueError, f'{count} of its {count} cells'):
                state_tax_table.require(cells)

    def test_a_missing_or_changed_cell_is_refused(self) -> None:
        """One blank rate, or one changed amount, is enough to refuse the plan."""
        rate = f'{state_tax_table.STATE_COLUMNS["CA"]}{state_tax_table.row_numbers()["Surtax rate"]}'
        for change in ('missing', 'changed'):
            cells = table()
            if change == 'missing':
                del cells[SHEET][rate]
            else:
                cells[SHEET][rate] = 0
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, f'1 of its .* {rate}'):
                state_tax_table.require(cells)

    def test_the_compiler_refuses_a_plan_without_the_table(self) -> None:
        """Compiling a multi-state plan whose table was never written fails and writes no plan."""
        with TemporaryDirectory() as directory:
            plan = Path(directory) / 'plan.json'
            environment = {**os.environ, 'PYTHONPATH': str(ROOT / 'tools')}
            result = subprocess.run(
                [sys.executable, '-W', 'ignore', '-c', WITHOUT_TABLE, '--test-multi-state-runtime',
                 'workbook/build-template.xlsx', str(plan)],
                cwd=ROOT, env=environment, capture_output=True, text=True, check=False)
            self.assertNotEqual(result.returncode, 0, result.stdout[-2000:])
            self.assertIn('read the shared state tax table', result.stderr)
            self.assertFalse(plan.exists())
