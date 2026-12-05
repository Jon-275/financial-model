"""Qualify the packaged one-year workbook against independent payroll receipts."""

from concurrent.futures import ThreadPoolExecutor
from os import environ
from pathlib import Path
from shutil import which
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from zipfile import ZipFile

from openpyxl import load_workbook

from contribution_policy import (
    HSAContributionRequest, HSACoverage, HSAMonth, WorkplaceContributionRequest,
)
from investment_results import CELLS, SHEET as ASSETS
from package_macro import _require_compatible_layout
from payroll_annual_workbook import INPUT_CELLS, READY
from payroll_policy import CaliforniaMatchSDI, PayrollEarnerRequest, quote_payroll_return
from payroll_worksheet import CALC, MONTHS, QUOTE, RATES, payroll_worksheet_plan
from plan_report import METRICS
from risk_engine.scenario import ScenarioError, load_scenario, load_state_runtime_scenario
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook, scan_errors


ROOT = Path(__file__).resolve().parents[1]
SOFFICE = environ.get('SOFFICE_BIN') or which('soffice')


def _earner(dollars: int, age: int, coverage: HSACoverage) -> PayrollEarnerRequest:
    cents = dollars * 100
    return PayrollEarnerRequest(
        gross_cash_wages_cents=cents,
        workplace=WorkplaceContributionRequest(
            age_at_year_end=age, compensation_cents=cents, available_pay_cents=cents,
            traditional_requested_cents=2_000_000, roth_requested_cents=1_300_000,
            catch_up_permitted=True, roth_permitted=True, prior_sponsor_fica_wages_cents=16_000_000,
            match_rate_bps=5_000, match_pay_share_bps=600,
        ),
        hsa=HSAContributionRequest(
            age_at_year_end=age, months=(HSAMonth(coverage=coverage),) * 12,
            employer_requested_cents=50_000, payroll_requested_cents=250_000,
            direct_requested_cents=450_000, eligible_payroll_cents=cents,
        ),
        california_match_sdi=CaliforniaMatchSDI.SUBJECT,
    )


PRIMARY = _earner(195_000, 60, HSACoverage.SELF_ONLY)
JOINT_PRIMARY = _earner(195_000, 60, HSACoverage.FAMILY)
SPOUSE = _earner(130_000, 55, HSACoverage.FAMILY)


def _source_edits(year, state, primary, spouse=None):
    filing = 'MFJ' if spouse else 'Single'
    household = sum(person.gross_cash_wages_cents for person in (primary, spouse) if person)
    source = payroll_worksheet_plan(year, filing, primary, spouse=spouse, california=state == 'CA')['cells']
    changes = {
        QUOTE: {'C4': state, **{
            address: value for address, value in source[QUOTE].items()
            if address in INPUT_CELLS
        }},
        MONTHS: {address: value for address, value in source[MONTHS].items() if type(value) is int},
    }
    # The calendar, scenario-level wages and owner records must match.
    changes['Inputs'] = {
        'B4': 1, 'B130': year - 1, 'D8': 59, 'D9': 54, 'D10': 65, 'D11': 2 if spouse else 1,
        'D12': household / 100, 'D13': 0, 'D14': 0, 'D25': 0, 'D26': 0, 'D27': 0,
        'D30': 0, 'D31': 0, 'D35': 0, 'D36': 30_000, 'D44': 0, 'D45': 70, 'D51': 0, 'D52': 0,
        'D53': 60, 'D54': 999, 'D98': 0, 'D101': 0,
        'D126': primary.gross_cash_wages_cents / household, 'D136': state,
        'D137': 'Joint' if spouse else 'Single',
    }
    return changes


@skipUnless(SOFFICE, 'requires LibreOffice')
class DatedPayrollAnnualWorkbookTests(TestCase):
    def test_model_build_reconciles_supported_years_and_refuses_changed_facts(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            workbook = self._build(root)
            source = _source_edits(2027, 'CA', PRIMARY)
            cases = {
                '2027-single-ca': (source, 2027, 'CA', PRIMARY, None),
                '2026-joint-ca': (_source_edits(2026, 'CA', JOINT_PRIMARY, SPOUSE), 2026, 'CA', JOINT_PRIMARY, SPOUSE),
                '2026-single-fl': (_source_edits(2026, 'FL', PRIMARY), 2026, 'FL', PRIMARY, None),
                '2027-joint-tx': (_source_edits(2027, 'TX', JOINT_PRIMARY, SPOUSE), 2027, 'TX', JOINT_PRIMARY, SPOUSE),
            }
            refusals = {
                'unsupported-year': ({'B130': 2027}, {}, '2026 or 2027'),
                'old-record': ({'B130': 2025}, {}, 'confirmed year'),
                'new-profile': ({'D137': 'Joint'}, {}, 'confirmed year'),
                'new-state': ({'D136': 'TX'}, {}, 'confirmed year'),
                'extra-year': ({'D53': 61}, {}, 'one year'),
                'pay-disagrees': ({'D12': 195_001}, {}, 'payroll wages'),
                'unconfirmed': ({}, {QUOTE: {'C9': 0}}, 'annual payroll'),
            }
            saved = root / 'calculated'
            saved.mkdir()

            def calculate(name, changes):
                opened = root / f'{name}.xlsx'
                prepare_xlsx(workbook, opened, changes, compact=True)
                return recalculate(opened, saved, root / f'{name}-profile', str(SOFFICE), 360)

            with ThreadPoolExecutor(max_workers=2) as pool:
                supported = {name: pool.submit(calculate, name, changes)
                             for name, (changes, *_) in cases.items()}
                refused = {name: pool.submit(calculate, name, {
                    **source, 'Inputs': {**source['Inputs'], **inputs},
                    QUOTE: {**source[QUOTE], **other.get(QUOTE, {})},
                }) for name, (inputs, other, _) in refusals.items()}
                for name, job in supported.items():
                    with self.subTest(case=name), Workbook(job.result()) as book:
                        scan_errors(book)
                        self._reconcile(book, *cases[name][1:])
                for name, job in refused.items():
                    with self.subTest(case=name), Workbook(job.result()) as book:
                        scan_errors(book)
                        self.assertEqual(book['Inputs']['B70'].value, 0)
                        self.assertIn(refusals[name][-1], book[QUOTE]['C73'].value)
                        self.assertEqual(book[METRICS]['B25'].value, book[QUOTE]['C73'].value)
                        for sheet, address in (('Projection', 'I6'), ('Projection', 'AV6'), ('Cash_Flow', 'AN6')):
                            self.assertIn(book[sheet][address].value, ('', None))

    def _build(self, root):
        template = ROOT / 'workbook' / 'build-template.xlsx'
        plan, authored, workbook = (root / name for name in ('plan.json', 'authored.xlsx', 'payroll.xlsx'))
        for tool, args in (
            ('model_plan', ('--test-dated-payroll-one-year', template, plan)),
            ('author_model', (plan, authored)), ('package_model', (template, plan, authored, workbook)),
        ):
            step = run([executable, str(ROOT / 'tools' / f'{tool}.py'), *map(str, args)],
                       check=False, capture_output=True, text=True)
            self.assertEqual(step.returncode, 0, step.stderr)
        with ZipFile(workbook) as package:
            self.assertNotIn('xl/vbaProject.bin', package.namelist())
        for load in (load_scenario, load_state_runtime_scenario):
            with self.assertRaisesRegex(ScenarioError, 'one-year payroll preview'):
                load(workbook)
        raw = load_workbook(workbook, read_only=True, keep_links=False)
        try:
            for sheet in (CALC, RATES):
                self.assertEqual(raw[sheet].sheet_state, 'hidden')
            with self.assertRaisesRegex(ValueError, 'one-year payroll preview is macro-free'):
                _require_compatible_layout(raw, multi_state_preflight=False, state_catalog_preflight=True)
        finally:
            raw.close()
        return workbook

    def _reconcile(self, book, year, state, primary, spouse):
        quote = quote_payroll_return(year, 'MFJ' if spouse else 'Single', primary,
                                     spouse=spouse, california=state == 'CA')
        people = [quote.primary] + ([quote.spouse] if quote.spouse else [])
        calculate = book['Projection']
        cash = book['Cash_Flow']
        roth = book['Roth_Access']
        self.assertEqual(book[QUOTE]['C73'].value, READY)
        self.assertEqual(book['Inputs']['B70'].value, 2)
        self.assertEqual(book['Trial_Inputs']['B70'].value, 0)
        self.assertEqual(book['Income_Targeting']['B6'].value, 0)
        self.assertEqual(calculate['B6'].value, year)
        self.assertEqual(calculate['F6'].value, 'MFJ' if spouse else 'Single')
        self.assertEqual(cash['AM6'].value, 'OK')
        for controls in (calculate['B7'], cash['B7']):
            self.assertIn(controls.value, ('', None))
        for column, expected in {
            'I': sum(person.gross_cash_wages_cents for person in people),
            'J': sum(person.workplace.employee_traditional_cents for person in people),
            'K': sum(person.hsa.account_contribution_cents for person in people),
            'L': sum(person.workplace.employer_match_cents for person in people),
            'AR': quote.federal_payroll_tax_cents,
            'AU': quote.california_sdi_cents,
            'AD': sum(person.federal_income_wages_cents for person in people) - quote.federal_direct_hsa_deduction_cents,
            'CC': sum(person.california_pit_wages_cents or 0 for person in people),
        }.items():
            self.assertAlmostEqual(calculate[f'{column}6'].value, expected / 100, places=2, msg=column)
        wage_cash = quote.net_cash_before_income_taxes_cents + quote.federal_payroll_tax_cents + quote.california_sdi_cents
        self.assertAlmostEqual(cash['AN6'].value, wage_cash / 100, places=2)
        self.assertAlmostEqual(cash['AB6'].value, cash['AN6'].value, places=2)
        self.assertAlmostEqual(cash['M6'].value, sum(calculate[f'{c}6'].value for c in ('AN', 'AO', 'AP', 'AQ', 'AR', 'AT', 'AU')), places=2)
        self.assertAlmostEqual(cash['N6'].value, cash['M6'].value, places=2)
        grow = 1 + book[ASSETS][CELLS[21]].value
        for index, column in enumerate(('AK', 'AL')):
            deposit = people[index].workplace.employee_roth_cents if index < len(people) else 0
            self.assertAlmostEqual(roth[f'{column}6'].value, deposit / 100 * grow, places=2)
        employer = sum(person.workplace.employer_match_cents + person.hsa.employer_cents for person in people)
        gross_receipts = (sum(person.gross_cash_wages_cents for person in people) + employer) / 100
        contribution_savings = sum(
            person.workplace.employee_pay_reduction_cents + person.workplace.employer_match_cents
            + person.hsa.account_contribution_cents for person in people
        ) / 100
        self.assertAlmostEqual(book[METRICS]['B12'].value, (contribution_savings + cash['T6'].value) / gross_receipts)
