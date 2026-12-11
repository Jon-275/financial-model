"""Reconcile independently calculated worksheet formulas in headless Calc."""

from dataclasses import replace
from os import environ
from pathlib import Path
from shutil import which
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from contribution_policy import HSACoverage, HSAContributionRequest, HSAMonth, WorkplaceContributionRequest
from payroll_policy import CaliforniaMatchSDI, PayrollEarnerRequest, quote_payroll_return
from payroll_worksheet import MONTHS, OWNER_OUTPUTS, QUOTE, RETURN_OUTPUTS, build_payroll_worksheet
from xlsx_read import Workbook, scan_errors
from xlsx_values import write_values


SOFFICE = environ.get('SOFFICE_BIN') or which('soffice')
SELF = HSAMonth(coverage=HSACoverage.SELF_ONLY)
FAMILY = HSAMonth(coverage=HSACoverage.FAMILY)
MEDICARE = replace(SELF, medicare=True)


def _earner(
    gross: int, age: int, months: tuple[HSAMonth, ...], *, prior_wages: int = 0,
    traditional: int = 3_000_000, roth: int = 0, match_rate: int = 5_000,
    match_sdi: CaliforniaMatchSDI = CaliforniaMatchSDI.EXCLUDED,
) -> PayrollEarnerRequest:
    return PayrollEarnerRequest(
        gross_cash_wages_cents=gross, california_match_sdi=match_sdi,
        workplace=WorkplaceContributionRequest(
            age_at_year_end=age, compensation_cents=gross, available_pay_cents=gross,
            traditional_requested_cents=traditional, roth_requested_cents=roth, match_rate_bps=match_rate,
            match_pay_share_bps=600, catch_up_permitted=True, roth_permitted=True, match_catch_up=True,
            prior_sponsor_fica_wages_cents=prior_wages,
        ),
        hsa=HSAContributionRequest(
            age_at_year_end=age, months=months, employer_requested_cents=25_000,
            payroll_requested_cents=170_000, direct_requested_cents=330_000, eligible_payroll_cents=gross,
        ),
    )


SINGLE_2026 = _earner(19_240_000, 55, (SELF,) * 9 + (MEDICARE,) * 3)
SINGLE_2027 = _earner(48_000_000, 60, (SELF,) * 12, prior_wages=15_500_001,
                     roth=1_175_000, match_rate=15_000, match_sdi=CaliforniaMatchSDI.SUBJECT)
JOINT_PRIMARY = _earner(18_450_000, 57, (FAMILY,) * 10 + (SELF,) + (MEDICARE,))
JOINT_SPOUSE = _earner(14_000_000, 53, (SELF,) * 9 + (MEDICARE,) * 3, traditional=570_000)
PLAIN = PayrollEarnerRequest(gross_cash_wages_cents=20_000_000)


def _expected_owner(person) -> dict[str, int | None]:
    workplace, hsa = person.workplace, person.hsa
    return {
        'hsa_base': hsa.base_limit_cents if hsa else 0,
        'hsa_catch_up': hsa.catch_up_limit_cents if hsa else 0,
        'hsa_employer': hsa.employer_cents if hsa else 0,
        'hsa_payroll': hsa.payroll_cents if hsa else 0,
        'hsa_direct': hsa.direct_cents if hsa else 0,
        'hsa_employer_excess': hsa.unaccepted_employer_cents if hsa else 0,
        'hsa_payroll_excess': hsa.unaccepted_payroll_cents if hsa else 0,
        'hsa_direct_excess': hsa.unaccepted_direct_cents if hsa else 0,
        'traditional_regular': workplace.regular_traditional_cents if workplace else 0,
        'roth_regular': workplace.regular_roth_cents if workplace else 0,
        'traditional_catch_up': workplace.catch_up_traditional_cents if workplace else 0,
        'roth_catch_up': workplace.catch_up_roth_cents if workplace else 0,
        'traditional_excess': workplace.unaccepted_traditional_cents if workplace else 0,
        'roth_excess': workplace.unaccepted_roth_cents if workplace else 0,
        'match': workplace.employer_match_cents if workplace else 0,
        'match_excess': workplace.unaccepted_employer_match_cents if workplace else 0,
        'annual_additions': workplace.annual_additions_cents if workplace else 0,
        'federal_income_wages': person.federal_income_wages_cents,
        'federal_social_security_wages': person.federal_social_security_wages_cents,
        'federal_medicare_wages': person.federal_medicare_wages_cents,
        'social_security_tax': person.social_security_cents,
        'medicare_tax': person.medicare_cents,
        'california_pit_wages': person.california_pit_wages_cents,
        'california_sdi_wages': person.california_sdi_wages_cents,
        'california_sdi_tax': person.california_sdi_cents,
        'cash_before_taxes': person.wage_cash_before_taxes_cents,
    }


class PayrollWorksheetTests(TestCase):
    def test_unsupported_year_refuses_export(self):
        with TemporaryDirectory() as temporary:
            target = Path(temporary) / 'unsupported.xlsx'
            with self.assertRaisesRegex(ValueError, 'No published employee payroll policy'):
                build_payroll_worksheet(target, year=2028, filing_status='Single', primary=SINGLE_2026)
            self.assertFalse(target.exists())

    @skipUnless(SOFFICE, 'LibreOffice Calc is required for payroll worksheet reconciliation')
    def test_dated_payroll_and_material_edits_in_headless_calc(self):
        cases = {
            'single-2026': dict(year=2026, filing_status='Single', primary=SINGLE_2026, california=True),
            'single-2027': dict(year=2027, filing_status='Single', primary=SINGLE_2027, california=True),
            'joint-2026': dict(year=2026, filing_status='MFJ', primary=JOINT_PRIMARY, spouse=JOINT_SPOUSE,
                               california=True, primary_family_share_bps=6667),
            'joint-2027': dict(year=2027, filing_status='MFJ', primary=PLAIN, spouse=PLAIN),
        }
        edits = {
            'unknown-year': ('single-2026', {QUOTE: {'C5': 2028}}, 'Use the published 2026 or 2027 schedule'),
            'missing-prior-wage': ('single-2026', {QUOTE: {'C28': None}}, 'Confirm prior sponsor wages'),
            'missing-match-confirmation': ('single-2027', {QUOTE: {'C29': None}}, 'Confirm California SDI on the match'),
            'missing-month': ('joint-2026', {MONTHS: {'D11': None}}, 'Confirm the owner inputs and HSA months'),
            'zero-deferral': ('single-2026', {QUOTE: {'C19': 0}}, 'Ready'),
            'unsupported-wage-text': ('single-2026', {QUOTE: {'C15': 'Pending'}}, 'Confirm the owner inputs and HSA months'),
            'single-with-spouse-facts': ('joint-2026', {QUOTE: {'C6': 'Single'}}, 'Ready'),
        }
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            calculated = root / 'calc'
            calculated.mkdir()
            for label, request in cases.items():
                build_payroll_worksheet(root / f'{label}.xlsx', **request)
            with Workbook(root / 'single-2026.xlsx') as workbook:
                cell = workbook[QUOTE]['C56']
                self.assertIsNotNone(cell.formula)
                self.assertIsNone(cell.value)
            for label, (original, values, _) in edits.items():
                write_values(root / f'{original}.xlsx', root / f'{label}.xlsx', values)
            subprocess.run(
                [SOFFICE, f'-env:UserInstallation={(root / "profile").as_uri()}', '--headless',
                 '--convert-to', 'xlsx', '--outdir', str(calculated), *(str(root / f'{name}.xlsx') for name in (*cases, *edits))],
                check=True, capture_output=True, text=True, timeout=55,
            )
            for label, request in cases.items():
                self._verify(calculated, label, quote_payroll_return(**request))
            zero = replace(SINGLE_2026, workplace=replace(SINGLE_2026.workplace, traditional_requested_cents=0))
            self._verify(calculated, 'zero-deferral',
                         quote_payroll_return(2026, 'Single', zero, california=True))
            self._verify(calculated, 'single-with-spouse-facts',
                         quote_payroll_return(2026, 'Single', JOINT_PRIMARY, california=True))
            for label, (_, _, expected) in edits.items():
                if expected != 'Ready':
                    with self.subTest(label=label), Workbook(calculated / f'{label}.xlsx') as workbook:
                        scan_errors(workbook)
                        self.assertEqual(workbook[QUOTE]['C10'].value, expected)
                        for col in 'CD':
                            self.assertIn(workbook[QUOTE][f'{col}56'].value, (None, ''))
                        self.assertIn(workbook[QUOTE]['C71'].value, (None, ''))

    def _verify(self, calculated: Path, label: str, expected) -> None:
        with self.subTest(label=label), Workbook(calculated / f'{label}.xlsx') as workbook:
            scan_errors(workbook)
            sheet = workbook[QUOTE]
            self.assertEqual(sheet['C10'].value, 'Ready')
            for col, person in zip('CD', (expected.primary, expected.spouse), strict=True):
                values = _expected_owner(person) if person is not None else {}
                for key, (row, _) in OWNER_OUTPUTS.items():
                    with self.subTest(column=col, key=key):
                        actual = sheet[f'{col}{row}'].value
                        normalized = None if actual == '' else actual
                        self.assertEqual(normalized, values.get(key))
            for key, value in zip(RETURN_OUTPUTS, (
                expected.additional_medicare_cents, expected.federal_payroll_tax_cents, expected.california_sdi_cents,
                expected.federal_direct_hsa_deduction_cents, expected.net_cash_before_income_taxes_cents,
            ), strict=True):
                row, _ = RETURN_OUTPUTS[key]
                self.assertEqual(sheet[f'C{row}'].value, value, key)
