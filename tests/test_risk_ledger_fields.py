"""The ledger field registry: one name for every column of the annual sheets.

Invariants, written before the code:

1. The registry holds 222 fields: Projection 86, Cash_Flow 49, Healthcare 32, Roth_Access 42
   and Checks 13. A sheet has one field a column and one column a field.
2. A field's v1.7.0 column and header are row 4 of each of the twelve frozen v1.7.0 records,
   and every header in those rows is registered. The records hold no Checks sheet, so its 13
   fields are compared with the tracked workbook only.
3. A field's current column and header are row 4 of the tracked workbook, and every header
   there is registered.
4. A name, its sheet and its v1.7.0 column never change: their digest is pinned here.
5. A name is its header under the one naming rule of ``tools/ledger_fields.py``.
6. ``tools/risk_engine/ledger.py`` and the VBA constants are a pure function of the registry;
   the committed Python file equals a fresh write.
7. No file under ``tools`` or ``tests`` gains a hand-written ledger coordinate: the count for
   each file is pinned in ``tests/ledger_coordinate_census.json``.
8. Nothing that builds the workbook reads the registry in this pull request.

No test here starts LibreOffice or changes a workbook.
"""

from __future__ import annotations

import ast
import io
import json
import re
from collections import Counter
from collections.abc import Mapping
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest import TestCase, main
from unittest.mock import patch

import ledger_fields
import shared_state_baseline
from ledger_fields import Field
from risk_engine import ledger
from vba_declarations import RESERVED
from xlsx_read import Workbook

ROOT = Path(__file__).resolve().parents[1]
WORKBOOK = ROOT / 'workbook' / 'retirement-model.xlsm'
COUNTS = {'Projection': 86, 'Cash_Flow': 49, 'Healthcare': 32, 'Roth_Access': 42, 'Checks': 13}
# Name, sheet and v1.7.0 column of the 222 fields. A field added later has no v1.7.0 column and
# is left out, so this value changes only if a v1.7.0 field is renamed, moved or removed.
V170_NAMES = '6d8e8a27aadeba89f73db10278a499893f65a999f44b99ef18e355bdcc252e34'
# The naming rule: these parts of a header are rewritten, then every run of other characters
# becomes one underscore. The first three put the person first or name the count of years.
SPELLED_OUT = (
    ('Age You', 'primary age'), ('Age Sp.', 'spouse age'), ('Yr', 'year index'), ('401(k)', '401k'),
    ('72(t)', '72t'), ('contrib.', 'contribution'), ('a/c', 'account'), ('Fed ', 'federal '),
    (' std ', ' standard '), ('Non-SS', 'non social security'), ("today's $", 'todays dollars'),
    (' as % of ', ' to '), (' / ', ' to '),
)
Rows = dict[str, dict[str, str]]
Cells = Mapping[str, object]


def named(header: str) -> str:
    """Return the field part of a name for a row-4 header, by the naming rule."""
    for written, spelled in SPELLED_OUT:
        header = header.replace(written, spelled)
    return re.sub(r'[^a-z0-9]+', '_', header.lower()).strip('_')


def at(sheet: str, cell: str) -> str:
    """Join a sheet and a cell, so that this file writes no coordinate the census would count."""
    return f'{sheet}!{cell}'


def split(address: str) -> tuple[str, int]:
    """Split a cell address into its column letter and row number."""
    match = re.fullmatch(r'([A-Z]+)([0-9]+)', address)
    assert match is not None, address
    return match.group(1), int(match.group(2))


def header_row(cells: Cells) -> dict[str, str]:
    """Return the row-4 text of one sheet by column letter."""
    return {column: str(value) for address, value in cells.items()
            for column, row in (split(address),) if row == ledger_fields.HEADER_ROW}


def tracked_cells() -> dict[str, dict[str, object]]:
    """Read the saved cells of the five ledger sheets of the tracked workbook."""
    with Workbook(WORKBOOK) as book:
        return {sheet: {cell.coordinate: cell.value for row in book[sheet].iter_rows() for cell in row
                        if cell.value is not None}
                for sheet in ledger_fields.SHEETS}


def reads_registry(path: Path) -> bool:
    """Say whether a Python file imports the registry or its generated constants."""
    modules = ('ledger_fields', 'risk_engine.ledger')
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import) and any(alias.name in modules for alias in node.names):
            return True
        if isinstance(node, ast.ImportFrom):
            module = node.module or ''
            if module in modules or (node.level > 0 and module == 'ledger'):
                return True
            package = module == 'risk_engine' or (node.level > 0 and not module)
            if package and any(alias.name == 'ledger' for alias in node.names):
                return True
    return False


def kind(value: object) -> str:
    """Say whether a saved value is text, a whole number or another number."""
    if isinstance(value, str) and value.lstrip('-').startswith('0x'):
        value = float.fromhex(value)
    if isinstance(value, str):
        return 'text'
    assert isinstance(value, (int, float)) and not isinstance(value, bool), value
    return 'integer' if float(value).is_integer() else 'number'


class RegistryTests(TestCase):
    """The registry file agrees with the frozen records and the tracked workbook."""

    @classmethod
    def setUpClass(cls) -> None:
        """Load the registry, the twelve records and the tracked workbook once."""
        cls.fields = ledger_fields.load()
        cls.records = {case.name: shared_state_baseline.read(case) for case in shared_state_baseline.CASES}
        cls.tracked = tracked_cells()

    def test_the_registry_holds_every_field_of_the_five_sheets(self) -> None:
        """Invariant 1: 222 fields, counted by sheet, in sheet and column order."""
        self.assertEqual(dict(Counter(field.sheet for field in self.fields)), COUNTS)
        self.assertEqual(len(self.fields), 222)
        self.assertEqual(ledger_fields.problems(self.fields), [])
        order = [(ledger_fields.SHEETS.index(field.sheet), field.index) for field in self.fields]
        self.assertEqual(order, sorted(order))
        for sheet, count in COUNTS.items():
            self.assertEqual([field.index for field in self.fields if field.sheet == sheet], list(range(1, count + 1)))

    def test_v170_columns_and_headers_are_row_4_of_the_twelve_frozen_records(self) -> None:
        """Invariant 2: each record's row 4 is the registry's v1.7.0 view, in both directions."""
        self.assertEqual(len(self.records), 12)
        recorded = [field for field in self.fields if field.sheet != 'Checks']
        compared = 0
        for name, sheets in self.records.items():
            with self.subTest(record=name):
                self.assertEqual(sorted(sheets), sorted(set(ledger_fields.SHEETS) - {'Checks'}))
                rows = {sheet: header_row(cells) for sheet, cells in sheets.items()}
                self.assertEqual(ledger_fields.header_problems(recorded, rows, v170=True, source=name), [])
                compared += sum(map(len, rows.values()))
        # 209 headers in each of twelve records; the 13 Checks fields are in no record.
        self.assertEqual((compared, len(self.fields) - len(recorded)), (12 * 209, 13))

    def test_current_columns_and_headers_are_row_4_of_the_tracked_workbook(self) -> None:
        """Invariant 3: the tracked workbook's row 4 is the registry's current view, in both directions."""
        rows = {sheet: header_row(cells) for sheet, cells in self.tracked.items()}
        self.assertEqual(sum(map(len, rows.values())), 222)
        self.assertEqual(ledger_fields.header_problems(self.fields, rows, v170=False, source='tracked'), [])
        # The tracked workbook is still v1.7.0, which is the only frozen source for Checks.
        self.assertEqual(ledger_fields.header_problems(self.fields, rows, v170=True, source='tracked'), [])

    def test_a_name_and_its_v170_column_never_change(self) -> None:
        """Invariant 4: the names, sheets and v1.7.0 columns of the v1.7.0 fields are pinned."""
        lines = [f'{field.name}\t{field.sheet}\t{field.v170_column}' for field in self.fields if field.v170_column]
        self.assertEqual(len(lines), 222)
        self.assertEqual(sha256('\n'.join(lines).encode('ascii')).hexdigest(), V170_NAMES)

    def test_each_name_is_its_header_under_the_naming_rule(self) -> None:
        """Invariant 5: a name is the sheet in lower case, a dot and the header spelled out."""
        for field in self.fields:
            with self.subTest(field=field.name):
                self.assertEqual(field.name, f'{field.sheet.lower()}.{named(field.header)}')
        used = {written for written, _ in SPELLED_OUT for field in self.fields if written in field.header}
        self.assertEqual(used, {written for written, _ in SPELLED_OUT}, 'every rewrite of the rule is in use')

    def test_each_type_and_unit_fits_the_saved_values(self) -> None:
        """A text field holds only text, a whole-number field only whole numbers, a number field no text."""
        allowed = {'text': {'text'}, 'integer': {'integer'}, 'number': {'integer', 'number'}}
        books = dict(self.records) | {'tracked': self.tracked}
        checked = 0
        for field in self.fields:
            seen: Counter[str] = Counter()
            for cells in books.values():
                for row in range(ledger_fields.FIRST_ROW, ledger_fields.LAST_ROW + 1):
                    value = cells.get(field.sheet, {}).get(f'{field.v170_column}{row}')
                    if value is not None and value != '':
                        seen[kind(value)] += 1
            with self.subTest(field=field.name):
                self.assertTrue(seen, 'a field has saved values to compare')
                self.assertLessEqual(set(seen), allowed[field.type], dict(seen))
                self.assertEqual(field.type == 'integer', field.unit in ('age', 'year', 'count', 'flag'))
            checked += sum(seen.values())
        self.assertGreater(checked, 100_000)

    def test_each_broken_rule_is_named(self) -> None:
        """``problems`` names a bad name, sheet, unit, type, writer, column, header and each duplicate."""
        first, second = self.fields[8], self.fields[9]
        cases = {
            'a name is': replace(first, name='projection.Gross Wages'),
            'a name is the sheet': replace(first, name='cash_flow.gross_wages'),
            'unknown sheet': replace(first, sheet='Summary', name='summary.gross_wages'),
            'unknown unit': replace(first, unit='dollars'),
            'unknown type': replace(first, type='float'),
            'unknown writer': replace(first, written_by='quote'),
            'disagree': replace(first, index=first.index + 1),
            'is not a column letter': replace(first, v170_column='9'),
            'must be ASCII text': replace(first, header=''),
            'both be text or neither': replace(first, unit='text'),
            'name projection.401k_deferrals is used 2 times': replace(first, name=second.name),
            'constant PROJECTION_401K_DEFERRALS is used 2 times': replace(first, name=second.name),
            f'column {at("Projection", "J")} is used 2 times': replace(first, column='J', index=10),
            f'v1.7.0 column {at("Projection", "J")} is used 2 times': replace(first, v170_column='J'),
            'header Projection: 401(k) deferrals is used 2 times': replace(first, header=second.header),
        }
        for message, broken in cases.items():
            with self.subTest(message=message):
                found = ledger_fields.problems([broken, *self.fields[9:]])
                self.assertTrue(any(message in problem for problem in found), found)
        later = replace(first, name='projection.added_later', column='CI', index=87, v170_column='', header='Added later')
        self.assertEqual(ledger_fields.problems([*self.fields, later]), [])

    def test_a_stale_header_row_is_named(self) -> None:
        """``header_problems`` names a moved field, a changed header, an unregistered one and a missing sheet."""
        rows: Rows = {sheet: header_row(cells) for sheet, cells in self.tracked.items()}

        def found(changed: Rows, *, v170: bool = False) -> list[str]:
            """Compare the registry with changed header rows."""
            return ledger_fields.header_problems(self.fields, changed, v170=v170, source='case')

        renamed = rows | {'Projection': rows['Projection'] | {'I': 'Pay'}}
        self.assertEqual(found(renamed),
                         [f"case: {at('Projection', 'I4')} is 'Pay', not 'Gross wages' (projection.gross_wages)"])
        extra = rows | {'Checks': rows['Checks'] | {'N': 'New check'}}
        self.assertEqual(found(extra), [f"case: {at('Checks', 'N4')} 'New check' is not in the registry"])
        short = rows | {'Checks': {column: text for column, text in rows['Checks'].items() if column != 'M'}}
        self.assertEqual(found(short), [f'case: checks.taxable_basis_reconciliation has no header at {at("Checks", "M4")}'])
        self.assertEqual(found({sheet: row for sheet, row in rows.items() if sheet != 'Checks'}),
                         ['case: no Checks sheet for 13 registered fields'])
        # A field that moved keeps its v1.7.0 column: the old record still matches, the new workbook must too.
        moved = [replace(field, column='CI', index=87) if field.name == 'projection.gross_wages' else field
                 for field in self.fields]
        self.assertEqual(ledger_fields.header_problems(moved, rows, v170=True, source='case'), [])
        self.assertEqual(len(ledger_fields.header_problems(moved, rows, v170=False, source='case')), 2)

    def test_a_registry_file_that_breaks_a_rule_does_not_load(self) -> None:
        """``load`` refuses a wrong layout row, a missing key and a broken field, naming each."""
        record = json.loads(ledger_fields.REGISTRY.read_text())
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / 'ledger_fields.json'
            for message, change in (
                ('header_row is 3, not 4', lambda r: r.update(header_row=3)),
                ('field 1 must hold exactly the text keys', lambda r: r['fields'][0].pop('unit')),
                ("column 'a' is not a column letter", lambda r: r['fields'][0].update(column='a')),
                ('unknown writer', lambda r: r['fields'][0].update(written_by='quote')),
            ):
                broken = json.loads(json.dumps(record))
                change(broken)
                path.write_text(json.dumps(broken))
                with self.subTest(message=message), self.assertRaisesRegex(ValueError, re.escape(message)):
                    ledger_fields.load(path)


class GeneratedTests(TestCase):
    """The generated constants are a fresh, complete write of the registry."""

    @classmethod
    def setUpClass(cls) -> None:
        """Load the registry once."""
        cls.fields = ledger_fields.load()

    def test_the_committed_constants_are_fresh(self) -> None:
        """Invariant 6: the committed file equals a fresh write and ``--check`` passes."""
        self.assertEqual(ledger_fields.GENERATED.read_text(), ledger_fields.emit(self.fields))
        self.assertFalse(ledger_fields.stale())
        self.assertEqual(ledger_fields.main(['--check']), 0)

    def test_a_hand_edit_or_a_registry_change_makes_the_constants_stale(self) -> None:
        """``--check`` fails after a hand edit, a missing file or a registry change, and a write repairs it."""
        with TemporaryDirectory() as temporary:
            registry, generated = Path(temporary) / 'ledger_fields.json', Path(temporary) / 'ledger.py'
            registry.write_text(ledger_fields.REGISTRY.read_text())
            self.assertTrue(ledger_fields.stale(registry, generated))
            generated.write_text(ledger_fields.emit(self.fields))
            self.assertFalse(ledger_fields.stale(registry, generated))
            generated.write_text(generated.read_text().replace("'Projection', 'I', 'I', 9", "'Projection', 'J', 'I', 9"))
            self.assertTrue(ledger_fields.stale(registry, generated))
            errors = io.StringIO()
            with patch.object(ledger_fields, 'GENERATED', generated):
                with redirect_stderr(errors):
                    self.assertEqual(ledger_fields.main(['--check']), 1)
                self.assertIn('ledger.py is stale', errors.getvalue())
                self.assertEqual(ledger_fields.main([]), 0)
                self.assertEqual(ledger_fields.main(['--check']), 0)
            self.assertEqual(generated.read_text(), ledger_fields.GENERATED.read_text())
            generated.write_text(ledger_fields.emit(self.fields))
            registry.write_text(registry.read_text().replace('"Gross wages"', '"Pay"'))
            self.assertTrue(ledger_fields.stale(registry, generated))

    def test_the_python_constants_hold_every_field(self) -> None:
        """One constant a field, ``BY_NAME`` by name and ``COLUMNS`` from the left of each sheet."""
        self.assertEqual(list(ledger.BY_NAME.values()), list(self.fields))
        self.assertEqual(list(ledger.COLUMNS), list(ledger_fields.SHEETS))
        for sheet, fields in ledger.COLUMNS.items():
            self.assertEqual(fields, tuple(field for field in self.fields if field.sheet == sheet))
        for field in self.fields:
            self.assertIs(getattr(ledger, ledger_fields.constant(field.name)), ledger.BY_NAME[field.name])
        self.assertIsInstance(ledger.PROJECTION_GROSS_WAGES, Field)
        self.assertEqual((ledger.PROJECTION_GROSS_WAGES.column, ledger.PROJECTION_GROSS_WAGES.index), ('I', 9))
        self.assertEqual((ledger.HEADER_ROW, ledger.FIRST_ROW, ledger.LAST_ROW), (4, 5, 130))

    def test_the_vba_constants_are_valid_and_complete(self) -> None:
        """Each field is one ASCII ``Public Const`` with a legal, unique VBA name and its column number."""
        source = ledger_fields.emit_vba(self.fields)
        self.assertTrue(source.isascii())
        self.assertTrue(source.startswith('Attribute VB_Name = "LedgerFields"\nOption Explicit\n'))
        constants = dict(re.findall(r'^Public Const ([A-Za-z0-9_]+) As Long = ([0-9]+)$', source, re.MULTILINE))
        self.assertEqual(source.count('Public Const'), len(constants))
        expected = {ledger_fields.constant(field.name): str(field.index) for field in self.fields}
        expected |= {'LEDGER_HEADER_ROW': '4', 'LEDGER_FIRST_ROW': '5', 'LEDGER_LAST_ROW': '130'}
        self.assertEqual(constants, expected)
        self.assertEqual(len({name.lower() for name in constants}), 225, 'VBA names ignore case')
        for name in constants:
            self.assertRegex(name, r'^[A-Z][A-Z0-9_]{0,254}$')
            self.assertNotIn(name.lower(), RESERVED)
        self.assertLessEqual(max(map(len, source.splitlines())), 1023)

    def test_a_report_reference_comes_from_the_name(self) -> None:
        """``ref`` gives the absolute cell of a field and refuses an unknown name or row."""
        self.assertEqual(ledger_fields.ref('projection.gross_wages', 6), at('Projection', '$I$6'))
        self.assertEqual(ledger_fields.ref('checks.reconciliation', 130), at('Checks', '$J$130'))
        for field in self.fields:
            self.assertEqual(ledger_fields.ref(field.name, 5), f'{field.sheet}!${field.column}$5')
        with self.assertRaises(KeyError):
            ledger_fields.ref('projection.wages', 6)
        outside: list[Any] = [3, 131, True, 6.0]
        for row in outside:
            with self.subTest(row=row), self.assertRaises(ValueError):
                ledger_fields.ref('projection.gross_wages', row)

    def test_the_command_prints_and_rejects(self) -> None:
        """``--names`` lists 222 fields, ``--vba`` the module, and an unknown option is refused."""
        for option, lines in (('--names', 222), ('--vba', len(ledger_fields.emit_vba(self.fields).splitlines()))):
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(ledger_fields.main([option]), 0)
            self.assertEqual(len(output.getvalue().splitlines()), lines)
        with redirect_stderr(io.StringIO()):
            self.assertEqual(ledger_fields.main(['--write']), 2)


class CensusTests(TestCase):
    """Hand-written ledger coordinates are counted, named by file and not allowed to grow."""

    def test_no_file_gains_a_hand_written_coordinate(self) -> None:
        """Invariant 7: the count for each file equals its pin; more is a new coordinate, fewer lowers the pin."""
        pinned = json.loads(ledger_fields.CENSUS.read_text())
        found = ledger_fields.coordinate_census()
        grown = {name: (pinned['files'].get(name, 0), count) for name, count in found['files'].items()
                 if count > pinned['files'].get(name, 0)}
        self.assertEqual(grown, {}, 'new hand-written ledger coordinates (pinned, found): use the registry name')
        shrunk = {name: (count, found['files'].get(name, 0)) for name, count in pinned['files'].items()
                  if found['files'].get(name, 0) < count}
        self.assertEqual(shrunk, {}, 'coordinates were removed (pinned, found): lower the pin with --census')
        self.assertEqual(found, pinned)
        self.assertEqual(ledger_fields.CENSUS.read_text(), ledger_fields.census_text(found))
        self.assertEqual(found['total'], sum(found['files'].values()))
        self.assertNotIn('tools/ledger_fields.py', found['files'])
        self.assertNotIn('tests/test_risk_ledger_fields.py', found['files'])
        self.assertNotIn('tools/risk_engine/ledger.py', found['files'])

    def test_the_census_counts_each_written_form_and_nothing_else(self) -> None:
        """Each way of writing a sheet and column counts once; names, words and built references do not."""
        vba = 'Worksheets("{}").Range({})'
        counted = [
            at('Projection', '$G$5'), at('Projection', 'BN6'), at("'Cash_Flow'", 'C6'), at('Trial_Projection', 'G{row}'),
            at('Healthcare', 'K'), at('Roth_Access', '$T$6:$T$130'), at('Checks', 'J'), at("'Trial_Checks'", 'N6'),
            vba.format('Trial_Projection', '"BH5"'), vba.format('Cash_Flow', '"$D$5"'),
        ]
        ignored = [
            at('Inputs', '$B$70'), at('Projection', '${column}$5'), at('Projection', '{column}6'), 'Projection sheet',
            at('Projection', 'Gross'), vba.format('Projection', 'ADDRESS'), at('Tax_Tables', 'A214'),
            "projection['BT']", at('Report_Data', '$Q$2'),
        ]
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            for folder in ('tools', 'tests', 'tools/.hidden', 'tests/__pycache__', 'docs'):
                (root / folder).mkdir(parents=True)
            (root / 'tools' / 'author.py').write_text('\n'.join(counted + ignored))
            (root / 'tests' / 'clean.py').write_text('\n'.join(ignored))
            (root / 'tests' / 'record.json').write_text(json.dumps({'cell': counted[0]}))
            (root / 'tests' / 'packed.gz').write_bytes(b'\x1f\x8b\xff\xfe')
            for skipped in ('tools/.hidden/a.py', 'tests/__pycache__/a.py', 'docs/a.md', 'tests/pin.json'):
                (root / skipped).write_text(counted[0])
            census = ledger_fields.coordinate_census(root, pin=root / 'tests' / 'pin.json')
            self.assertEqual(census['files'], {'tools/author.py': len(counted), 'tests/record.json': 1})
            self.assertEqual((census['total'], census['files_with_coordinates']), (11, 2))
            self.assertEqual(census['not_text_by_suffix'], {'.gz': 1})
            (root / 'tests' / 'clean.py').write_text(counted[1])
            self.assertEqual(ledger_fields.coordinate_census(root, pin=root / 'tests' / 'pin.json')['total'], 12)

    def test_nothing_that_builds_the_workbook_reads_the_registry(self) -> None:
        """Invariant 8: under ``tools`` only the generated constants import the registry, and nothing imports them."""
        readers = [str(path.relative_to(ROOT)) for path in sorted((ROOT / 'tools').rglob('*.py')) if reads_registry(path)]
        self.assertEqual(readers, ['tools/risk_engine/ledger.py'])
        with TemporaryDirectory() as temporary:
            for line in ('import ledger_fields', 'from ledger_fields import ref', 'import risk_engine.ledger',
                         'from risk_engine import annual, ledger', 'from . import (\n    annual,\n    ledger,\n)',
                         'from .ledger import BY_NAME', 'from risk_engine.ledger import COLUMNS'):
                path = Path(temporary) / 'author.py'
                path.write_text(line + '\n')
                with self.subTest(line=line):
                    self.assertTrue(reads_registry(path))
            path.write_text('import json\nfrom risk_engine import annual\nledger = {}\n')
            self.assertFalse(reads_registry(path))


if __name__ == '__main__':
    main()
