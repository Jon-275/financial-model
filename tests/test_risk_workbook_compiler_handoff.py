"""Protect the compiler, author and packager handoff for rebuilt workbooks."""

from pathlib import Path
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

from workbook_plan import plan_digest, read_plan, write_plan


TOOLS = Path(__file__).resolve().parents[1] / 'tools'


class WorkbookCompilerHandoffTests(TestCase):
    def test_cli_rejects_a_mixed_plan_and_stage(self) -> None:
        """Check the actual author and package commands before reading any XML."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            template = root / 'template.xlsx'
            with ZipFile(template, 'x') as archive:
                archive.writestr('fixture.txt', 'example baseline')
            plan = root / 'plan.json'
            stage = root / 'draft.xlsx'
            destination = root / 'candidate.xlsx'
            first = {'order': ['Inputs'], 'cells': {'Inputs': {'B4': 1}}, 'styles': {}, 'shared': {}}
            write_plan(plan, first, plan_digest(template))
            run([executable, TOOLS/'author_model.py', plan, stage], check=True)
            with ZipFile(stage) as archive:
                self.assertEqual(archive.comment, read_plan(plan).author_receipt)
            write_plan(plan, {**first, 'cells': {'Inputs': {'B4': 2}}}, plan_digest(template))
            result = run([executable, TOOLS/'package_model.py', template, plan, stage, destination],
                         capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('different workbook plan', result.stderr)
            self.assertFalse(destination.exists())
            template.write_bytes(b'another baseline')
            result = run([executable, TOOLS/'package_model.py', template, plan, stage, destination],
                         capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('different workbook template', result.stderr)
            self.assertFalse(destination.exists())

    def test_legacy_handoff_and_unknown_versions_are_distinct(self) -> None:
        """Read existing fixtures while treating an explicit unknown version as invalid."""
        with TemporaryDirectory() as directory:
            plan = Path(directory)/'plan.json'
            plan.write_text('{"order":["Inputs"],"cells":{}}')
            self.assertIsNone(read_plan(plan).author_receipt)
            plan.write_text('{"schema":"retirement-workbook-plan-v999","order":["Inputs"],"cells":{}}')
            with self.assertRaisesRegex(ValueError, 'Unsupported workbook plan'):
                read_plan(plan)
