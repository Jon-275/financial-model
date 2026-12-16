"""Check the VBA port-rule lint with small fictional snippets.

Each rule has a snippet that passes and one that fails. A failing snippet must produce
findings for its own rule only, so a rule cannot hide behind another. The rule numbers
are those of docs/decisions/engine-architecture.md.
"""
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import vba_lint
from vba_lint import EXCLUDED, REVIEW_RULES, Finding, lint_module, lint_project, review_sites
import vba_modules
from vba_modules import Kind, VbaModule

HEAD = 'Attribute VB_Name = "Sample"\nOption Explicit\n'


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
    ('4', 'excel', in_sub('Dim word As Double'), in_sub('Dim word As LongLong'), 1),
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
        self.assertEqual(covered, {'1', '2', '3', '4', '5', '6', '7', '10', '11', '15', '16', '18', '20', '21', '22'})
        self.assertEqual(covered & set(REVIEW_RULES), {'2', '5'})
        self.assertEqual(covered | set(REVIEW_RULES), {str(number) for number in range(1, 24)})

    def test_kernel_rules_follow_the_module_kind(self) -> None:
        sheet = in_sub('Dim block As Variant\nblock = Range("A1:B2").Value2\nDebug.Print CStr(block(1, 1))')
        self.assertEqual(lint_module(module('excel'), sheet), [])
        self.assertEqual(rules('kernel', sheet), Counter({'2': 1, '15': 1, '16': 2}))
        files = in_sub('Dim unit As Long\nunit = FreeFile')
        self.assertEqual(lint_module(module('harness'), files), [])
        self.assertEqual(rules('excel', files), Counter({'22': 1}))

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
        for rule in ('2', '5', '9', '12', '13', '14', '19', '23'):
            self.assertIn(f'rule {rule} (whole module, no site listed):', text)
        self.assertNotIn('rule 17', text)


class CommandTests(unittest.TestCase):
    def run_main(self, sources: dict[str, str]) -> tuple[int, str]:
        """Run the command over fictional kernel modules, with one listed module missing."""
        with TemporaryDirectory() as directory:
            modules = []
            for name, source in sources.items():
                path = Path(directory) / f'{name}.bas'
                path.write_text(source, encoding='ascii')
                modules.append(VbaModule(name, path, 'kernel'))
            missing = VbaModule('SampleLater', Path(directory) / 'SampleLater.bas', 'harness')
            output = StringIO()
            with (patch.object(vba_lint, 'ENGINE', tuple(modules)), patch.object(vba_lint, 'HARNESS', (missing,)),
                  redirect_stdout(output)):
                return vba_lint.main([]), output.getvalue()

    def test_clean_modules_pass_and_everything_left_out_is_named_and_counted(self) -> None:
        code, text = self.run_main({'SampleOne': in_sub('Dim years As Long\nyears = years Mod 4')})
        self.assertEqual(code, 0)
        self.assertIn('SampleOne (kernel): 0 findings.', text)
        self.assertIn('Project checks over 1 modules: 0 findings.', text)
        self.assertIn('Modules not written yet and not linted: 1 (SampleLater).', text)
        self.assertIn('Excluded from the lint: MarketRiskRunner (RunMarketRisk.bas), the old runner. '
                      'The rules would find 51 there (rule 3: 2, rule 6: 1, rule 10: 3, rule 21: 40, casing: 5).', text)
        self.assertIn('Left to review: 10 rules (2, 5, 8, 9, 12, 13, 14, 17, 19, 23), 1 listed sites.', text)

    def test_a_finding_fails_the_command(self) -> None:
        bad = in_sub('Dim pick As Long\npick = IIf(pick > 0, 1, 2)')
        code, text = self.run_main({'SampleOne': bad, 'SampleTwo': bad.replace('pick', 'Pick')})
        self.assertEqual(code, 1)
        self.assertIn('SampleOne (kernel): 1 findings.', text)
        self.assertIn('Project checks over 2 modules: 4 findings.', text)
        self.assertIn('  SampleOne:7: rule 6: IIf is not allowed: it evaluates both branches.', text)
        self.assertIn('  SampleTwo:5: public-name: Public procedure Sample is also declared in SampleOne.', text)


class RepositorySourceTests(unittest.TestCase):
    def test_the_old_runner_is_excluded_and_its_findings_are_counted(self) -> None:
        self.assertEqual([(excluded.name, excluded.path) for excluded in EXCLUDED],
                         [('MarketRiskRunner', ROOT / 'tools' / 'vba' / 'RunMarketRisk.bas')])
        self.assertNotIn('MarketRiskRunner', {listed.name for listed in (*vba_modules.ENGINE, *vba_modules.HARNESS)})
        source = EXCLUDED[0].path.read_text(encoding='ascii')
        found = lint_module(EXCLUDED[0], source)
        self.assertEqual(Counter(finding.rule for finding in found), Counter({'3': 2, '6': 1, '10': 3, '21': 40}))
        self.assertEqual([finding.line for finding in found if finding.rule == '6'], [247])
        casing = lint_project({'MarketRiskRunner': source})
        self.assertEqual({finding.rule for finding in casing}, {'casing'})
        self.assertEqual(sorted(finding.message.split(': ')[1] for finding in casing),
                         ['Areas, areas.', 'Column, column.', 'Count, count.', 'HasFormula, hasFormula.', 'Name, name.'])
        self.assertEqual(Counter(site.rule for site in review_sites(EXCLUDED[0], source)),
                         Counter({'2': 65, '8': 3, '9': 14, '19': 4, '23': 7}))

    def test_every_engine_and_harness_module_that_exists_is_clean(self) -> None:
        present = {listed: listed.path.read_text(encoding='ascii')
                   for listed in (*vba_modules.ENGINE, *vba_modules.HARNESS) if listed.path.exists()}
        for listed, source in present.items():
            with self.subTest(module=listed.name):
                self.assertEqual([str(finding) for finding in lint_module(listed, source)], [])
        packaged = {listed.name: source for listed, source in present.items()}
        self.assertEqual([str(finding) for finding in lint_project(packaged)], [])


if __name__ == '__main__':
    unittest.main()
