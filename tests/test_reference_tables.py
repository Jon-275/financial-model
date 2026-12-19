"""Compare the reference law fixtures with the saved Tax_Tables values and with the lines that state them.

This is the only test that loads both the reference folder and the workbook. Every
difference, every fixture with no table cell and every fixture compared only in part
must be listed in tests/reference/table_differences.json; an unlisted or stale entry fails.

A difference that the table's own rule does not turn into the fixture value is open. An
open difference passes only while the record marks it expected and names the unit that
will close it; once the table is fixed the entry is stale and must be removed.

One fixture has no cell of its own but is still compared: the Oregon joint chart base tax,
which the planner derives from the bracket floors and rates. The comparison derives it the
same way from the saved table values and lists what it finds like any other difference.
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
import unittest
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal
from pathlib import Path
from types import SimpleNamespace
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
    'ss.benefit.base_amount.mfj': ['B135'], 'ss.benefit.base_amount.single': ['B176'],
    'ss.benefit.adjusted_base_amount.single': ['B177'], 'ss.benefit.adjusted_base_amount.mfj': ['B136'],
    'ss.benefit.inclusion_rates': ['B137:B138'],
    'rmd.uniform_lifetime.divisor.age75': ['B101'], 'rmd.uniform_lifetime.divisors.age72_to_80': ['B99:B106'],
    'or.chart.upper_bounds.mfj': ['F286:F288'], 'or.chart.rates': ['F295:F298'],
    'or.standard_deduction.mfj': ['F311'], 'or.lro.standard_deduction.mfj': ['F311'], 'or.age_or_blind_increase.mfj': ['F313'],
    'or.exemption_credit': ['F317'], 'or.lro.exemption_credit': ['F317'],
    'or.exemption_credit.federal_agi_limit_per_filer': ['F324'],
    'or.federal_tax_subtraction.cap.first_tier': ['F341'], 'or.federal_tax_subtraction.first_step_per_filer': ['F330'],
}
# Fixture id -> (bracket floor range, bracket rate range, rounding switch). The table has no cell for the value; the planner
# prices it from these cells, so the comparison derives it from them.
DERIVED = {'or.chart.base_tax.mfj': ('F286:F288', 'F295:F298', 'F308')}
# Fixture id -> (number of leading values the table has no cell for, what they are). The rest is compared.
PARTLY = {'rmd.uniform_lifetime.divisors.age72_to_80': (1, 'age 72 (27.4)')}
# Oregon cells hold statutory base amounts; these name the table's own index and rounding cells for each range:
# (multiplier, round mode, round multiple, keep at least the stored amount, cap, joint multiplier).
TABLE_RULES = {
    'F286:F288': ('F360', 'F361', 'F362', 'F363', 'F305', 'F306'),
    'F311': ('F365', 'F366', 'F367', 'F368', None, None),
    'F317': ('F370', 'F371', 'F372', 'F373', None, None),
    'F341': ('F380', 'F381', 'F382', 'F383', None, 'F347'),
}


BASE_TAX = 'or.chart.base_tax.mfj Tax_Tables!F286:F288,F295:F298,F308'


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


# Unit OR-2's switch: each band's tax on the indexed floors rounded to the dollar, a half up. A table written
# before OR-2 (the tracked v1.7.0 workbook) has no such row, and its bases are the exact sums.
BAND_SWITCH = ('A407', 'F407', 'Chart band taxes rounded to the dollar on the indexed floors')


def bands_rounded(sheet: Any) -> bool:
    """Say whether the table rounds each Oregon band's tax to the dollar: row 407 holds the switch, set to 1."""
    label, value, name = BAND_SWITCH
    try:
        found = sheet[label].value
    except KeyError:
        return False
    return found == name and Decimal(repr(sheet[value].value)) == 1


def chart_base_tax(sheet: Any, floors: str, rates: str, switch: str) -> list[str]:
    """Return the tax at the lower bound of each joint bracket as the planner prices it from the table.

    The bounds are the table's floors under its own index rule and joint multiplier. The tax
    at a bound is the tax at the bound below plus the band between them at that band's rate,
    rounded to the dollar (a half up) when the table's band switch is set (row 407, unit OR-2).
    The switch "Chart base tax rounded to the nearest dollar" is Missouri's rule on its stored
    floors and must be 0 here: a table with it set fails, so that the unit which sets it also
    says how the rounded bases compare.
    """
    if Decimal(repr(sheet[switch].value)) != 0:
        raise AssertionError(f'Tax_Tables!{switch} is set: model the chart base tax rounding before comparing')
    ruled = table_rule(sheet, floors)
    assert ruled is not None
    bounds = [Decimal(0), *map(Decimal, ruled)]
    band_rates = [Decimal(repr(sheet[cell].value)) for cell in cells(rates)]
    assert len(band_rates) == len(bounds)
    rounded = bands_rounded(sheet)
    out, total = [Decimal(0)], Decimal(0)
    for lower, upper, rate in zip(bounds, bounds[1:], band_rates):
        tax = (upper - lower) * rate
        total += tax.quantize(Decimal(1), ROUND_HALF_UP) if rounded else tax
        out.append(total)
    return [str(value.normalize() + 0) for value in out]


def observe(law: Any) -> dict[str, Any]:
    """Compare every fixture with its table cells and return the differences and the fixtures without cells."""
    differences, missing, partly, compared, derived_count = [], [], [], 0, 0
    with Workbook(WORKBOOK) as book:
        sheet = book['Tax_Tables']
        for fixture_id, fixture in law.fixtures.items():
            if fixture_id in DERIVED:
                derived_count += 1
                derived = chart_base_tax(sheet, *DERIVED[fixture_id])
                held = [str(value.normalize() + 0) for value in fixture.values]
                if derived != held:
                    differences.append({
                        'fixture': fixture_id, 'cells': f'Tax_Tables!{",".join(DERIVED[fixture_id])}', 'fixture_value': held,
                        'table_value': derived, 'table_rule_value': None, 'reconciled_by_table_rule': False})
                continue
            if fixture_id not in COUNTERPARTS:
                missing.append(fixture_id)
                continue
            values = list(fixture.values)
            if fixture_id in PARTLY:
                values = values[PARTLY[fixture_id][0]:]
                partly += [{'fixture': fixture_id, 'cells': f'Tax_Tables!{address}', 'not_in_table': PARTLY[fixture_id][1]}
                           for address in COUNTERPARTS[fixture_id]]
            for address in COUNTERPARTS[fixture_id]:
                compared += 1
                table = [Decimal(repr(sheet[cell].value)) for cell in cells(address)]
                if table != values:
                    ruled = table_rule(sheet, address)
                    differences.append({
                        'fixture': fixture_id, 'cells': f'Tax_Tables!{address}',
                        'fixture_value': [str(value) for value in values], 'table_value': [str(value) for value in table],
                        'table_rule_value': ruled, 'reconciled_by_table_rule': ruled == [str(value) for value in values]})
    counts = {'fixtures': len(law.fixtures), 'ranges_compared': compared, 'derived_compared': derived_count,
              'equal': compared + derived_count - len(differences),
              'different': len(differences), 'open_expected': len(unreconciled(differences)),
              'no_table_counterpart': len(missing), 'partly_compared': len(partly)}
    return {'counts': counts, 'differences': differences, 'no_table_counterpart': missing, 'partly_compared': partly}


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
    listed = {(item['fixture'], item['cells']): {key: value for key, value in item.items() if key not in ('meaning', 'expected_open', 'closed_by')}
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
    expected = {f'{item["fixture"]} {item["cells"]}' for item in record['differences'] if item.get('expected_open') is True}
    found += [f'open difference not marked expected {name}' for name in set(unreconciled(observed['differences'])) - expected]
    found += [f'difference marked expected open is not open {name}' for name in expected - set(unreconciled(observed['differences']))]
    found += [f'no closing unit named for {item["fixture"]}' for item in record['differences']
              if item.get('expected_open') is True and not str(item.get('closed_by', '')).strip()]
    part = [{key: value for key, value in item.items() if key != 'reason'} for item in record['partly_compared']]
    found += [] if part == observed['partly_compared'] else [f'partly compared {part} != {observed["partly_compared"]}']
    found += [f'no reason for the part of {item["fixture"]} left out' for item in record['partly_compared'] if not str(item.get('reason', '')).strip()]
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
        for item in observed['partly_compared']:
            print(f'  compared in part: {item["fixture"]} {item["cells"]}; the table has no cell for {item["not_in_table"]}')
        self.assertEqual(problems(self.record(), observed), [])
        open_items = sorted({*unreconciled(observed['differences']), *unreconciled(self.record()['differences'])})
        print(f'  open differences, each expected and waiting for a named fix: {len(open_items)} {open_items}')
        self.assertEqual(open_items, [BASE_TAX, 'or.exemption_credit Tax_Tables!F317', 'or.standard_deduction.mfj Tax_Tables!F311'])
        self.assertEqual(self.record()['counts']['open_expected'], 3)
        self.assertEqual(self.record()['no_table_counterpart'], [], 'every fixture is compared with the table, in a cell or derived')
        self.assertTrue(set(COUNTERPARTS) | set(DERIVED) <= set(load_law().fixtures), 'a counterpart names a fixture that does not exist')
        self.assertEqual(set(COUNTERPARTS) & set(DERIVED), set())
        self.assertTrue(set(PARTLY) <= set(COUNTERPARTS), 'a partly compared fixture has no counterpart')

    def test_unlisted_stale_and_changed_entries_fail(self) -> None:
        law = load_law()
        observed = observe(law)
        floors = law.values('fed.ordinary.floors.single')
        moved = observe(law.changed('fed.ordinary.floors.single', (*floors[:-1], floors[-1] + 1)))
        self.assertEqual(problems(self.record(), moved), [
            "counts {'fixtures': 31, 'ranges_compared': 32, 'derived_compared': 1, 'equal': 26, 'different': 7, 'open_expected': 3, "
            "'no_table_counterpart': 0, 'partly_compared': 1} != {'fixtures': 31, 'ranges_compared': 32, 'derived_compared': 1, 'equal': 25, "
            "'different': 8, 'open_expected': 4, 'no_table_counterpart': 0, 'partly_compared': 1}",
            'open difference not marked expected fed.ordinary.floors.single Tax_Tables!E144:E150',
            "unlisted difference ('fed.ordinary.floors.single', 'Tax_Tables!E144:E150')"])
        both = ['or.standard_deduction.mfj Tax_Tables!F311', 'or.exemption_credit Tax_Tables!F317']
        self.assertEqual(unreconciled(observed['differences']), [BASE_TAX, *both])
        self.assertEqual(unreconciled(moved['differences']), ['fed.ordinary.floors.single Tax_Tables!E144:E150', BASE_TAX, *both])
        unsettled = self.record()['differences']
        self.assertEqual([item['fixture'] for item in unsettled], [
            'or.chart.upper_bounds.mfj', 'or.chart.base_tax.mfj', 'or.standard_deduction.mfj', 'or.lro.standard_deduction.mfj',
            'or.exemption_credit', 'or.lro.exemption_credit', 'or.federal_tax_subtraction.cap.first_tier'])
        unsettled[3]['reconciled_by_table_rule'] = False
        del unsettled[5]['reconciled_by_table_rule']
        self.assertEqual(unreconciled(unsettled), [BASE_TAX, both[0], 'or.lro.standard_deduction.mfj Tax_Tables!F311', both[1],
                                                   'or.lro.exemption_credit Tax_Tables!F317'])
        dropped, blank, extra, value = self.record(), self.record(), self.record(), self.record()
        del dropped['differences'][0]
        blank['differences'][0]['meaning'] = ' '
        extra['no_table_counterpart'].append({'fixture': 'ss.wage_base', 'reason': 'planted'})
        value['differences'][3]['table_value'] = ['5821.92']
        self.assertEqual(problems(dropped, observed), ["unlisted difference ('or.chart.upper_bounds.mfj', 'Tax_Tables!F286:F288')"])
        self.assertEqual(problems(blank, observed), ['no meaning for or.chart.upper_bounds.mfj'])
        self.assertEqual(problems(extra, observed), ['stale fixture without a table cell ss.wage_base'])
        self.assertEqual(problems(value, observed), ["changed difference ('or.lro.standard_deduction.mfj', 'Tax_Tables!F311')"])
        # A fixture with neither a cell nor a derivation must be listed with a reason.
        planted = type(law)({**law.fixtures, 'planted.fixture': law.fixtures['ss.wage_base']}, law.not_yet_fixtured)
        self.assertIn('unlisted fixture without a table cell planted.fixture', problems(self.record(), observe(planted)))

    def test_an_open_difference_passes_only_while_it_is_marked_expected_with_a_closing_unit(self) -> None:
        law = load_law()
        observed = observe(law)
        unmarked, unnamed, wrongly = self.record(), self.record(), self.record()
        del unmarked['differences'][2]['expected_open']
        unnamed['differences'][4]['closed_by'] = ' '
        wrongly['differences'][3]['expected_open'] = True
        wrongly['differences'][3]['closed_by'] = 'planted'
        self.assertEqual(problems(unmarked, observed), ['open difference not marked expected or.standard_deduction.mfj Tax_Tables!F311'])
        self.assertEqual(problems(unnamed, observed), ['no closing unit named for or.exemption_credit'])
        self.assertEqual(problems(wrongly, observed), ['difference marked expected open is not open or.lro.standard_deduction.mfj Tax_Tables!F311'])
        # When a fix unit makes the table and the fixtures agree, the three entries become stale and fail.
        fixed = observe(law.changed('or.standard_deduction.mfj', (law.value('or.lro.standard_deduction.mfj'),))
                        .changed('or.exemption_credit', (law.value('or.lro.exemption_credit'),))
                        .changed('or.chart.base_tax.mfj', tuple(Decimal(text) for text in ('0', '432.25', '1357', '21237'))))
        self.assertEqual(fixed['counts']['open_expected'], 0)
        self.assertIn(f"stale difference ('or.chart.base_tax.mfj', '{BASE_TAX.split()[1]}')", problems(self.record(), fixed))
        self.assertEqual([item for item in problems(self.record(), fixed) if item.startswith('difference marked')], [
            f'difference marked expected open is not open {BASE_TAX}',
            'difference marked expected open is not open or.exemption_credit Tax_Tables!F317',
            'difference marked expected open is not open or.standard_deduction.mfj Tax_Tables!F311'])
        part = self.record()
        part['partly_compared'][0]['not_in_table'] = 'nothing'
        self.assertTrue(problems(part, observed)[0].startswith('partly compared'))
        part = self.record()
        part['partly_compared'][0]['reason'] = ''
        self.assertEqual(problems(part, observed), ['no reason for the part of rmd.uniform_lifetime.divisors.age72_to_80 left out'])

    def test_the_planner_prices_the_second_joint_oregon_bracket_base_a_quarter_dollar_above_the_chart(self) -> None:
        law = load_law()
        with Workbook(WORKBOOK) as book:
            sheet = book['Tax_Tables']
            self.assertEqual(sheet['A308'].value, 'Chart base tax rounded to the nearest dollar')
            self.assertEqual(sheet['F308'].value, 0)
            derived = chart_base_tax(sheet, *DERIVED['or.chart.base_tax.mfj'])
        # 9,100 x 4.75% = 432.25; + 13,700 x 6.75% = 924.75 -> 1,357.00; + 227,200 x 8.75% = 19,880 -> 21,237.00
        self.assertEqual(derived, ['0', '432.25', '1357', '21237'])
        self.assertEqual(law.values('or.chart.base_tax.mfj'), tuple(map(Decimal, ('0', '432', '1357', '21237'))))
        entry = next(item for item in self.record()['differences'] if item['fixture'] == 'or.chart.base_tax.mfj')
        self.assertEqual((entry['fixture_value'], entry['table_value'], entry['reconciled_by_table_rule'], entry['expected_open']),
                         (['0', '432', '1357', '21237'], derived, False, True))
        for phrase in ('432.25', '432', '0.25', '9,100', '22,800', 'F308'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, entry['meaning'])
        self.assertTrue(entry['closed_by'].strip())
        # The comparison models the switch at 0 only; a table with the switch set must fail, not pass unmodelled.
        with self.assertRaisesRegex(AssertionError, 'F308 is set'):
            chart_base_tax({'F308': SimpleNamespace(value=1)}, *DERIVED['or.chart.base_tax.mfj'])

    def test_the_table_the_source_writes_prices_the_printed_chart(self) -> None:
        """Unit OR-2: with row 407 set, the derived joint bases are the printed 0 / 432 / 1,357 / 21,237.

        The tracked workbook predates OR-2 (no row 407), so its difference stays open until the
        release rebuilds it; the rows ``state_tax_table`` writes already close it.
        """
        import state_tax_table as table
        written = {f'{column}{number}': SimpleNamespace(value=value)
                   for number, row in enumerate(table.rows(), table.FIRST_DATA_ROW)
                   for column, value in (('A', row.name), ('F', row.value('OR')))}
        self.assertTrue(bands_rounded(written))
        self.assertEqual(chart_base_tax(written, *DERIVED['or.chart.base_tax.mfj']), ['0', '432', '1357', '21237'])
        with Workbook(WORKBOOK) as book:
            self.assertFalse(bands_rounded(book['Tax_Tables']))
        unset = {**written, BAND_SWITCH[1]: SimpleNamespace(value=0)}
        self.assertEqual(chart_base_tax(unset, *DERIVED['or.chart.base_tax.mfj']), ['0', '432.25', '1357', '21237'])

    def test_each_fixture_value_is_written_on_the_line_it_cites(self) -> None:
        fixtures = load_law().fixtures
        unplaced = [fixture_id for fixture_id, fixture in fixtures.items() if fixture.asserted_at is None]
        print(f'\nfixtures checked against the repository line that states them: {len(fixtures) - len(unplaced)}; '
              f'with no repository line, so not checked: {len(unplaced)} {unplaced}')
        self.assertEqual(unplaced, ['ss.benefit.base_amount.single', 'ss.benefit.adjusted_base_amount.single',
                                    'ss.benefit.adjusted_base_amount.mfj', 'ss.benefit.inclusion_rates',
                                    'rmd.uniform_lifetime.divisors.age72_to_80'])
        for fixture_id, fixture in fixtures.items():
            if fixture.asserted_at is not None:
                with self.subTest(fixture=fixture_id):
                    self.assertEqual(set(fixture.stated) - numbers_on(fixture.asserted_at), set(), fixture.asserted_at)

    def test_reference_modules_do_not_share_a_name_with_tools_or_tests_modules(self) -> None:
        own = {path.stem for path in REFERENCE.glob('*.py')}
        taken = {path.stem for folder in ('tools', 'tests') for path in (ROOT / folder).glob('*.py')}
        self.assertEqual(own & taken, set())
        self.assertFalse((REFERENCE / '__init__.py').exists(), 'the reference folder must stay out of the main test discovery')


if __name__ == '__main__':
    unittest.main()
