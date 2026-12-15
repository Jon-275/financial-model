"""Compare the reference law fixtures with the saved Tax_Tables values and with the lines that state them.

This is the only test that loads both the reference folder and the workbook. Every
difference, and every fixture with no table cell, must be listed in
tests/reference/table_differences.json; an unlisted or stale entry fails.
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
import unittest
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from xlsx_read import Workbook

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / 'tests' / 'reference'
WORKBOOK = ROOT / 'workbook' / 'retirement-model.xlsm'
RECORD = REFERENCE / 'table_differences.json'
# Fixture id -> Tax_Tables ranges that hold the same quantity. A fixture absent here has no table cell.
COUNTERPARTS = {
    'fed.ordinary.floors.single': ['E144:E150'], 'fed.ordinary.floors.mfj': ['E6:E12'],
    'fed.ordinary.rates': ['B6:B12', 'B144:B150'],
    'fed.standard_deduction.single': ['B232'], 'fed.standard_deduction.mfj': ['B231'],
    'fed.additional_deduction_age65.single': ['B234'], 'fed.additional_deduction_age65.mfj': ['B233'],
    'fed.gain.floors.single': ['E154:E156'], 'fed.gain.floors.mfj': ['E17:E19'], 'fed.gain.rates': ['B17:B19', 'B154:B156'],
    'ss.wage_base': ['B240'], 'payroll.social_security_rate.employee': ['B50'], 'payroll.medicare_rate.employee': ['B52'],
    'ss.benefit.base_amount.mfj': ['B135'], 'rmd.uniform_lifetime.divisor.age75': ['B101'],
    'or.chart.upper_bounds.mfj': ['F286:F288'], 'or.chart.rates': ['F295:F298'],
    'or.standard_deduction.mfj': ['F311'], 'or.age_or_blind_increase.mfj': ['F313'], 'or.exemption_credit': ['F317'],
    'or.exemption_credit.federal_agi_limit_per_filer': ['F324'],
    'or.federal_tax_subtraction.cap.first_tier': ['F341'], 'or.federal_tax_subtraction.first_step_per_filer': ['F330'],
}
# Oregon cells hold statutory base amounts; these name the table's own index and rounding cells for each range:
# (multiplier, round mode, round multiple, keep at least the stored amount, cap, joint multiplier).
TABLE_RULES = {
    'F286:F288': ('F360', 'F361', 'F362', 'F363', 'F305', 'F306'),
    'F311': ('F365', 'F366', 'F367', 'F368', None, None),
    'F317': ('F370', 'F371', 'F372', 'F373', None, None),
    'F341': ('F380', 'F381', 'F382', 'F383', None, 'F347'),
}


def load_law() -> Any:
    """Load tests/reference/law.py under a private name, so no reference module name joins the tests path."""
    spec = importlib.util.spec_from_file_location('reference_law', REFERENCE / 'law.py')
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module.load()


def cells(address: str) -> list[str]:
    """Expand a one-column range such as B6:B12 into its cell addresses."""
    first, _, last = address.partition(':')
    column = first.rstrip('0123456789')
    start, end = int(first[len(column):]), int((last or first)[len(column):])
    return [f'{column}{row}' for row in range(start, end + 1)]


def table_rule(sheet: Any, address: str) -> list[str] | None:
    """Apply the table's own index, rounding, cap and joint multiplier to a range, or return None when it has none."""
    if address not in TABLE_RULES:
        return None
    multiplier, mode, multiple, keep, cap, joint = (None if name is None else Decimal(repr(sheet[name].value))
                                                    for name in TABLE_RULES[address])
    assert multiplier is not None and mode in (1, 2) and multiple is not None
    out = []
    for cell in cells(address):
        stored = Decimal(repr(sheet[cell].value))
        value = (stored * multiplier / multiple).quantize(Decimal(1), ROUND_FLOOR if mode == 2 else ROUND_HALF_UP) * multiple
        value = max(value, stored) if keep else value
        value = min(value, cap) if cap is not None else value
        out.append(str((value * (joint if joint is not None else 1)).normalize() + 0))
    return out


def observe(law: Any) -> dict[str, Any]:
    """Compare every fixture with its table cells and return the differences and the fixtures without cells."""
    differences, missing, compared = [], [], 0
    with Workbook(WORKBOOK) as book:
        sheet = book['Tax_Tables']
        for fixture_id, fixture in law.fixtures.items():
            if fixture_id not in COUNTERPARTS:
                missing.append(fixture_id)
                continue
            for address in COUNTERPARTS[fixture_id]:
                compared += 1
                table = [Decimal(repr(sheet[cell].value)) for cell in cells(address)]
                if table != list(fixture.values):
                    ruled = table_rule(sheet, address)
                    differences.append({
                        'fixture': fixture_id, 'cells': f'Tax_Tables!{address}',
                        'fixture_value': [str(value) for value in fixture.values], 'table_value': [str(value) for value in table],
                        'table_rule_value': ruled, 'reconciled_by_table_rule': ruled == [str(value) for value in fixture.values]})
    counts = {'fixtures': len(law.fixtures), 'ranges_compared': compared, 'equal': compared - len(differences),
              'different': len(differences), 'no_table_counterpart': len(missing)}
    return {'counts': counts, 'differences': differences, 'no_table_counterpart': missing}


def numbers_on(place: str) -> set[Decimal]:
    """Return every number written on the cited line or line range of a repository file."""
    name, _, lines = place.rpartition(':')
    first, _, last = lines.partition('-')
    text = (ROOT / name).read_text(encoding='utf-8').splitlines()[int(first) - 1:int(last or first)]
    joined = re.sub(r'(?<=\d)[_,](?=\d)', '', ' '.join(text))
    return {Decimal(token) for token in re.findall(r'(?<![\w.])(?:\d+(?:\.\d+)?|\.\d+)(?!\w)', joined)}


def problems(record: dict[str, Any], observed: dict[str, Any]) -> list[str]:
    """List every way the committed record and the observed comparison disagree; an empty list means they match."""
    found = [] if record['counts'] == observed['counts'] else [f'counts {record["counts"]} != {observed["counts"]}']
    listed = {(item['fixture'], item['cells']): {key: value for key, value in item.items() if key != 'meaning'}
              for item in record['differences']}
    seen = {(item['fixture'], item['cells']): item for item in observed['differences']}
    found += [f'unlisted difference {key}' for key in seen.keys() - listed.keys()]
    found += [f'stale difference {key}' for key in listed.keys() - seen.keys()]
    found += [f'changed difference {key}' for key in listed.keys() & seen.keys() if listed[key] != seen[key]]
    found += [f'no meaning for {item["fixture"]}' for item in record['differences'] if not str(item.get('meaning', '')).strip()]
    absent = {item['fixture'] for item in record['no_table_counterpart']}
    found += [f'unlisted fixture without a table cell {name}' for name in set(observed['no_table_counterpart']) - absent]
    found += [f'stale fixture without a table cell {name}' for name in absent - set(observed['no_table_counterpart'])]
    found += [f'no reason for {item["fixture"]}' for item in record['no_table_counterpart'] if not str(item.get('reason', '')).strip()]
    return sorted(found)


def unreconciled(differences: list[dict[str, Any]]) -> list[str]:
    """Name each listed difference that the table's own rule does not turn into the fixture value."""
    return [f'{item["fixture"]} {item["cells"]}' for item in differences if item.get('reconciled_by_table_rule') is not True]


class ReferenceTableTest(unittest.TestCase):
    def record(self) -> dict[str, Any]:
        """Return a fresh copy of the committed record."""
        return json.loads(RECORD.read_text(encoding='utf-8'))

    def test_differences_match_the_committed_record(self) -> None:
        observed = observe(load_law())
        print(f'\nreference fixtures against Tax_Tables: {observed["counts"]}')
        for item in observed['differences']:
            print(f'  differs: {item["fixture"]} {item["cells"]} fixture {item["fixture_value"]} table {item["table_value"]}'
                  f' reconciled by table rule: {item["reconciled_by_table_rule"]}')
        self.assertEqual(problems(self.record(), observed), [])
        open_items = sorted({*unreconciled(observed['differences']), *unreconciled(self.record()['differences'])})
        print(f'  unreconciled listed differences: {len(open_items)} {open_items}')
        self.assertEqual(len(open_items), 0, open_items)
        self.assertTrue(set(COUNTERPARTS) <= set(load_law().fixtures), 'a counterpart names a fixture that does not exist')

    def test_unlisted_stale_and_changed_entries_fail(self) -> None:
        law = load_law()
        observed = observe(law)
        floors = law.values('fed.ordinary.floors.single')
        moved = observe(law.changed('fed.ordinary.floors.single', (*floors[:-1], floors[-1] + 1)))
        self.assertEqual(problems(self.record(), moved), [
            "counts {'fixtures': 24, 'ranges_compared': 25, 'equal': 21, 'different': 4, 'no_table_counterpart': 1} != "
            "{'fixtures': 24, 'ranges_compared': 25, 'equal': 20, 'different': 5, 'no_table_counterpart': 1}",
            "unlisted difference ('fed.ordinary.floors.single', 'Tax_Tables!E144:E150')"])
        self.assertEqual(unreconciled(observed['differences']), [])
        self.assertEqual(unreconciled(moved['differences']), ['fed.ordinary.floors.single Tax_Tables!E144:E150'])
        unsettled = self.record()['differences']
        unsettled[1]['reconciled_by_table_rule'] = False
        del unsettled[2]['reconciled_by_table_rule']
        self.assertEqual(unreconciled(unsettled), ['or.standard_deduction.mfj Tax_Tables!F311', 'or.exemption_credit Tax_Tables!F317'])
        dropped, blank, extra, value = self.record(), self.record(), self.record(), self.record()
        del dropped['differences'][0]
        blank['differences'][0]['meaning'] = ' '
        extra['no_table_counterpart'].append({'fixture': 'ss.wage_base', 'reason': 'planted'})
        value['differences'][1]['table_value'] = ['5821.92']
        self.assertEqual(problems(dropped, observed), ["unlisted difference ('or.chart.upper_bounds.mfj', 'Tax_Tables!F286:F288')"])
        self.assertEqual(problems(blank, observed), ['no meaning for or.chart.upper_bounds.mfj'])
        self.assertEqual(problems(extra, observed), ['stale fixture without a table cell ss.wage_base'])
        self.assertEqual(problems(value, observed), ["changed difference ('or.standard_deduction.mfj', 'Tax_Tables!F311')"])
        extra['no_table_counterpart'] = []
        self.assertEqual(problems(extra, observed), ['unlisted fixture without a table cell or.chart.base_tax.mfj'])

    def test_each_fixture_value_is_written_on_the_line_it_cites(self) -> None:
        for fixture_id, fixture in load_law().fixtures.items():
            with self.subTest(fixture=fixture_id):
                self.assertEqual(set(fixture.stated) - numbers_on(fixture.asserted_at), set(), fixture.asserted_at)

    def test_reference_modules_do_not_share_a_name_with_tools_or_tests_modules(self) -> None:
        own = {path.stem for path in REFERENCE.glob('*.py')}
        taken = {path.stem for folder in ('tools', 'tests') for path in (ROOT / folder).glob('*.py')}
        self.assertEqual(own & taken, set())
        self.assertFalse((REFERENCE / '__init__.py').exists(), 'the reference folder must stay out of the main test discovery')


if __name__ == '__main__':
    unittest.main()
