"""Check the VBA port-rule lint with small fictional snippets.

Each rule has a snippet that passes and one that fails. A failing snippet must produce
findings for its own rule only, so a rule cannot hide behind another. The rule numbers
are those of docs/decisions/engine-architecture.md.
"""
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import vba_lint
from vba_lint import EXCLUDED, REVIEW_RULES, Finding, lint_module, lint_project, review_sites, undeclared_names
import vba_modules
from vba_modules import Kind, VbaModule

HEAD = 'Attribute VB_Name = "Sample"\nOption Explicit\n'


# A `Python:` value in the record's `module:qualname` form.
QUALNAME = re.compile(r'[A-Za-z_][\w.]*:[A-Za-z_][\w.]*')


def procedure_headers(source: str) -> list[list[str]]:
    """Return, for each procedure in one module, the text of the comment lines directly above it, top first.

    A comment line is one the lint reads as a comment with no code: an apostrophe or `Rem`
    line, with or without text. The walk stops at the first line with code or no comment.
    """
    lines = vba_lint._lines(source)
    headers: list[list[str]] = []
    for index, line in enumerate(lines):
        if not vba_lint.PROCEDURE_LINE.match(line.code):
            continue
        header: list[str] = []
        above = index - 1
        while above >= 0 and lines[above].comment is not None and not lines[above].code.strip():
            header.insert(0, (lines[above].comment or '').strip())
            above -= 1
        headers.append(header)
    return headers


def module(kind: Kind) -> VbaModule:
    """Name a fictional module of the given kind. The lint never reads its path."""
    return VbaModule('Sample', Path('Sample.bas'), kind)


def in_sub(body: str) -> str:
    """Wrap statements in a commented procedure of a module that starts correctly."""
    return f"{HEAD}\n' Run the sample.\nPublic Sub Sample()\n{body}\nEnd Sub\n"


def at_top(declarations: str) -> str:
    """Put declarations at module level."""
    return f'{HEAD}{declarations}\n'


def rules(kind: Kind, source: str) -> Counter[str]:
    """Count the findings of one module by rule."""
    return Counter(finding.rule for finding in lint_module(module(kind), source))


# rule, module kind, source that passes, source that fails, findings expected in the failing source
CASES: tuple[tuple[str, Kind, str, str, int], ...] = (
    ('1', 'kernel', at_top(''), "Attribute VB_Name = \"Sample\"\n' A comment only.\n", 1),
    ('1', 'excel', at_top('Private sampleCount As Long'), 'Private sampleCount As Long\nOption Explicit\n', 1),
    ('2', 'kernel', in_sub('Dim rate As Double, years As Long, known As Boolean, label As String'),
     in_sub('Dim rate As Variant, years As Integer, paid As Single, cash As Currency, sheet As Object'), 5),
    ('2', 'kernel', in_sub('Dim rate As Double'), in_sub('Dim rate, years As Long'), 1),
    ('2', 'kernel', at_top('Private Const LIMIT As Long = 3'), at_top('Private Const LIMIT = 3'), 1),
    ('2', 'kernel', at_top("' Add one.\nPrivate Function AddOne(ByVal years As Long) As Long\nEnd Function"),
     at_top("' Add one.\nPrivate Function AddOne(ByVal years)\nEnd Function"), 2),
    ('2', 'kernel', at_top('Private Type SampleYear\n    balance As Double\nEnd Type'),
     at_top('Private Type SampleYear\n    balance\nEnd Type'), 1),
    ('3', 'excel', in_sub('Dim top As Double\ntop = 2'),
     in_sub('Dim top As Double\ntop = Application.WorksheetFunction.Max(1, 2)'), 1),
    ('3', 'harness', at_top(''), at_top('Private Declare Function SampleTick Lib "sample" () As Long'), 1),
    ('3', 'excel', in_sub('Application.Calculate\nApplication.StatusBar = False'),
     in_sub('Dim top As Double\ntop = Application.Max(1, 2)\ntop = Application.Sum(top)'), 2),
    ('2', 'kernel', in_sub('Dim rate#, years&, label$'), in_sub('Dim paid As Byte, day As Date, cost As Decimal'), 3),
    ('2', 'kernel', in_sub('Dim rate As Double'), in_sub('Dim paid!, cash@, years%\npaid! = 1'), 4),
    ('2', 'kernel', in_sub('Dim rate As Double\nrate = CDbl(rate)'), in_sub('Dim rate As Double\nrate = CVar(rate)'), 1),
    ('2', 'excel', at_top('Private sampleDefault As Long'), at_top('DefInt A-Z\nDefDbl R'), 2),
    ('4', 'excel', in_sub('Dim word As Double'), in_sub('Dim word As LongLong'), 1),
    ('4', 'excel', in_sub('Dim word As Long\nword = CLng(word)'),
     in_sub('Dim word As LongPtr\nDim wide^\nword = CLngLng(1) + CLngPtr(1) + 5^'), 5),
    ('5', 'kernel', in_sub('Dim ms As Double, years As Long\nms = 1000# * -60\nms = (1000#) * 60\n'
                           'years = 30000& + 30000\nyears = 100 + 200\nms = 0.5 + 0.25 + 40000#'),
     in_sub('Dim ms As Double, years As Long\nms = 1000 * -60\nms = (1000) * 60\nms = 1000 * (60)\n'
            'years = 30000 + 30000\nms = 2000000000 + 2000000000&'), 5),
    ('9', 'kernel', in_sub('Dim cash As Double\ncash = cash + 1'),
     in_sub('Dim cash As Double\ncash = CCur(cash) + CSng(cash) + CByte(cash) + CDec(cash)'), 4),
    ('10', 'kernel', in_sub('Dim rate As Double\nrate = rate / 4 + 3 * rate / 8 + 1E+16 + 5E-1'),
     in_sub('Dim rate As Double\nrate = rate * (1 / 3)\nrate = rate * 5 / 1000\nrate = (1) / -3\nrate = 1E-1'), 4),
    ('10', 'excel', at_top('Private Const SAMPLE_RATE As Double = 0.03125'),
     at_top('Private Const SAMPLE_RATE As Double = 3 / 100'), 1),
    ('10', 'kernel', in_sub('Dim rate As Double\nrate = 16777217# + 3&'),
     in_sub('Dim rate As Double\nrate = 16777217!\nrate = 1@ / 3@'), 4),
    ('16', 'kernel', in_sub('Dim label As String\nlabel = "plan"'),
     in_sub('Dim label As String, cash As Double\nlabel = FormatNumber(cash, 2)\nlabel = FormatCurrency(cash)\n'
            'label = FormatPercent(cash)'), 3),
    ('20', 'kernel', in_sub('Dim paths() As Double, years As Long\nIf years > 0 Then ReDim paths(1 To years)\n'
                            'If years > 0 Then years = 1 Else ReDim paths(0 To years)\nStatic grid(1 To 3) As Double'),
     in_sub('Dim paths() As Double, years As Long\nIf years > 0 Then ReDim paths(years)\n'
            'If years > 0 Then years = 1 Else ReDim paths(years)\nStatic grid(3) As Double'), 3),
    ('22', 'excel', in_sub('Dim book As Workbook\nbook.Close'),
     in_sub('Dim folder As String\nfolder = VBA.Environ("SAMPLE_DIR")\nVBA.Kill folder\n'
            'folder = VBA.FileSystem.Dir(folder)\nfolder = Interaction.Environ("SAMPLE_DIR")'), 4),
    ('5', 'kernel', in_sub('Dim ms As Double, half As Long\nms = 1000# * 60\nms = CDbl(half) * 65536#\nms = 2 * ms\n'
                           'ms = 1.5 * 2\nms = ms * 60 \' not 1000 * 60\nDebugNote "1000 * 60"'),
     in_sub('Dim ms As Double\nms = 1000 * 60'), 1),
    ('5', 'excel', in_sub('Dim ms As Double\nms = 1000# * _\n    60'), in_sub('Dim ms As Double\nms = 1000 * _\n    60&'), 1),
    ('6', 'excel', in_sub('Dim pick As Long\nIf pick > 0 Then pick = 1 Else pick = 2'),
     in_sub('Dim pick As Long\npick = IIf(pick > 0, 1, 2)'), 1),
    ('7', 'kernel', in_sub('Dim grown As Double\ngrown = grown * grown'),
     in_sub('Dim grown As Double\ngrown = Round(grown)\ngrown = grown ^ 2'), 2),
    ('10', 'kernel', in_sub('Dim rate As Double\nrate = 0.5 + 0.25 + 65536# + 1E+16 + .125 \' not 0.1\nNote "0.1"'),
     in_sub('Dim rate As Double\nrate = 0.1\nrate = 1.1E-3 + .7'), 3),
    ('11', 'kernel', in_sub('Dim word As Double\nword = 123456789012345# + 0.000030517578125\nNote "&HCA6B"'),
     in_sub('Dim word As Double\nword = &HCA6B\nword = &O17\nword = 1234567890123456#'), 3),
    ('15', 'kernel', in_sub('Dim cash As Double\ncash = cash + 1'),
     in_sub('Dim cash As Double\ncash = Range("A1").Value2\ncash = Cells(1, 1).Value2\n'
            'cash = Worksheets(1).UsedRange.Value2\ncash = Application.Evaluate("1")\ncash = [A1]'), 6),
    ('15', 'excel', in_sub('Dim cash As Double\ncash = Range("A1").Value2\nCells(1, 1).Value2 = cash'),
     in_sub('Dim cash As Double\ncash = Range("A1").Value\nCells(1, 1).Value = cash'), 2),
    ('16', 'kernel', in_sub('Dim label As String\nlabel = "plan"'),
     in_sub('Dim label As String, cash As Double\nlabel = CStr(cash)\nlabel = Str$(cash)\nlabel = Format(cash, "0")\n'
            'cash = Val(label)\nDebug.Print cash'), 5),
    ('18', 'kernel', in_sub("' A plain comment."), in_sub("' A café comment."), 1),
    ('18', 'harness', in_sub("' Option VBASupport is added by the installer."), at_top('Option VBASupport 1'), 1),
    ('20', 'kernel', in_sub('Dim paths() As Double, grid(0 To 2, 1 To 3) As Double, years As Long\n'
                            'ReDim paths(1 To years)\nReDim Preserve paths(1 To years + 1)\ngrid(0, 1) = paths(3)'),
     in_sub('Dim grid(3) As Double, mixed(1 To 2, 3) As Double, paths() As Double, years As Long\n'
            'ReDim paths(years)\nReDim Preserve paths(years, 1 To 2)'), 4),
    ('20', 'excel', at_top('Private sampleYears(1 To 5) As Long\nPrivate Type SampleRow\n'
                           '    cells(1 To 3) As Double\nEnd Type'),
     at_top('Option Base 1\nPrivate sampleYears(5) As Long\nPrivate Type SampleRow\n'
            '    cells(3) As Double\nEnd Type'), 3),
    ('21', 'kernel', at_top("' Get the rate.\nPublic Property Get Rate() As Double\nEnd Property\n"
                            "' Set the rate, _\n  on two comment lines.\nPrivate Static Sub Keep()\nEnd Sub"),
     at_top("Public Property Get Rate() As Double\nEnd Property\n' Too far away.\n\nPrivate Sub Keep()\nEnd Sub\n"
            "Dim sampleGap As Long ' Not a header.\nPrivate Function Twice() As Long\nEnd Function"), 3),
    ('22', 'harness', in_sub('Dim folder As String, unit As Long\nfolder = Environ("SAMPLE_DIR")\nunit = FreeFile\n'
                             'Open folder For Input As #unit\nLine Input #unit, folder\nClose #unit\n'
                             'Kill folder\nfolder = Dir(folder)'),
     '', 0),
    ('22', 'excel', in_sub('Dim book As Workbook\nbook.Close'),
     in_sub('Dim folder As String, unit As Long\nfolder = Environ("SAMPLE_DIR")\nunit = FreeFile\n'
            'Open folder For Input As #unit\nLine Input #unit, folder\nClose #unit\n'
            'Kill folder\nfolder = Dir(folder)'), 7),
    ('22', 'kernel', in_sub('Dim years As Long'), in_sub('Dim years As Long\nyears = FreeFile'), 1),
)


class RuleTests(unittest.TestCase):
    def test_each_rule_passes_its_good_snippet_and_fails_its_bad_one(self) -> None:
        for index, (rule, kind, good, bad, expected) in enumerate(CASES):
            with self.subTest(case=index, rule=rule, kind=kind):
                self.assertEqual(lint_module(module(kind), good), [])
                if bad:
                    self.assertEqual(rules(kind, bad), Counter({rule: expected}))

    def test_every_token_and_text_rule_has_a_failing_snippet(self) -> None:
        covered = {rule for rule, _, _, bad, _ in CASES if bad}
        self.assertEqual(covered, {'1', '2', '3', '4', '5', '6', '7', '9', '10', '11', '15', '16', '18', '20', '21',
                                   '22'})
        self.assertEqual(covered & set(REVIEW_RULES), {'2', '3', '5', '9', '10', '16'})
        self.assertEqual(covered | set(REVIEW_RULES), {str(number) for number in range(1, 24)})

    def test_kernel_rules_follow_the_module_kind(self) -> None:
        sheet = in_sub('Dim block As Variant\nblock = Range("A1:B2").Value2\nDebug.Print CStr(block(1, 1))')
        self.assertEqual(lint_module(module('excel'), sheet), [])
        self.assertEqual(rules('kernel', sheet), Counter({'2': 1, '15': 1, '16': 2}))
        files = in_sub('Dim unit As Long\nunit = FreeFile')
        self.assertEqual(lint_module(module('harness'), files), [])
        self.assertEqual(rules('excel', files), Counter({'22': 1}))

    def test_text_the_tokenizer_cannot_read_is_a_finding_not_a_pass(self) -> None:
        for text, message in (('label = "plan', 'a string literal is not closed before the end of the line'),
                              ('label = `plan`', "cannot read '`'")):
            source = in_sub(f'Dim label As String\n{text}')
            with self.subTest(text=text):
                found = lint_module(module('excel'), source)
                self.assertEqual({finding.rule for finding in found}, {'syntax'})
                self.assertEqual(str(found[0]), f'Sample:7: syntax: The source cannot be read: {message}.')
                self.assertEqual({(finding.line, finding.rule) for finding in lint_project({'Sample': source})},
                                 {(7, 'syntax')})

    def test_a_bare_octal_literal_is_a_radix_literal(self) -> None:
        self.assertEqual(rules('kernel', in_sub('Dim word As Long\nword = &17')), Counter({'11': 1, 'syntax': 1}))
        self.assertEqual(lint_module(module('kernel'), in_sub('Dim label As String\nlabel = label & "17" & label')), [])

    def test_a_finding_names_its_module_line_and_rule(self) -> None:
        found = lint_module(module('excel'), in_sub('Dim pick As Long\npick = IIf(pick > 0, 1, 2)'))
        self.assertEqual(found, [Finding('Sample', 7, '6', 'IIf is not allowed: it evaluates both branches.')])
        self.assertEqual(str(found[0]), 'Sample:7: rule 6: IIf is not allowed: it evaluates both branches.')

    def test_a_comment_cannot_suppress_a_finding(self) -> None:
        for comment in ("' noqa", "' lint: ignore rule 6", "' vba_lint: off"):
            source = in_sub(f'Dim pick As Long\npick = IIf(pick > 0, 1, 2) {comment}')
            self.assertEqual(rules('excel', source), Counter({'6': 1}))

    def test_text_inside_strings_and_comments_breaks_no_rule(self) -> None:
        source = in_sub('Dim label As String\nlabel = "IIf(0.1) ^ &HFF Range 1000 * 60 ""quoted"" \' not a comment"\n'
                        "' IIf(0.1) ^ &HFF Round 1000 * 60\nRem IIf 0.1 &HFF")
        self.assertEqual(lint_module(module('kernel'), source), [])


class ProjectTests(unittest.TestCase):
    def test_a_public_procedure_name_in_two_modules(self) -> None:
        first = at_top("' Run.\nPublic Sub SampleRun()\nEnd Sub\n' Help.\nPrivate Sub Helper()\nEnd Sub")
        second = at_top("' Run.\nSub samplerun()\nEnd Sub\n' Help.\nPrivate Sub Helper()\nEnd Sub")
        self.assertEqual(lint_project({'First': first, 'Second': first.replace('SampleRun', 'OtherRun')}), [])
        found = lint_project({'First': first, 'Second': second})
        self.assertEqual(Counter((finding.module, finding.rule) for finding in found),
                         Counter({('First', 'public-name'): 1, ('Second', 'public-name'): 1,
                                  ('First', 'casing'): 1, ('Second', 'casing'): 1}))
        self.assertIn(Finding('First', 4, 'public-name', 'Public procedure SampleRun is also declared in Second.'), found)
        same_casing = second.replace('samplerun', 'SampleRun')
        self.assertEqual([finding.rule for finding in lint_project({'First': first, 'Second': same_casing})],
                         ['public-name', 'public-name'])
        pair = at_top("' Get.\nPublic Property Get Rate() As Double\nEnd Property\n"
                      "' Let.\nPublic Property Let Rate(ByVal value As Double)\nEnd Property")
        self.assertEqual(lint_project({'First': pair}), [])
        friend = first.replace('Public Sub SampleRun', 'Friend Sub SampleRun')
        self.assertEqual([finding.rule for finding in lint_project({'First': friend, 'Second': same_casing})],
                         ['public-name', 'public-name'])

    def test_a_public_constant_variable_type_or_enumeration_in_two_modules(self) -> None:
        cases = (
            ('Public Const SAMPLE_LIMIT As Long = 3', 'Public constant SAMPLE_LIMIT'),
            ('Global Const SAMPLE_LIMIT As Long = 3', 'Public constant SAMPLE_LIMIT'),
            ('Public sampleLimit As Long, sampleCount As Long', 'Public variable sampleCount'),
            ('Global sampleCount As Long', 'Public variable sampleCount'),
            ('Type SampleYear\n    balance As Double\nEnd Type', 'Public type SampleYear'),
            ('Public Enum SampleKind\n    SampleBase\n    SampleMarket = 2\nEnd Enum', 'Public enumeration SampleKind'),
            ('Enum SampleKind\n    SampleBase\nEnd Enum', 'Public enumeration member SampleBase'),
        )
        for declaration, named in cases:
            with self.subTest(declaration=declaration):
                found = lint_project({'First': at_top(declaration), 'Second': at_top(declaration)})
                self.assertEqual({finding.rule for finding in found}, {'public-name'})
                self.assertIn(f'{named} is also declared in Second.', [finding.message for finding in found])
                self.assertEqual({finding.module for finding in found}, {'First', 'Second'})
                private = declaration.replace('Public ', 'Private ').replace('Global ', 'Private ')
                if not private.startswith('Private'):
                    private = f'Private {private}'
                self.assertEqual(lint_project({'First': at_top(declaration), 'Second': at_top(private)}), [])
        # A name inside a procedure is local, and a public constant may not share a public procedure's name.
        local = in_sub('Const SAMPLE_LIMIT As Long = 3\nDim sampleCount As Long')
        self.assertEqual(lint_project({'First': local, 'Second': local.replace('Sample()', 'Other()')}), [])
        found = lint_project({'First': at_top('Public Const SampleShared As Long = 3'),
                              'Second': at_top("' Run.\nPublic Sub SampleShared()\nEnd Sub")})
        self.assertEqual([finding.message for finding in found],
                         ['Public constant SampleShared is also declared in Second.',
                          'Public procedure SampleShared is also declared in First.'])

    def test_an_identifier_spelled_with_two_casings(self) -> None:
        first = in_sub('Dim yearCount As Long\nyearCount = 1')
        second = first.replace('Sample()', 'Other()')
        self.assertEqual(lint_project({'First': first, 'Second': second}), [])
        found = lint_project({'First': first, 'Second': second.replace('yearCount = 1', 'YearCount = 1')})
        message = 'Identifier is spelled with 2 casings in the project: YearCount, yearCount.'
        self.assertEqual(found, [Finding('First', 6, 'casing', message), Finding('Second', 6, 'casing', message)])
        # Keywords, member names and one module on its own are covered; strings and comments are not.
        self.assertEqual([finding.line for finding in lint_project({'First': first + "' Run.\nPrivate sub Low()\nEnd Sub\n"})],
                         [5])
        self.assertEqual(lint_project({'First': first.replace('yearCount = 1', "yearCount = Len(\"YEARCOUNT\") ' YEARCOUNT")}), [])
        self.assertEqual(len(lint_project({'First': first, 'Second': in_sub('Dim rows As Range\nrows.YEARCOUNT = 1')
                                           .replace('Sample()', 'Other()')})), 2)

    def test_only_the_test_entry_may_pass_a_fault_to_the_seam(self) -> None:
        runner = at_top(
            "' Run the engine, failing at the stage when asked.\n"
            'Private Sub RunEngine(ByVal faultStage As Long, ByVal faultCount As Long)\nEnd Sub\n'
            "' Calculate the plan.\nPublic Sub CalculatePlan()\n    RunEngine 0, 0\nEnd Sub\n"
            "' Calculate the market trials.\nPublic Sub CalculateMarket()\n    Call RunEngine(0, 0)\nEnd Sub\n"
            "' Run with a fault, for the state tests only.\n"
            'Public Sub EngineTest_Run(ByVal stage As Long, ByVal count As Long)\n    RunEngine stage, count\nEnd Sub')
        self.assertEqual(lint_project({'EngineRunner': runner}), [])
        for call in ('RunEngine 1, 0', 'RunEngine 0, 3', 'Call RunEngine(2, 1)', 'RunEngine stage, 0', 'RunEngine 0, 0 + 1',
                     'RunEngine 0'):
            with self.subTest(call=call):
                found = lint_project({'EngineRunner': runner.replace('    RunEngine 0, 0\n', f'    {call}\n')})
                self.assertEqual([(finding.line, finding.rule) for finding in found], [(8, 'fault-seam')])
        other = at_top("' Start a run.\nPublic Sub SampleStart()\n    RunEngine 4, 1\nEnd Sub")
        self.assertEqual([(finding.module, finding.rule) for finding in lint_project({'EngineRunner': runner, 'EngineWriter': other})],
                         [('EngineWriter', 'fault-seam')])
        caller = at_top("' Start a test run.\nPublic Sub SampleStart()\n    EngineTest_Run 1, 1\nEnd Sub")
        found = lint_project({'EngineRunner': runner, 'EngineWriter': caller})
        self.assertEqual(found, [Finding('EngineWriter', 5, 'fault-seam',
                                         'EngineTest_Run is a test entry point: no code may call it.')])

    def test_the_test_entry_cannot_be_reached_by_a_name_built_at_run_time(self) -> None:
        clean = at_top("' Start a run.\nPublic Sub SampleStart()\n    Dim label As String\n    label = \"Run\"\nEnd Sub")
        self.assertEqual(lint_project({'EngineWriter': clean}), [])
        for call, count in (('Application.Run "EngineTest_Run", 5, 1', 2), ('Application.Run "Engine" & "Test_Run", 5, 1', 1),
                            ('label = "enginetest_run"', 1), ('Application.OnTime Now, label', 1),
                            ('CallByName Application, label, 1', 1)):
            with self.subTest(call=call):
                found = lint_project({'EngineWriter': clean.replace('label = "Run"', call)})
                self.assertEqual([(finding.line, finding.rule) for finding in found], [(6, 'fault-seam')] * count)

    def test_a_fault_is_passed_on_unchanged_and_only_from_the_seam(self) -> None:
        writer = at_top(
            "' Write, failing at the stage when asked.\n"
            'Public Function EngineWriter_Commit(ByVal context As String, ByVal faultStage As Long, _\n'
            '                                    ByVal faultCount As Long) As String\n'
            '    EngineWriter_Commit = context\nEnd Function')
        runner = at_top(
            "' Run the engine, failing at the stage when asked.\n"
            'Private Sub RunEngine(ByVal faultStage As Long, ByVal faultCount As Long)\n'
            '    Dim note As String\n    note = EngineWriter_Commit("a", faultStage, faultCount)\nEnd Sub\n'
            "' Calculate the plan.\nPublic Sub CalculatePlan()\n    RunEngine 0, 0\nEnd Sub")
        self.assertEqual(lint_project({'EngineRunner': runner, 'EngineWriter': writer}), [])
        commit = 'note = EngineWriter_Commit("a", faultStage, faultCount)'
        for call in ('note = EngineWriter_Commit("a", 5, 1)', 'note = EngineWriter_Commit("a", faultStage, 1)',
                     'note = EngineWriter_Commit("a", faultStage + 1, faultCount)',
                     'note = EngineWriter_Commit("a", faultStage)', 'note = EngineWriter_Commit("a", note, faultCount)',
                     'If faultCount = 0 Then note = EngineWriter_Commit("a", 5, 0) Else note = ""'):
            with self.subTest(call=call):
                found = lint_project({'EngineRunner': runner.replace(commit, call), 'EngineWriter': writer})
                self.assertEqual([(finding.module, finding.line, finding.rule) for finding in found],
                                 [('EngineRunner', 6, 'fault-seam')])
        for call in ('note = EngineWriter_Commit("a", 0, 0)',
                     'If faultCount = 0 Then note = EngineWriter_Commit("a", 0, 0) Else note = ""'):
            with self.subTest(call=call):
                self.assertEqual(lint_project({'EngineRunner': runner.replace(commit, call), 'EngineWriter': writer}), [])
        found = lint_project({'EngineRunner': runner.replace(commit, f'faultStage = 5\n    {commit}'),
                              'EngineWriter': writer})
        self.assertEqual(found, [Finding('EngineRunner', 6, 'fault-seam',
                                         'Only EngineTest_Run may set a fault: faultStage is assigned here.')])
        # A fault set after a Then or an Else, after a colon, or by Let or For, is still set.
        for line, assigned in (('If faultCount = 0 Then faultStage = 5', 6),
                               ('If faultCount = 0 Then note = "" Else faultStage = 5', 6),
                               ('note = "": faultStage = 5', 6), ('If faultCount = 0 Then note = "": faultCount = 1', 6),
                               ('Let faultStage = 5', 6), ('For faultStage = 1 To 2\n    Next faultStage', 6)):
            with self.subTest(line=line):
                found = lint_project({'EngineRunner': runner.replace(commit, f'{line}\n    {commit}'),
                                      'EngineWriter': writer})
                self.assertEqual([(finding.line, finding.rule, finding.message.split(': ')[1]) for finding in found],
                                 [(assigned, 'fault-seam', f'{line.split(" = ")[-2].split()[-1]} is assigned here.')])
        for line in ('If faultStage = 5 Then note = ""', 'If faultCount = 0 Then note = "" Else note = "a"',
                     'Do While faultStage = 5\n    Loop', 'note = CStr(faultStage = 5)'):
            with self.subTest(line=line):
                self.assertEqual(lint_project({'EngineRunner': runner.replace(commit, f'{line}\n    {commit}'),
                                               'EngineWriter': writer}), [])
        # A call through the module's name is the same call; a member of anything else is not.
        for call in ('note = EngineWriter.EngineWriter_Commit("a", 5, 1)',
                     'note = VBAProject.EngineWriter.EngineWriter_Commit("a", faultStage, 1)',
                     'Call EngineWriter.EngineWriter_Commit("a", 5, 1)'):
            with self.subTest(call=call):
                found = lint_project({'EngineRunner': runner.replace(commit, call), 'EngineWriter': writer})
                self.assertEqual([(finding.module, finding.line, finding.rule) for finding in found],
                                 [('EngineRunner', 6, 'fault-seam')])
        for call in ('note = EngineWriter.EngineWriter_Commit("a", faultStage, faultCount)',
                     'note = EngineWriter.EngineWriter_Commit("a", 0, 0)', 'note = Sheet1.EngineWriter_Commit("a", 5, 1)'):
            with self.subTest(call=call):
                self.assertEqual(lint_project({'EngineRunner': runner.replace(commit, call), 'EngineWriter': writer}), [])
        # A caller that is not the seam has no fault to pass on.
        other = at_top("' Write now.\nPublic Sub SampleWrite(ByVal stage As Long)\n    Dim note As String\n"
                       '    note = EngineWriter_Commit("a", stage, 0)\nEnd Sub')
        found = lint_project({'EngineRunner': runner, 'EngineWriter': writer, 'EngineSheetRead': other})
        self.assertEqual([(finding.module, finding.line, finding.rule) for finding in found],
                         [('EngineSheetRead', 6, 'fault-seam')])


class UndeclaredNameTests(unittest.TestCase):
    def test_a_name_is_known_only_when_the_installed_set_declares_it(self) -> None:
        first = at_top(
            'Public Const SAMPLE_LIMIT As Long = 3\nPrivate Const SAMPLE_HIDDEN As Long = 4\nPrivate sampleTotal As Double\n'
            'Private Type SampleYear\n    balance As Double\nEnd Type\n'
            "' Add up.\nPublic Function Sample_Add(ByVal years As Long, ByRef rows() As Double) As Double\n"
            '    Dim k As Long, held As SampleYear\n    Const STEP_SIZE As Long = 1\n    On Error GoTo Failed\n'
            '    For k = 1 To years Step STEP_SIZE\n        sampleTotal = sampleTotal + rows(k) + SAMPLE_HIDDEN\n    Next k\n'
            '    held.balance = Abs(sampleTotal)\n    Sample_Add = held.balance\n    Exit Function\nFailed:\n'
            '    Err.Raise 5, Description:="no"\nEnd Function')
        second = at_top("' Use the other module.\nPublic Sub Other_Run()\n    Dim rows(1 To 3) As Double\n"
                        '    If Sample_Add(SAMPLE_LIMIT, rows) > 0 Then First.Sample_Add 1, rows\nEnd Sub')
        self.assertEqual(undeclared_names({'First': first, 'Second': second}), [])
        # Without the module that declares them, its public names and its own name are unknown.
        self.assertEqual([(finding.line, finding.message.split()[0]) for finding in undeclared_names({'Second': second})],
                         [(6, 'First'), (6, 'SAMPLE_LIMIT'), (6, 'Sample_Add')])
        cases = (('SAMPLE_LIMIT, rows', 'SAMPLE_HIDDEN, rows', 'SAMPLE_HIDDEN'),  # private to the other module
                 ('SAMPLE_LIMIT, rows', 'years, rows', 'years'),                  # a parameter of another procedure
                 ('SAMPLE_LIMIT, rows', 'k, rows', 'k'),                          # a variable of another procedure
                 ('Dim rows(1 To 3) As Double', 'Dim rows(1 To 3) As SampleYear', 'SampleYear'),
                 ('Public Sub Other_Run()', 'Public Sub Other_Run()\n    Sample_Reset', 'Sample_Reset'))
        for old, new, name in cases:
            with self.subTest(name=name):
                found = undeclared_names({'First': first, 'Second': second.replace(old, new)})
                self.assertEqual([(finding.module, finding.rule, finding.message) for finding in found],
                                 [('Second', 'undeclared', f'{name} is declared in no module of this set.')])


class ReviewListTests(unittest.TestCase):
    def test_review_sites_are_listed_by_rule(self) -> None:
        source = in_sub('Dim years As Long, cash As Double, block As Variant, paths() As Double\n'
                        'years = years Mod 4 + years \\ 2\ncash = Int(cash) + Fix(cash) + CLng(cash) + CInt(cash)\n'
                        'years = years Xor 3\ncash = Timer\nReDim paths(1 To years)')
        sites = review_sites(module('harness'), source)
        self.assertEqual(Counter(site.rule for site in sites),
                         Counter({'2': 1, '8': 2, '9': 4, '14': 1, '17': 1, '19': 1, '23': 1}))
        self.assertEqual([(site.line, site.text) for site in sites if site.rule == '8'], [(7, 'Mod'), (7, '\\')])
        # In the kernel a Variant is a finding, not a review site, and rule 17 covers the harness only.
        self.assertEqual(Counter(site.rule for site in review_sites(module('kernel'), source)),
                         Counter({'8': 2, '9': 4, '14': 1, '19': 1, '23': 1}))

    def test_what_no_token_decides_is_listed_by_rule(self) -> None:
        sheet = in_sub('Dim paid As Single, cash As Currency, day As Date, small As Byte, cost As Decimal, old!, held@, n%\n'
                       'paid = paid / 2 + 3 / paid + paid / old!\ncash = Evaluate("MAX(1, 2)") + [A1]')
        sites = review_sites(module('excel'), sheet)
        self.assertEqual(Counter(site.rule for site in sites), Counter({'2': 9, '3': 2, '10': 2}))
        self.assertEqual([site.text for site in sites if site.rule == '2'],
                         ['Byte', 'Currency', 'Date', 'Decimal', 'Single', 'held@', 'n%', 'old!', 'old!'])
        self.assertEqual([site.text for site in sites if site.rule == '3'], ['Evaluate', '[A1]'])
        kernel = in_sub('Dim cash As Double, label As String, row As SampleYear, book As New SampleBook\n'
                        'cash = CDbl(label) + cash / 2\nlabel = label & "a"')
        sites = review_sites(module('kernel'), kernel)
        self.assertEqual([(site.rule, site.text) for site in sites],
                         [('2', 'SampleBook'), ('2', 'SampleYear'), ('10', '/'), ('16', 'CDbl'), ('16', '&')])
        self.assertEqual(lint_module(module('kernel'), kernel), [])

    def test_every_review_rule_is_printed_even_with_no_site(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'Sample.bas'
            path.write_text(in_sub('Dim years As Long\nyears = years Mod 4'), encoding='ascii')
            output = StringIO()
            with (patch.object(vba_lint, 'ENGINE', (VbaModule('Sample', path, 'kernel'),)),
                  patch.object(vba_lint, 'HARNESS', ()), redirect_stdout(output)):
                self.assertEqual(vba_lint.main(['--review-sites']), 0)
        text = output.getvalue()
        self.assertIn('Review list for Sample (kernel): 1 sites.', text)
        self.assertIn('rule 8 (1 sites):', text)
        self.assertIn('Sample:7: rule 8: Mod', text)
        for rule in ('2', '5', '9', '10', '12', '13', '14', '16', '19', '23'):
            self.assertIn(f'rule {rule} (whole module, no site listed):', text)
        self.assertNotIn('rule 17', text)
        self.assertEqual(vba_lint.REVIEW_RULE_KINDS, {'16': 'kernel', '17': 'harness'})


class CommandTests(unittest.TestCase):
    def run_main(self, sources: dict[str, str], *, pending: bool = True, old_runner: str | None = None) -> tuple[int, str]:
        """Run the command over fictional kernel modules, with one listed module that has no file."""
        with TemporaryDirectory() as directory:
            modules = []
            for name, source in sources.items():
                path = Path(directory) / f'{name}.bas'
                path.write_text(source, encoding='ascii')
                modules.append(VbaModule(name, path, 'kernel'))
            absent = VbaModule('SampleLater', Path(directory) / 'SampleLater.bas', 'harness', pending=pending)
            excluded = EXCLUDED
            if old_runner is not None:
                (Path(directory) / 'RunMarketRisk.bas').write_text(old_runner, encoding='ascii')
                excluded = (VbaModule('MarketRiskRunner', Path(directory) / 'RunMarketRisk.bas', 'excel'),)
            output = StringIO()
            with (patch.object(vba_lint, 'ENGINE', tuple(modules)), patch.object(vba_lint, 'HARNESS', (absent,)),
                  patch.object(vba_lint, 'EXCLUDED', excluded), redirect_stdout(output)):
                return vba_lint.main([]), output.getvalue()

    def test_clean_modules_pass_and_everything_left_out_is_named_and_counted(self) -> None:
        code, text = self.run_main({'SampleOne': in_sub('Dim years As Long\nyears = years Mod 4')})
        self.assertEqual(code, 0)
        self.assertIn('SampleOne (kernel): 0 findings.', text)
        self.assertIn('Project checks over 1 modules: 0 findings.', text)
        self.assertIn('Project checks over the 1 packaged modules beside the old runner: 0 findings.', text)
        self.assertIn('Modules not written yet and not linted: 1 (SampleLater).', text)
        self.assertNotIn('no source file', text)
        self.assertIn('Excluded from the lint: MarketRiskRunner (RunMarketRisk.bas), the old runner. '
                      'The rules would find 54 there (rule 3: 5, rule 6: 1, rule 10: 3, rule 21: 40, casing: 5).', text)
        self.assertIn('Left to review: 13 rules (2, 3, 5, 8, 9, 10, 12, 13, 14, 16, 17, 19, 23), 1 listed sites.', text)

    def test_a_listed_module_with_no_file_fails_unless_it_is_marked_as_not_written(self) -> None:
        clean = {'SampleOne': in_sub('Dim years As Long\nyears = years Mod 4')}
        self.assertEqual(self.run_main(clean, pending=True)[0], 0)
        code, text = self.run_main(clean, pending=False)
        self.assertEqual(code, 1)
        self.assertIn('SampleOne (kernel): 0 findings.', text)
        self.assertIn('Modules not written yet and not linted: 0.', text)
        self.assertRegex(text, r'Listed modules with no source file: 1 \(SampleLater at .*SampleLater\.bas\)\. '
                               'This fails the lint.')

    def test_a_finding_fails_the_command(self) -> None:
        bad = in_sub('Dim pick As Long\npick = IIf(pick > 0, 1, 2)')
        code, text = self.run_main({'SampleOne': bad, 'SampleTwo': bad.replace('pick', 'Pick')})
        self.assertEqual(code, 1)
        self.assertIn('SampleOne (kernel): 1 findings.', text)
        self.assertIn('Project checks over 2 modules: 4 findings.', text)
        self.assertIn('  SampleOne:7: rule 6: IIf is not allowed: it evaluates both branches.', text)
        self.assertIn('  SampleTwo:5: public-name: Public procedure Sample is also declared in SampleOne.', text)
        self.assertEqual(text.count('  SampleOne:7: rule 6:'), 1)

    def test_the_old_runner_is_part_of_the_project_checks_and_only_its_casing_is_counted(self) -> None:
        clean = {'SampleOne': in_sub('Dim years As Long\nyears = years Mod 4')}
        runner = ("Option Explicit\n\n' Run.\nPublic Sub SampleRun()\n    Dim sampleTotal As Double\n"
                  '    sampleTotal = 1\n    SampleTotal = 2\nEnd Sub\n')
        code, text = self.run_main(clean, old_runner=runner)
        self.assertEqual(code, 0)
        self.assertIn('The rules would find 1 there (casing: 1).', text)
        for added, finding in (
                ('    EngineTest_Run 6, 1\n', 'MarketRiskRunner:8: fault-seam: EngineTest_Run is a test entry point'),
                ('    Application.Run "Engine" & "Test_Run", 6, 1\n', 'MarketRiskRunner:8: fault-seam: Run starts a procedure'),
                ("End Sub\n' Run again.\nPublic Sub Sample()\n", 'MarketRiskRunner:10: public-name: Public procedure Sample'),
                ('    Dim Years As Long\n', 'SampleOne:6: casing: Identifier is spelled with 2 casings')):
            with self.subTest(added=added):
                code, text = self.run_main(clean, old_runner=runner.replace('End Sub\n', f'{added}End Sub\n'))
                self.assertEqual(code, 1)
                self.assertIn(f'  {finding}', text)
                self.assertIn('Project checks over 1 modules: 0 findings.', text)


class RepositorySourceTests(unittest.TestCase):
    def test_the_old_runner_is_excluded_and_its_findings_are_counted(self) -> None:
        self.assertEqual([(excluded.name, excluded.path) for excluded in EXCLUDED],
                         [('MarketRiskRunner', ROOT / 'tools' / 'vba' / 'RunMarketRisk.bas')])
        self.assertNotIn('MarketRiskRunner', {listed.name for listed in (*vba_modules.ENGINE, *vba_modules.HARNESS)})
        source = EXCLUDED[0].path.read_text(encoding='ascii')
        found = lint_module(EXCLUDED[0], source)
        self.assertEqual(Counter(finding.rule for finding in found), Counter({'3': 5, '6': 1, '10': 3, '21': 40}))
        self.assertEqual([finding.line for finding in found if finding.rule == '6'], [247])
        casing = lint_project({'MarketRiskRunner': source})
        self.assertEqual({finding.rule for finding in casing}, {'casing'})
        self.assertTrue(all(vba_lint.old_runner_counted(finding) for finding in casing))
        self.assertFalse(vba_lint.old_runner_counted(Finding('MarketRiskRunner', 1, 'fault-seam', 'a')))
        self.assertFalse(vba_lint.old_runner_counted(Finding('MarketRiskRunner', 1, 'public-name', 'a')))
        self.assertFalse(vba_lint.old_runner_counted(Finding('EngineRunner', 1, 'casing', 'a')))
        self.assertEqual(sorted(finding.message.split(': ')[1] for finding in casing),
                         ['Areas, areas.', 'Column, column.', 'Count, count.', 'HasFormula, hasFormula.', 'Name, name.'])
        self.assertEqual(Counter(site.rule for site in review_sites(EXCLUDED[0], source)),
                         Counter({'2': 66, '8': 3, '9': 14, '19': 4, '23': 7}))

    def test_every_engine_and_harness_module_that_exists_is_clean(self) -> None:
        present = {listed: listed.path.read_text(encoding='ascii')
                   for listed in (*vba_modules.ENGINE, *vba_modules.HARNESS) if listed.path.exists()}
        for listed, source in present.items():
            with self.subTest(module=listed.name):
                self.assertEqual([str(finding) for finding in lint_module(listed, source)], [])
        together = {listed.name: source for listed, source in present.items()}
        self.assertEqual([str(finding) for finding in lint_project(together)], [])
        # The workbook holds the engine modules beside the old runner, and never the harness.
        packaged = {listed.name: source for listed, source in present.items() if listed.kind != 'harness'}
        packaged[EXCLUDED[0].name] = EXCLUDED[0].path.read_text(encoding='ascii')
        self.assertEqual([str(finding) for finding in lint_project(packaged)
                          if not vba_lint.old_runner_counted(finding)], [])

    def test_the_guide_and_the_record_give_the_lint_figures_it_prints(self) -> None:
        words = {4: 'four', 10: 'ten'}
        engine = [(listed, listed.path.read_text(encoding='ascii')) for listed in vba_modules.ENGINE]
        harness = [(listed, listed.path.read_text(encoding='ascii')) for listed in vba_modules.HARNESS]
        engine_sites = sum(len(review_sites(listed, source)) for listed, source in engine)
        harness_sites = sum(len(review_sites(listed, source)) for listed, source in harness)
        modules = len(engine) + len(harness)
        guide = ' '.join((ROOT / 'tests' / 'README.md').read_text(encoding='utf-8').split())
        self.assertIn(f'{engine_sites + harness_sites} sites in the {modules} modules today ({engine_sites} in the '
                      f'{words[len(engine)]} engine modules, {harness_sites} in the {words[len(harness)]} harness '
                      'modules)', guide)
        self.assertIn(f'All {words[len(engine)]} engine modules and all {words[len(harness)]} harness modules have '
                      'a file.', guide)
        record = (ROOT / 'docs' / 'decisions' / 'engine-architecture.md').read_text(encoding='utf-8')
        self.assertIn(f'It runs on the {words[len(engine)]} engine modules and the {words[len(harness)]} harness '
                      f'modules, {modules} in all: 0 findings and {engine_sites + harness_sites} review sites '
                      f'({engine_sites} in the engine modules, {harness_sites} in the harness).', record)
        self.assertIn(f'| The port-rule lint on {modules} modules |', record)
        self.assertNotIn('nine engine modules', record)

    def test_the_record_says_what_rule_21_checks_today_and_counts_the_headers(self) -> None:
        # The record says rule 21 reads no header field yet. When D-2a makes it read them,
        # the first assertion fails and the record's rule 21 section is rewritten with the lint.
        no_fields = f"{HEAD}' Keep the sample.\nPublic Sub Keep()\nEnd Sub\n"
        self.assertEqual(lint_module(module('kernel'), no_fields), [])
        for no_header in ("'\n", "Dim kept As Long ' a comment after code\n", '\n'):
            source = f'{HEAD}{no_header}Public Sub Keep()\nEnd Sub\n'
            self.assertEqual([finding.rule for finding in lint_module(module('kernel'), source)], ['21'], no_header)
        procedures = 0
        tagged: Counter[str] = Counter()
        qualified = 0
        for listed in (*vba_modules.ENGINE, *vba_modules.HARNESS):
            for header in procedure_headers(listed.path.read_text(encoding='ascii')):
                procedures += 1
                fields = dict(text.partition(':')[::2] for text in header
                              if text.partition(':')[0] in ('Rule', 'Source', 'Python'))
                tagged.update(fields.keys())
                qualified += bool(QUALNAME.fullmatch(fields.get('Python', '').strip()))
        record = ' '.join((ROOT / 'docs' / 'decisions' / 'engine-architecture.md').read_text(encoding='utf-8').split())
        self.assertIn('not a comment-only line with text. A bare', record)
        self.assertIn('It does not read the fields yet.', record)
        self.assertIn(f'the {len(vba_modules.ENGINE) + len(vba_modules.HARNESS)} linted modules hold {procedures} '
                      f'procedures: {tagged["Rule"]} have a `Rule:` line, {tagged["Source"]} a `Source:` line and '
                      f'{tagged["Python"]} a `Python:` line', record)
        # The record says every `Python:` line is free text; a line in module:qualname form makes it false.
        self.assertEqual(qualified, 0)
        self.assertIn(f'those {tagged["Python"]} name the Python counterpart in free text, not as '
                      '`module:qualname`.', record)
        self.assertNotIn('21', REVIEW_RULES)
        self.assertIn(f'It lists {len(REVIEW_RULES)} rules left to review in whole or in part: '
                      f'{", ".join(list(REVIEW_RULES)[:-1])} and {list(REVIEW_RULES)[-1]}. The header fields of '
                      'rule 21 are also left to review, and the list does not name them', record)
        old_runner = sum(finding.rule == '21' for finding in
                         lint_module(EXCLUDED[0], EXCLUDED[0].path.read_text(encoding='ascii')))
        self.assertIn(f'the lint finds {old_runner} procedures there with no header comment, counts them and does '
                      'not refuse them.', record)

    def test_procedure_headers_reads_comments_as_the_lint_does(self) -> None:
        source = ("Option Explicit\n' Not a header.\nDim kept As Long\n"
                  "' Keeps a value.\nRem Rule: keep it.\n'\n' Source: record:parity-contract\n"
                  "Public Function Kept() As Long\nEnd Function\n\nPrivate Sub Bare()\nEnd Sub\n")
        self.assertEqual(procedure_headers(source),
                         [['Keeps a value.', 'Rule: keep it.', '', 'Source: record:parity-contract'], []])
        self.assertTrue(QUALNAME.fullmatch('risk_engine.tax:TaxTables.for_year'))
        self.assertIsNone(QUALNAME.fullmatch('the ValueError facts raises'))


if __name__ == '__main__':
    unittest.main()
