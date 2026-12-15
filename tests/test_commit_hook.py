"""Check that the pre-commit hook runs the privacy check with the project's Python."""

import os
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory
from unittest import TestCase


HOOK = Path(__file__).resolve().parents[1] / '.githooks' / 'pre-commit'


def _git(folder: Path, *arguments: str) -> None:
    """Run one git command in a folder and fail loudly if it fails."""
    run(['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.com', *arguments],
        cwd=folder, check=True, capture_output=True)


def _python(path: Path, label: str) -> None:
    """Write a stand-in interpreter that prints its label and the script it was given."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'#!/bin/sh\necho "{label} $1"\n')
    path.chmod(0o755)


class CommitHookTests(TestCase):
    """The hook prefers the checkout's venv, then the main checkout's, then ``python3``."""

    def used(self, folder: Path, path: Path) -> str:
        """Run the hook in a folder with a stand-in ``python3`` first on the path."""
        environment = {**os.environ, 'PATH': f'{path}{os.pathsep}{os.environ["PATH"]}'}
        result = run(['sh', str(HOOK)], cwd=folder, env=environment, capture_output=True, text=True, check=True)
        return result.stdout.strip()

    def test_the_hook_picks_the_project_python(self) -> None:
        with TemporaryDirectory() as temporary:
            base = Path(temporary).resolve()
            main, tree, system = base / 'main', base / 'tree', base / 'system'
            main.mkdir()
            _git(main, 'init', '-q')
            _git(main, 'commit', '-q', '--allow-empty', '-m', 'start')
            _git(main, 'worktree', 'add', '-q', str(tree))
            _python(system / 'python3', 'system')
            self.assertEqual(self.used(main, system), 'system tools/check_workbook_commit.py')
            self.assertEqual(self.used(tree, system), 'system tools/check_workbook_commit.py')
            _python(main / '.venv' / 'bin' / 'python', 'main-venv')
            self.assertEqual(self.used(main, system), 'main-venv tools/check_workbook_commit.py')
            self.assertEqual(self.used(tree, system), 'main-venv tools/check_workbook_commit.py')
            _python(tree / '.venv' / 'bin' / 'python', 'tree-venv')
            self.assertEqual(self.used(tree, system), 'tree-venv tools/check_workbook_commit.py')
