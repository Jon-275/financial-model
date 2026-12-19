"""Hold every numeric cell writer and the engine comparison to the two cell rules.

Lead ruling of 2026-12-17 23:30, from the Excel for Mac measurement
(``docs/development/excel-digits.md``): Excel holds -0 and every subnormal number as 0 in
a cell. So a cell writer writes -0 as 0 and counts and names each such cell, while the
exact transport keeps -0; and no shipped or compared value may be subnormal
(0 < |x| < 2.2250738585072014e-308), which is refused with the cell or field named.

1. ``CellNumbers``: -0 becomes +0, counted and named; a subnormal is refused by name;
   every other value is returned with the same bits.
2. ``xlsx_values.write_values`` (inputs, captures and run state) and
   ``risk_workbook._replace_snapshot`` (risk results) write +0 for -0 and return the
   named count, and refuse a subnormal before any file is written.
3. ``cache_model.py`` (cached formula and chart values) writes every number through
   ``CellNumbers`` and prints its count.
4. The engine comparison (``engine_parity.compare_values``, and so ``compare_facts`` and the
   kernel ledgers) counts and names a subnormal value on either side and fails the gate;
   only the transport's stub, whose values are the format edges themselves, allows them.
5. The authoring writers (``workbook_plan.write_plan`` for ``model_plan.py``'s constants,
   ``author_model.author`` and ``package_model.py``) write +0 for -0, print the named count,
   and refuse a subnormal value, naming its cell, before their file is written.
6. ``annual.reconcile`` (``held_to_workbook``) refuses a subnormal value on any of its three
   compared sides, naming the side and the cell. It writes no cell, so the -0 rule does not apply.
7. ``mfs_workbook.py`` (the separate-returns diagnostic) writes its ``Decimal`` amounts through
   ``CellNumbers``: -0 becomes 0, counted, named and printed; a subnormal amount is refused, naming
   its cell, before the workbook is saved.
"""

from __future__ import annotations

import math
import re
import sys
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, main
from zipfile import ZipFile

from lxml import etree
from openpyxl import Workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import engine_parity as parity
import mfs_workbook
import package_model
import risk_workbook
from author_model import author
from cell_numbers import SMALLEST_NORMAL, CellNumbers, SubnormalValue, is_negative_zero, is_subnormal
from ledger_fields import ref
from risk_engine import annual
from workbook_plan import read_plan, write_plan
from xlsx_values import X, sheet_parts, write_values

TINY = math.ldexp(1.0, -1074)
LARGEST_SUBNORMAL = SMALLEST_NORMAL - TINY


def bits(value: float) -> str:
    """A double's 64 bits as hexadecimal text, so -0 and 0 differ."""
    return value.hex()


def saved_values(workbook: Path, sheet: str) -> dict[str, str | None]:
    """The ``<v>`` text of every cell of a sheet, by address."""
    with ZipFile(workbook) as archive:
        root = etree.fromstring(archive.read(sheet_parts(archive)[sheet]))
    return {cell.get('r'): cell.findtext(X + 'v') for cell in root.iter(X + 'c')}


class Rules(TestCase):
    """1. The two rules on single values."""

    def test_negative_zero_is_written_as_zero_and_named(self) -> None:
        numbers = CellNumbers()
        self.assertEqual(bits(numbers.cell('Inputs!D5', -0.0)), bits(0.0))
        self.assertEqual(numbers.text('Inputs!D6', -0.0), '0.0')
        self.assertEqual(bits(numbers.cell('Inputs!D7', 0.0)), bits(0.0))
        self.assertEqual(numbers.negative_zeros, ['Inputs!D5', 'Inputs!D6'])
        self.assertEqual(numbers.report(), '2 negative zeros written as 0: Inputs!D5, Inputs!D6.')
        self.assertEqual(CellNumbers().report(), '0 negative zeros written as 0.')

    def test_a_subnormal_value_is_refused_by_name(self) -> None:
        numbers = CellNumbers()
        for value in (TINY, -TINY, LARGEST_SUBNORMAL, -LARGEST_SUBNORMAL):
            with self.assertRaisesRegex(SubnormalValue, r'^Risk_Data!AF9 holds the subnormal number '):
                numbers.cell('Risk_Data!AF9', value)
        self.assertEqual(numbers.negative_zeros, [])

    def test_every_other_value_keeps_its_bits(self) -> None:
        numbers = CellNumbers()
        for value in (0.0, SMALLEST_NORMAL, -SMALLEST_NORMAL, 1.0, -0.01, 0.1 + 0.2, 1.7976931348623157e308,
                      math.inf, 2 ** 53, 0):
            self.assertEqual(repr(numbers.cell('A1', value)), repr(value))
        self.assertEqual(numbers.negative_zeros, [])
        self.assertEqual((is_subnormal(SMALLEST_NORMAL), is_subnormal(LARGEST_SUBNORMAL), is_subnormal(0.0),
                          is_negative_zero(-0.0), is_negative_zero(0.0), is_negative_zero(0)),
                         (False, True, False, True, False, False))
        self.assertEqual(SMALLEST_NORMAL, 2.2250738585072014e-308)


class Writers(TestCase):
    """2 and 3. The workbook writers."""

    def shell(self, folder: Path) -> Path:
        """A workbook with one sheet named ``Inputs``."""
        book = Workbook()
        book.active.title = 'Inputs'
        book.save(folder / 'shell.xlsx')
        book.close()
        return folder / 'shell.xlsx'

    def test_write_values_writes_negative_zero_as_zero_and_names_it(self) -> None:
        with TemporaryDirectory() as scratch:
            shell = self.shell(Path(scratch))
            numbers = write_values(shell, Path(scratch) / 'out.xlsx', {'Inputs': {'A1': -0.0, 'A2': 1.5, 'A3': -0.0,
                                                                                  'A4': 0.0}})
            self.assertEqual(saved_values(Path(scratch) / 'out.xlsx', 'Inputs'),
                             {'A1': '0.0', 'A2': '1.5', 'A3': '0.0', 'A4': '0.0'})
            self.assertEqual(numbers.negative_zeros, ['Inputs!A1', 'Inputs!A3'])

    def test_write_values_refuses_a_subnormal_value_before_writing(self) -> None:
        with TemporaryDirectory() as scratch:
            shell = self.shell(Path(scratch))
            with self.assertRaisesRegex(SubnormalValue, r'^Inputs!B7 holds the subnormal number 5e-324\.'):
                write_values(shell, Path(scratch) / 'out.xlsx', {'Inputs': {'A1': 1.0, 'B7': TINY}})
            self.assertFalse((Path(scratch) / 'out.xlsx').exists())

    def test_the_risk_snapshot_writes_negative_zero_as_zero_and_refuses_a_subnormal(self) -> None:
        sheet = etree.fromstring(f'<worksheet xmlns="{X[1:-1]}"><sheetData><row r="5"><c r="AF5"><v>7</v></c></row>'
                                 '</sheetData></worksheet>'.encode())
        numbers = CellNumbers()
        risk_workbook._replace_snapshot(sheet, {'AF5': -0.0, 'AG5': 2.5, 'AH6': -0.0}, numbers)
        self.assertEqual({cell.get('r'): cell.findtext(X + 'v') for cell in sheet.iter(X + 'c')},
                         {'AF5': '0.0', 'AG5': '2.5', 'AH6': '0.0'})
        self.assertEqual(numbers.negative_zeros, [f'{risk_workbook.SHEET}!AF5', f'{risk_workbook.SHEET}!AH6'])
        with self.assertRaisesRegex(SubnormalValue, rf'^{risk_workbook.SHEET}!AI5 holds the subnormal number'):
            risk_workbook._replace_snapshot(sheet, {'AI5': -TINY}, CellNumbers())

    def test_the_cache_writer_writes_every_number_through_the_rules(self) -> None:
        source = (ROOT / 'tools' / 'cache_model.py').read_text(encoding='utf-8')
        # Every <v> or chart point text that holds a number comes from CellNumbers.text.
        self.assertEqual(re.findall(r"\.text=str\(", source), [])
        self.assertEqual(len(re.findall(r"numbers\.text\(", source)), 2)
        self.assertIn('print(numbers.report()', source)

    def test_only_the_measurement_writes_negative_zero_and_subnormal_numbers_into_cells(self) -> None:
        # Two measurements must write them, since what the host does with them is what they measure.
        kinds = sorted(f'{path.relative_to(ROOT).as_posix()}:{name}' for path in (*ROOT.glob('tools/**/*.py'),
                                                                                   *ROOT.glob('tests/*.py'))
                       for name in re.findall(r'^class (\w+)\(CellNumbers\)', path.read_text(encoding='utf-8'),
                                              re.MULTILINE))
        self.assertEqual(kinds, ['tests/exact_cells.py:ExactCells'])
        users = sorted(path.relative_to(ROOT).as_posix()
                       for path in (*ROOT.glob('tools/**/*.py'), *ROOT.glob('tests/*.py'))
                       if re.search(r'numbers=ExactCells\(\)', path.read_text(encoding='utf-8')))
        self.assertEqual(users, ['tests/excel_digits.py', 'tests/test_engine_state_calc.py'])


class Comparison(TestCase):
    """4. The engine comparison refuses a subnormal value on either side."""

    FIELDS = ('Stub!a', 'Stub!b')

    def test_a_subnormal_value_fails_the_comparison_and_is_named(self) -> None:
        for expected, actual, count in (({(0, 0, 2027, 1): TINY}, {(0, 0, 2027, 1): 1.0}, 1),
                                        ({(0, 0, 2027, 1): 0.0}, {(0, 0, 2027, 1): -LARGEST_SUBNORMAL}, 1)):
            report = parity.compare_values(expected, actual, self.FIELDS)
            self.assertEqual((report.subnormal, report.complete, report.exact, report.passes),
                             (count, False, False, False))
            self.assertRegex(report.first_subnormal[0], r'^trial 0 policy 0 year 2027 Stub!a (expected|actual) ')
        both = parity.compare_values({(0, 0, 2027, 2): TINY}, {(0, 0, 2027, 2): TINY}, self.FIELDS)
        self.assertEqual(both.first_subnormal, ['trial 0 policy 0 year 2027 Stub!b expected 0x0.0000000000001p-1022',
                                                'trial 0 policy 0 year 2027 Stub!b actual 0x0.0000000000001p-1022'])
        self.assertEqual(both.subnormal, 2)

    def test_only_the_transport_stub_may_compare_subnormal_values(self) -> None:
        rows = {(0, 0, 2027, 1): TINY, (0, 0, 2027, 2): 1.0}
        allowed = parity.compare_values(rows, dict(rows), self.FIELDS, subnormal_allowed=True)
        self.assertEqual((allowed.subnormal, allowed.exact, allowed.passes), (2, True, True))
        source = (ROOT / 'tests' / 'engine_parity.py').read_text(encoding='utf-8')
        self.assertEqual(re.findall(r'subnormal_allowed=True', source), ['subnormal_allowed=True'])
        self.assertEqual(parity.SUBNORMAL_HOUSEHOLDS, ('constructed-signed-zero',))
        self.assertIn('subnormal_allowed=name in SUBNORMAL_HOUSEHOLDS', source)
        self.assertIn("compare(folder / 'expected.txt', folder / 'actual.txt', STUB_FIELDS, subnormal_allowed=True)",
                      source)

    def test_the_facts_report_names_a_subnormal_value_of_a_household(self) -> None:
        report = parity.FactsReport(1)
        report.households['x-one'] = parity.compare_values({(0, 0, 2027, 1): TINY}, {(0, 0, 2027, 1): TINY},
                                                           self.FIELDS)
        self.assertFalse(report.passes)
        self.assertIn('x-one: 2 subnormal values (refused): trial 0 policy 0 year 2027 Stub!a expected '
                      '0x0.0000000000001p-1022; trial 0 policy 0 year 2027 Stub!a actual 0x0.0000000000001p-1022',
                      report.lines())
        self.assertTrue(report.summary().endswith(', 2 subnormal values (0 allowed in the constructed edge '
                                                  'household, 2 refused)'), report.summary())


    def test_only_the_constructed_edge_household_may_hold_subnormal_facts_and_they_are_named(self) -> None:
        report = parity.FactsReport(2)
        rows = {(0, 0, 2027, 1): TINY}
        report.households['constructed-signed-zero'] = parity.compare_values(rows, dict(rows), self.FIELDS,
                                                                            subnormal_allowed=True)
        report.households['x-two'] = parity.compare_values({(0, 0, 2027, 1): 1.0}, {(0, 0, 2027, 1): 1.0},
                                                           self.FIELDS)
        self.assertTrue(report.passes)
        self.assertIn('constructed-signed-zero: 2 subnormal values (allowed, the constructed edge household): '
                      'trial 0 policy 0 year 2027 Stub!a expected 0x0.0000000000001p-1022; trial 0 policy 0 year '
                      '2027 Stub!a actual 0x0.0000000000001p-1022', report.lines())
        # The one printed line of a passing run counts the allowed subnormal values too (verifier finding).
        self.assertTrue(report.summary().endswith(', 2 subnormal values (2 allowed in the constructed edge '
                                                  'household, 0 refused)'), report.summary())


class Authoring(TestCase):
    """5. The authoring writers: the plan's constants, the authored package and the packaged draft."""

    def test_the_plan_writes_negative_zero_as_zero_and_names_it(self) -> None:
        with TemporaryDirectory() as scratch:
            path = Path(scratch) / 'plan.json'
            numbers = write_plan(path, self.plan({'B4': -0.0, 'B5': 1.5, 'B6': 'text', 'B7': 3, 'B8': True}), '0' * 64)
            self.assertEqual(read_plan(path).values['cells']['Inputs'],
                             {'B4': 0.0, 'B5': 1.5, 'B6': 'text', 'B7': 3, 'B8': True})
            self.assertEqual(bits(read_plan(path).values['cells']['Inputs']['B4']), bits(0.0))
            self.assertEqual(numbers.report(), '1 negative zero written as 0: Inputs!B4.')

    def test_the_plan_refuses_a_subnormal_constant_before_writing(self) -> None:
        with TemporaryDirectory() as scratch:
            path = Path(scratch) / 'plan.json'
            with self.assertRaisesRegex(SubnormalValue, r'^Inputs!B7 holds the subnormal number 5e-324\.'):
                write_plan(path, self.plan({'B6': 1.0, 'B7': TINY}), '0' * 64)
            self.assertFalse(path.exists())

    def test_the_author_writes_negative_zero_as_zero_and_refuses_a_subnormal(self) -> None:
        with TemporaryDirectory() as scratch:
            numbers = author(self.plan({'B4': -0.0, 'B5': 2.5, 'B6': 7}), Path(scratch) / 'authored.xlsx')
            self.assertEqual(saved_values(Path(scratch) / 'authored.xlsx', 'Inputs'),
                             {'B4': '0.0', 'B5': '2.5', 'B6': '7'})
            self.assertEqual(numbers.negative_zeros, ['Inputs!B4'])
            with self.assertRaisesRegex(SubnormalValue, r'^Inputs!B5 holds the subnormal number -5e-324\.'):
                author(self.plan({'B4': 1.0, 'B5': -TINY}), Path(scratch) / 'refused.xlsx')
            self.assertFalse((Path(scratch) / 'refused.xlsx').exists())
        source = (ROOT / 'tools' / 'author_model.py').read_text(encoding='utf-8')
        self.assertIn('print(numbers.report()', source)

    def test_the_package_writes_negative_zero_as_zero_and_keeps_every_other_text(self) -> None:
        numbers = CellNumbers()
        self.assertEqual([package_model.numeric_text(numbers, f'Inputs!A{row}', text)
                          for row, text in enumerate(('5', '1.5', '0.1', '-0', '-0.0', '0', '1E-3', '2.5e+20'), 1)],
                         ['5', '1.5', '0.1', '0.0', '0.0', '0', '1E-3', '2.5e+20'])
        self.assertEqual(numbers.negative_zeros, ['Inputs!A4', 'Inputs!A5'])
        for text in ('5e-324', '-2.2250738585072009e-308'):
            with self.assertRaisesRegex(SubnormalValue, r'^Tax_Tables!C9 holds the subnormal number '):
                package_model.numeric_text(CellNumbers(), 'Tax_Tables!C9', text)
        source = (ROOT / 'tools' / 'package_model.py').read_text(encoding='utf-8')
        # The one numeric <v> the packager copies goes through numeric_text, and its count is printed.
        self.assertEqual(re.findall(r"E\.SubElement\(dst,x\('v'\)\)\.text=(\w+)", source), ['written'])
        self.assertIn('written=numeric_text(numbers,f', source)
        self.assertIn('print(numbers.report()', source)

    def test_the_plan_compiler_prints_the_count(self) -> None:
        source = (ROOT / 'tools' / 'model_plan.py').read_text(encoding='utf-8')
        self.assertIn('numbers = write_plan(', source)
        self.assertIn('print(numbers.report()', source)

    @staticmethod
    def plan(inputs: dict[str, object]) -> dict[str, object]:
        """A one-sheet plan holding ``inputs`` on ``Inputs``."""
        return {'order': ['Inputs'], 'cells': {'Inputs': inputs}, 'styles': {}, 'shared': {}}


class Reconcile(TestCase):
    """6. ``annual.reconcile`` compares no subnormal value: the workbook's rows, the held run, the results shown."""

    @staticmethod
    def rows(value: float) -> dict[str, dict[str, float]]:
        """One year's audited rows, every value 0 but the field ``healthcare.healthcare_status``."""
        return {'Projection': {'V': 0.0, 'AC': 0.0, 'AF': 0.0}, 'Cash_Flow': {'V': 0.0},
                'Healthcare': {'T': value}, 'Roth_Access': {}}

    def receipt(self, saved: float, held: float, shown: float) -> dict[str, object]:
        """``held_to_workbook`` on one year whose ``healthcare.healthcare_status`` is each side's value."""
        workbook = self.rows(saved)
        source = SimpleNamespace(year=2027, row=6, projection=workbook['Projection'], cash=workbook['Cash_Flow'],
                                 health=workbook['Healthcare'], roth=workbook['Roth_Access'])
        return annual.held_to_workbook([source], [SimpleNamespace(audit=self.rows(held))],
                                       [SimpleNamespace(audit=self.rows(shown), short=False, age=60)])

    def test_a_subnormal_compared_value_is_refused_by_side_and_cell(self) -> None:
        self.assertEqual(self.receipt(1.0, 1.0, 1.0)['values_compared'], 5)
        cell = re.escape(ref('healthcare.healthcare_status', 6).replace('$', ''))
        for values, side in (((TINY, 1.0, 1.0), "The workbook's saved"),
                             ((1.0, -TINY, 1.0), "The run under the workbook's own requests"),
                             ((1.0, 1.0, LARGEST_SUBNORMAL), 'The results shown')):
            with self.assertRaisesRegex(SubnormalValue, rf'^{side} {cell} holds the subnormal number '):
                self.receipt(*values)


class SeparateReturns(TestCase):
    """7. The separate-returns diagnostic writes ``Decimal`` amounts under both rules."""

    def test_the_rules_hold_for_decimal_amounts(self) -> None:
        numbers = CellNumbers()
        written = numbers.cell('MFS Audit!C4', Decimal('-0'))
        self.assertEqual((written, written.is_signed(), type(written)), (Decimal(0), False, Decimal))
        for value in (Decimal('0'), Decimal('0.01'), Decimal('-1.5'), Decimal(SMALLEST_NORMAL), Decimal('1E+400')):
            self.assertEqual(repr(numbers.cell('MFS Audit!C5', value)), repr(value))
        self.assertEqual(numbers.negative_zeros, ['MFS Audit!C4'])
        for value in (Decimal('1E-400'), Decimal('-1E-308'), Decimal(LARGEST_SUBNORMAL)):
            with self.assertRaisesRegex(SubnormalValue, r'^MFS Audit!C6 holds the subnormal number '):
                numbers.cell('MFS Audit!C6', value)
        self.assertEqual(numbers.negative_zeros, ['MFS Audit!C4'])

    def test_the_rows_write_negative_zero_as_zero_and_refuse_a_subnormal_amount(self) -> None:
        book = Workbook()
        sheet = book.active
        sheet.title = 'MFS Audit'
        numbers = CellNumbers()
        mfs_workbook._rows(sheet, [('Check', Decimal('-0'), Decimal('1.25'), 3, '=B1')], numbers)
        with TemporaryDirectory() as scratch:
            path = Path(scratch) / 'rows.xlsx'
            book.save(path)
            self.assertEqual(saved_values(path, 'MFS Audit'), {'A1': None, 'B1': '0', 'C1': '1.25', 'D1': '3',
                                                               'E1': ''})
        self.assertEqual(numbers.report(), '1 negative zero written as 0: MFS Audit!B1.')
        with self.assertRaisesRegex(SubnormalValue, r'^MFS Audit!C2 holds the subnormal number '):
            mfs_workbook._rows(sheet, [('Check', Decimal(1), Decimal('-1E-320'))], numbers)

    def test_the_diagnostic_returns_and_prints_its_count(self) -> None:
        fixture = ROOT / 'tests' / 'fixtures' / 'mfs_funding_2026.json'
        with TemporaryDirectory() as scratch:
            numbers = mfs_workbook.write_mfs_workbook(fixture.read_bytes(), Path(scratch) / 'separate-returns.xlsx')
        self.assertEqual(numbers.report(), '0 negative zeros written as 0.')
        source = (ROOT / 'tools' / 'mfs_workbook.py').read_text(encoding='utf-8')
        self.assertIn('print(numbers.report()', source)
        for record in ('docs/development/excel-digits.md', 'docs/decisions/engine-architecture.md'):
            self.assertIn('`mfs_workbook.py`', (ROOT / record).read_text(encoding='utf-8'), record)


if __name__ == '__main__':
    main()
