"""Employee state payroll is one line for every state, read from the shared state tax table.

Projection AU charges the selected state's rates: California SDI on every wage (unchanged),
Oregon's statewide transit tax on every wage and the Paid Leave Oregon employee share on
each earner's wages up to the Social Security wage base, and nothing for a state with no
payroll rows. ``risk_engine.state_payroll`` is the Python twin.
"""

from __future__ import annotations

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

import input_order
import published_tax
import state_tax_table as table
from r1_one_model import Case
from risk_engine import state_payroll
from risk_engine.oregon_tax import _EMPLOYEE_PAYROLL_RULES, OregonEmployment, estimate_oregon_employee_payroll
from shared_state_baseline import SOFFICE, build_source
from test_six_state_admission import PLAIN, plan
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook


ROOT = Path(__file__).resolve().parents[1]
RECALCULATE = os.environ.get('R1_RECALCULATE') == '1'
# Wages high enough that the primary earner passes the Social Security wage base.
WAGES, PRIMARY_SHARE = 400_000, .8


def _job(employee: int, wages: float) -> OregonEmployment:
    """One earner's year at one employer, paying the largest employee Paid Leave share."""
    return OregonEmployment(employee_id=employee, employer_id=1, transit_taxable_wages=wages, paid_leave_subject_wages=wages,
                            workers_benefit_assessable_hours=0, employee_paid_leave_share=.6,
                            employee_workers_benefit_share=0)


class OregonTwinTests(TestCase):
    """The twin agrees with the Oregon reference engine in its published years."""

    def test_twin_matches_the_reference_engine(self) -> None:
        """Transit plus Paid Leave, with one earner over the published wage cap."""
        for year, (cap, _) in _EMPLOYEE_PAYROLL_RULES.items():
            for primary, spouse in ((250_000, 60_000), (90_000, 0), (0, 0)):
                with self.subTest(year=year, primary=primary, spouse=spouse):
                    reference = estimate_oregon_employee_payroll(year, (_job(1, primary), _job(2, spouse)))
                    twin = state_payroll.employee_payroll(state_payroll.OREGON, primary, spouse, cap)
                    self.assertAlmostEqual(twin, reference.statewide_transit_tax + reference.paid_leave_contribution,
                                           delta=1e-9)

    def test_paid_leave_cap_is_the_social_security_wage_base(self) -> None:
        """Oregon's published caps are the wage bases the workbook indexes (Tax_Tables B51 and B240)."""
        with Workbook(ROOT / 'workbook' / 'build-template.xlsx') as book:
            self.assertEqual(book['Tax_Tables']['B51'].value, _EMPLOYEE_PAYROLL_RULES[2026][0])
        self.assertEqual(published_tax.SCALARS[240][1], _EMPLOYEE_PAYROLL_RULES[2027][0])

    def test_table_rows_come_from_the_twin(self) -> None:
        """The Oregon rows hold the twin's rates; no other state has payroll rows but California."""
        rows = {row.name: row for row in table.rows()}
        self.assertEqual(rows[table.TRANSIT].value('OR'), state_payroll.OREGON.all_wages)
        self.assertEqual(rows[table.PAID_LEAVE].value('OR'), state_payroll.OREGON.capped_wages)
        self.assertEqual(rows[table.PAID_LEAVE_CAPPED].value('OR'), 1)
        for name in (table.SDI_2026, table.SDI_2027, table.TRANSIT, table.PAID_LEAVE, table.PAID_LEAVE_CAPPED):
            for state in ('FL', 'TX', 'KS', 'MO'):
                self.assertEqual(rows[name].value(state), 0)


class PayrollFormulaTests(TestCase):
    """The plain engine reads the table; a build without the table keeps California SDI only."""

    def test_plain_engine_reads_the_table(self) -> None:
        """Every projection year's AU is the table's payroll line, under the working test."""
        cells = plan()['Projection']
        self.assertEqual(cells['AU4'], 'State payroll tax')
        for row in (6, 40, 120):
            with self.subTest(row=row):
                wage_base = published_tax.indexed('Tax_Tables!$B$51', 'Tax_Tables!$B$240', f'B{row}', f'H{row}')
                payroll = table.employee_payroll(f'B{row}', f'I{row}', f'BT{row}', f'BU{row}', wage_base)
                self.assertIn(f'IF(E{row}="Working",{payroll},0)', cells[f'AU{row}'])
                self.assertNotIn('$B$46', cells[f'AU{row}'])

    def test_builds_without_the_table_keep_california_sdi(self) -> None:
        """The multi-state build without the shared table charges SDI in California only."""
        formula = plan('--test-florida-policy')['Projection']['AU6']
        self.assertIn('Tax_Tables!$B$251,Tax_Tables!$B$46', formula)
        self.assertNotIn(f'${table.SELECTED}$', formula)


@skipUnless(SOFFICE and RECALCULATE, 'Set R1_RECALCULATE=1 with LibreOffice installed to recalculate the cases')
class PayrollCalcTests(TestCase):
    """Recalculate the plain engine for California and Oregon and compare AU with the twin."""

    years: dict[str, list[dict[str, float | str]]]
    tables: dict[str, dict[str, float]]

    @classmethod
    def setUpClass(cls) -> None:
        """Build once; recalculate a Joint household whose primary earner passes the wage base."""
        cls.years, cls.tables = {}, {}
        with TemporaryDirectory(prefix='state-payroll-') as folder:
            directory = Path(folder)
            source = build_source(directory / 'source', PLAIN)
            for state in ('CA', 'OR'):
                overrides = Case(state, 'Joint', 40).overrides()
                overrides['Plan Inputs'].update({'B4': 3, **input_order.fixture_entries({'F12': WAGES, 'F126': PRIMARY_SHARE})})
                work = directory / state
                (work / 'saved').mkdir(parents=True)
                fixture = work / 'input.xlsx'
                prepare_xlsx(source, fixture, overrides, compact=True)
                with Workbook(recalculate(fixture, work / 'saved', work / 'profile', SOFFICE, 900)) as book:
                    sheet, tax = book['Projection'], book['Tax_Tables']
                    cls.tables[state] = {cell: tax[cell].value for cell in ('B46', 'B251', 'B51', 'B240', 'B219')}
                    cls.tables[state]['inflation'] = book['Inputs']['B14'].value
                    cls.years[state] = [{column: sheet[f'{column}{row}'].value
                                         for column in ('B', 'E', 'H', 'I', 'BT', 'BU', 'AU')}
                                        for row in range(6, 130) if isinstance(sheet[f'B{row}'].value, (int, float))]

    def _wage_base(self, state: str, year: dict[str, float | str]) -> float:
        """The year's Social Security wage base per earner, as Tax_Tables indexes it."""
        t = self.tables[state]
        if t['B219'] == 1 and year['B'] >= 2027:
            return t['B240'] * year['H'] / (1 + t['inflation'])
        return t['B51'] * year['H']

    def _twin(self, state: str, year: dict[str, float | str]) -> float:
        """The twin's payroll for one recalculated year."""
        t = self.tables[state]
        published = t['B219'] == 1 and year['B'] >= 2027
        wage_base = self._wage_base(state, year)
        rates = (state_payroll.california(t['B251'] if published else t['B46']) if state == 'CA'
                 else state_payroll.OREGON)
        if year['E'] != 'Working':
            return 0.0
        return state_payroll.employee_payroll(rates, year['BT'], year['BU'], wage_base)

    def test_payroll_matches_the_twin(self) -> None:
        """California SDI and Oregon transit plus Paid Leave match the twin in every year."""
        for state in ('CA', 'OR'):
            working = [year for year in self.years[state] if year['E'] == 'Working']
            self.assertGreater(len(working), 20)
            self.assertGreater(len(self.years[state]), len(working))
            for year in self.years[state]:
                with self.subTest(state=state, year=year['B']):
                    self.assertAlmostEqual(year['AU'], self._twin(state, year), delta=1e-6)

    def test_oregon_caps_paid_leave_and_charges_transit(self) -> None:
        """The cap binds on the primary earner, and Oregon payroll is charged in working years."""
        first = next(year for year in self.years['OR'] if year['E'] == 'Working')
        wage_base = self._wage_base('OR', first)
        self.assertGreater(first['BT'], wage_base)
        uncapped = state_payroll.employee_payroll(state_payroll.OREGON, first['BT'], first['BU'], float('inf'))
        self.assertLess(first['AU'], uncapped - 1)
        self.assertGreater(first['AU'], first['I'] * state_payroll.OREGON.all_wages)
