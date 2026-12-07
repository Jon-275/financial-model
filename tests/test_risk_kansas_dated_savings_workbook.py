"""Reconcile the private Kansas workbook with the independent account witnesses."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from zipfile import ZipFile

from openpyxl import load_workbook

from contribution_policy import WorkplaceContributionRequest, quote_workplace
from model_plan import _arguments
from package_macro import _require_compatible_layout
from payroll_policy import PayrollEarnerRequest, quote_payroll_return
from test_risk_ordered_state_catalog_preflight import SOFFICE, build, calculate
from test_risk_shared_kansas_nominal_wages import editable_fixture
from xlsx_read import Workbook


OPTION = '--test-ordered-kansas-dated-savings'
SCHEMA = 'retirement-risk-ordered-kansas-dated-savings-preview-v1'
SINGLE = (63, 98_880, 6_000, 2_000)
JOINT_PRIMARY = (63, 92_700, 6_000, 2_000)
JOINT_SPOUSE = (61, 61_800, 3_000, 1_200)


def fixture(profile: str, code: int = 1, *, employee: int = 6_000, employer: int = 2_000,
            state: str = 'KS') -> dict[str, dict[str, object]]:
    """Enter the reviewed literals in the ordinary editable scenario column."""
    joint = profile == 'Joint'
    first = (JOINT_PRIMARY if joint else SINGLE)[:2] + (employee, employer)
    plan = editable_fixture(state, profile, employee + (3_000 if joint else 0))
    plan['Inputs'].update({
        'B130': 2026, 'B131': 0, 'F8': 62, 'F9': 60 if joint else 0, 'F10': 64,
        'F12': 150_000 if joint else 96_000, 'F13': .03, 'F14': .02, 'F26': 50_000,
        'F33': employer + (1_200 if joint else 0), 'F36': 64_000 if joint else 40_000,
        'F37': 72_000 if joint else 42_000, 'F53': 64, 'F126': .60 if joint else 1,
    })
    plan['Risk_Settings'].update(B31=0, B32=0)
    plan['Risk_Trials']['B3'] = code
    plan['Asset_Allocation'].update({
        f'{col}{row}': value for row in range(6, 11) for col, value in zip('BCDE', (.05, 0, 0, 0), strict=True)
    })
    if state == 'KS':
        elections = first + (JOINT_SPOUSE if joint else ())
        plan['State Details'].update({f'F{row}': value for row, value in enumerate(elections, 31)})
    return plan


class KansasDatedSavingsWorkbookTests(TestCase):
    def test_requires_its_own_macro_free_source_mode(self) -> None:
        """Leave all existing authoring modes independent."""
        args = _arguments((OPTION, 'source.xlsx', 'plan.json'))
        self.assertTrue(args.test_ordered_kansas_dated_savings)
        self.assertFalse(args.test_ordered_five_state_invested_native)

    def test_trial_fixtures_keep_their_own_risk_settings(self) -> None:
        """A sampled-settings refusal must leave the fixed trial fixture intact."""
        fixed = fixture('Single')
        sampled = fixture('Single')
        sampled['Risk_Settings']['B31'] = 1
        self.assertEqual(fixed['Risk_Settings']['B31'], 0)

    def check_route(self, workbook: Workbook, profile: str, prefix: str, price: float, *, employer_only: bool) -> None:
        """Check both years and reconcile selected fields to exact independent amounts."""
        scenario = {
            ('Single', 1.02): (98_880, 6_120, 2_040, 7_564.32, 11_296.70, 4_376.321, 60_660),
            ('Single', 1.04): (98_880, 6_240, 2_080, 7_564.32, 11_270.30, 4_369.625, 60_820),
            ('Joint', 1.02): (154_500, 9_180, 3_264, 11_819.25, 13_749.40, 6_452.008, 64_944),
            ('Joint', 1.04): (154_500, 9_360, 3_328, 11_819.25, 13_709.80, 6_441.964, 65_188),
        }
        if employer_only:
            expected = (98_880, 0, 2_040, 7_564.32, 12_643.10, 4_717.817, 54_540)
        else:
            expected = scenario[profile, price]
        wages, employee, employer, fica, federal, kansas, close = expected
        ordinary = wages - employee
        state_taxable = ordinary - (12_765 if profile == 'Single' else 26_560)
        projection = workbook[prefix + 'Projection']
        for field, target in {'G': price, 'I': wages, 'J': employee, 'L': employer, 'W': 0, 'AK': ordinary,
                              'AR': fica, 'AS': state_taxable, 'AT': kansas, 'AV': federal + kansas + fica,
                              'BE': close}.items():
            self.assertAlmostEqual(projection[f'{field}6'].value, target, delta=.005, msg=f'{prefix}Projection!{field}6')
        self.assertAlmostEqual(workbook[prefix + 'Cash_Flow']['AN6'].value, ordinary, delta=.005)
        self.assertEqual(projection['E7'].value, 'Pre-Medicare')
        for field in ('I', 'J', 'K', 'L', 'AR', 'BT', 'BU'):
            self.assertEqual(projection[f'{field}7'].value, 0, f'{prefix}Projection!{field}7')
        retained = close - projection['W7'].value - projection['AA7'].value
        self.assertAlmostEqual(projection['BE7'].value, retained * 1.05, delta=.005)

    def check_case(self, name: str, path: Path) -> None:
        """Read the saved result without relying on Calc's in-memory state."""
        with Workbook(path) as workbook:
            if name in ('wrong-owner', 'wrong-retirement-date', 'wrong-price-grid',
                        'wrong-confirmed-wage', 'inconsistent-owner-split'):
                self.assertIn('dated Kansas savings', workbook['Inputs']['B129'].value)
                self.assertEqual(workbook['Inputs']['B70'].value, 0)
                self.assertEqual(workbook['Risk_Trials']['C7'].value, 0)
                for column in 'HI':
                    self.assertIs(workbook['State Details'][f'{column}30'].value, False)
                    for row in (31, 32, 34, 35, 36, 37, 38, 39, 40):
                        self.assertIsNone(workbook['State Details'][f'{column}{row}'].value)
                return
            if name == 'stress-cap':
                self.assertEqual(workbook['Inputs']['B129'].value, 'OK')
                self.assertEqual(workbook['Projection']['J6'].value, 540)
                self.assertEqual(workbook['Cash_Flow']['AN6'].value, 98_340)
                self.assertEqual(workbook['Risk_Trials']['C7'].value, 0)
                self.assertIsNone(workbook['State Details']['I38'].value)
                self.assertIsNone(workbook['State Details']['I40'].value)
                self.assertIsNone(workbook['Trial_Projection']['BE6'].value)
                return
            if name.startswith('sampled-trial-'):
                self.assertEqual(workbook['Inputs']['B129'].value, 'OK')
                self.assertEqual(workbook['Projection']['BE6'].value, 60_660)
                self.assertIs(workbook['State Details']['I30'].value, False)
                self.assertEqual(workbook['Risk_Trials']['C7'].value, 0)
                self.assertIsNone(workbook['Trial_Projection']['BE6'].value)
                return
            if name == 'florida-control':
                self.assertEqual(workbook['Projection']['BE6'].value, 65_566.20)
                self.assertEqual(workbook['Trial_Projection']['BE6'].value, 65_822.40)
                for column in 'HI':
                    self.assertIs(workbook['State Details'][f'{column}30'].value, False)
                    self.assertIsNone(workbook['State Details'][f'{column}40'].value)
                self.assertEqual(workbook['State Details']['F38'].value, 1200)
                return
            if name.startswith('precision-'):
                expected = 1.01 if name == 'precision-half-cent' else 1
                self.assertEqual(workbook['Inputs']['B129'].value, 'OK')
                self.assertEqual(workbook['Risk_Trials']['C7'].value, 1)
                for sheet in ('Projection', 'Trial_Projection'):
                    for field in ('J6', 'L6'):
                        self.assertEqual(workbook[sheet][field].value, expected)
                return
            self.assertEqual(workbook['Inputs']['B129'].value, 'OK')
            self.assertEqual(workbook['Risk_Trials']['C7'].value, 1)
            self.assertEqual(workbook['Trial_Checks']['J6'].value, 'OK')
            self.assertIs(workbook['Trial_Projection']['CP6'].value, True)
            if name.startswith('confirmed-cents-'):
                self.check_confirmed_wages(workbook, joint=name.endswith('joint'))
                return
            profile = 'Joint' if name.startswith('joint') else 'Single'
            employer_only = name == 'employer-only'
            self.check_route(workbook, profile, '', 1.02, employer_only=employer_only)
            self.check_route(workbook, profile, 'Trial_', 1.04 if name.endswith('stress') else 1.02,
                             employer_only=employer_only)

    def check_confirmed_wages(self, workbook: Workbook, *, joint: bool) -> None:
        """Use the same confirmed wage cents in cash, tax and both payroll ledgers."""
        wages = (9_270_001, 6_180_000) if joint else (9_888_001,)
        elections = ((63, 600_000, 200_000), (61, 300_000, 120_000)) if joint else ((63, 600_000, 200_000),)
        for prefix, price in (('', 102), ('Trial_', 104)):
            with self.subTest(sheet=prefix + 'Projection'):
                requests = [
                    WorkplaceContributionRequest(
                        age_at_year_end=age, compensation_cents=wage, available_pay_cents=wage,
                        traditional_requested_cents=employee * price // 100,
                        fixed_employer_traditional_cents=employer * price // 100,
                    )
                    for wage, (age, employee, employer) in zip(wages, elections, strict=True)
                ]
                deposits = [quote_workplace(2027, request) for request in requests]
                earners = [
                    PayrollEarnerRequest(gross_cash_wages_cents=wage, workplace=replace(
                        request, traditional_requested_cents=deposit.employee_traditional_cents,
                        fixed_employer_traditional_cents=None,
                    ))
                    for wage, request, deposit in zip(wages, requests, deposits, strict=True)
                ]
                quote = quote_payroll_return(2027, 'MFJ' if joint else 'Single',
                                             earners[0], spouse=earners[1] if joint else None)
                owners = (quote.primary,) if quote.spouse is None else (quote.primary, quote.spouse)
                pay = sum(owner.federal_income_wages_cents for owner in owners)
                fica = quote.federal_payroll_tax_cents
                projection = workbook[prefix + 'Projection']
                for column, cents in {
                    'I': sum(wages), 'BT': wages[0], 'BU': wages[1] if joint else 0,
                    'J': sum(deposit.employee_traditional_cents for deposit in deposits),
                    'L': sum(deposit.fixed_employer_traditional_cents or 0 for deposit in deposits),
                    'AK': pay, 'AR': fica,
                }.items():
                    self.assertAlmostEqual(projection[f'{column}6'].value, cents / 100, places=8, msg=column)
                pre_tax_cash = quote.net_cash_before_income_taxes_cents + fica
                self.assertAlmostEqual(workbook[prefix + 'Cash_Flow']['AN6'].value, pre_tax_cash / 100, places=8)
                for column in ('I', 'J', 'K', 'L', 'AR', 'BT', 'BU'):
                    self.assertEqual(projection[f'{column}7'].value, 0, column)

    @skipUnless(SOFFICE, 'LibreOffice Calc is required for the private authored workbook')
    def test_base_and_selected_trial_post_fixed_deposits_after_growth(self) -> None:
        """Verify both profiles, 4% stress, employer-only, and guarded refusals."""
        with TemporaryDirectory(prefix='kansas-dated-savings-') as directory:
            root = Path(directory)
            source = build(root / 'build', OPTION)
            cases = {
                'single': fixture('Single'), 'joint': fixture('Joint'),
                'single-stress': fixture('Single', 2201), 'joint-stress': fixture('Joint', 2201),
                'employer-only': fixture('Single', employee=0),
                'wrong-owner': fixture('Joint'), 'stress-cap': fixture('Single', 2201, employer=73_000),
                'wrong-retirement-date': fixture('Single'),
                'florida-control': fixture('Joint', 2201),
                'precision-half-cent': fixture('Single', employee=1, employer=1),
                'precision-below-half-cent': fixture('Single', employee=1, employer=1),
                'wrong-price-grid': fixture('Single', employee=7_986.71, employer=7_986.71),
                'confirmed-cents-single': fixture('Single', 2201),
                'confirmed-cents-joint': fixture('Joint', 2201),
                'wrong-confirmed-wage': fixture('Single'),
                'inconsistent-owner-split': fixture('Joint'),
                'sampled-trial-returns': fixture('Single'),
                'sampled-trial-inflation': fixture('Single'),
            }
            cases['florida-control']['Inputs']['F136'] = 'FL'
            cases['precision-half-cent']['Inputs']['F14'] = .005
            cases['precision-below-half-cent']['Inputs']['F14'] = .0049
            cases['wrong-price-grid']['Inputs']['F14'] = .0777835929938603
            cases['wrong-owner']['State Details']['F35'] = 62
            cases['wrong-retirement-date']['Inputs']['F10'] = 65
            cases['confirmed-cents-single']['Inputs']['F12'] = 96_000.01
            cases['confirmed-cents-single']['State Details']['F32'] = 98_880.01
            cases['confirmed-cents-joint']['Inputs']['F12'] = 150_000.01
            cases['confirmed-cents-joint']['State Details']['F32'] = 92_700.01
            cases['wrong-confirmed-wage']['Inputs']['F12'] = 96_000.01
            cases['wrong-confirmed-wage']['State Details']['F32'] = 98_880.02
            cases['inconsistent-owner-split']['Inputs'].update(F12=150_000.01, F126=.5)
            cases['inconsistent-owner-split']['State Details'].update(F32=77_250.01, F36=77_250.01)
            cases['sampled-trial-returns']['Risk_Settings']['B31'] = 1
            cases['sampled-trial-inflation']['Risk_Settings'].update(B32=1, B33=0)
            with ZipFile(source) as archive:
                self.assertNotIn('xl/vbaProject.bin', archive.namelist())
            with Workbook(source) as workbook:
                self.assertEqual(workbook['Risk_Data']['Z2'].value, SCHEMA)
            workbook = load_workbook(source, read_only=False, keep_links=False)
            try:
                state_details = workbook['State Details']
                self.assertTrue(state_details.protection.sheet)
                self.assertTrue(state_details['H30'].protection.locked)
                self.assertTrue(state_details['I30'].protection.locked)
                for row in range(31, 39):
                    for column in 'DEF':
                        self.assertFalse(state_details[f'{column}{row}'].protection.locked)
                for projection in (workbook['Projection'], workbook['Trial_Projection']):
                    self.assertTrue(projection.protection.sheet)
                    for column in ('I', 'J', 'K', 'L', 'AR', 'BT', 'BU'):
                        self.assertTrue(projection[f'{column}7'].protection.locked)
                with self.assertRaisesRegex(ValueError, 'dated Kansas savings workbook is macro-free'):
                    _require_compatible_layout(workbook, multi_state_preflight=False)
            finally:
                workbook.close()
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = {name: pool.submit(calculate, source, root, name, edits, compact=False)
                           for name, edits in cases.items()}
                for name, result in futures.items():
                    with self.subTest(case=name):
                        self.check_case(name, result.result())
