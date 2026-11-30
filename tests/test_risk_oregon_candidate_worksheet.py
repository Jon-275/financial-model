"""Recalculate the isolated Oregon quote and match an independent Python candidate."""

from collections.abc import Mapping
from decimal import Decimal
from math import isclose
import os
from pathlib import Path
from shutil import which
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
import unittest

from openpyxl.utils import get_column_letter

from author_model import author
from fixtures import COMMON
from oregon_candidate_worksheet import SCHEDULE, candidate_formulas, schedule_cells
from risk_engine.oregon_indexed_forecast import OregonIndexedIncomeForecast
from risk_engine.oregon_tax import (
    OregonFederalTaxInputs, OregonIncomeBasis, OregonIncomeInputs, estimate_oregon_income_tax,
)
from risk_engine.tax import TaxInputs, TaxTables
from state_policy import FLORIDA_POLICY
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook


SOFFICE = os.environ.get('SOFFICE_BIN') or which('soffice')
NOMINAL = OregonIncomeBasis.LEGISLATIVE_REVENUE_2026
INDEXED = OregonIndexedIncomeForecast(
    year=2027, observed_through_year=2026, cpi_u_average=Decimal('329.22331857539234'),
)
DEFAULT = {
    'year': 2027, 'state': 'OR', 'filing': 'Single', 'full_year_resident': True, 'uses_standard_deduction': True,
    'primary_age': 50, 'spouse_age': None, 'primary_blind': False, 'spouse_blind': False,
    'federal_agi': 50_000, 'gross_social_security': 0, 'taxable_social_security': 0, 'tax_exempt_interest': 0,
    'federal_income_tax': 5_000, 'niit': 0, 'federal_payroll_tax': 0,
    'enrollment_premium': 0, 'benchmark_premium': 0, 'poverty_guideline': 0,
    'oregon_additions': 0, 'oregon_subtractions': 0,
}


class OregonCandidateWorksheetTests(unittest.TestCase):
    @unittest.skipUnless(SOFFICE, 'LibreOffice is required for Oregon worksheet parity')
    def test_selected_aca_cliff_flows_to_settlement_and_healthcare(self) -> None:
        """Keep the credit at exactly 400% when the funding quote sells brokerage."""
        root = Path(__file__).resolve().parents[1]
        template = root / 'workbook/build-template.xlsx'
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            plan, authored, preview, source = (folder / name for name in (
                'plan.json', 'authored.xlsx', 'preview.xlsx', 'aca-boundary.xlsx',
            ))
            run([executable, str(root / 'tools/model_plan.py'), '--test-oregon-annual-preview',
                 str(template), str(plan)], check=True, capture_output=True)
            run([executable, str(root / 'tools/author_model.py'), str(plan), str(authored)],
                check=True, capture_output=True)
            run([executable, str(root / 'tools/package_model.py'), str(template), str(plan),
                 str(authored), str(preview)], check=True, capture_output=True)
            prepare_xlsx(preview, source, {
                'Inputs': {**COMMON['Inputs'], 'B130': 2026, 'B131': 0, 'D8': 62, 'D9': 60,
                           'D10': 63, 'D25': 10_000.07, 'D26': 100_000, 'D37': 61_152.945,
                           'D51': 10_000.07, 'D53': 63, 'D98': 0, 'D101': 1, 'D102': 1,
                           'D104': 65, 'D106': 10_000, 'D116': 1, 'D119': 14_000,
                           'D127': 0, 'D128': 0, 'D132': 0, 'D136': 'OR', 'D137': 'Single',
                           'D139': 'Single', 'D141': 2026, **{f'D{row}': 0 for row in range(143, 147)}},
                'Asset_Allocation': COMMON['Asset_Allocation'],
                'Tax_Tables': {'B219': 1},
                'Risk_Trials': {'B3': 1},
            })
            target = folder / 'saved'
            target.mkdir()
            saved = recalculate(source, target, folder / 'profile', str(SOFFICE), 360)
            # At $63,840 of income the credit is 14,000 - 63,840 * .1022.
            # The exact draw leaves .002 in cash. The previous cent is unfunded.
            expected = {
                'Oregon_Funding': {'B12': 73_840.07, 'B16': 'Funded', 'B17': .002},
                'Projection': {'V6': 10_000.07, 'W6': 63_840, 'AK6': 63_840, 'AN6': 5_412.8,
                               'AT6': 4_749.875, 'AV6': 10_162.675},
                'Healthcare': {'AC6': 63_840, 'AD6': 4, 'R6': 7_475.552, 'S6': 2_524.448},
                'Cash_Flow': {'AC6': 7_475.552, 'M6': 10_162.675, 'Q6': 0, 'AM6': 'OK'},
                'Checks': {'K6': 0},
                'Planning Metrics': {'B25': 'YES'},
                'Trial_Inputs': {'B70': 0},
            }
            with Workbook(saved) as book:
                for sheet, cells in expected.items():
                    for address, value in cells.items():
                        with self.subTest(sheet=sheet, cell=address):
                            actual = book[sheet][address].value
                            if isinstance(value, str):
                                self.assertEqual(actual, value)
                            else:
                                self.assertAlmostEqual(actual, value, places=7)
                for address in ('AC6', 'R6'):
                    self.assertIn(book['Trial_Healthcare'][address].value, (None, ''))
                trial_funding = book['Trial_Funding_Calc']
                quote_sources = [cell.coordinate for row in trial_funding.iter_rows() for cell in row
                                 if isinstance(cell.value, str) and cell.value.startswith('Oregon_Funding!')]
                self.assertTrue(quote_sources)
                for address in quote_sources:
                    self.assertIn(trial_funding[address.replace('BD', 'BE', 1)].value, (None, ''))

    @classmethod
    def setUpClass(cls) -> None:
        """Use the published federal tables already used by the workbook."""
        path = Path(__file__).resolve().parents[1] / 'workbook' / 'retirement-model.xlsm'
        with Workbook(path) as book:
            cells = {cell.coordinate: cell.value for row in book['Tax_Tables'].iter_rows()
                     for cell in row if type(cell.value) in (int, float)}
            projection, healthcare = book['Projection'], book['Healthcare']
            cls.release_year = {
                'year': projection['B6'].value, 'filing': projection['F6'].value,
                'primary_age': projection['C6'].value + 1,
                'federal_agi': projection['AK6'].value,
                'gross_social_security': projection['N6'].value,
                'taxable_social_security': projection['AI6'].value,
                'tax_exempt_interest': projection['AG6'].value,
                'federal_income_tax': sum(projection[f'{column}6'].value for column in ('AN', 'AO', 'AQ')),
                'niit': projection['AP6'].value, 'federal_payroll_tax': projection['AR6'].value,
                'enrollment_premium': healthcare['M6'].value, 'benchmark_premium': healthcare['N6'].value,
                'poverty_guideline': healthcare['O6'].value,
            }
        cls.cells = cells
        cls.tax_tables = TaxTables.from_cells(cells, state_policy=FLORIDA_POLICY)

    def test_requires_one_named_basis(self) -> None:
        """Missing, ambiguous and wrong-year assumptions never become a quote."""
        wrong_year = OregonIndexedIncomeForecast(
            year=2028, observed_through_year=2026, cpi_u_average=Decimal('330'),
        )
        for kwargs in ({}, {'basis': NOMINAL, 'forecast': INDEXED},
                       {'basis': OregonIncomeBasis.OR_ESTIMATE_2026},
                       {'basis': 'legislative-revenue-2026'}, {'forecast': wrong_year}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                schedule_cells(**kwargs)

    def expected(self, source: Mapping[str, int | float | str | bool | None], *, indexed: bool) -> dict:
        """Price the same candidate's ACA and Oregon return independently."""
        year = self.tax_tables.for_year(2027, 0, 1, source['filing'], source['primary_age'], source['spouse_age'] or 0)
        magi = (source['federal_agi'] + source['gross_social_security'] - source['taxable_social_security']
                + source['tax_exempt_interest'])
        credit = year.premium_credit(
            magi, source['enrollment_premium'], source['benchmark_premium'], source['poverty_guideline'],
        )
        facts = OregonIncomeInputs(
            federal_agi=source['federal_agi'], federally_taxable_social_security=source['taxable_social_security'],
            federal_tax=OregonFederalTaxInputs(federal_form_1040_line_22=source['federal_income_tax'],
                                              allowable_aca_premium_credit=credit),
            primary_age=source['primary_age'], spouse_age=source['spouse_age'],
            primary_blind=source['primary_blind'], spouse_blind=source['spouse_blind'],
            oregon_income_additions=source['oregon_additions'], other_oregon_income_subtractions=source['oregon_subtractions'],
        )
        result = estimate_oregon_income_tax(2027, source['filing'], facts,
                                           **({'forecast': INDEXED} if indexed else {'basis': NOMINAL}))
        return {
            'aca_magi': magi, 'allowable_aca': credit, 'oregon_agi': result.oregon_adjusted_gross_income,
            'standard_deduction': result.standard_deduction, 'eligible_federal_tax': result.eligible_federal_income_tax,
            'federal_subtraction': result.federal_tax_subtraction, 'taxable_income': result.taxable_income,
            'gross_oregon_tax': result.tax_before_exemption_credit, 'exemption_credit': result.exemption_credit,
            'oregon_tax': result.income_tax,
            'tax_due': source['federal_income_tax'] + source['niit'] + source['federal_payroll_tax'] + result.income_tax,
        }

    @unittest.skipUnless(SOFFICE, 'LibreOffice Calc is unavailable')
    def test_calculated_candidate_matches_source_and_all_2027_state_boundaries(self) -> None:
        """Reconcile both profiles and bases without selecting a withdrawal amount."""
        for indexed in (False, True):
            with self.subTest(indexed=indexed), TemporaryDirectory() as directory:
                folder = Path(directory)
                source = folder / 'candidate.xlsx'
                target = folder / 'saved'
                target.mkdir()
                basis = OregonIncomeBasis.STATUTORY_INDEX_FORECAST if indexed else NOMINAL
                schedule = schedule_cells(**({'forecast': INDEXED} if indexed else {'basis': NOMINAL}))
                joint_income = TaxInputs(260_000, investment_interest=10_000, tax_exempt_interest=500,
                                         social_security=25_000, payroll_tax=8_500)
                joint_tax = self.tax_tables.for_year(2027, 0, 1, 'MFJ', 66, 61).evaluate(joint_income, 0, 0, -10_000)
                self.assertEqual(joint_tax.federal_capital_income, -3_000)
                self.assertGreater(joint_tax.niit, 0)
                # This is the v1.3 fictional example's 2027 federal source row.
                cases = [self.release_year, {
                    'primary_age': 66, 'spouse_age': 61, 'filing': 'MFJ', 'spouse_blind': True,
                    'federal_agi': joint_tax.agi, 'gross_social_security': joint_income.social_security,
                    'taxable_social_security': joint_tax.taxable_ss, 'tax_exempt_interest': joint_income.tax_exempt_interest,
                    'oregon_additions': 2_000, 'oregon_subtractions': 2_500,
                    'federal_income_tax': joint_tax.federal_ordinary + joint_tax.federal_gains + joint_tax.amt,
                    'niit': joint_tax.niit, 'federal_payroll_tax': joint_income.payroll_tax,
                    'enrollment_premium': 7_000, 'benchmark_premium': 12_000, 'poverty_guideline': 50_000,
                }]
                # Federal and ACA inputs from independent draws around both FPL cutoffs.
                fed = self.tax_tables.for_year(2027, 0, 1, 'Single', 50, 0)
                for income in (11_500, 49_000):
                    for draw in (999.99, 1_000, 1_000.01):
                        quote = fed.evaluate(TaxInputs(income, payroll_tax=1_800), draw, 0, 0)
                        cases.append({'federal_agi': quote.agi, 'federal_income_tax': quote.federal_ordinary + quote.amt,
                                      'taxable_social_security': quote.taxable_ss, 'federal_payroll_tax': 1_800,
                                      'enrollment_premium': 9_000, 'benchmark_premium': 10_000,
                                      'poverty_guideline': 12_500})
                for filing, factor in (('Single', 1), ('MFJ', 2)):
                    facts = {'filing': filing, 'spouse_age': 58} if factor == 2 else {}
                    standard = (INDEXED.single_deduction if indexed else 2910) if factor == 1 else (
                        INDEXED.joint_deduction if indexed else 5820)
                    chart = ((4_700, 11_750, 125_000) if indexed else (4_550, 11_400, 125_000)) if factor == 1 else (
                        (9_400, 23_500, 250_000) if indexed else (9_100, 22_800, 250_000))
                    for threshold in chart:
                        for delta in (-.01, 0, .01):
                            cases.append({**facts, 'federal_agi': standard + threshold + delta, 'federal_income_tax': 0})
                    for threshold in (100_000, 125_000, 130_000, 135_000, 140_000, 145_000):
                        for delta in (-.01, 0, .01):
                            cases.append({**facts, 'federal_agi': threshold * factor + delta, 'federal_income_tax': 30_000})
                invalid = (
                    {'year': 2028}, {'basis': ''}, {'basis': 'or-estimate-2026'},
                    {'state': 'FL'}, {'filing': 'single'}, {'filing': 'MFJ'},
                    {'full_year_resident': 1}, {'uses_standard_deduction': False},
                    {'spouse_age': 45}, {'enrollment_premium': None}, {'niit': -1},
                    {'taxable_social_security': 1},
                )
                values = [{**DEFAULT, 'basis': basis.value, **changes} for changes in (*cases, *invalid)]
                first_refs = iter(range(1, 100))
                columns = {key: get_column_letter(next(first_refs)) for key in values[0]}
                outputs = candidate_formulas(lambda key: key)
                columns.update({key: get_column_letter(next(first_refs)) for key in outputs})
                cells = {f'{column}1': key for key, column in columns.items()}
                for row, inputs in enumerate(values, 2):
                    cells.update({f'{columns[key]}{row}': value for key, value in inputs.items()})
                    formulas = candidate_formulas(lambda key: f'{columns[key]}{row}')
                    cells.update({f'{columns[key]}{row}': f'={value}' for key, value in formulas.items()})
                author({'order': ['Candidate', SCHEDULE, 'Tax_Tables'],
                        'cells': {'Candidate': cells, SCHEDULE: schedule, 'Tax_Tables': self.cells}}, source)
                saved = recalculate(source, target, folder / 'profile', str(SOFFICE), 45)
                with Workbook(saved) as book:
                    sheet = book['Candidate']
                    for row, inputs in enumerate(values, 2):
                        actual = {key: sheet[f'{columns[key]}{row}'].value for key in outputs}
                        if row >= len(cases) + 2:
                            self.assertEqual(actual.pop('status'), 'Check Oregon candidate inputs')
                            self.assertTrue(all(value in (None, '') for value in actual.values()))
                            continue
                        self.assertEqual(actual.pop('status'), 'OK')
                        self.assertEqual(actual.pop('basis_used'), basis.value)
                        self.assertEqual(actual.pop('assumption_year'), 2026)
                        for key, expected in self.expected(inputs, indexed=indexed).items():
                            self.assertTrue(isclose(actual[key], expected, abs_tol=1e-7, rel_tol=0),
                                            (row, key, inputs, actual[key], expected))
                    self.assertAlmostEqual(sheet[f'{columns["oregon_tax"]}2'].value,
                                           6_538.984375 if indexed else 6_588.359375)
