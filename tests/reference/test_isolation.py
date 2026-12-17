"""The reference folder stands alone: standard library and sibling modules only, and no read outside itself.

Static layer: every file in the folder is parsed and each forbidden construct is listed.
Dynamic layer: the folder's suite runs in a child `python -I` that records every import
and every opened path; an open is allowed only inside the folder, the standard library or
the system temporary folder.
"""
from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import unittest
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

FOLDER = Path(__file__).resolve().parent
REPO = FOLDER.parents[1]
CHILD_FLAG = 'REFERENCE_ISOLATION_CHILD'
# Modules that import by name, reach loaded modules or the import machinery, or start a process.
BANNED_MODULES = {'importlib', 'runpy', 'subprocess', 'site', 'ctypes', '_ctypes', 'multiprocessing', 'pkgutil',
                  'zipimport', 'builtins', 'gc'}
BANNED_NAMES = {'__import__', '__builtins__', 'exec', 'eval', 'compile'}
# Attributes that reach the import function or the builtins under any base: builtins.__import__, x.__builtins__.
BANNED_ATTRIBUTES = {'__import__', '__builtins__'}
# os functions that start a process, replace this one or change the working folder, under any alias.
PROCESS_CALLS = re.compile(r'system|popen|chdir|fchdir|fork|forkpty|posix_spawnp?|exec[lv]p?e?|spawn[lv]p?e?')
ENVIRONMENT_NAMES = {'environ', 'environb', 'getenv', 'getenvb', 'putenv', 'unsetenv'}
# sys attributes that change where imports come from, or (modules) hand out a module already loaded:
# a function taken from the module cache is an import by another name.
SYS_PATH_NAMES = {'path', 'meta_path', 'path_hooks', 'modules'}
# Runs in a child `python -I`: records every import and every opened path while the folder's own suite runs.
# A relative path is resolved against the working folder at the moment it is opened.
CHILD = r"""
import json, os, sys, sysconfig, tempfile, unittest
folder, pattern = sys.argv[1:3]
paths = sysconfig.get_paths()
base = {"base": sys.base_prefix, "platbase": sys.base_exec_prefix}
roots = {"stdlib": [paths["stdlib"], paths["platstdlib"], os.path.dirname(os.__file__)],
         "site": [paths["purelib"], paths["platlib"], sysconfig.get_path("purelib", vars=base),
                  sysconfig.get_path("platlib", vars=base)],
         "temp": [tempfile.gettempdir()]}
events = {"imports": [], "opens": []}
def hook(event, args):
    if event == "import":
        events["imports"].append(args[0])
    elif event == "open" and isinstance(args[0], (str, bytes, os.PathLike)):
        events["opens"].append(os.path.abspath(os.fsdecode(args[0])))
before = set(sys.modules)
sys.addaudithook(hook)
program = unittest.main(module=None, argv=["reference", "discover", "-s", folder, "-p", pattern], exit=False)
files = sorted({getattr(sys.modules[name], "__file__", None) or "" for name in set(sys.modules) - before} - {""})
print(json.dumps({"ran": program.result.testsRun, "ok": program.result.wasSuccessful(), "files": files,
                  "roots": roots, **events}))
"""


@contextmanager
def scratch_copy() -> Iterator[Path]:
    """Yield a copy of the folder inside a new temporary folder, and delete the copy afterwards.

    The copy is deleted by walking it with full paths, not with shutil.rmtree: rmtree opens each
    folder by a name relative to a directory handle, and the record of opened paths cannot tell
    such a name from one relative to the working folder, so it would be reported as a violation.
    """
    scratch = tempfile.mkdtemp()
    try:
        copy = Path(scratch) / 'reference'
        shutil.copytree(FOLDER, copy, ignore=shutil.ignore_patterns('__pycache__'))
        yield copy
    finally:
        for root, folders, files in os.walk(scratch, topdown=False):
            for name in files:
                os.unlink(os.path.join(root, name))
            for name in folders:
                os.rmdir(os.path.join(root, name))
        os.rmdir(scratch)


def tool_stems(repo: Path) -> frozenset[str]:
    """Return the module names in the repository's tools folder, from file names only."""
    return frozenset(path.stem for path in (repo / 'tools').glob('*.py'))


def static_violations(folder: Path, forbidden_stems: frozenset[str]) -> list[str]:
    """Walk every Python file in the folder, including imports inside functions, and list each broken rule."""
    files = sorted(folder.glob('*.py'))
    siblings = {path.stem for path in files}
    found = [f'{stem}.py has the same name as a tools module' for stem in sorted(siblings & forbidden_stems)]
    found += [f'{path.name} mentions the child flag {CHILD_FLAG}' for path in sorted(folder.iterdir())
              if path.is_file() and path.name != 'test_isolation.py' and CHILD_FLAG.encode() in path.read_bytes()]
    for path in files:
        own = path.name == 'test_isolation.py'
        tree = ast.parse(path.read_text(encoding='utf-8'), str(path))
        sys_names = {'sys'} | {alias.asname or alias.name for node in ast.walk(tree) if isinstance(node, ast.Import)
                               for alias in node.names if alias.name == 'sys'}
        modules = {alias.asname or alias.name.split('.')[0] for node in ast.walk(tree) if isinstance(node, ast.Import)
                   for alias in node.names}
        for node in ast.walk(tree):
            where = f'{path.name}:{getattr(node, "lineno", 0)}'
            names: list[str] = []
            used: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or '.'] if node.level == 0 else ['.']
                used = [alias.name for alias in node.names]
                found += [f'{where} uses sys.{name} through from sys import' for name in used if node.module == 'sys']
            elif isinstance(node, ast.Name) and node.id in BANNED_NAMES:
                found.append(f'{where} uses {node.id}')
            elif isinstance(node, ast.Attribute):
                used = [node.attr]
                base = node.value
                on_sys = isinstance(base, ast.Name) and base.id in sys_names or isinstance(base, ast.Attribute) and base.attr == 'sys'
                if node.attr in SYS_PATH_NAMES and on_sys:
                    found.append(f'{where} uses sys.{node.attr}')
                elif node.attr in BANNED_ATTRIBUTES:
                    found.append(f'{where} uses {node.attr}')
            elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'getattr'
                  and node.args and isinstance(node.args[0], ast.Name) and node.args[0].id in modules):
                found.append(f'{where} calls getattr on the module {node.args[0].id}')
            for name in used:
                if PROCESS_CALLS.fullmatch(name):
                    found.append(f'{where} uses {name}, which starts a process or changes the working folder')
                elif name in ENVIRONMENT_NAMES and not own:
                    found.append(f'{where} uses {name}; only test_isolation.py may read the environment')
            for name in names:
                top = name.split('.')[0]
                if top in BANNED_MODULES and not (top == 'subprocess' and own):
                    found.append(f'{where} imports {top}, which is not allowed here')
                elif top == 'test_isolation':
                    found.append(f'{where} imports test_isolation, which holds the child flag')
                elif top not in sys.stdlib_module_names and top not in siblings:
                    found.append(f'{where} imports {name}, which is neither standard library nor a sibling module')
    return found


def _inside(target: Path, roots: Iterable[Path]) -> bool:
    """Report whether the resolved target is one of the roots or lies under one."""
    return any(target == root or root in target.parents for root in roots)


def dynamic_violations(folder: Path, repo: Path, pattern: str = 'test_*.py') -> list[str]:
    """Run the folder's tests in a child `python -I` and list every import and open that left the allowed places.

    PYTHONPATH is set to the tools folder on purpose, but `-I` ignores it, so a tools import
    fails in the child; the attempt is still recorded and reported. An opened path is allowed
    only inside the folder under test, the interpreter's standard library (not its
    site-packages) or the system temporary folder. Everything else in the repository, and
    everything outside those places, is a violation. All roots come from the child's own
    sys, sysconfig and tempfile, and are compared after resolving symbolic links. A relative
    path is taken against the working folder at the time, also when it was opened relative to
    a directory handle, so such an open is reported unless it lands in an allowed place.
    """
    environment = {**os.environ, 'PYTHONPATH': str(repo / 'tools'), CHILD_FLAG: '1'}
    child = subprocess.run([sys.executable, '-I', '-c', CHILD, str(folder), pattern], capture_output=True, text=True,
                           env=environment, cwd=repo, timeout=600, check=False)
    if child.returncode or not child.stdout.strip():
        return [f'child run failed with code {child.returncode}: {child.stderr[-2000:]}']
    report = json.loads(child.stdout.strip().splitlines()[-1])
    found = [] if report['ok'] and report['ran'] else [f'child suite ran {report["ran"]} tests and did not pass: {child.stderr[-2000:]}']
    home, whole = [folder.resolve()], [repo.resolve()]
    stdlib, site, temp = ([Path(item).resolve() for item in report['roots'][key] if item] for key in ('stdlib', 'site', 'temp'))

    def standard(target: Path) -> bool:
        """Report whether the target is inside the standard library and not inside site-packages."""
        return _inside(target, stdlib) and not _inside(target, site)
    for opened in sorted(set(report['opens'])):
        target = Path(opened).resolve()
        if not (_inside(target, home) or standard(target) or _inside(target, temp) and not _inside(target, whole)):
            found.append(f'opened {target}')
    for loaded in report['files']:
        target = Path(loaded).resolve()
        if not (_inside(target, home) or standard(target)):
            found.append(f'loaded module file {target}')
    siblings = {path.stem for path in folder.glob('*.py')}
    for name in sorted(set(report['imports'])):
        top = name.split('.')[0]
        if top not in sys.stdlib_module_names and top not in siblings:
            found.append(f'tried to import {name}')
    return found


class StaticIsolationTest(unittest.TestCase):
    def planted(self, name: str, body: str) -> list[str]:
        """Copy the folder, add one file with the given body and return the static violations of the copy."""
        with scratch_copy() as copy:
            (copy / name).write_text(body, encoding='utf-8')
            return static_violations(copy, frozenset({'input_order'}))

    def test_folder_imports_only_standard_library_and_siblings(self) -> None:
        stems = tool_stems(REPO)
        if (REPO / 'tests' / 'reference') == FOLDER:
            self.assertIn('input_order', stems, 'the tools folder was not found next to tests/reference')
        self.assertEqual(static_violations(FOLDER, stems), [])

    def test_planted_import_inside_a_function_is_caught(self) -> None:
        found = self.planted('planted.py', 'def late() -> None:\n    """Import a tools module late."""\n    import input_order\n')
        self.assertEqual(found, ['planted.py:3 imports input_order, which is neither standard library nor a sibling module'])

    def test_each_forbidden_construct_is_caught(self) -> None:
        cases = {
            'import importlib\n': 'imports importlib',
            'from importlib import util\n': 'imports importlib',
            'import subprocess\n': 'imports subprocess',
            'import runpy\n': 'imports runpy',
            'import site\n': 'imports site',
            'from . import law\n': 'imports .',
            'import sys\nsys.path.insert(0, "tools")\n': 'uses sys.path',
            'from sys import path\n': 'uses sys.path',
            'x = __import__("input_order")\n': 'uses __import__',
            'exec("import input_order")\n': 'uses exec',
            'eval("1")\n': 'uses eval',
            'import risk_engine.tax\n': 'imports risk_engine.tax',
            'import ctypes\n': 'imports ctypes',
            'def late() -> None:\n    """Late."""\n    from ctypes import CDLL\n': 'imports ctypes',
            'import multiprocessing.pool\n': 'imports multiprocessing',
            'import os\nos.system("true")\n': 'uses system',
            'import os as o\no.popen("true")\n': 'uses popen',
            'import os\nos.execv("/bin/true", ["true"])\n': 'uses execv',
            'import os\nos.spawnlp(0, "true", "true")\n': 'uses spawnlp',
            'import os\nos.posix_spawn("/bin/true", ["true"], {})\n': 'uses posix_spawn',
            'import os\nos.chdir("tools")\n': 'uses chdir',
            'from os import chdir as move\n': 'uses chdir',
            'compile("1", "x", "eval")\n': 'uses compile',
            'import sys as s\ns.path.append("tools")\n': 'uses sys.path',
            'import os\nos.sys.path.append("tools")\n': 'uses sys.path',
            'import sys\nsys.meta_path.clear()\n': 'uses sys.meta_path',
            'from sys import modules\n': 'uses sys.modules through from sys import',
            'from sys import path as p\n': 'uses sys.path',
            'import os\nos.environ.get("X")\n': 'uses environ',
            'from os import getenv\n': 'uses getenv',
            'import test_isolation\n': 'imports test_isolation',
            # An engine function taken from the module cache, or an import by another route (H3-1 review).
            'import sys\nm = sys.modules["risk_engine.funding_domain"].select_funding_cent\n': 'uses sys.modules',
            'import sys\nm = sys.modules.get("risk_engine.funding_domain")\n': 'uses sys.modules',
            'import sys as s\nm = s.modules.get("risk_engine")\n': 'uses sys.modules',
            'import os\nm = os.sys.modules\n': 'uses sys.modules',
            'import sys\nil = sys.modules["importlib"]\nm = il.import_module("risk_engine")\n': 'uses sys.modules',
            'import pkgutil\nm = pkgutil.resolve_name("risk_engine.funding_domain")\n': 'imports pkgutil',
            'import builtins\nm = builtins.__import__("risk_engine")\n': ('imports builtins', 'uses __import__'),
            'import builtins\nm = getattr(builtins, "__imp" + "ort__")("risk_engine")\n':
                ('imports builtins', 'calls getattr on the module builtins'),
            'from builtins import __import__ as load\n': 'imports builtins',
            'm = __builtins__["__import__"]("risk_engine") if isinstance(__builtins__, dict) else None\n':
                'uses __builtins__',
            'import math\nm = math.__builtins__\n': 'uses __builtins__',
            'import zipimport\n': 'imports zipimport',
            'import gc\nm = [o for o in gc.get_objects() if type(o).__name__ == "module"]\n': 'imports gc',
            'import math\nf = getattr(math, "floor")\n': 'calls getattr on the module math',
            'import os.path as p\nf = getattr(p, "join")\n': 'calls getattr on the module p',
        }
        for body, expected in cases.items():
            messages = (expected,) if isinstance(expected, str) else expected
            with self.subTest(body=body):
                found = self.planted('planted.py', body)
                self.assertTrue(found, body)
                self.assertTrue(all(any(message in item for message in messages) for item in found), found)
                self.assertTrue(all(any(message in item for item in found) for message in messages), found)

    def test_getattr_on_a_value_that_is_not_a_module_is_allowed(self) -> None:
        """Reading a field of a record by name is not an import."""
        body = 'import math\nfrom fractions import Fraction\nv = getattr(Fraction(1, 2), "numerator") + math.floor(1.5)\n'
        self.assertEqual(self.planted('planted.py', body), [])

    def test_mention_of_the_child_flag_outside_test_isolation_is_caught(self) -> None:
        guard = f'import os\nQUIET = os.environ.get({CHILD_FLAG!r})\n'
        self.assertEqual(self.planted('planted.py', guard), [
            f'planted.py mentions the child flag {CHILD_FLAG}',
            'planted.py:2 uses environ; only test_isolation.py may read the environment'])
        self.assertEqual(self.planted('notes.json', json.dumps({'flag': CHILD_FLAG})), [f'notes.json mentions the child flag {CHILD_FLAG}'])

    def test_sibling_named_like_a_tools_module_is_caught(self) -> None:
        self.assertEqual(self.planted('input_order.py', '"""Shadow."""\n'), ['input_order.py has the same name as a tools module'])


@unittest.skipIf(os.environ.get(CHILD_FLAG), 'already inside the isolation child run')
class DynamicIsolationTest(unittest.TestCase):
    def planted(self, body: str) -> list[str]:
        """Copy the folder, add one test module with the given body and return what running that module reached."""
        with scratch_copy() as copy:
            (copy / 'test_planted.py').write_text(body, encoding='utf-8')
            return dynamic_violations(copy, REPO, 'test_planted.py')

    def test_suite_reaches_nothing_outside_the_folder_and_the_standard_library(self) -> None:
        self.assertEqual(dynamic_violations(FOLDER, REPO), [])

    def reached(self, *lines: str) -> list[str]:
        """Plant one passing test made of the given statements and return what running it reached."""
        body = ('import os\nimport pathlib\nimport tempfile\nimport unittest\nimport zipfile\n\n\n'
                'class Planted(unittest.TestCase):\n    def test_read(self) -> None:\n')
        return self.planted(body + ''.join(f'        {line}\n' for line in lines))

    def test_planted_open_of_a_tools_file_is_caught(self) -> None:
        target = REPO / 'tools' / 'input_order.py'
        self.assertEqual(self.reached(f'open({str(target)!r}, encoding="utf-8").close()'), [f'opened {target.resolve()}'])

    def test_planted_open_of_the_workbook_is_caught(self) -> None:
        target = REPO / 'workbook' / 'retirement-model.xlsm'
        self.assertEqual(self.reached(f'zipfile.ZipFile({str(target)!r}).close()'), [f'opened {target.resolve()}'])

    def test_planted_open_by_bytes_path_or_path_object_is_caught(self) -> None:
        target = REPO / 'tools' / 'input_order.py'
        for label, opener in (('bytes', f'open({os.fsencode(target)!r}, "rb").close()'),
                              ('path object', f'open(pathlib.Path({str(target)!r}), "rb").close()'),
                              ('os.open', f'os.close(os.open({os.fsencode(target)!r}, os.O_RDONLY))')):
            with self.subTest(kind=label):
                self.assertEqual(self.reached(opener), [f'opened {target.resolve()}'])

    def test_planted_change_of_folder_then_relative_open_is_caught(self) -> None:
        target = REPO / 'tools' / 'input_order.py'
        found = self.reached(f'os.chdir({str(target.parent)!r})', f'open({target.name!r}, encoding="utf-8").close()')
        self.assertEqual(found, [f'opened {target.resolve()}'])
        self.assertEqual(self.reached('open("tools/input_order.py", encoding="utf-8").close()'), [f'opened {target.resolve()}'])

    def test_planted_read_of_the_audit_record_is_caught(self) -> None:
        for name in ('tests/audit/v170_cases.json', 'tests/golden/texas_example_v170.json', 'tests/test_reference_tables.py'):
            target = REPO / name
            with self.subTest(name=name):
                self.assertTrue(target.is_file(), target)
                self.assertEqual(self.reached(f'open({str(target)!r}, encoding="utf-8").close()'), [f'opened {target.resolve()}'])

    def test_planted_open_outside_every_allowed_place_is_caught_even_when_the_file_is_missing(self) -> None:
        target = REPO.resolve().parent / 'no-such-folder-for-the-isolation-test' / 'data.json'
        found = self.reached('with self.assertRaises(FileNotFoundError):', f'    open({str(target)!r}, encoding="utf-8")')
        self.assertEqual(found, [f'opened {target}'])

    def test_planted_open_inside_site_packages_is_caught_even_where_it_sits_inside_the_standard_library(self) -> None:
        target = Path(sysconfig.get_path('purelib')).resolve()
        found = self.reached('with self.assertRaises(OSError):', f'    open({str(target)!r}, "rb")')
        self.assertEqual(found, [f'opened {target}'])

    def test_temporary_files_and_the_folder_itself_may_be_opened(self) -> None:
        found = self.reached('with tempfile.TemporaryFile() as handle:', '    handle.write(b"1")',
                             'open(pathlib.Path(__file__).with_name("law.json"), encoding="utf-8").close()')
        self.assertEqual(found, [])

    def test_planted_import_inside_a_function_is_caught_when_it_runs(self) -> None:
        body = ('import unittest\n\n\nclass Planted(unittest.TestCase):\n    def test_late(self) -> None:\n'
                '        with self.assertRaises(ImportError):\n            import input_order\n')
        self.assertEqual(self.planted(body), ['tried to import input_order'])



class WalkIsolationTest(unittest.TestCase):
    """H3-1: the legal set and the cent oracle stand apart from the walk they will check.

    The folder reaches none of ``risk_engine.funding_direct``, ``allocation.exhaustion`` or the
    walk's legal-set code (``next_legal_request``); the general rules above already refuse any
    tools import, and these planted imports show that each of the three is refused by name, in
    the source and when it runs under ``python -I``.
    """

    PLANTED = {
        'from risk_engine import funding_direct\n': 'imports risk_engine',
        'import risk_engine.funding_direct\n': 'imports risk_engine.funding_direct',
        'from risk_engine.allocation import exhaustion\n': 'imports risk_engine.allocation',
        'from risk_engine.funding_direct import next_legal_request\n': 'imports risk_engine.funding_direct',
        'import funding_direct\n': 'imports funding_direct',
    }

    def test_the_legal_set_and_the_oracle_are_in_the_folder_and_clean(self) -> None:
        """Both modules sit in the folder, the folder is clean, and neither names the walk's code."""
        for name in ('legal_requests.py', 'cent_oracle.py'):
            self.assertTrue((FOLDER / name).is_file(), name)
            text = (FOLDER / name).read_text(encoding='utf-8')
            for walk in ('funding_direct', 'next_legal_request', 'allocation.exhaustion', 'risk_engine'):
                self.assertNotIn(walk, text.replace('``funding_domain.select_funding_cent``', ''), (name, walk))
        self.assertEqual(static_violations(FOLDER, tool_stems(REPO)), [])

    def test_each_planted_import_of_the_walk_is_caught(self) -> None:
        """Static layer: each import of the walk's code is named."""
        for body, message in self.PLANTED.items():
            with self.subTest(body=body), scratch_copy() as copy:
                (copy / 'planted.py').write_text(body, encoding='utf-8')
                found = static_violations(copy, frozenset())
                self.assertTrue(found and all(message in item for item in found), found)

    @unittest.skipIf(os.environ.get(CHILD_FLAG), 'already inside the isolation child run')
    def test_a_planted_import_of_the_walk_is_caught_when_it_runs(self) -> None:
        """Dynamic layer: under python -I the attempt is recorded and reported."""
        body = ('import unittest\n\n\nclass Planted(unittest.TestCase):\n    def test_walk(self) -> None:\n'
                '        with self.assertRaises(ImportError):\n            from risk_engine import funding_direct\n')
        with scratch_copy() as copy:
            (copy / 'test_planted.py').write_text(body, encoding='utf-8')
            self.assertEqual(dynamic_violations(copy, REPO, 'test_planted.py'), ['tried to import risk_engine'])

if __name__ == '__main__':
    unittest.main()
