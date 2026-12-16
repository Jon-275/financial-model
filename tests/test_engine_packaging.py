"""Check the multi-module packager with small fictional engine modules.

Invariants:

1. Without `engine`, the package holds the runner alone, with the text packaged before.
2. With `engine`, the project holds the runner and every listed engine module, and each
   module equals its own source.
3. The caller sets `engine`. An audit never reads it from the workbook.
4. An engine module is refused if it breaks a port rule, shares a public name with
   another module, or spells an identifier in a casing another module does not use.
5. Every earlier protection still applies to every module.
6. The old runner is part of the project checks. Only its own counted casing findings
   are left out: a runner that calls the engine's test entry is refused.
7. An engine module cannot take the name of the runner or of a document module.
"""
import inspect
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from openpyxl import Workbook
from pyopenvba import ExcelFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import package_macro as packager
from package_macro import MODULE, SOURCE, package_macro, verify_project, verify_released_project
import vba_modules
from vba_modules import VbaModule

KERNEL = '''Attribute VB_Name = "SampleKernel"
Option Explicit

' Return twice the amount.
Public Function SampleTwice(ByVal sampleAmount As Double) As Double
    SampleTwice = sampleAmount + sampleAmount
End Function
'''
SHEET = '''Attribute VB_Name = "SampleSheet"
Option Explicit

' Write twice the sample amount to the first cell.
Public Sub SampleWrite()
    Dim sampleAmount As Double
    sampleAmount = SampleTwice(2)
    ThisWorkbook.Worksheets(1).Range("A1").Value2 = sampleAmount
End Sub
'''
RUNNER = '''Attribute VB_Name = "MarketRiskRunner"
Option Explicit

Public Sub SampleRun()
    Dim sampleTotal As Double
    sampleTotal = 1
End Sub
'''


class EnginePackagingTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        book = Workbook()
        book.save(self.root / 'example.xlsx')
        book.close()
        self.engine = (VbaModule('SampleKernel', self.root / 'SampleKernel.bas', 'kernel'),
                       VbaModule('SampleSheet', self.root / 'SampleSheet.bas', 'excel'))
        self.write(KERNEL, SHEET)
        patcher = patch.object(vba_modules, 'ENGINE', self.engine)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.count = 0

    def write(self, kernel: str, sheet: str) -> None:
        """Write the two fictional engine sources."""
        self.engine[0].path.write_text(kernel, encoding='ascii')
        self.engine[1].path.write_text(sheet, encoding='ascii')

    def package(self, **options: object) -> Path:
        """Package the blank workbook into a new file and return it."""
        self.count += 1
        destination = self.root / f'example-{self.count}.xlsm'
        package_macro(self.root / 'example.xlsx', destination, **options)
        return destination

    def refused(self, error: str, **options: object) -> None:
        """Require the package to fail with the error and leave no workbook."""
        with self.assertRaisesRegex(ValueError, error):
            self.package(**options)
        self.assertEqual(list(self.root.glob('*.xlsm')), [])

    @staticmethod
    def modules(path: Path) -> dict[str, str]:
        """Read the embedded module texts."""
        with ExcelFile(path) as workbook:
            return dict(workbook.vba_modules())

    def test_default_package_is_the_runner_alone_with_the_same_text(self) -> None:
        packaged = self.package()
        modules = self.modules(packaged)
        self.assertEqual(set(modules), {MODULE, 'ThisWorkbook', 'Sheet1'})
        self.assertEqual(modules[MODULE].splitlines(), SOURCE.read_text(encoding='ascii').splitlines())
        verify_project(packaged)
        for function in (package_macro, verify_project):
            self.assertIs(inspect.signature(function).parameters['engine'].default, False)
        self.assertNotIn('engine', inspect.signature(verify_released_project).parameters)

    def test_engine_package_adds_each_module_as_its_own_source(self) -> None:
        packaged = self.package(engine=True)
        modules = self.modules(packaged)
        self.assertEqual(set(modules), {MODULE, 'SampleKernel', 'SampleSheet', 'ThisWorkbook', 'Sheet1'})
        self.assertEqual(modules[MODULE].splitlines(), SOURCE.read_text(encoding='ascii').splitlines())
        self.assertEqual(modules['SampleKernel'].splitlines(), KERNEL.splitlines())
        self.assertEqual(modules['SampleSheet'].splitlines(), SHEET.splitlines())
        verify_project(packaged, engine=True)

    def test_the_engine_flag_comes_from_the_caller_not_the_workbook(self) -> None:
        with_engine = self.package(engine=True)
        without = self.package()
        with self.assertRaisesRegex(ValueError, 'unexpected records'):
            verify_project(with_engine)
        with self.assertRaisesRegex(ValueError, 'unexpected records'):
            verify_project(without, engine=True)
        # The module audit refuses both on its own, behind the binary-record check.
        with patch.object(packager, 'audit_project_metadata'):
            with self.assertRaisesRegex(ValueError, 'unexpected modules or forms'):
                verify_project(with_engine)
            with self.assertRaisesRegex(ValueError, 'unexpected modules or forms'):
                verify_project(without, engine=True)

    def test_each_engine_module_is_compared_with_its_own_source(self) -> None:
        packaged = self.package(engine=True)
        self.write(KERNEL, SHEET.replace('SampleTwice(2)', 'SampleTwice(4)'))
        with self.assertRaisesRegex(ValueError, 'embedded module SampleSheet differs from its source'):
            verify_project(packaged, engine=True)
        self.write(KERNEL.replace('twice the amount', 'two times the amount'), SHEET)
        with self.assertRaisesRegex(ValueError, 'embedded module SampleKernel differs from its source'):
            verify_project(packaged, engine=True)
        self.write(KERNEL, SHEET)
        verify_project(packaged, engine=True)
        with patch.object(packager, 'SOURCE', self.root / 'runner.bas'):
            (self.root / 'runner.bas').write_text(RUNNER, encoding='ascii')
            with self.assertRaisesRegex(ValueError, 'embedded runner differs from its published source'):
                verify_project(packaged, engine=True)

    def test_a_module_outside_the_list_is_refused(self) -> None:
        packaged = self.package(engine=True)
        with patch.object(vba_modules, 'ENGINE', self.engine[:1]):
            with self.assertRaisesRegex(ValueError, 'unexpected records'):
                verify_project(packaged, engine=True)
            with patch.object(packager, 'audit_project_metadata'):
                with self.assertRaisesRegex(ValueError, 'unexpected modules or forms'):
                    verify_project(packaged, engine=True)

    def test_an_engine_module_that_breaks_a_port_rule_is_refused(self) -> None:
        self.write(KERNEL.replace('sampleAmount + sampleAmount', 'IIf(sampleAmount > 0, sampleAmount, 0)'), SHEET)
        self.refused('SampleKernel breaks the VBA port rules. 1 findings: SampleKernel:6: rule 6', engine=True)
        # The kernel rules follow the module's kind: the same sheet access is allowed in the Excel-only module.
        self.write(KERNEL.replace('SampleTwice = sampleAmount + sampleAmount',
                                  'SampleTwice = ThisWorkbook.Worksheets(1).Range("A1").Value2'), SHEET)
        self.refused('SampleKernel breaks the VBA port rules. 3 findings', engine=True)

    def test_a_public_procedure_name_in_two_modules_is_refused(self) -> None:
        duplicate = SHEET + "\n' Return the amount.\nPublic Function SampleTwice(ByVal other As Double) As Double\nEnd Function\n"
        self.write(KERNEL, duplicate)
        self.refused('cannot be packaged together. 2 findings: SampleKernel:5: public-name', engine=True)
        private = duplicate.replace('Public Function SampleTwice', 'Private Function SampleTwice')
        self.write(KERNEL, private.replace('SampleTwice(2)', '2'))
        self.package(engine=True)
        for path in self.root.glob('*.xlsm'):
            path.unlink()
        # The runner counts as a module: an engine procedure may not take one of its public names.
        self.write(KERNEL, SHEET.replace('SampleWrite', 'SampleRun'))
        self.refused('cannot be packaged together. 2 findings: MarketRiskRunner:4: public-name: .*; '
                     'SampleSheet:5: public-name', engine=True, test_runner_source=RUNNER)

    def test_an_identifier_with_two_casings_is_refused(self) -> None:
        self.write(KERNEL, SHEET.replace('sampleAmount', 'SampleAmount'))
        self.refused('cannot be packaged together. 2 findings: SampleKernel:5: casing: .*SampleAmount, sampleAmount',
                     engine=True)
        # Excel keeps one casing for the whole project, so the runner's spelling counts too.
        self.write(KERNEL, SHEET.replace('Dim sampleAmount', 'Dim SampleTotal As Double\n    Dim sampleAmount'))
        self.refused('cannot be packaged together. 1 findings: SampleSheet:6: casing: .*SampleTotal, sampleTotal',
                     engine=True, test_runner_source=RUNNER)
        self.package(engine=True)

    def test_a_casing_split_inside_the_old_runner_alone_is_not_a_new_refusal(self) -> None:
        # The released runner spells five identifiers two ways. The engine modules here use none of them.
        self.package(engine=True)
        for path in self.root.glob('*.xlsm'):
            path.unlink()
        self.write(KERNEL, SHEET.replace('sampleAmount', 'count'))
        self.refused('cannot be packaged together. 1 findings: SampleSheet:6: casing: .*Count, count', engine=True)

    def test_a_fault_seam_finding_in_the_old_runner_is_refused(self) -> None:
        self.package(engine=True, test_runner_source=RUNNER)
        for path in self.root.glob('*.xlsm'):
            path.unlink()
        for call, named in (('EngineTest_Run 6, 1', 'EngineTest_Run is a test entry point'),
                            ('Application.Run "Engine" & "Test_Run", 6, 1', 'Run starts a procedure by a name')):
            with self.subTest(call=call):
                faulty = RUNNER.replace('    sampleTotal = 1\n', f'    sampleTotal = 1\n    {call}\n')
                self.refused(f'cannot be packaged together. 1 findings: MarketRiskRunner:7: fault-seam: {named}',
                             engine=True, test_runner_source=faulty)
        # Without the engine there is no test entry to reach, and the runner is packaged as before.
        self.package(test_runner_source=RUNNER.replace('    sampleTotal = 1\n', '    sampleTotal = 1\n    SampleRun\n'))

    def test_an_engine_module_cannot_take_the_name_of_the_runner_or_of_a_document_module(self) -> None:
        taken = VbaModule(MODULE, self.root / f'{MODULE}.bas', 'kernel')
        taken.path.write_text(KERNEL.replace('SampleKernel', MODULE), encoding='ascii')
        with patch.object(vba_modules, 'ENGINE', (taken,)):
            self.refused(f'An engine module may not take the name of the runner, {MODULE}', engine=True)
        packaged = self.package(engine=True)
        runner = SOURCE.read_text(encoding='ascii')
        documents = {'ThisWorkbook', 'Sheet1'}
        with self.assertRaisesRegex(ValueError, 'unexpected modules or forms'):
            packager._audit_modules(packaged, documents | {'SampleSheet'},
                                    {MODULE: runner, 'SampleKernel': KERNEL, 'SampleSheet': SHEET}, 'published')
        packager._audit_modules(packaged, documents, {MODULE: runner, 'SampleKernel': KERNEL, 'SampleSheet': SHEET},
                                'published')

    def test_earlier_protections_apply_to_each_engine_module(self) -> None:
        self.write(KERNEL + "\n' Repeat the name.\nPrivate Sub sampletwice()\nEnd Sub\n", SHEET)
        self.refused('duplicate VBA procedure', engine=True)
        self.write(KERNEL, SHEET.replace('Dim sampleAmount As Double', 'Dim sampleAmount As Double, tAb As Double'))
        self.refused('reserved VBA variable name', engine=True)
        self.write(KERNEL.replace('Attribute VB_Name = "SampleKernel"', 'Attribute VB_Name = "Other"'), SHEET)
        self.refused('SampleKernel must start with its own Attribute VB_Name line', engine=True)
        self.engine[0].path.write_text(KERNEL.replace('twice', 'twic\u00e9'), encoding='latin-1')
        with self.assertRaises(UnicodeDecodeError):
            self.package(engine=True)
        self.assertEqual(list(self.root.glob('*.xlsm')), [])

    def test_document_modules_stay_empty_and_references_stay_approved(self) -> None:
        packaged = self.package(engine=True)
        real = ExcelFile.vba_modules

        def with_sheet_code(workbook: ExcelFile) -> dict[str, str]:
            """Return the embedded modules with one line of code in a worksheet module."""
            modules = dict(real(workbook))
            modules['Sheet1'] += '\r\nPublic Sub SampleEvent()\r\nEnd Sub\r\n'
            return modules

        with patch.object(ExcelFile, 'vba_modules', with_sheet_code):
            with self.assertRaisesRegex(ValueError, 'Unexpected code in a workbook or worksheet module'):
                verify_project(packaged, engine=True)
        with patch.object(ExcelFile, 'references', lambda workbook: []):
            with self.assertRaisesRegex(ValueError, 'Unexpected library reference'):
                verify_project(packaged, engine=True)
        with patch.object(ExcelFile, 'forms', lambda workbook: ['SampleForm']):
            with self.assertRaisesRegex(ValueError, 'unexpected modules or forms'):
                verify_project(packaged, engine=True)


class ModuleListTests(unittest.TestCase):
    def test_engine_and_harness_lists(self) -> None:
        self.assertEqual([(module.name, module.kind) for module in vba_modules.ENGINE], [
            ('EngineTypes', 'kernel'), ('EngineFactFields', 'kernel'), ('EngineInputs', 'kernel'),
            ('EnginePlan', 'kernel'), ('EngineFacts', 'kernel'), ('EnginePolicy', 'kernel'), ('EngineKernel', 'kernel'),
            ('EngineSheetRead', 'excel'), ('EngineRunner', 'excel'), ('EngineWriter', 'excel'),
        ])
        self.assertEqual([(module.name, module.kind) for module in vba_modules.HARNESS],
                         [('ParityCodec', 'harness'), ('ParityHarness', 'harness'), ('ParityLoader', 'harness'),
                          ('ParityFacts', 'harness')])
        # Every listed module has its source: none is marked as not written yet.
        self.assertEqual([module.name for module in (*vba_modules.ENGINE, *vba_modules.HARNESS) if module.pending], [])
        for module in (*vba_modules.ENGINE, *vba_modules.HARNESS):
            self.assertTrue(module.path.is_file(), module.name)
        # Only the loader and the facts mode name the engine, so only they are kept out of a profile that has no
        # engine module.
        self.assertEqual([module.name for module in (*vba_modules.ENGINE, *vba_modules.HARNESS) if module.needs_engine],
                         ['ParityLoader', 'ParityFacts'])
        self.assertFalse(VbaModule('Sample', ROOT / 'Sample.bas', 'kernel').pending)
        names = [module.name for module in (*vba_modules.ENGINE, *vba_modules.HARNESS)]
        self.assertEqual(len(names), len(set(names)))
        self.assertNotIn(MODULE, names)
        for module in (*vba_modules.ENGINE, *vba_modules.HARNESS):
            self.assertEqual(module.path.name, f'{module.name}.bas')
            self.assertTrue(module.path.is_relative_to(ROOT / 'tools' / 'vba'))
            self.assertNotEqual(module.path.parent, SOURCE.parent)

    def test_sources_are_read_as_strict_ascii_and_named_once(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'Sample.bas'
            path.write_text('Option Explicit\n', encoding='ascii')
            module = VbaModule('Sample', path, 'kernel')
            self.assertEqual(vba_modules.sources((module,)), {'Sample': 'Option Explicit\n'})
            with self.assertRaisesRegex(ValueError, 'names Sample twice'):
                vba_modules.sources((module, module))
            path.write_text("' café\n", encoding='utf-8')
            with self.assertRaises(UnicodeDecodeError):
                vba_modules.sources((module,))


if __name__ == '__main__':
    unittest.main()
