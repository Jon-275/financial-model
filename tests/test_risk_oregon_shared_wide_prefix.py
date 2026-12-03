"""Reconcile a proved wide shared withdrawal prefix against the annual oracle."""

from collections import defaultdict
from dataclasses import replace
from decimal import Decimal
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType
from unittest import TestCase, skipUnless

from openpyxl import Workbook as Author

from oregon_combined_credit_quote import SCALE
from oregon_dated_settlement import DATED_SCHEDULE, FORECAST, configure as schedule
from oregon_shared_wide_prefix import FIRST, PREFIX, ROOT, PRIOR, configure, margin_floor
from risk_engine.oregon_funding import OregonCandidatePricer
from risk_engine.oregon_ira_credit_funding import OregonIraFundingFacts, solve_oregon_ira_credit_funding
from risk_engine.oregon_marketplace import OregonMarketplaceCoverage
from risk_engine.tax import TaxInputs
import test_risk_oregon_combined_credit_quote as quotes
import test_risk_oregon_combined_credit_search as search
import test_risk_oregon_shared_exhaustive_search as shared
import test_risk_oregon_signed_funding as signed
from test_risk_oregon_dated_settlement import SOFFICE
from workbook_recalc import recalculate
from xlsx_read import Workbook


def _expected(cash: search.Cash) -> tuple[float, ...]:
    """Use the independently partitioned Oregon search over the full account domain."""
    case = cash.quote
    fixture = signed.OregonSignedFundingTests()
    fixture.setUp()
    filing = 'MFJ' if case.filing == 'Joint' else 'Single'
    inflation = case.inflation / 10_000
    federal = fixture.tables.for_year(case.year, 0, 1+inflation, filing, case.primary, case.spouse or 0)
    poverty = (21_640 if filing == 'MFJ' else 15_960)*(1+inflation)
    forecast = FORECAST if case.year == 2028 else None
    pricer = OregonCandidatePricer(year=case.year, filing_status=filing, federal_tax=federal,
        income=TaxInputs(case.ordinary), primary_age=case.primary, spouse_age=case.spouse,
        income_forecast=forecast, aca_actual=12000, aca_benchmark=12000, aca_fpl=poverty)
    facts = OregonIraFundingFacts(traditional_owner=case.owner, primary_year_end_age=case.primary,
        spouse_year_end_age=case.spouse, nonpension_household_income=case.ordinary)
    coverage = OregonMarketplaceCoverage(year=case.year, primary_full_year=True, spouse_full_year=False)
    brokerage, ira = float(cash.brokerage), float(cash.ira)
    conditions = replace(fixture.cash, cash_income=float(cash.income), required_spending=float(cash.spending),
        opening_tax_payable=float(cash.prior_tax), taxable_available=brokerage, opening_brokerage_basis=brokerage,
        traditional_available=ira, opening_traditional=ira, mandatory=float(cash.mandatory),
        aca_actual=12000, aca_benchmark=12000, aca_fpl=poverty)
    choice = solve_oregon_ira_credit_funding(pricer, conditions, facts, marketplace_coverage=coverage,
        first_year_inflation=inflation if forecast else None).funding
    return (choice.requested_draw, choice.taxable_draw, choice.traditional_draw, choice.tax.tax_due,
            choice.tax.premium_credit, choice.margin)


@skipUnless(SOFFICE, 'LibreOffice verifies the wide Oregon prefix')
class WidePrefixTests(TestCase):
    def test_margin_bound_is_positive_across_every_smooth_piece(self) -> None:
        """Pin the smallest proved change before any request is evaluated."""
        self.assertEqual(margin_floor(), Decimal('.1952'))

    def test_zero_sign_requires_a_verified_extent_and_quote(self) -> None:
        """A numeric zero-request margin cannot override a missing, mistyped or errored proof."""
        book = Author()
        book.active.title = 'Common facts'
        book.create_sheet('Confirmed facts')
        model = ModuleType('worksheet')
        model.MODULES = []
        model.cells = defaultdict(dict)
        model.put = lambda name, address, value, *_: model.cells[name].__setitem__(address, value)
        years = schedule(model, full_horizon=True)
        cash = next(w.cash for w in shared._cases() if w.label == 'Chart funds')
        cases = (
            ('B5', False, 50), ('B5', False, -50), ('B5', 1, 50), ('B5', '=NA()', -50),
            (f'F{FIRST}', False, 50), (f'F{FIRST}', False, -50), (f'F{FIRST}', 1, 50),
            (f'F{FIRST}', '=1/0', -50), (f'F{FIRST}', True, '=1/0'),
            ('B5', False, None), (f'F{FIRST}', False, None),
        )
        for index, (proof, value, margin) in enumerate(cases):
            name = f'Case {index}'
            status = 'Extent' if proof == 'B5' else 'Selection'
            shared._author(model, book, years, shared.Witness(name, cash, status), index,
                           compiler=configure)
            model.cells[name][proof] = value
            if margin is not None:
                model.cells[name][f'G{FIRST}'] = margin
        for name, cells in model.cells.items():
            sheet = book.create_sheet(name)
            for address, value in cells.items():
                sheet[address] = value
        with TemporaryDirectory(prefix='oregon-zero-proof-') as folder:
            root = Path(folder)
            source, output = root/'wide.xlsx', root/'calc'
            output.mkdir()
            book.save(source)
            with Workbook(recalculate(source, output, root/'profile', str(SOFFICE), 180)) as checked:
                for index, (proof, value, margin) in enumerate(cases):
                    with self.subTest(proof=proof, value=value, margin=margin):
                        sheet = checked[f'Case {index}']
                        if margin is None:
                            self.assertIn(sheet[f'G{FIRST}'].value, ('', None))
                        self.assertIs(sheet['T5'].value, False)
                        self.assertIs(sheet['T6'].value, False)
                        self.assertIs(sheet[f'C{PREFIX}'].value, False)
                        self.assertTrue(sheet['B6'].value.startswith('Extent' if proof == 'B5' else 'Selection'))
                        self.assertTrue(all(sheet[f'B{row}'].value in ('', None) for row in (*range(7, 13), 14)))

    def test_annual_root_and_unresolved_prefixes(self) -> None:
        """Check a realistic annual root, narrow equality and withheld wider cases."""
        signed.OregonSignedFundingTests.setUpClass()
        money = Decimal
        normal = search.Cash(replace(quotes.JOINT, ordinary=31_310), money(0), money(20_000),
                            money('250.0375'), money(43_045), income=money(31_310), prior_tax=money(0))
        broad = replace(normal, ira=money(100_000))
        carried = search.Cash(replace(quotes.JOINT, year=2028, inflation=100, ordinary=31_623.1,
                                     primary=62, spouse=63), money(0), money('17453.0875'),
                             money('.000875246310897637'), money('43597.85'), money('31623.1'), money(0))
        _, broker_used, ira_used, _, _, residual = _expected(normal)
        linked = replace(carried, brokerage=normal.brokerage-money(str(broker_used))+money(str(residual)),
                         ira=normal.ira-money(str(ira_used)))
        narrow = next(w.cash for w in shared._cases() if w.label == 'Chart funds')
        fractional = next(w.cash for w in shared._cases() if w.label == 'Exact fractional endpoint')
        unsigned = next(w.cash for w in shared._cases() if w.label == 'Unsigned margin')
        exhausted = next(w.cash for w in shared._cases() if w.label == 'Equivalent negative endpoints')
        replay = search.OregonCombinedCreditSearchTests()
        replay.setUpClass()
        exemption = replay.around(search.Cash(replace(quotes.SINGLE, ordinary=99500), money(0), money(20000),
                                             income=money(99500)), '500','-.001')
        federal_cap = replace(exemption, quote=replace(exemption.quote, ordinary=124900),
                              income=money(124900), spending=money(105000))
        cases = (
            ('Normal full domain', normal, None, 'Funded'),
            ('Early funded prefix', broad, 700000, 'Funded'),
            ('Carried brokerage', carried, None, 'Funded'),
            ('Two-year linked carry', linked, None, 'Funded'),
            ('Full domain shortfall', replace(normal, spending=money(75_000)), None, 'Unfunded'),
            ('Truncated shortfall', broad, 60000, 'Prefix ends before'),
            ('Crosses tax and coverage cuts', broad, None, 'Prefix crosses'),
            ('Zero already funds', replace(broad, spending=money(25_000)), None, 'Funded'),
            ('Exact lower chart end', narrow, 200000, 'Funded'),
            ('Inclusive fractional capacity', fractional, None, 'Funded'),
            ('Next cent changes the chart', narrow, 200001, 'Prefix crosses'),
            ('Next cent loses inclusive ACA', replace(fractional, ira=money('65778.59')), 6577860, 'Prefix crosses'),
            ('Earlier ACA floor changes', replace(normal, quote=replace(normal.quote, ordinary=21_590),
                                                 income=money(21_590)), 100000, 'Prefix crosses'),
            ('Exact AGI exemption end', exemption, 50000, 'Funded'),
            ('Next cent loses AGI exemption', exemption, 50001, 'Prefix crosses'),
            ('Federal subtraction cap changes', federal_cap, 100000, 'Prefix crosses'),
            ('Ambiguous prefix sign', unsigned, 200000, 'Selection has'),
            ('Past available capacity', normal, 2100000, 'Extent'),
            ('Distinct endpoint rounds away', replace(exhausted, brokerage=money('.00000000000001')), None, 'Extent'),
        )
        book = Author()
        book.active.title = 'Common facts'
        book.create_sheet('Confirmed facts')
        model = ModuleType('worksheet')
        model.MODULES = []
        model.cells = defaultdict(dict)
        model.put = lambda name, address, value, *_: model.cells[name].__setitem__(address, value)
        years = schedule(model, full_horizon=True)
        addresses = {}
        for index, (name, cash, prefix, status) in enumerate(cases):
            addresses[name] = shared._author(model, book, years, shared.Witness(name,cash,status), index,
                compiler=partial(configure, prefix_rank=str(prefix) if prefix is not None else None))
        base, later = addresses['Normal full domain'], addresses['Two-year linked carry']
        source = book['Common facts']
        first_funded = "EXACT('Case 0'!B6,\"Funded\")"
        source[later['brokerage']] = (f'=IF({first_funded},MAX(0,{base["brokerage"]}-\'Case 0\'!B8)'
                                       '+\'Case 0\'!B12,"")')
        source[later['basis']] = f'={later["brokerage"]}'
        first_ira = "'Case 0'!B9"
        exact_ira = f'AND(GESTEP({first_ira},ROUND({first_ira},4)),GESTEP(ROUND({first_ira},4),{first_ira}))'
        source[later['ira']] = (f'=IF(AND({first_funded},{exact_ira}),'
                                 f'(ROUND({base["ira"]}*{SCALE},0)-ROUND({first_ira}*{SCALE},0))/{SCALE},"")')
        for name in (DATED_SCHEDULE, *(f'Case {idx}' for idx in range(len(cases)))):
            sheet = book.create_sheet(name)
            for address, value in model.cells[name].items():
                self.assertLessEqual(len(value) if isinstance(value,str) else 0,8192)
                sheet[address] = value
        with TemporaryDirectory(prefix='oregon-wide-prefix-') as folder:
            root = Path(folder)
            source, output = root/'wide.xlsx', root/'calc'
            output.mkdir()
            book.save(source)
            saved = recalculate(source, output, root/'profile', str(SOFFICE), 180)
            with Workbook(saved) as checked:
                for index, (name,cash,_,status) in enumerate(cases):
                    with self.subTest(name=name):
                        sheet = checked[f'Case {index}']
                        actual = sheet['B6'].value
                        self.assertTrue(actual.startswith(status),actual)
                        for row in range(FIRST, PRIOR+1):
                            for column in 'FGKLMNOP':
                                self.assertNotIn(sheet[f'{column}{row}'].value,
                                                 ('#VALUE!', '#NUM!', '#REF!', '#DIV/0!'))
                        if status not in ('Funded','Unfunded'):
                            self.assertTrue(all(sheet[f'B{row}'].value in ('',None) for row in range(7,13)))
                            continue
                        for row, expected in enumerate(_expected(cash),7):
                            self.assertAlmostEqual(sheet[f'B{row}'].value,expected,places=7)
                        if name.startswith('Normal'):
                            self.assertGreater(sheet['B4'].value,68)
                            self.assertLess(sheet[f'G{PRIOR}'].value,0)
                            self.assertGreater(sheet[f'G{ROOT}'].value,0)
                        if name == 'Zero already funds':
                            self.assertEqual(sheet['B7'].value,0)
                            self.assertGreater(sheet[f'G{FIRST}'].value,0)
                            self.assertIs(sheet[f'C{PREFIX}'].value,False)
                        if name == 'Exact lower chart end':
                            self.assertEqual(sheet['B7'].value, float(replay.direct(cash)[0]))
                        if name == 'Exact AGI exemption end':
                            self.assertEqual(sheet['B7'].value,500)
