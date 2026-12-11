"""The plain engine admits every state of the shared state tax table, and nothing else.

The admission gate (Inputs!B129), the annual-trial gate (Market_Paths!AL4) and the state
dropdown read the table's header (Tax_Tables!B282:G282), so a state is selectable exactly
when the table has its column. A plan whose first cash year precedes the selected state's
first priced year is refused by name, never priced as 0.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from lxml import etree as ET

import input_order
import input_validation
import ordered_input_layout
import state_tax_table as table
from r1_one_model import Case
from shared_state_baseline import SOFFICE, build_source, worker_count
from state_policy import WORKBOOK_JURISDICTION_ROW
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook


ROOT = Path(__file__).resolve().parents[1]
PLAIN = '--test-ordered-state-catalog-runtime'
RECALCULATE = os.environ.get('R1_RECALCULATE') == '1'
STATE = f'$B${WORKBOOK_JURISDICTION_ROW}'


def plan(option: str = PLAIN) -> dict[str, dict[str, object]]:
    """Compile one build mode and return its cells."""
    with TemporaryDirectory(prefix='six-state-admission-') as folder:
        path = Path(folder) / 'plan.json'
        subprocess.run([sys.executable, '-W', 'ignore', 'tools/model_plan.py', option,
                        str(ROOT / 'workbook' / 'build-template.xlsx'), str(path)],
                       cwd=ROOT, check=True, capture_output=True, env={'PYTHONPATH': 'tools', 'PATH': '/usr/bin:/bin'})
        return json.loads(path.read_text())['cells']


def state_rule(**flags: bool) -> ET._Element:
    """Return the dropdown rule that input_validation writes on the Inputs state row."""
    root = ET.Element(input_validation.X + 'worksheet')
    input_validation.apply('Inputs', root, with_state_policy=True, with_multi_state_policy=True,
                           with_state_filing=True, **flags)
    return next(rule for rule in root.iter(input_validation.X + 'dataValidation')
                if rule.get('sqref') == f'D{WORKBOOK_JURISDICTION_ROW}:F{WORKBOOK_JURISDICTION_ROW}')


class AdmissionFromTheTableTests(TestCase):
    """The gate, the trial gate and the dropdown all name the table's states."""

    @classmethod
    def setUpClass(cls) -> None:
        """Compile the plain engine once."""
        cls.cells = plan()

    def test_header_holds_the_six_states_in_dispatch_order(self) -> None:
        """The range the gates read is exactly the table's state header."""
        written: dict[str, object] = {}
        table.configure(lambda sheet, address, value, style: written.__setitem__(address, value))
        self.assertEqual(table.state_codes(), 'Tax_Tables!$B$282:$G$282')
        self.assertEqual([written[f'{column}{table.HEADER_ROW}'] for column in 'BCDEFG'],
                         ['CA', 'FL', 'TX', 'KS', 'OR', 'MO'])

    def test_input_gate_reads_the_table(self) -> None:
        """B129 tests membership of the table header and names the first priced year."""
        gate = self.cells['Inputs']['B129']
        self.assertIn(table.admitted(STATE), gate)
        self.assertNotIn(f'EXACT({STATE},"CA")', gate)
        self.assertIn(table.unpriced_plan('$B$130'), gate)
        self.assertIn(table.unpriced_message(), gate)
        self.assertEqual(self.cells['Inputs'][f'G{WORKBOOK_JURISDICTION_ROW}'],
                         'Choose CA, FL, TX, KS, OR or MO for a full-year resident.')

    def test_trial_gate_reads_the_table(self) -> None:
        """AL4 admits the same states as B129."""
        gate = self.cells['Market_Paths']['AL4']
        self.assertIn(table.admitted(f'Inputs!{STATE}'), gate)
        self.assertNotIn('EXACT(Inputs!$B$136,"CA")', gate)

    def test_dropdown_lists_the_table_header(self) -> None:
        """The plain engine's state list points at the table; the Oregon preview keeps its own."""
        rule = state_rule(with_state_catalog=True)
        self.assertEqual(rule.findtext(input_validation.X + 'formula1'), table.state_codes())
        self.assertEqual(rule.get('error'), table.admission_note())
        oregon = state_rule(with_state_catalog=True, with_oregon_preview=True)
        self.assertEqual(oregon.findtext(input_validation.X + 'formula1'), '"CA,FL,TX,OR"')

    def test_input_record_names_every_table_state(self) -> None:
        """Summary B132 and B164 name the selected state for every state the table admits."""
        for address in ('B132', 'B164'):
            record = self.cells['Summary'][address]
            with self.subTest(cell=address):
                self.assertIn(table.admitted(f'Inputs!B{WORKBOOK_JURISDICTION_ROW}'), record)
                self.assertIn(table.selected('State name'), record)
                self.assertNotIn(f'EXACT(Inputs!B{WORKBOOK_JURISDICTION_ROW},"CA")', record)

    def test_report_wording_admits_every_table_state(self) -> None:
        """The report's opening line reads the table's wording for every state the table admits."""
        opening = self.cells['Summary']['B6']
        self.assertIn(table.admitted(f'Inputs!{STATE}'), opening)
        self.assertIn(table.selected('Report tax scope'), opening)
        self.assertNotIn(f'EXACT(Inputs!{STATE},"CA")', opening)

    def test_tax_tables_caption_names_no_single_state(self) -> None:
        """The Tax_Tables caption covers federal and state tables, not California alone."""
        self.assertEqual(self.cells['Tax_Tables']['A2'], table.CAPTION)
        self.assertNotIn('California', table.CAPTION)

    def test_ordered_editor_keeps_the_table_reference(self) -> None:
        """Moving the rule to the ordered editor leaves a reference to another sheet unchanged."""
        origin = f'D{WORKBOOK_JURISDICTION_ROW}'
        self.assertEqual(ordered_input_layout._formula(table.state_codes(), origin, origin), table.state_codes())


@skipUnless(SOFFICE and RECALCULATE, 'Set R1_RECALCULATE=1 with LibreOffice installed to recalculate the cases')
class PlainEngineAdmissionCalcTests(TestCase):
    """Recalculate the plain engine for each state, an unknown code and an early opening year."""

    results: dict[str, dict[str, object]]

    @classmethod
    def setUpClass(cls) -> None:
        """Build the plain engine once and recalculate every case."""
        cases = {code: (code, 2026) for code in table.STATES}
        cases |= {'NY': ('NY', 2026), 'lower-ca': ('ca', 2026), 'MO-2025': ('MO', 2025), 'KS-2025': ('KS', 2025)}
        with TemporaryDirectory(prefix='six-state-admission-') as folder:
            directory = Path(folder)
            source = build_source(directory / 'source', PLAIN)

            def run(name: str) -> tuple[str, dict[str, object]]:
                """Recalculate one case and read its gates and state tax."""
                state, opening = cases[name]
                overrides = Case(state, 'Single', 62).overrides()
                overrides['Plan Inputs'].update({'B4': 3, **input_order.fixture_entries({'B130': opening})})
                work = directory / name
                (work / 'saved').mkdir(parents=True)
                fixture = work / 'input.xlsx'
                prepare_xlsx(source, fixture, overrides, compact=True)
                with Workbook(recalculate(fixture, work / 'saved', work / 'profile', SOFFICE, 900)) as book:
                    projection = book['Projection']
                    taxes = [projection[f'AT{row}'].value for row in range(6, 130)
                             if isinstance(projection[f'C{row}'].value, (int, float))]
                    summary = book['Summary']
                    return name, {'gate': book['Inputs']['B129'].value, 'years': book['Inputs']['B70'].value,
                                  'trial': book['Market_Paths']['AL4'].value, 'taxes': taxes,
                                  'last_age': projection[f'C{5 + len(taxes)}'].value,
                                  'record': [summary[address].value for address in ('B132', 'B164')],
                                  'opening': summary['B6'].value}

            with ThreadPoolExecutor(worker_count()) as pool:
                cls.results = dict(pool.map(run, cases))

    def test_every_table_state_is_admitted_through_105(self) -> None:
        """Each state passes the input and trial gates and prices state tax as a number in every year to 105."""
        for code in table.STATES:
            result = self.results[code]
            with self.subTest(state=code):
                self.assertEqual(result['gate'], 'OK')
                self.assertEqual(result['trial'], 'OK')
                self.assertEqual(result['years'], 105 - 62 + 1)
                self.assertEqual(result['last_age'], 105)
                self.assertTrue(all(isinstance(tax, (int, float)) for tax in result['taxes']), result['taxes'])
                name = table.STATE_NAMES[code]
                for record in result['record']:
                    self.assertTrue(str(record).endswith(f' • {name}'), record)
                self.assertTrue(str(result['opening']).startswith('Retire at age '), result['opening'])
                if code in ('FL', 'TX'):
                    self.assertEqual(set(result['taxes']), {0})
                else:
                    self.assertGreater(sum(result['taxes']), 0)

    def test_a_state_outside_the_table_is_refused(self) -> None:
        """An unknown or lower-case code fails the gate and the plan has no years."""
        for code in ('NY', 'lower-ca'):
            with self.subTest(state=code):
                self.assertEqual(self.results[code]['gate'], 'Check state tax jurisdiction')
                self.assertEqual(self.results[code]['trial'], 'Check state tax jurisdiction')
                self.assertEqual(self.results[code]['years'], 0)

    def test_a_plan_before_the_first_priced_year_is_refused(self) -> None:
        """Missouri prices from 2027: opening in 2025 is refused by name; Kansas, from 2026, is admitted."""
        self.assertEqual(self.results['MO-2025']['gate'],
                         'State tax rules for MO start in 2027. Choose an opening year of 2026 or later.')
        self.assertEqual(self.results['MO-2025']['trial'], self.results['MO-2025']['gate'])
        self.assertEqual(self.results['MO-2025']['years'], 0)
        self.assertEqual(self.results['KS-2025']['gate'], 'OK')
