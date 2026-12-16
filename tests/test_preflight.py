"""Check the dependency locks and the preflight report that reads them."""

import ast
from pathlib import Path
import re
from unittest import TestCase

import preflight


ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = sorted((ROOT / '.github' / 'workflows').glob('*.yml'))
GUIDE = ROOT / 'tests' / 'README.md'
INSTALL = re.compile(r'pip install\b[^\n]*')


class LockTests(TestCase):
    """Every installed package is pinned to one version and its published hashes."""

    def test_each_lock_pins_and_hashes_every_package(self) -> None:
        for lock in preflight.LOCKS:
            with self.subTest(lock=lock.name):
                text = lock.read_text()
                self.assertTrue(preflight.locked_versions(text))
                self.assertEqual(preflight.unhashed(text), [])

    def test_each_lock_holds_the_versions_its_source_names(self) -> None:
        for lock in preflight.LOCKS:
            with self.subTest(lock=lock.name):
                locked = preflight.locked_versions(lock.read_text())
                for name, version in preflight.source_pins(lock.with_suffix('.in')).items():
                    self.assertEqual(locked.get(name), version, name)

    def test_the_test_lock_contains_the_build_lock(self) -> None:
        build, test = (preflight.locked_versions(lock.read_text()) for lock in preflight.LOCKS)
        self.assertEqual({name: test.get(name) for name in build}, build)
        self.assertIn('pypdf', test)
        self.assertIn('pdfplumber', test)

    def test_a_block_without_a_hash_is_named(self) -> None:
        text = 'alpha==1.0 \\\n    --hash=sha256:aa\nbeta==2.0\ngamma==3.0 \\\n    --hash=sha256:bb\n'
        self.assertEqual(preflight.unhashed(text), ['beta'])


class InstallCommandTests(TestCase):
    """CI and the maintainer guide install only from a lock, with hashes required."""

    def test_every_install_command_requires_hashes_from_a_lock(self) -> None:
        commands = [(path.name, command) for path in (*WORKFLOWS, GUIDE)
                    for command in INSTALL.findall(path.read_text())]
        self.assertTrue(commands)
        for source, command in commands:
            with self.subTest(source=source, command=command):
                self.assertRegex(command, r'--require-hashes -r tools/requirements(-test)?\.txt`?$')


class PreflightTests(TestCase):
    """The report names what blocks the checks and what only skips some of them."""

    def test_python_before_3_11_is_a_finding(self) -> None:
        self.assertIsNone(preflight.python_finding((3, 11, 0)))
        self.assertIsNone(preflight.python_finding((3, 12, 16)))
        self.assertIn('3.11', preflight.python_finding((3, 10, 14)) or '')

    def test_a_missing_or_different_package_is_a_finding(self) -> None:
        locked = {'openpyxl': '3.1.5', 'lxml': '6.1.1', 'pypdf': '6.21.4'}
        installed = {'openpyxl': '3.1.5', 'lxml': '6.0.0'}
        findings = preflight.package_findings(locked, installed.get)
        self.assertEqual(findings, ['lxml 6.0.0 is installed; the lock names 6.1.1',
                                    'pypdf is not installed; the lock names 6.21.4'])

    def test_a_marked_package_may_be_absent_only_where_its_condition_is_false(self) -> None:
        text = ("cffi==2.1.1 ; platform_python_implementation != 'PyPy' \\\n    --hash=sha256:aa\n"
                "pycparser==3.12 ; implementation_name != 'PyPy' and platform_python_implementation != 'PyPy' \\\n"
                "    --hash=sha256:bb\n"
                "odd==1.0 ; python_version < '3.13' or extra == 'x' \\\n    --hash=sha256:cc\n")
        locked = preflight.locked_versions(text)
        self.assertEqual(locked, {'cffi': '2.1.1', 'pycparser': '3.12', 'odd': '1.0'})
        cpython = {'platform_python_implementation': 'CPython', 'implementation_name': 'cpython'}
        pypy = {'platform_python_implementation': 'PyPy', 'implementation_name': 'pypy'}
        self.assertEqual(preflight.not_required(text, cpython), set())
        # A condition this tool cannot read keeps its package required.
        self.assertEqual(preflight.not_required(text, pypy), {'cffi', 'pycparser'})
        missing = preflight.package_findings(locked, {}.get, optional=preflight.not_required(text, cpython))
        self.assertEqual(len(missing), 3)
        self.assertEqual(preflight.package_findings(locked, {'odd': '1.0'}.get,
                                                    optional=preflight.not_required(text, pypy)), [])
        self.assertEqual(preflight.not_required(text), preflight.not_required(text, preflight.environment()))

    def test_the_tool_starts_on_the_stock_python_so_it_can_say_what_is_needed(self) -> None:
        """Python 3.9 must reach the version finding: no syntax or dataclass option it lacks."""
        tree = ast.parse((ROOT / 'tools' / 'preflight.py').read_text(), feature_version=(3, 9))
        options = {keyword.arg for node in ast.walk(tree) if isinstance(node, ast.Call)
                   and getattr(node.func, 'id', '') == 'dataclass' for keyword in node.keywords}
        self.assertEqual(options - {'frozen'}, set())

    def test_the_calc_version_is_read_from_its_banner(self) -> None:
        self.assertEqual(preflight.calc_version('LibreOffice 26.8.3.2 abcdef0123\n'), '26.8.3.2')
        self.assertIsNone(preflight.calc_version('not found'))

    def test_the_report_fails_only_on_findings(self) -> None:
        clean = preflight.Report((3, 12, 16), [], '26.8.3.2', {'workbook/build-template.xlsx': 'ab' * 32})
        self.assertEqual(clean.exit_code, 0)
        self.assertIn('LibreOffice Calc 26.8.3.2', clean.text)
        no_calc = preflight.Report((3, 12, 16), [], None, {})
        self.assertEqual(no_calc.exit_code, 0)
        self.assertIn('Calc checks will be skipped', no_calc.text)
        broken = preflight.Report((3, 12, 16), ['pypdf is not installed; the lock names 6.21.4'], '26.8.3.2', {})
        self.assertEqual(broken.exit_code, 1)
        self.assertIn('pypdf is not installed', broken.text)
