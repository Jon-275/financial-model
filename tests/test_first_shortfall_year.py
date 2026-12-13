"""Keep the first shortfall report chronological and reveal calculation errors."""

import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from lxml import etree
from openpyxl import Workbook, load_workbook
from openpyxl.formula.tokenizer import Token, Tokenizer

import model_plan

ROOT = Path(__file__).resolve().parents[1]
SHEET_NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
RELATIONSHIP_ID = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'
# Parameters that Excel evaluates as arrays even in an ordinary (non-array) formula.
ARRAY_PARAMETERS: dict[str, frozenset[int] | None] = {
    'INDEX': frozenset({0}), 'MATCH': frozenset({1}), 'LOOKUP': frozenset({1, 2}), 'XMATCH': frozenset({1}),
    'XLOOKUP': frozenset({1, 2}), 'SUMPRODUCT': None, 'MMULT': None, 'TRANSPOSE': None, 'FREQUENCY': None,
}
# Parameters that take a reference as it is, but need array entry to evaluate an expression over one.
AGGREGATES = frozenset({
    'SUM', 'MAX', 'MIN', 'AVERAGE', 'COUNT', 'COUNTA', 'AND', 'OR', 'PRODUCT', 'MEDIAN', 'LARGE', 'SMALL',
    'PERCENTILE', 'QUARTILE', 'STDEV', 'VAR', 'NPV', 'COUNTIF', 'COUNTIFS', 'SUMIF', 'SUMIFS', 'AVERAGEIF',
    'AVERAGEIFS', 'MAXIFS', 'MINIFS', 'COUNTBLANK', 'ROWS', 'COLUMNS', 'ROW', 'COLUMN', 'OFFSET', 'VLOOKUP',
    'HLOOKUP', 'SUBTOTAL', 'AGGREGATE', 'CONCAT', 'TEXTJOIN',
})
# Excel applies implicit intersection to these arguments in an ordinary formula, even inside an
# array parameter, so a range inside them reaches the outer function as one value. Calc does not.
SCALAR_GATES = frozenset({'IF', 'IFS', 'IFERROR', 'IFNA', 'CHOOSE', 'SWITCH', 'N', 'T'})
MULTI_CELL = re.compile(r'(?:^|!)(?:\$?[A-Z]{1,3}\$?\d+:\$?[A-Z]{1,3}\$?\d+|\$?[A-Z]{1,3}:\$?[A-Z]{1,3}|\$?\d+:\$?\d+)$')


class _Call:
    """One function call or parenthesised group in a tokenised formula."""

    def __init__(self, name: str | None, parent: '_Call | None', parameter: int) -> None:
        """Record the function name and which parameter of the parent holds this call."""
        self.name, self.parent, self.parameter = name, parent, parameter
        self.argument = 0
        self.carries_range = False

    def consumes(self, parameter: int) -> bool:
        """Return whether this function takes a reference or array in the given parameter."""
        if self.name in AGGREGATES:
            return True
        if self.name not in ARRAY_PARAMETERS:
            return False
        parameters = ARRAY_PARAMETERS[self.name]
        return parameters is None or parameter in parameters


def array_context_hazards(formula: str) -> list[str]:
    """Name each IF-like call that passes a multi-cell range to an array or aggregate parameter.

    In an ordinary formula Excel intersects such a range with the formula's row or column, so the
    outer function sees one value; LibreOffice evaluates the whole range. The two engines then disagree.
    """
    root = current = _Call(None, None, 0)
    calls: list[_Call] = []
    for token in Tokenizer(formula).items:
        if token.subtype == Token.OPEN:
            name = token.value[:-1].upper().removeprefix('_XLFN.') if token.type == Token.FUNC else None
            current = _Call(name, current, current.argument)
            calls.append(current)
        elif token.subtype == Token.CLOSE:
            current = current.parent or root
        elif token.type == Token.SEP and token.subtype == Token.ARG:
            current.argument += 1
        elif ((token.type == Token.OPERAND and token.subtype == Token.RANGE and MULTI_CELL.search(token.value))
              or (token.type == Token.OP_IN and token.value == ':')):
            call: _Call | None = current
            parameter = current.argument
            while call is not None and call is not root and not call.consumes(parameter):
                call.carries_range = True
                parameter, call = call.parameter, call.parent
    hazards = []
    for call in calls:
        if call.name not in SCALAR_GATES or not call.carries_range:
            continue
        outer, parameter = call.parent, call.parameter
        while outer is not None and outer is not root:
            if outer.consumes(parameter):
                hazards.append(f'{call.name} over a range inside {outer.name}')
                break
            parameter, outer = outer.parameter, outer.parent
    return hazards


def workbook_formula_hazards(path: Path) -> list[str]:
    """Scan every ordinary formula of a saved workbook for IF-like calls over ranges in array parameters."""
    found = []
    with ZipFile(path) as archive:
        book = etree.fromstring(archive.read('xl/workbook.xml'))
        relationships = etree.fromstring(archive.read('xl/_rels/workbook.xml.rels'))
        targets = {item.get('Id'): item.get('Target') for item in relationships}
        for sheet in book.iter(f'{SHEET_NS}sheet'):
            part = 'xl/' + targets[sheet.get(RELATIONSHIP_ID)].removeprefix('/xl/')
            with archive.open(part) as stream:
                for _, cell in etree.iterparse(stream, tag=f'{SHEET_NS}c'):
                    formula = cell.find(f'{SHEET_NS}f')
                    if formula is not None and formula.text and formula.get('t') != 'array':
                        found += [f"'{sheet.get('name')}'!{cell.get('r')}: {hazard}"
                                  for hazard in array_context_hazards('=' + formula.text)]
                    cell.clear()
    return found


def report_formulas() -> dict[str, str]:
    """Collect the actual source formulas for the two report metrics."""
    with patch.object(model_plan, 'put') as put:
        model_plan.reporting()
    return {call.args[1]: call.args[2] for call in put.call_args_list if call.args[1] in ('B25', 'B26')}


class FirstShortfallYearTests(TestCase):
    def test_source_avoids_minifs(self) -> None:
        """Limit the source to array lookup supported by the tested engines."""
        formula = report_formulas()['B26']
        self.assertNotIn('_xlfn.', formula)
        self.assertEqual(array_context_hazards(formula), [])

    def test_hazard_scan_finds_if_over_a_range_in_an_array_parameter(self) -> None:
        """Flag the forms Excel evaluates on one row, and pass the forms it evaluates in full."""
        flagged = {
            '=MATCH(TRUE(),INDEX(IF(ISNUMBER(A1:A9),A1:A9>=0.01,FALSE()),0),0)': ['IF over a range inside INDEX'],
            '=SUMPRODUCT(IF(A1:A9>0,1,0))': ['IF over a range inside SUMPRODUCT'],
            '=MAX(IFERROR(A1:A9,0))': ['IFERROR over a range inside MAX'],
            '=MATCH(1,CHOOSE(1,A1:A9),0)': ['CHOOSE over a range inside MATCH'],
        }
        passed = (
            '=MATCH(1,INDEX(ISNUMBER(A1:A9)*(A1:A9>=0.01),0),0)', '=IF(B1="YES",SUMPRODUCT(--(A1:A9>0)),"")',
            '=IF(MAX(A1:A9)<0.01,"YES","NO")', '=SUM(INDEX(A1:A9,1):INDEX(A1:A9,3))',
            '=MIN(IF(B1,1,2),SUMPRODUCT(A1:A9))', '=IF(A5>0,A5,0)',
        )
        for formula, hazards in flagged.items():
            with self.subTest(formula=formula):
                self.assertEqual(array_context_hazards(formula), hazards)
        for formula in passed:
            with self.subTest(formula=formula):
                self.assertEqual(array_context_hazards(formula), [])

    def test_release_workbook_has_no_if_over_a_range_in_an_array_parameter(self) -> None:
        """Keep every ordinary formula of the tracked release equal in Excel and Calc."""
        self.assertEqual(workbook_formula_hazards(ROOT / 'workbook/retirement-model.xlsm'), [])

    def test_calc_uses_first_threshold_and_preserves_invalid_result(self) -> None:
        """Exercise status, threshold, unused rows, and a broken projection value."""
        office = os.environ.get('SOFFICE_BIN') or shutil.which('soffice')
        if office is None:
            self.skipTest('Install LibreOffice or set SOFFICE for formula execution.')
        cases = {
            'Funded': ((0, 0, 0, 0), 'YES', 'None'),
            'Threshold': ((0.009, 0, 0.01, 700), 'NO - cash shortfall', 2029),
            'First': ((0, 900, 60, 10), 'NO - cash shortfall', 2028),
            'Unready': ((0, 900, 0, 0), 'Check funding calculation', None),
            'Text': (('=""', 'gap', None, 0.02), 'NO - cash shortfall', 2030),
            'Broken': (('=1/0', 10, 0, 0), '#DIV/0!', '#DIV/0!'),
        }
        with TemporaryDirectory(prefix='first-shortfall-') as temp:
            root = Path(temp)
            archive = root / 'input.xlsx'
            output = root / 'calc'
            output.mkdir()
            workbook = Workbook()
            workbook.active.title = 'Inputs'
            workbook['Inputs']['B70'] = 4
            workbook.create_sheet('Healthcare')
            ledger = workbook.create_sheet('Cash_Flow')
            workbook.create_sheet('Unready_Flow')
            for row in range(5, 9):
                ledger[f'AM{row}'] = 'OK'
            formulas = report_formulas()
            for name, (gaps, _, _) in cases.items():
                projection = workbook.create_sheet(f'Projection_{name}')
                metrics = workbook.create_sheet(name)
                for row, gap in enumerate(gaps, 5):
                    projection[f'B{row}'] = 2022 + row
                    projection[f'BR{row}'] = gap
                projection['BR9'] = '=""'
                for address, formula in formulas.items():
                    if name == 'Unready':
                        formula = formula.replace('Cash_Flow!', 'Unready_Flow!')
                    metrics[address] = formula.replace('Projection!', f'{projection.title}!')
            workbook.save(archive)
            subprocess.run([office, f'-env:UserInstallation={root.as_uri()}/profile', '--headless',
                            '--convert-to', 'xlsx', '--outdir', str(output), str(archive)],
                           check=True, timeout=40, capture_output=True)
            saved = load_workbook(output / archive.name, data_only=True)
            self.addCleanup(saved.close)
            for name, (_, status, result) in cases.items():
                with self.subTest(name=name):
                    self.assertEqual(saved[name]['B25'].value, status)
                    self.assertEqual(saved[name]['B26'].value, result)
