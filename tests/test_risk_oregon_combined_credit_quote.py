"""Check the quote workbook against the combined Oregon annual reference."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from zipfile import ZipFile

from openpyxl import load_workbook

from model_plan import _arguments
from oregon_combined_credit_quote import SCHEMA, SHEET
from oregon_dated_settlement import FORECAST
from package_macro import package_macro
from risk_engine.oregon_funding import OregonCandidatePricer
from risk_engine.oregon_ira_credit_funding import OregonIraFundingFacts, solve_oregon_ira_credit_funding
from risk_engine.oregon_marketplace import OregonMarketplaceCoverage
from risk_engine.tax import TaxInputs
import test_risk_oregon_signed_funding as signed_tests
from test_risk_oregon_dated_settlement import SOFFICE
from test_risk_ordered_state_catalog_preflight import build, calculate
from xlsx_read import Workbook


OPTION = '--test-oregon-combined-credit-quote'


@dataclass(frozen=True, slots=True)
class Case:
    """Describe one fixed, fictional taxable retirement distribution."""

    year: int
    filing: str
    ordinary: float
    draw: float
    primary: int = 63
    spouse: int | None = None
    owner: int = 1
    inflation: int = 0

    def overrides(self) -> dict[str, dict]:
        """Author only reviewed literal inputs for the disposable fixture."""
        return {SHEET: {'B15': self.year, 'B16': self.filing, 'B17': self.inflation, 'B18': self.primary,
                        'B19': self.spouse, 'B20': self.owner, 'B21': 1, 'B22': self.ordinary, 'B23': self.draw,
                        'B26': 1, 'B27': 0 if self.spouse else None, 'B28': 12_000, 'B29': 12_000, 'B30': 1},
                'Inputs': {'B4': 1, 'D8': 62, 'D53': 64, 'D136': 'OR'}}


SINGLE = Case(2027, 'Single', 10_000, 53_840)
JOINT = Case(2027, 'Joint', 12_000, 74_560, primary=61, spouse=62, owner=2)
PROJECTED_SINGLE = replace(SINGLE, year=2028, inflation=250, draw=55_436)
FRACTIONAL_JOINT = replace(JOINT, year=2028, inflation=123, ordinary=21_846.13, draw=65_778.558)
BOTH_SINGLE = replace(SINGLE, draw=11_000)
BOTH_JOINT = replace(JOINT, draw=20_000)


class OregonCombinedCreditQuoteTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Load federal assumptions from the fictional reference workbook."""
        signed_tests.OregonSignedFundingTests.setUpClass()

    def test_mode_uses_its_own_selector(self) -> None:
        """Require an explicit quote mode distinct from existing authors."""
        options = _arguments((OPTION, 'template.xlsx', 'plan.json'))
        self.assertTrue(options.test_oregon_combined_credit_quote)
        self.assertFalse(options.test_ordered_state_catalog_marketplace_native)
        self.assertFalse(options.test_ordered_state_catalog_ira_credit_preview)

    def expected(self, case: Case) -> dict[str, float]:
        """Price the entered distribution as a mandatory draw in the exact Python reference."""
        fixture = signed_tests.OregonSignedFundingTests()
        fixture.setUp()
        joint = case.filing == 'Joint'
        filing = 'MFJ' if joint else 'Single'
        inflation = case.inflation/10_000
        federal = fixture.tables.for_year(case.year, 0, 1+inflation, filing, case.primary, case.spouse or 0)
        guideline = (21_640 if joint else 15_960) * (1+inflation)
        forecast = FORECAST if case.year == 2028 else None
        pricer = OregonCandidatePricer(year=case.year, filing_status=filing, federal_tax=federal,
            income=TaxInputs(case.ordinary), primary_age=case.primary, spouse_age=case.spouse,
            income_forecast=forecast, aca_actual=12_000, aca_benchmark=12_000, aca_fpl=guideline)
        facts = OregonIraFundingFacts(traditional_owner=case.owner, primary_year_end_age=case.primary,
            spouse_year_end_age=case.spouse, nonpension_household_income=case.ordinary)
        coverage = OregonMarketplaceCoverage(year=case.year, primary_full_year=True, spouse_full_year=False)
        cash = replace(fixture.cash, cash_income=case.ordinary, required_spending=12_000,
                       aca_actual=12_000, aca_benchmark=12_000, aca_fpl=guideline,
                       traditional_available=case.draw, opening_traditional=case.draw, mandatory=case.draw)
        quote = solve_oregon_ira_credit_funding(pricer, cash, facts, marketplace_coverage=coverage,
            first_year_inflation=inflation if forecast else None)
        tax = quote.funding.tax
        return {'B6': tax.federal.aca_magi, 'B7': tax.premium_credit, 'B8': quote.retirement_credit.credit,
                'B9': tax.oregon.income_tax, 'B10': tax.federal.total_tax, 'B11': tax.tax_due,
                'B41': tax.federal.amt_tentative, 'B42': tax.oregon.federal_tax_subtraction}

    def compare(self, quoted: Workbook, case: Case) -> dict[str, float]:
        """Reconcile the exact output, including the reduction in the Oregon subtraction."""
        book = quoted[SHEET]
        self.assertEqual(book['B5'].value, 'OK')
        self.assertEqual((quoted['Inputs']['B70'].value, quoted['Trial_Inputs']['B70'].value), (0, 0))
        values = self.expected(case)
        for address, wanted in values.items():
            self.assertAlmostEqual(book[address].value, wanted, places=7, msg=address)
        return values

    @skipUnless(SOFFICE, 'LibreOffice is needed for the combined quote worksheet')
    def test_compiled_quote_proves_cutoffs_both_profiles_and_failures(self) -> None:
        """Calculate exact cutoff and off-edge requests plus active concurrent credits."""
        with TemporaryDirectory(prefix='oregon-combined-quote-') as directory:
            root = Path(directory)
            source = build(root/'draft', OPTION)
            with ZipFile(source) as archive:
                self.assertNotIn('xl/vbaProject.bin', archive.namelist())
            with closing(load_workbook(source, read_only=True)) as raw:
                self.assertEqual(raw['Risk_Data']['Z2'].value, SCHEMA)
                self.assertFalse(raw[SHEET]['B23'].protection.locked)
                self.assertTrue(raw[SHEET]['B7'].protection.locked)
            for flags in ({}, {'ordered_catalog_marketplace': True}, {'ordered_catalog_preflight': True}):
                with self.subTest(flags=flags), self.assertRaises(ValueError):
                    package_macro(source, root/'refused.xlsm', **flags)
            self.assertFalse((root/'refused.xlsm').exists())
            cases = {'27single': SINGLE, '27joint': JOINT, '28single': PROJECTED_SINGLE,
                     '28joint-fraction': FRACTIONAL_JOINT, 'both-single': BOTH_SINGLE, 'both-joint': BOTH_JOINT,
                     '28joint-above': replace(FRACTIONAL_JOINT, draw=65_778.5581),
                     'federal-amt-phaseout': replace(SINGLE, draw=525_000)}
            edits = JOINT.overrides()
            overrides = {label: case.overrides() for label, case in cases.items()} | {
                'missing-joint-proof': edits | {SHEET: edits[SHEET] | {'B27': None}},
                'excess-precision': edits | {SHEET: edits[SHEET] | {'B23': 74_560.00001}},
            }
            with ThreadPoolExecutor(max_workers=2) as workers:
                pending = {key: workers.submit(calculate, source, root, key, values) for key, values in overrides.items()}
                outputs = {key: job.result() for key, job in pending.items()}
            for key, case in cases.items():
                with self.subTest(key=key), Workbook(outputs[key]) as book:
                    actual = self.compare(book, case)
                    if key.startswith('both-'):
                        self.assertGreater(min(actual['B7'], actual['B8']), 0)
                    elif key in ('28joint-above', 'federal-amt-phaseout'):
                        self.assertEqual(actual['B7'], 0)
                    else:
                        self.assertGreater(actual['B7'], 2500)
            for key, message in (('missing-joint-proof', 'each adult'), ('excess-precision', 'four decimal')):
                with self.subTest(key=key), Workbook(outputs[key]) as book:
                    self.assertIn(message, book[SHEET]['B5'].value)
                    self.assertTrue(all(book[SHEET][address].value in (None, '') for address in ('B6', 'B7', 'B8', 'B9', 'B11')))
