"""Check the engine skeleton's sources and its fixture workbook without Excel or LibreOffice.

Invariants held here:

1. Only ``EngineWriter.bas`` names the stored-context ranges, and only it assigns,
   clears or protects anything on a sheet (run-state invariant 3: nothing else can set
   ``current``). No other engine module holds a range name in a text, whole or in parts,
   or reaches a range by another way; inside the Writer each change sits in a named
   procedure, and the write's steps are pinned statement by statement, so a helper, a
   dead branch or a moved line fails here.
2. A fault reaches ``RunEngine`` only from ``EngineTest_Run``, and no code calls
   ``EngineTest_Run``, by name or by a text.
6. The oracle of the state cases fails when it should: ``judge`` is fed evidence written
   out here, once passing and once for each thing it checks (outcome, protection,
   status, banner, context, cells, a typed input and its context segment, the report
   total), with no host involved. Every case fails for a cell changed on any sheet and for
   a changed protection setting in any of its copies, and a case that saves a copy no
   check compares whole is itself a failure.
7. Each kind of cell the sheet reader tells apart (``ENGINE_CELL_*``) has a branch and a
   marker of its own in the fixture's context formula, so two cells that read the same
   and load as different kinds never share a context (run-state invariant 3).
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
    BANNER_NONE, BANNER_STALE, BLOCKS, ENTRY_SHEET, FORMULA_CELL, FORMULA_IN_LEDGER, FORMULA_LEDGER, FORMULA_TEXT,
    LEDGERS, NEVER_CURRENT, NEVER_CURRENT_STATUS, RUN_BASE, RUN_MARKET, SEGMENT_BRANCHES, STATE_CELLS, STATE_SHEET,
    STORED_CONTEXTS, VARIANTS, Cells, Input, build_calculation_workbook, build_fixture, engine_version, input_cells,
    segment, segment_formula, stub_expected,
)
from package_macro import MODULE, SOURCE, verify_project
from vba_lint import FAULT_SEAM, FAULT_SEAM_TEST_ENTRY, Token, _is_op, _name, _statements, lint_module, lint_project
from vba_modules import ENGINE, HARNESS, sources

TWO_CASINGS = ('count', 'column', 'hasformula', 'name', 'areas')
SHEET_CHANGES = ('clearcontents', 'clear', 'delete', 'insert', 'protect', 'unprotect', 'copy', 'cut', 'pastespecial',
                 'autofill', 'filldown', 'merge', 'sort', 'replace')
CELL_PROPERTIES = ('value2', 'value', 'formula', 'formula2', 'formular1c1', 'numberformat')
# Functions that hand back a range: assigning to their result with no property writes the cells.
RANGE_MAKERS = ('enginesheetread_area', 'ledgerarea', 'contextarea', 'range', 'cells')
# Other ways to reach a sheet or to run code by a text. Only the sheet reader and the Writer may use the first group.
SHEET_ACCESS = ('enginesheetread_area', 'range', 'cells', 'names', 'thisworkbook', 'activeworkbook', 'worksheets',
                'sheets', 'activesheet', 'activecell', 'selection', 'workbooks')
BY_TEXT = ('callbyname', 'evaluate', 'executeexcel4macro', 'run', 'ontime', 'onkey')
BLOCK_OPENERS = ('for', 'do', 'while', 'select', 'with')
BLOCK_CLOSERS = ('next', 'loop', 'wend')


def constants(source: str) -> dict[str, str]:
    """Each ``Public Const`` of a module by name, as its source text."""
    return dict(re.findall(r'(?m)^Public Const (\w+) As \w+ = (.+)$', source))


def identifiers(source: str) -> set[str]:
    """Every identifier of a module, in lower case without a type suffix."""
    return {_name(token) for statement in _statements(source) for token in statement if token.kind == 'ident'}


def changes_in(statement: list[Token]) -> list[tuple[str, int]]:
    """Each change one statement makes to a sheet: the method or property, and its line."""
    found = []
    for index, token in enumerate(statement):
        after_dot = index > 0 and _is_op(statement[index - 1], '.')
        if after_dot and index > 1 and _name(statement[index - 2]) == 'err':
            continue  # Err.Clear clears the error object, not a sheet.
        assigned = index + 1 < len(statement) and _is_op(statement[index + 1], '=')
        if token.kind == 'ident' and after_dot and (
                _name(token) in SHEET_CHANGES or (_name(token) in CELL_PROPERTIES and assigned)):
            found.append((_name(token), token.line))
    # A range's default property: ``LedgerArea(k) = block`` writes the cells with no property named.
    start = 1 if statement and statement[0].lower in ('let', 'set') else 0
    if len(statement) > start + 1 and _name(statement[start]) in RANGE_MAKERS and _is_op(statement[start + 1], '('):
        depth = 0
        for index in range(start + 1, len(statement)):
            depth += _is_op(statement[index], '(') - _is_op(statement[index], ')')
            if depth == 0:
                if index + 1 < len(statement) and _is_op(statement[index + 1], '='):
                    found.append(('default property', statement[start].line))
                break
    return found


def sheet_changes(source: str) -> list[int]:
    """The lines where a module assigns a cell property or calls a method that changes a sheet."""
    return [line for statement in _statements(source) for _, line in changes_in(statement)]


def text_of(statement: list[Token]) -> str:
    """One statement as text, its tokens one space apart and each string in quotes."""
    return ' '.join(f'"{token.text}"' if token.kind == 'string' else token.text for token in statement)


def procedures(source: str) -> dict[str, list[tuple[list[Token], int]]]:
    """Each procedure's statements in order, each with how many blocks (If, For, Select, ...) enclose it."""
    found: dict[str, list[tuple[list[Token], int]]] = {}
    current: list[tuple[list[Token], int]] | None = None
    depth = 0
    for statement in _statements(source):
        words = [token.lower for token in statement]
        header = [index for index, word in enumerate(words[:3]) if word in ('sub', 'function')]
        if header and words[0] not in ('end', 'exit'):
            current = found.setdefault(statement[header[0] + 1].text, [])
            depth = 0
            continue
        if current is None:
            continue
        if words[:2] in (['end', 'sub'], ['end', 'function']):
            current = None
            continue
        if words[0] in BLOCK_CLOSERS or words[:2] in (['end', 'if'], ['end', 'select'], ['end', 'with']):
            depth -= 1
        current.append((statement, depth))
        if words[0] in BLOCK_OPENERS or (words[0] == 'if' and words[-1] == 'then'):
            depth += 1
    return found


def changes_by_procedure(source: str) -> dict[str, list[str]]:
    """The changes each procedure of a module makes to a sheet, in order. A procedure with none is left out."""
    found = {name: [change for statement, _ in body for change, _ in changes_in(statement)]
             for name, body in procedures(source).items()}
    return {name: changes for name, changes in found.items() if changes}


def changers(source: str) -> set[str]:
    """The procedures of a module that change a sheet, themselves or through a procedure they call."""
    bodies = procedures(source)
    found = set(changes_by_procedure(source))
    while True:
        more = {name for name, body in bodies.items()
                if any(_name(token) in {known.lower() for known in found} for statement, _ in body for token in statement
                       if token.kind == 'ident')} - found
        if not more:
            return found
        found |= more


def effects(source: str, procedure: str) -> list[tuple[str, int]]:
    """The statements of one procedure that change a sheet or call a procedure that does, with their depth."""
    known = {name.lower() for name in changers(source)} - {procedure.lower()}
    return [(text_of(statement), depth) for statement, depth in procedures(source)[procedure]
            if changes_in(statement) or any(token.kind == 'ident' and _name(token) in known for token in statement)]


def literals(source: str) -> list[str]:
    """Every text a module holds."""
    return [token.text for statement in _statements(source) for token in statement if token.kind == 'string']


class Sources(TestCase):
    """The six engine sources as text."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.engine = sources(ENGINE)

    def test_the_ten_modules_start_with_their_own_name(self) -> None:
        self.assertEqual([(module.name, module.kind) for module in ENGINE],
                         [('EngineTypes', 'kernel'), ('EngineFactFields', 'kernel'), ('EngineInputs', 'kernel'),
                          ('EnginePlan', 'kernel'), ('EngineFacts', 'kernel'), ('EnginePolicy', 'kernel'),
                          ('EngineKernel', 'kernel'),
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
        # A name built from parts: no other engine module holds any piece of an engine range name, or the
        # word "context" as a piece, except the names the sheet reader reads.
        reads = {'Engine_LiveContext', 'Engine_BaseStatus', 'Engine_MarketStatus', 'Engine_Version', 'Engine_In_'}
        for name, source in self.engine.items():
            pieces = {text for text in literals(source)
                      if text.lower().startswith('engine_') or (' ' not in text and 'context' in text.lower())}
            if name == 'EngineSheetRead':
                self.assertEqual(pieces, reads)
            elif name != 'EngineWriter':
                self.assertEqual(pieces, set(), name)
        concatenated = self.engine['EngineRunner'].replace(
            '    RequireReady\n', '    RequireReady\n    EngineSheetRead_Area("Engine_Base" & "Context") = context\n', 1)
        self.assertNotEqual(concatenated, self.engine['EngineRunner'])
        self.assertEqual({text for text in literals(concatenated) if ' ' not in text and 'context' in text.lower()},
                         {'Context'})
        self.assertEqual(len(sheet_changes(concatenated)), 1)

    def test_only_the_reader_and_the_writer_can_reach_a_sheet_and_nothing_runs_code_by_a_text(self) -> None:
        for name, source in self.engine.items():
            used = identifiers(source)
            if name not in ('EngineSheetRead', 'EngineWriter'):
                self.assertEqual(sorted(used & set(SHEET_ACCESS)), [], name)
            self.assertEqual(sorted(used & set(BY_TEXT)), [], name)
            self.assertEqual([text for text in literals(source)
                              if any(word in text.lower() for word in ('enginetest', 'runengine', 'enginewriter_'))],
                             [], name)
        self.assertEqual(sorted(identifiers(self.engine['EngineSheetRead']) & set(SHEET_ACCESS)),
                         ['enginesheetread_area', 'names', 'range', 'thisworkbook'])

    def test_only_the_writer_changes_a_sheet(self) -> None:
        changed = {name: sheet_changes(source) for name, source in self.engine.items()}
        self.assertEqual({name: lines for name, lines in changed.items() if lines and name != 'EngineWriter'}, {})
        self.assertGreaterEqual(len(changed['EngineWriter']), 5)
        self.assertEqual(sheet_changes('Option Explicit\nSub A()\n    Range("A1").Value2 = 1\n    x.Clear\nEnd Sub\n'),
                         [3, 4])
        self.assertEqual(sheet_changes('Option Explicit\nSub A()\n    held = Range("A1").Value2\nEnd Sub\n'), [])
        self.assertEqual(sheet_changes('Option Explicit\nSub A()\n    LedgerArea(k) = block\n    grid(k) = 1\n'
                                       '    Let Range("A1") = 2\nEnd Sub\n'), [3, 5])

    def test_each_change_to_a_sheet_sits_in_a_named_procedure_of_the_writer(self) -> None:
        # A helper that writes, clears or unprotects is a new entry here, so it cannot slip in before the clear.
        writer = self.engine['EngineWriter']
        self.assertEqual(changes_by_procedure(writer), {
            'ClearContext': ['clearcontents'],
            'ApplyProtection': ['protect', 'protect'],
            'PrepareSheet': ['unprotect'],
            'RestorePrior': ['clearcontents', 'value2', 'value2'],
            'EngineWriter_Commit': ['value2', 'value2'],
        })
        self.assertEqual(changers(writer), {'ClearContext', 'ApplyProtection', 'PrepareSheet', 'PrepareSheets',
                                            'RestoreSheets', 'RestorePrior', 'EngineWriter_Commit'})

    def test_the_write_clears_the_stored_context_first_and_stores_the_new_one_last(self) -> None:
        # The end-state case ``stopped-write-is-not-current`` shows the order through the ABANDON fault. This
        # holds it in the source as well: every statement of the write that changes a sheet, in order, each
        # whole and outside any block unless shown. A clear inside a dead branch, behind a helper or after a
        # write is another list.
        writer = self.engine['EngineWriter']
        self.assertEqual(effects(writer, 'EngineWriter_Commit'), [
            ('PrepareSheets', 0),
            ('ClearContext', 0),
            ('LedgerArea ( k ) . Value2 = ledgers ( k )', 1),
            ('If HasContext ( ) Then ContextArea ( ) . Value2 = context', 0),
            ('EngineWriter_Commit = RestoreSheets ( )', 0),
            ('If began And faultStage <> ENGINE_FAULT_ABANDON Then ended = RestorePrior ( faultStage )', 0),
            ('note = RestoreSheets ( )', 0),
        ])
        self.assertEqual(effects(writer, 'RestorePrior'), [
            ('LedgerArea ( k ) . ClearContents', 1),
            ('LedgerArea ( k ) . Value2 = mPrior ( k )', 1),
            ('ClearContext', 1),
            ('If Not IsEmpty ( mPriorContext ) Then ContextArea ( ) . Value2 = mPriorContext', 1),
            ('ClearContext', 0),
        ])
        self.assertEqual([text_of(statement) for statement, _ in procedures(writer)['ClearContext']],
                         ['Dim stored As Range', 'If Not HasContext ( ) Then Exit Sub', 'Set stored = ContextArea ( )',
                          'stored . ClearContents'])
        dead = writer.replace('    began = True\n    ClearContext\n',
                              '    began = True\n    If False Then ClearContext\n', 1)
        self.assertEqual(effects(dead, 'EngineWriter_Commit')[1], ('If False Then ClearContext', 0))
        late = writer.replace('    began = True\n    ClearContext\n', '    began = True\n', 1).replace(
            '    If HasContext() Then ContextArea().Value2 = context\n',
            '    ClearContext\n    If HasContext() Then ContextArea().Value2 = context\n', 1)
        self.assertEqual([text for text, _ in effects(late, 'EngineWriter_Commit')][:3],
                         ['PrepareSheets', 'LedgerArea ( k ) . Value2 = ledgers ( k )', 'ClearContext'])
        helper = writer.replace('    PrepareSheets\n    began = True\n',
                                '    PrepareSheets\n    Sneak\n    began = True\n', 1) + (
            "\n' Write through a helper.\nPrivate Sub Sneak()\n    ContextArea().Value2 = \"x\"\nEnd Sub\n")
        self.assertEqual(effects(helper, 'EngineWriter_Commit')[1], ('Sneak', 0))
        self.assertEqual(changes_by_procedure(helper)['Sneak'], ['value2'])

    def test_a_request_is_claimed_before_it_replaces_the_running_one(self) -> None:
        runner = self.engine['EngineRunner']
        self.assertEqual([text_of(statement) for statement, _ in procedures(runner)['Claim']], [
            'If mRunning Then', 'mOutcome = ENGINE_OUTCOME_BUSY',
            'mMessage = "A calculation is already running. Use Cancel to stop it."', 'Exit Function', 'End If',
            'mRunning = True', 'mRequest = runKind', 'Claim = True'])
        assigned = [name for name, body in procedures(runner).items()
                    for statement, _ in body if text_of(statement).startswith('mRequest =')]
        self.assertEqual(assigned, ['Claim'])
        for entry, kind in (('CalculatePlan', 'ENGINE_RUN_BASE'), ('CalculateMarket', 'ENGINE_RUN_MARKET'),
                            ('ViewPath', 'ENGINE_RUN_VIEW')):
            self.assertEqual([text_of(statement) for statement, _ in procedures(runner)[entry]],
                             [f'If Claim ( {kind} ) Then RunEngine 0 , 0', 'Announce'])
        released = [text_of(statement) for statement, _ in procedures(runner)['RunEngine']]
        self.assertEqual(released[released.index('CleanExit'):],
                         ['CleanExit', 'On Error Resume Next', 'EngineWriter_Close', 'If saved Then',
                          'Application . Calculate', 'unrestored = RestoreExcelState ( )', 'If unrestored > 0 Then',
                          'mMessage = mMessage & " " & CStr ( unrestored ) & " Excel settings could not be restored."',
                          'End If', 'End If', 'mRunning = False', 'mCancelRequested = False', 'On Error GoTo 0'])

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
        # The Writer's fault parameters come from the seam's own, at its one call, and are never assigned.
        calls = [text_of(statement) for name, source in self.engine.items() for statement in _statements(source)
                 if 'enginewriter_commit' in {_name(token) for token in statement} and name != 'EngineWriter']
        self.assertEqual(calls, ['note = EngineWriter_Commit ( mRequest , ledgers , context , faultStage , faultCount )'])
        for name in ('EngineRunner', 'EngineWriter'):
            self.assertEqual([text_of(statement) for statement in _statements(self.engine[name])
                              if statement[0].lower in ('faultstage', 'faultcount')], [], name)
        faulty = runner.replace('RunEngine 0, 0\n', 'RunEngine 5, 1\n', 1)
        found = lint_project({**self.engine, 'EngineRunner': faulty})
        self.assertEqual([(finding.module, finding.rule) for finding in found], [('EngineRunner', 'fault-seam')])
        caller = self.engine['EngineWriter'] + "\n' Call the test entry.\nPublic Sub Sneak()\n    EngineTest_Run 5, 1\nEnd Sub\n"
        found = lint_project({**self.engine, 'EngineWriter': caller})
        self.assertEqual({(finding.module, finding.rule) for finding in found}, {('EngineWriter', 'fault-seam')})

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
                  for name in ('READ', 'COMPUTE', 'CANCEL', 'REVIEW', 'WRITE', 'RESTORE', 'BUSY', 'ABANDON')}
        self.assertEqual(stages, {'READ': cases.READ, 'COMPUTE': cases.COMPUTE, 'CANCEL': cases.CANCEL,
                                  'REVIEW': cases.REVIEW, 'WRITE': cases.WRITE, 'RESTORE': cases.RESTORE,
                                  'BUSY': cases.BUSY, 'ABANDON': cases.ABANDON})
        self.assertEqual(sorted(stages.values()), list(range(1, 9)))
        self.assertEqual({name: int(declared[f'ENGINE_RUN_{name}']) for name in ('BASE', 'MARKET', 'VIEW')},
                         {'BASE': cases.BUTTONS['CalculatePlan'], 'MARKET': cases.BUTTONS['CalculateMarket'],
                          'VIEW': cases.BUTTONS['ViewPath']})
        start, end = cases.undetailed_note(RUN_BASE).split('9')
        self.assertLessEqual({start, end}, set(literals(self.engine['EngineWriter'])))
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

    def test_each_kind_of_cell_the_reader_loads_has_its_own_branch_of_the_context_formula(self) -> None:
        kinds = {name for name in constants(self.engine['EngineTypes']) if name.startswith('ENGINE_CELL_')}
        self.assertEqual(len(kinds), 4)
        self.assertEqual({kind for _, kind, _, _ in SEGMENT_BRANCHES}, kinds)
        self.assertEqual(len({marker for _, _, marker, _ in SEGMENT_BRANCHES}), len(kinds))
        self.assertTrue(all(len(marker) == 1 for _, _, marker, _ in SEGMENT_BRANCHES))
        # The reader: a calculation error is refused first, then one case for each kind and no other.
        body = [text_of(statement) for statement, _ in procedures(self.engine['EngineSheetRead'])['LoadCell']]
        self.assertTrue(body[0].startswith('If IsError ( held ) Then Refuse'), body[0])
        self.assertEqual([line for line in body if line.startswith('Case')],
                         ['Case vbEmpty', 'Case vbDouble', 'Case vbString', 'Case vbBoolean', 'Case Else'])
        puts = dict(re.findall(r'(?s)Public Sub EngineInputs_(Put\w+)\(.*?mKind\(at\) = (ENGINE_CELL_\w+)',
                               self.engine['EngineInputs']))
        self.assertEqual(puts, {'PutNumber': 'ENGINE_CELL_NUMBER', 'PutText': 'ENGINE_CELL_TEXT',
                                'PutFlag': 'ENGINE_CELL_FLAG'})
        loads = {'vbEmpty': 'ENGINE_CELL_BLANK',
                 **{held: puts[put] for held, put in zip(('vbDouble', 'vbString', 'vbBoolean'), re.findall(
                     r'EngineInputs_(Put\w+) blockIndex', self.engine['EngineSheetRead']), strict=True)}}
        self.assertEqual(set(loads.values()), kinds)
        # The worksheet's test for what each VarType of Range.Value2 holds.
        tests = {'vbEmpty': 'ISBLANK', 'vbBoolean': 'ISLOGICAL', 'vbDouble': 'ISNUMBER', 'vbString': 'ISTEXT'}
        self.assertEqual({(tests[held], kind) for held, kind in loads.items()},
                         {(test, kind) for test, kind, _, _ in SEGMENT_BRANCHES})
        # The fixture: every driving input has the formula, and the formula has the branches, in order.
        with TemporaryDirectory() as scratch:
            book = load_workbook(build_calculation_workbook(Path(scratch) / 'plain.xlsx'))
            try:
                found = {cell.coordinate: cell.value for cell in book[ENTRY_SHEET]['C'][1:] if cell.value is not None}
            finally:
                book.close()
        driving = [cell for cell in input_cells() if cell != cases.VIEW_CELL]
        self.assertEqual(found, {f'C{cell[1:]}': segment_formula(cell) for cell in driving})
        self.assertEqual(len(found), 10)
        formula = segment_formula('B8')
        self.assertEqual(re.findall(r'IF\((IS[A-Z]+)\(B8\),"(.)"', formula),
                         [(test, marker) for test, _, marker, _ in SEGMENT_BRANCHES])
        self.assertEqual([test for test, _, _, _ in SEGMENT_BRANCHES], ['ISBLANK', 'ISLOGICAL', 'ISNUMBER', 'ISTEXT'])
        self.assertTrue(formula.endswith(',NA()))))&"|"'), formula)
        self.assertEqual(formula.count('IF(IS'), len(kinds))

    def test_values_that_read_the_same_as_different_kinds_never_share_a_context(self) -> None:
        # One displayed text, two kinds of cell: TRUE, FALSE, 1, 0, 5 and nothing at all.
        same_look: tuple[tuple[Input, Input], ...] = ((True, 'TRUE'), (False, 'FALSE'), (1.0, '1'), (0.0, '0'),
                                                      (5.0, '5'), (None, ''), (True, 1.0), (False, 0.0))
        for one, other in same_look:
            with self.subTest(one=one, other=other):
                self.assertNotEqual(cases.cell_kind(one), cases.cell_kind(other))
                self.assertNotEqual(segment(one), segment(other))
        self.assertEqual([segment(value) for value in (None, '', True, False, 'TRUE', 5.0, '5', -1.5)],
                         ['b|', 't0:|', 'l1|', 'l0|', 't4:TRUE|', 'n5.00000000000000E+00|', 't1:5|',
                          'n-1.50000000000000E+00|'])
        pool: tuple[Input, ...] = (None, '', True, False, 'TRUE', 'FALSE', 1.0, 0.0, '1', '0', 5.0, '5', 'a', 'a|ta',
                                   'a|t1:a', 'b', '|', 'l1', 'n5.00000000000000E+00')
        kinds = {cases.cell_kind(value) for value in pool}
        self.assertEqual(kinds, {'blank', 'text', 'logical value', 'number'})
        alike = [(one, other) for one in pool for other in pool
                 if (segment(one) == segment(other)) != (cases.cell_kind(one) == cases.cell_kind(other) and one == other)]
        self.assertEqual(alike, [])
        # A text cannot pass for the end of its segment and the start of the next: two cells in a row.
        joined: dict[str, tuple[Input, Input]] = {}
        for one in pool:
            for other in pool:
                self.assertNotIn(segment(one) + segment(other), joined)
                joined[segment(one) + segment(other)] = (one, other)
        # Known and named (UNTESTED): a number keeps 15 significant digits in the context.
        self.assertEqual(segment(62.0), segment(61.99999999999999))
        self.assertIn('numbers-past-fifteen-digits', cases.UNTESTED)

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

    def test_each_faulty_variant_differs_from_the_fixture_in_its_one_cell(self) -> None:
        self.assertEqual(VARIANTS, ('', NEVER_CURRENT, FORMULA_IN_LEDGER))
        with TemporaryDirectory() as scratch:
            read = {}
            for variant in VARIANTS:
                book = load_workbook(build_calculation_workbook(Path(scratch) / f'{variant or "standard"}.xlsx',
                                                                variant=variant))
                try:
                    read[variant] = {(sheet.title, cell.coordinate): cell.value
                                     for sheet in book.worksheets for row in sheet.iter_rows() for cell in row
                                     if cell.value is not None}
                finally:
                    book.close()
            with self.assertRaisesRegex(ValueError, 'Unknown fixture variant'):
                build_calculation_workbook(Path(scratch) / 'other.xlsx', variant='other')
        standard = read['']
        status = (STATE_SHEET, STATE_CELLS['Engine_BaseStatus'])
        self.assertEqual({key: value for key, value in read[NEVER_CURRENT].items() if standard.get(key) != value},
                         {status: NEVER_CURRENT_STATUS})
        self.assertNotIn('current', NEVER_CURRENT_STATUS)
        ledger = LEDGERS[FORMULA_LEDGER - 1]
        self.assertEqual({key: value for key, value in read[FORMULA_IN_LEDGER].items() if standard.get(key) != value},
                         {(ledger.sheet, FORMULA_CELL): FORMULA_TEXT})
        self.assertIn(FORMULA_CELL, [address for row in ledger.addresses() for address in row])
        self.assertEqual((ledger.index, ledger.run, ledger.name), (8, RUN_BASE, 'Engine_Out_Conversion_Detail'))
        self.assertEqual(set(read[NEVER_CURRENT]), set(standard))


LIVE = 'engine-context-v1|fictional|'
SHEETS = (ENTRY_SHEET, STATE_SHEET, *(ledger.sheet for ledger in LEDGERS))


def copy_of(base: str = 'none', market: str = 'none', *, runs: tuple[int, ...] = (),
            change: dict[tuple[str, str], object] | None = None) -> Cells:
    """The cells of one saved copy, written out here: the state for two statuses, and the ledgers of some runs."""
    banner = {'none': BANNER_NONE, 'stale': BANNER_STALE, 'current': ''}[base]
    stored = {'none': None, 'stale': 'engine-context-v1|older|', 'current': LIVE}
    state: dict[str, object] = {
        'Engine_Version': 'fictional', 'Engine_LiveContext': LIVE, 'Engine_BaseContext': stored[base],
        'Engine_MarketContext': stored[market], 'Engine_BaseStatus': base, 'Engine_MarketStatus': market,
        'Engine_Banner': banner}
    values: dict[tuple[str, str], object] = {(STATE_SHEET, STATE_CELLS[name]): value for name, value in state.items()}
    values[(ENTRY_SHEET, 'B3')] = 48250.75
    for kind in runs:
        values.update(stub_expected(kind))
    values.update(change or {})
    if cases.TOTAL not in values:
        values[cases.TOTAL] = sum(float(str(values.get(key) or 0.0)) for key in cases.PROJECTION)
    return {key: (value, None) for key, value in values.items() if value is not None}


def guarded(*labels: str) -> dict[str, dict[str, dict[str, str]]]:
    """Every sheet of every copy protected."""
    return {label: {sheet: {'sheet': '1'} for sheet in SHEETS} for label in labels}


class Oracle(TestCase):
    """``judge`` on evidence written out here: it passes what is right and fails each thing that is wrong."""

    def case(self, name: str) -> cases.Case:
        """One case of the list by its id."""
        return next(case for case in cases.CASES if case.id == name)

    def base(self, *, outcomes: list[str] | None = None, cells: dict[str, Cells] | None = None,
             protection: dict[str, dict[str, dict[str, str]]] | None = None, host: str = cases.EXCEL) -> cases.Evidence:
        """Evidence that passes ``base-success``, with some of its parts replaced."""
        return cases.Evidence(
            ['done|'] if outcomes is None else outcomes,
            {'before': copy_of(), 'after': copy_of('current', runs=(RUN_BASE,))} if cells is None else cells,
            guarded('before', 'after') if protection is None else protection, host)

    def failures(self, name: str, evidence: cases.Evidence) -> tuple[str, ...]:
        """The failures of one case on some evidence; the result must say failed exactly when there are any."""
        result = cases.judge(self.case(name), evidence)
        self.assertEqual(result.result, 'failed' if result.failures else 'passed')
        return result.failures

    def after(self, change: dict[tuple[str, str], object], base: str = 'current') -> dict[str, Cells]:
        """The two copies of ``base-success`` with cells of the second one changed."""
        return {'before': copy_of(), 'after': copy_of(base, runs=(RUN_BASE,), change=change)}

    def test_right_evidence_passes_and_every_cell_is_counted(self) -> None:
        result = cases.judge(self.case('base-success'), self.base())
        expected = stub_expected(RUN_BASE)
        self.assertEqual((result.result, result.failures, result.cells_differing), ('passed', (), 0))
        # The stub cells, then every other cell of the two copies but the state cells a base run changes:
        # the version, the live context and the one input written out above.
        self.assertEqual(len(expected), 130)
        self.assertEqual(result.cells_compared, 130 + 3)
        market = cases.Evidence(['done|', 'done|'], {'start': copy_of(), 'base': copy_of('current', runs=(RUN_BASE,)),
                                                    'after': copy_of('current', 'current', runs=(RUN_BASE, RUN_MARKET))},
                                guarded('start', 'base', 'after'))
        self.assertEqual(self.failures('market-success', market), ())

    def test_a_wrong_outcome_fails(self) -> None:
        for outcome in ('failed|Calculation stopped.', 'cancelled|', 'busy|', 'done', 'done|A note.', ''):
            with self.subTest(outcome):
                self.assertEqual(self.failures('base-success', self.base(outcomes=[outcome])),
                                 (f"run 1 ended {outcome!r}, expected exactly 'done|'",))
        self.assertEqual(self.failures('base-success', self.base(outcomes=[])),
                         ('0 outcomes for 1 runs', 'run 1 has no outcome, expected done'))
        self.assertEqual(self.failures('base-success', self.base(outcomes=['done|', 'done|'])), ('2 outcomes for 1 runs',))

    def test_done_must_carry_the_protection_note_in_libreoffice_and_nothing_in_excel(self) -> None:
        note = cases.undetailed_note(RUN_BASE)
        self.assertEqual(note, 'The detailed protection settings of 9 sheets could not be read, so they were '
                               'protected again without them.')
        self.assertEqual([cases.undetailed_note(kind).split(' sheets')[0][-1] for kind in (1, 2, 3)], ['9', '3', '1'])
        self.assertEqual(self.failures('base-success', self.base(outcomes=[f'done|{note}'], host=cases.LIBREOFFICE)), ())
        self.assertEqual(len(self.failures('base-success', self.base(host=cases.LIBREOFFICE))), 1)
        self.assertEqual(len(self.failures('base-success', self.base(outcomes=[f'done|{note}']))), 1)
        other = cases.undetailed_note(RUN_MARKET)
        self.assertEqual(len(self.failures('base-success', self.base(outcomes=[f'done|{other}'], host=cases.LIBREOFFICE))), 1)

    def test_a_failed_run_needs_its_status_each_phrase_and_no_forbidden_phrase(self) -> None:
        def ended(outcome: str) -> tuple[str, ...]:
            check = cases.Check(cases.Evidence([outcome], {}, {}))
            check.outcome(0, 'failed', 'the inputs changed', 'again', absent='restored')
            self.assertEqual(check.read, {0})
            return tuple(check.failures)

        self.assertEqual(ended('failed|the inputs changed, calculate again'), ())
        for outcome in ('done|the inputs changed again', 'failed|the inputs changed', 'failed|again',
                        'failed|the inputs changed again, restored', 'failedx|the inputs changed again'):
            with self.subTest(outcome):
                self.assertEqual(len(ended(outcome)), 1)

    def test_changed_or_missing_protection_fails(self) -> None:
        open_after = guarded('before', 'after')
        open_after['after']['Projection'] = {}
        self.assertEqual(self.failures('base-success', self.base(protection=open_after)),
                         ('sheet protection differs between before and after',
                          'after: 1 of 13 sheets are not protected: Projection'))
        other = guarded('before', 'after')
        other['after']['Projection'] = {'sheet': '1', 'formatCells': '0'}
        self.assertEqual(self.failures('base-success', self.base(protection=other)),
                         ('sheet protection differs between before and after',))
        bare = guarded('before', 'after')
        for label in bare:
            bare[label]['Checks'] = {}
        self.assertEqual(self.failures('base-success', self.base(protection=bare)),
                         ('before: 1 of 13 sheets are not protected: Checks',
                          'after: 1 of 13 sheets are not protected: Checks'))

    def test_a_wrong_status_fails(self) -> None:
        status = (STATE_SHEET, STATE_CELLS['Engine_BaseStatus'])
        self.assertEqual(self.failures('base-success', self.base(cells=self.after({status: 'stale'}))),
                         ("after shows the statuses 'stale' and 'none', expected 'current' and 'none'",))
        market = (STATE_SHEET, STATE_CELLS['Engine_MarketStatus'])
        self.assertEqual(self.failures('base-success', self.base(cells=self.after({market: 'current'}))),
                         ("after shows the statuses 'current' and 'current', expected 'current' and 'none'",))

    def test_a_wrong_banner_fails(self) -> None:
        banner = (STATE_SHEET, STATE_CELLS['Engine_Banner'])
        self.assertEqual(self.failures('base-success', self.base(cells=self.after({banner: BANNER_STALE}))),
                         (f"after shows the banner {BANNER_STALE!r}, expected None",))
        before = {'before': copy_of(change={banner: None}), 'after': copy_of('current', runs=(RUN_BASE,))}
        self.assertEqual(self.failures('base-success', self.base(cells=before)),
                         (f"before shows the banner None, expected {BANNER_NONE!r}",))

    def test_a_wrong_stored_context_fails(self) -> None:
        stored = (STATE_SHEET, STATE_CELLS['Engine_BaseContext'])
        self.assertEqual(self.failures('base-success', self.base(cells=self.after({stored: None}))),
                         ('after: status current with stored context None',
                          'after: current without a stored context equal to the live context'))
        self.assertEqual(self.failures('base-success', self.base(cells=self.after({stored: LIVE + 'x'}))),
                         ('after: current without a stored context equal to the live context',))
        before = {'before': copy_of(change={stored: LIVE}), 'after': copy_of('current', runs=(RUN_BASE,))}
        self.assertEqual(self.failures('base-success', self.base(cells=before)),
                         (f'before: status none with stored context {LIVE!r}',))
        batch = (STATE_SHEET, STATE_CELLS['Engine_MarketContext'])
        market = cases.Evidence(['done|', 'done|'], {
            'start': copy_of(), 'base': copy_of('current', runs=(RUN_BASE,)),
            'after': copy_of('current', 'current', runs=(RUN_BASE, RUN_MARKET), change={batch: LIVE + 'x'})},
            guarded('start', 'base', 'after'))
        self.assertEqual(self.failures('market-success', market),
                         ('after: a current batch without the stored context of the base result',))

    def test_a_wrong_cell_fails(self) -> None:
        first = next(iter(stub_expected(RUN_BASE)))
        found = cases.judge(self.case('base-success'), self.base(cells=self.after({first: 1.0})))
        self.assertEqual(found.failures, (f'1 of 130 cells of after are not the stub values: {first[0]}!{first[1]}=1.0',))
        self.assertEqual((found.result, found.cells_differing), ('failed', 1))
        self.assertEqual(len(self.failures('base-success', self.base(cells=self.after({first: None})))), 1)
        # A cell no run may touch: an input, a label, a ledger of another run.
        for stray in ((ENTRY_SHEET, 'B3'), ('Projection', 'A1'), ('Path_Ledger', 'B2'), (STATE_SHEET, 'B1')):
            with self.subTest(stray):
                found = cases.judge(self.case('base-success'), self.base(cells=self.after({stray: 7.0})))
                self.assertEqual(found.failures, (f'1 cells differ between before and after: {stray[0]}!{stray[1]}',))
                self.assertEqual(found.cells_differing, 1)

    def test_an_unread_outcome_or_a_missing_copy_fails(self) -> None:
        silent = cases.Case('silent', '3', (cases.save('before'), cases.run(), cases.save('after')),
                            lambda check: check.same('before', 'after'))
        evidence = cases.Evidence(['failed|'], {'before': copy_of(), 'after': copy_of()}, guarded('before', 'after'))
        self.assertEqual(cases.judge(silent, evidence).failures, ('the check read no outcome for runs [1]',))
        missing = self.base(cells={'before': copy_of()}, protection=guarded('before'))
        self.assertEqual(self.failures('base-success', missing), ("1 saved copies for 2 saves; missing: ['after']",))

    def test_a_copy_that_no_check_compares_whole_fails(self) -> None:
        steps = (cases.save('a'), cases.run(), cases.save('b'), cases.save('c'))
        evidence = cases.Evidence(['done|'], {label: copy_of() for label in 'abc'}, guarded(*'abc'))

        def failures(*pairs: tuple[str, str]) -> tuple[str, ...]:
            def check(found: cases.Check) -> None:
                found.outcome(0, 'done')
                for before, after in pairs:
                    found.same(before, after)
                # Reading a copy's state or some of its cells does not compare the copy.
                found.state('c', 'none', 'none')
                found.holds('c', {('Projection', 'B2'): None})
            return cases.judge(cases.Case('partly', '3', steps, check), evidence).failures

        self.assertEqual(failures(('a', 'b'), ('b', 'c')), ())
        self.assertEqual(failures(('a', 'b'), ('a', 'c')), ())
        self.assertEqual(failures(('a', 'b')), ('the check compared no other copy whole with: c',))
        self.assertEqual(failures(('a', 'c'), ('b', 'c')), ('the check compared no other copy whole with: b',))
        self.assertEqual(failures(('b', 'c')), ('the check compared no other copy whole with: a, b',))
        self.assertEqual(failures(), ('the check compared no other copy whole with: a, b, c',))
        # A later copy must be the later side of a comparison, and the first copy the earlier side.
        self.assertEqual(failures(('b', 'a'), ('b', 'c')), ('the check compared no other copy whole with: a, b',))

    def test_a_changed_cell_or_protection_setting_in_any_copy_fails_every_case(self) -> None:
        # Cells no case names: a label on a ledger, on the inputs and on the state, a ledger of another
        # run, and a sheet the fixture does not have.
        strays = (('Checks', 'A1'), (ENTRY_SHEET, 'A9'), (STATE_SHEET, 'A5'), ('Path_Ledger', 'A1'), ('Unlisted', 'B2'))
        copies = 0
        for case in cases.CASES:
            kinds = [cases.run_kind(step) for step in case.steps if cases.run_kind(step) is not None]
            labels = [str(step[1]) for step in case.steps if step[0] == 'save']

            def pairs(prefix: str, suffix: str, cells: dict[str, Cells],
                      protection: dict[str, dict[str, dict[str, str]]]) -> list[tuple[str, ...]]:
                """The two copies each matching failure names."""
                found = cases.judge(case, cases.Evidence(['done|'] * len(kinds), cells, protection)).failures
                return [tuple(failure[len(prefix):len(failure) - len(suffix)].split(' and '))
                        for failure in found if failure.startswith(prefix) and failure.endswith(suffix)]

            same = {label: copy_of() for label in labels}
            # Copies that are all alike differ nowhere, so each difference found below is the one made here.
            self.assertEqual([pair for pair in pairs('', '', same, guarded(*labels)) if 'differ' in pair[0]], [], case.id)
            for index, label in enumerate(labels):
                copies += 1
                # Changed in this copy alone; then in this copy and every later one, as a write that stays.
                # The first copy is saved before anything ran, so nothing can have written to it.
                for alone in (True, False) if index else (True,):
                    touched = [name for name in labels[index:] if name == label or not alone]
                    for stray in strays:
                        with self.subTest(case.id, copy=label, stray=stray, alone=alone):
                            cells = {name: copy_of(change={stray: 'stray'} if name in touched else None)
                                     for name in labels}
                            found = pairs('1 cells differ between ', f': {stray[0]}!{stray[1]}', cells, guarded(*labels))
                            self.assertTrue(any(label in pair for pair in found), found)
                            self.assertTrue(index == 0 or any(pair[1] == label for pair in found), found)
                    with self.subTest(case.id, copy=label, protection=True, alone=alone):
                        changed = guarded(*labels)
                        for name in touched:
                            changed[name]['Checks'] = {'sheet': '1', 'formatCells': '0'}
                        found = pairs('sheet protection differs between ', '', same, changed)
                        self.assertTrue(any(label in pair for pair in found), found)
                        self.assertTrue(index == 0 or any(pair[1] == label for pair in found), found)
        self.assertEqual(copies, sum(step[0] == 'save' for case in cases.CASES for step in case.steps))
        self.assertEqual(copies, 73)

    def test_a_logical_value_replaced_by_its_text_must_turn_the_result_stale(self) -> None:
        name = 'logical-value-replaced-by-its-text-turns-stale'
        flag, shown = (ENTRY_SHEET, cases.FLAG_CELL), (ENTRY_SHEET, 'C8')
        live, stored = (STATE_SHEET, STATE_CELLS['Engine_LiveContext']), (STATE_SHEET, STATE_CELLS['Engine_BaseContext'])
        logical: dict[tuple[str, str], object] = {flag: True, shown: 'l1|'}
        typed: dict[tuple[str, str], object] = {flag: 'TRUE', shown: 't4:TRUE|', live: LIVE + 'text|'}
        self.assertEqual(cases.TEXT_SEED, cases.OLD_SEED - 1)

        def failures(edited: Cells) -> tuple[str, ...]:
            copies = {'start': copy_of(change=logical), 'prior': copy_of('current', runs=(RUN_BASE,), change=logical),
                      'edited': edited,
                      'again': copy_of('current', change={**stub_expected(RUN_BASE, seed=cases.TEXT_SEED), **typed,
                                                          stored: LIVE + 'text|'})}
            return self.failures(name, cases.Evidence(['done|', 'done|'], copies, guarded(*copies)))

        self.assertEqual(failures(copy_of('stale', runs=(RUN_BASE,), change={**typed, stored: LIVE})), ())
        # The defect: the text shares the logical value's segment, so the context and the status stay as they were.
        shared = failures(copy_of('current', runs=(RUN_BASE,), change={flag: 'TRUE', shown: 'tTRUE|'}))
        self.assertEqual(shared[:2], ("edited: the context segment of B8 is 'tTRUE|', expected 't4:TRUE|'",
                                      "edited shows the statuses 'current' and 'none', expected 'stale' and 'none'"))
        # A host that reads the typed entry as the logical value again changes nothing, and the case says so.
        coerced = failures(copy_of('current', runs=(RUN_BASE,), change=logical))
        self.assertEqual(coerced[0], "edited: the input B8 holds the logical value True, expected the text 'TRUE'")
        self.assertIn("edited shows the statuses 'current' and 'none', expected 'stale' and 'none'", coerced)
        quoted = failures(copy_of('stale', runs=(RUN_BASE,), change={**typed, flag: "'TRUE", stored: LIVE}))
        self.assertEqual(quoted[0], "edited: the input B8 holds the text \"'TRUE\", expected the text 'TRUE'")

        # The number one is not the logical value, though Python calls them equal.
        number = cases.Check(cases.Evidence([], {'copy': {flag: (1, None), shown: ('l1|', None)}}, {}))
        number.input('copy', cases.FLAG_CELL, True)
        self.assertEqual(number.failures, ['copy: the input B8 holds the number 1, expected the logical value True'])
        self.assertEqual((number.compared, number.differing), (2, 1))

    def test_a_wrong_report_total_fails(self) -> None:
        self.assertEqual(self.failures('base-success', self.base(cells=self.after({cases.TOTAL: 1.0}))),
                         ('after shows the report total 1.0, expected 13209156.0',))
        self.assertEqual(sum(float(str(value)) for key, value in stub_expected(RUN_BASE).items()
                             if key[0] == 'Projection'), 13209156.0)

    def test_every_case_reads_every_outcome_and_names_a_known_invariant(self) -> None:
        self.assertEqual(len(cases.CASES), 18)
        self.assertEqual(len({case.id for case in cases.CASES}), 18)
        for case in cases.CASES:
            with self.subTest(case.id):
                kinds = [cases.run_kind(step) for step in case.steps if cases.run_kind(step) is not None]
                labels = [str(step[1]) for step in case.steps if step[0] == 'save']
                self.assertEqual(len(labels), len(set(labels)))
                # Every case saves a copy before anything runs, so its first run is compared too.
                self.assertEqual(case.steps[0][0], 'save')
                self.assertGreaterEqual(len(labels), 2)
                blank = cases.Evidence(['done|'] * len(kinds), {label: copy_of() for label in labels},
                                       guarded(*labels))
                found = cases.judge(case, blank)
                self.assertEqual(found.result, 'failed')
                self.assertFalse(any('read no outcome' in failure for failure in found.failures), found.failures)
                self.assertFalse(any('compared no other copy' in failure for failure in found.failures), found.failures)
                self.assertLessEqual(set(case.invariant.split(' and ')), {'1', '2', '3', '4', '6', '7', '8'})
                self.assertIn(case.variant, VARIANTS)
        self.assertEqual({case.variant for case in cases.CASES}, set(VARIANTS))
        self.assertEqual({part for case in cases.CASES for part in case.invariant.split(' and ')},
                         {'1', '2', '3', '4', '6', '7', '8'})

    def test_what_no_case_shows_is_named_and_counted(self) -> None:
        self.assertEqual(len(cases.UNTESTED), 16)
        self.assertTrue(all(reason.endswith('.') and len(reason) > 40 for reason in cases.UNTESTED.values()))


if __name__ == '__main__':
    main()
