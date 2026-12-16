"""Check the engine skeleton's sources and its fixture workbook without Excel or LibreOffice.

Invariants held here:

1. Only ``EngineWriter.bas`` names the stored-context ranges, and only it assigns,
   clears or protects anything on a sheet (run-state invariant 3: nothing else can set
   ``current``).
2. A fault reaches ``RunEngine`` only from ``EngineTest_Run``, and no code calls
   ``EngineTest_Run``.
3. Every engine module starts with its own ``Attribute VB_Name``, passes the port-rule
   lint with zero findings, and packages beside the old runner: it uses no identifier the
   old runner spells in two casings.
4. The fixture workbook, the Python mirror of the stub kernel and the case list use the
   names and numbers the VBA sources declare.
5. The skeleton is in the fixture workbook only, never in the product workbook.
"""

from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, main

from openpyxl import load_workbook
from pyopenvba import ExcelFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import engine_state_cases as cases
from engine_fixture_workbook import (
    BLOCKS, LEDGERS, STATE_CELLS, STATE_SHEET, STORED_CONTEXTS, build_fixture, engine_version, stub_expected,
)
from package_macro import MODULE, SOURCE, verify_project
from vba_lint import FAULT_SEAM, FAULT_SEAM_TEST_ENTRY, _is_op, _name, _statements, lint_module, lint_project
from vba_modules import ENGINE, HARNESS, sources

TWO_CASINGS = ('count', 'column', 'hasformula', 'name', 'areas')
SHEET_CHANGES = ('clearcontents', 'clear', 'delete', 'insert', 'protect', 'unprotect', 'copy', 'cut', 'pastespecial',
                 'autofill', 'filldown', 'merge', 'sort', 'replace')
CELL_PROPERTIES = ('value2', 'value', 'formula', 'formula2', 'formular1c1', 'numberformat')


def constants(source: str) -> dict[str, str]:
    """Each ``Public Const`` of a module by name, as its source text."""
    return dict(re.findall(r'(?m)^Public Const (\w+) As \w+ = (.+)$', source))


def identifiers(source: str) -> set[str]:
    """Every identifier of a module, in lower case without a type suffix."""
    return {_name(token) for statement in _statements(source) for token in statement if token.kind == 'ident'}


def sheet_changes(source: str) -> list[int]:
    """The lines where a module assigns a cell property or calls a method that changes a sheet."""
    lines = []
    for statement in _statements(source):
        for index, token in enumerate(statement):
            after_dot = index > 0 and _is_op(statement[index - 1], '.')
            if after_dot and index > 1 and _name(statement[index - 2]) == 'err':
                continue  # Err.Clear clears the error object, not a sheet.
            assigned = index + 1 < len(statement) and _is_op(statement[index + 1], '=')
            if token.kind == 'ident' and after_dot and (
                    _name(token) in SHEET_CHANGES or (_name(token) in CELL_PROPERTIES and assigned)):
                lines.append(token.line)
    return lines


class Sources(TestCase):
    """The six engine sources as text."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.engine = sources(ENGINE)

    def test_the_six_modules_start_with_their_own_name(self) -> None:
        self.assertEqual([(module.name, module.kind) for module in ENGINE],
                         [('EngineTypes', 'kernel'), ('EngineInputs', 'kernel'), ('EngineKernel', 'kernel'),
                          ('EngineSheetRead', 'excel'), ('EngineRunner', 'excel'), ('EngineWriter', 'excel')])
        for name, source in self.engine.items():
            self.assertEqual(source.splitlines()[:2], [f'Attribute VB_Name = "{name}"', 'Option Explicit'])

    def test_the_lint_finds_nothing_alone_or_beside_the_old_runner(self) -> None:
        for module in ENGINE:
            self.assertEqual([str(finding) for finding in lint_module(module, self.engine[module.name])], [])
        together = {**self.engine, MODULE: SOURCE.read_text(encoding='ascii')}
        self.assertEqual([str(finding) for finding in lint_project(together) if finding.module != MODULE], [])
        self.assertEqual([str(finding) for finding in lint_project({**self.engine, **sources(HARNESS)})], [])

    def test_no_module_uses_an_identifier_the_old_runner_spells_two_ways(self) -> None:
        for name, source in self.engine.items():
            self.assertEqual(sorted(identifiers(source) & set(TWO_CASINGS)), [], name)

    def test_only_the_writer_names_the_stored_contexts(self) -> None:
        texts = {path: path.read_text(encoding='latin-1')
                 for path in (*(ROOT / 'tools' / 'vba').rglob('*.bas'), *(ROOT / 'tools' / 'vba').rglob('*.fragment'),
                              *(ROOT / 'tests').glob('*.bas'), *(ROOT / 'tests').glob('*.applescript'))}
        self.assertGreaterEqual(len(texts), 10)
        for stored in STORED_CONTEXTS:
            named = sorted(path.name for path, text in texts.items() if stored.lower() in text.lower())
            self.assertEqual(named, ['EngineWriter.bas'], stored)
        for path, text in texts.items():
            if path.name != 'EngineWriter.bas' and path.parent.name == 'engine':
                literals = re.findall(r'"([^"]*)"', text)
                self.assertEqual([literal for literal in literals
                                  if 'context' in literal.lower() and literal != 'Engine_LiveContext'
                                  and literal.lower().startswith('engine_')], [], path.name)

    def test_only_the_writer_changes_a_sheet(self) -> None:
        changed = {name: sheet_changes(source) for name, source in self.engine.items()}
        self.assertEqual({name: lines for name, lines in changed.items() if lines and name != 'EngineWriter'}, {})
        self.assertGreaterEqual(len(changed['EngineWriter']), 5)
        self.assertEqual(sheet_changes('Option Explicit\nSub A()\n    Range("A1").Value2 = 1\n    x.Clear\nEnd Sub\n'),
                         [3, 4])
        self.assertEqual(sheet_changes('Option Explicit\nSub A()\n    held = Range("A1").Value2\nEnd Sub\n'), [])

    def test_the_write_clears_the_stored_context_first_and_stores_the_new_one_last(self) -> None:
        # No end-state test can see this order: it matters only when Excel dies part way through a
        # write, and every injected fault is recovered. So the order is held in the source.
        writer = self.engine['EngineWriter']
        commit = writer[writer.index('Public Function EngineWriter_Commit('):]
        commit = commit[:commit.index('\nFailed:\n')]
        steps = [line.strip() for line in commit.splitlines()
                 if 'ClearContext' in line or '.Value2 =' in line or line.strip() == 'PrepareSheets']
        self.assertEqual(steps, ['PrepareSheets', 'ClearContext', 'LedgerArea(k).Value2 = ledgers(k)',
                                 'If HasContext() Then ContextArea().Value2 = context'])
        restore = writer[writer.index('Private Function RestorePrior('):writer.index('\nCouldNot:\n')]
        self.assertEqual([line.strip() for line in restore.splitlines() if '.Value2 =' in line],
                         ['LedgerArea(k).Value2 = mPrior(k)', 'If HasContext() Then ContextArea().Value2 = mPriorContext'])

    def test_a_fault_reaches_the_seam_only_from_the_test_entry_point(self) -> None:
        runner = self.engine['EngineRunner']
        self.assertEqual((FAULT_SEAM, FAULT_SEAM_TEST_ENTRY), ('RunEngine', 'EngineTest_Run'))
        self.assertIn('\nPrivate Sub RunEngine(ByVal faultStage As Long, ByVal faultCount As Long)\n', runner)
        self.assertEqual(runner.count('RunEngine 0, 0\n'), 3)
        self.assertEqual([name for name, source in self.engine.items() if 'runengine' in identifiers(source)],
                         ['EngineRunner'])
        self.assertEqual([name for name, source in {**self.engine, **sources(HARNESS)}.items()
                          if 'enginetest_run' in identifiers(source)], ['EngineRunner'])
        for entry in ('CalculatePlan', 'CalculateMarket', 'CancelCalculate', 'ViewPath'):
            self.assertIn(f'\nPublic Sub {entry}()\n', runner)
        faulty = runner.replace('RunEngine 0, 0\n', 'RunEngine 5, 1\n', 1)
        found = lint_project({**self.engine, 'EngineRunner': faulty})
        self.assertEqual([(finding.module, finding.rule) for finding in found], [('EngineRunner', 'fault-seam')])
        caller = self.engine['EngineWriter'] + "\n' Call the test entry.\nPublic Sub Sneak()\n    EngineTest_Run 5, 1\nEnd Sub\n"
        found = lint_project({**self.engine, 'EngineWriter': caller})
        self.assertEqual([(finding.module, finding.rule) for finding in found], [('EngineWriter', 'fault-seam')])

    def test_the_kernel_is_marked_as_a_stub_with_no_financial_rule(self) -> None:
        kernel = self.engine['EngineKernel']
        self.assertIn("' STUB kernel. It holds no financial rule.", kernel)
        self.assertEqual(sorted(re.findall(r'(?m)^Public (?:Sub|Function) (\w+)', kernel)),
                         ['EngineKernel_FillLedger', 'EngineKernel_PathTotal', 'EngineKernel_RunPath',
                          'EngineKernel_Seed', 'EngineKernel_ViewPath'])

    def test_the_python_side_uses_the_names_and_numbers_the_sources_declare(self) -> None:
        declared = constants(self.engine['EngineTypes'])
        self.assertEqual(declared['ENGINE_VERSION'], f'"{engine_version()}"')
        stages = {name: int(declared[f'ENGINE_FAULT_{name}'])
                  for name in ('READ', 'COMPUTE', 'CANCEL', 'REVIEW', 'WRITE', 'RESTORE')}
        self.assertEqual(stages, {'READ': cases.READ, 'COMPUTE': cases.COMPUTE, 'CANCEL': cases.CANCEL,
                                  'REVIEW': cases.REVIEW, 'WRITE': cases.WRITE, 'RESTORE': cases.RESTORE})
        self.assertEqual(int(declared['ENGINE_FAULT_RUN_STEP']), cases.MARKET)
        self.assertEqual(cases.VIEW, 2 * cases.MARKET)
        self.assertEqual(int(declared['ENGINE_LEDGER_TOTAL']), len(LEDGERS))
        self.assertEqual((int(declared['ENGINE_BASE_LAST']), cases.BASE_SHEETS, cases.MARKET_SHEETS), (8, 8, 2))
        writer = self.engine['EngineWriter']
        self.assertEqual(re.findall(r'LedgerLabel = "(\w+)"', writer), [ledger.name for ledger in LEDGERS])
        reader = self.engine['EngineSheetRead']
        self.assertEqual(re.findall(r'BlockTitle = "(\w+)"', reader), list(BLOCKS))
        self.assertEqual(int(declared['ENGINE_BLOCK_TOTAL']), len(BLOCKS))
        named = set(re.findall(r'"(Engine_[A-Za-z]+)"', writer + reader)) - {'Engine_In_', 'Engine_Out_'}
        self.assertEqual({name for name in named if not name.startswith(('Engine_Out_', 'Engine_In_'))},
                         set(STATE_CELLS) - {'Engine_Banner'})

    def test_every_stub_value_is_a_whole_number_a_save_keeps(self) -> None:
        for run_kind in (1, 2, 3):
            values = [value for value in stub_expected(run_kind).values() if value is not None]
            self.assertTrue(values)
            self.assertTrue(all(value == int(value) and abs(value) < 1e15 for value in values))
        self.assertEqual(len({key for run_kind in (1, 2, 3) for key in stub_expected(run_kind)}),
                         sum(ledger.rows * ledger.columns for ledger in LEDGERS))


class FixtureWorkbook(TestCase):
    """The packaged fixture workbook."""

    def test_the_fixture_holds_the_runner_and_the_six_engine_modules(self) -> None:
        with TemporaryDirectory() as scratch:
            packaged = build_fixture(Path(scratch) / 'build')
            verify_project(packaged, engine=True)
            with self.assertRaisesRegex(ValueError, 'unexpected records'):
                verify_project(packaged)
            with ExcelFile(packaged) as workbook:
                modules = dict(workbook.vba_modules())
            engine = sources(ENGINE)
            self.assertEqual({name for name in modules if not name.startswith(('Sheet', 'ThisWorkbook'))},
                             {MODULE, *engine})
            for name, source in engine.items():
                self.assertEqual(modules[name].splitlines(), source.splitlines())
            book = load_workbook(packaged, keep_vba=True)
            try:
                self.assertEqual(book[STATE_SHEET][STATE_CELLS['Engine_Version']].value, engine_version())
                self.assertEqual(set(book.defined_names),
                                 {*STATE_CELLS, *(ledger.name for ledger in LEDGERS), *(f'Engine_In_{name}' for name in BLOCKS)})
                self.assertTrue(all(sheet.protection.sheet for sheet in book.worksheets))
                for stored in STORED_CONTEXTS:
                    self.assertIsNone(book[STATE_SHEET][STATE_CELLS[stored]].value)
            finally:
                book.close()

    def test_the_product_workbook_holds_no_engine_module(self) -> None:
        with ExcelFile(ROOT / 'workbook' / 'retirement-model.xlsm') as workbook:
            modules = set(workbook.vba_modules())
        self.assertIn(MODULE, modules)
        self.assertEqual(sorted(name for name in modules if name.startswith(('Engine', 'Parity'))), [])


if __name__ == '__main__':
    main()
