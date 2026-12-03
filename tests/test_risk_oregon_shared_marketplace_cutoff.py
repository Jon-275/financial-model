"""Exercise both sides of the inclusively applied Marketplace cutoff."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType
from unittest import TestCase, skipUnless

from openpyxl import Workbook as WorkbookAuthor

from oregon_combined_credit_bound import refresh
from oregon_dated_settlement import DATED_SCHEDULE, configure as schedule
from oregon_shared_exhaustive_search import _at
from oregon_shared_marketplace_cutoff import CAPACITY, RIGHT_FIRST, configure
from package_macro import package_macro
from test_risk_oregon_combined_ordered_intake import SINGLE, SOFFICE, build, calculate, prepare_xlsx
import test_risk_oregon_shared_combined_route as shared
import test_risk_oregon_shared_exhaustive_search as bank
import test_risk_oregon_shared_wide_prefix as proof
from workbook_recalc import recalculate
from xlsx_read import Workbook


OPTION = '--test-ordered-state-catalog-shared-combined-credit-133'
SINGLE_AFTER_CUTOFF = replace(SINGLE, yearly=(
    (21_210,31_734,12_240,12_240,0),
    (21_422.1,32_205.363,12_484.8,12_484.8,0),
))
SINGLE_SHORTFALL = replace(SINGLE, yearly=(
    (21_210,62_842,12_240,12_240,0),
    (21_422.1,63_624.443,12_484.8,12_484.8,0),
))


@skipUnless(SOFFICE,'LibreOffice verifies the shared Marketplace cutoff')
class SharedMarketplaceCutoffTests(TestCase):
    def check_selected_region(self, actual: Workbook, name: str) -> None:
        """Check the elected candidate and the proof for its coverage."""
        first = actual['Oregon Shared 2027']
        if name == 'funded-left':
            self.assertEqual(first['B6'].value,'Funded')
            self.assertLess(first['B7'].value,116.82)
            self.assertIn(first[f'G{RIGHT_FIRST}'].value,('',None))
        elif name == 'funded-right':
            self.assertEqual(first['B6'].value,'Funded')
            self.assertGreater(first['B7'].value,116.82)
            self.assertLess(first['G17'].value,0)
            self.assertLess(first[f'G{RIGHT_FIRST}'].value,0)
        else:
            self.assertEqual(first['B6'].value,'Unfunded')
            self.assertEqual(first['B7'].value,15_100.0125)
            self.assertGreater(actual['Cash_Flow']['Q6'].value,0)
            self.assertEqual(actual['Cash_Flow']['AR7'].value,actual['Cash_Flow']['Q6'].value)

    def test_boundary_membership_shortfalls_and_unproved_regions(self) -> None:
        """Certify exact membership, fractional capacity and only full-domain shortfalls."""
        proof.signed.OregonSignedFundingTests.setUpClass()
        cash = proof.search.Cash(
            replace(proof.quotes.SINGLE,ordinary=21_210),Decimal(0),Decimal('17.5'),
            spending=Decimal(40_000),income=Decimal(21_210),prior_tax=Decimal(0),
        )
        fractional = replace(cash,quote=replace(cash.quote,ordinary=21_210.0001),
                             income=Decimal('21210.0001'),ira=Decimal('16.8000'),brokerage=Decimal('.00213781'))
        cases = (
            bank.Witness('Exact equality',cash,'Unfunded'),
            bank.Witness('Full fractional right capacity',fractional,'Unfunded'),
            bank.Witness('Best right shortfall',replace(cash,ira=Decimal(15_000),spending=Decimal(50_000)),
                         'Unfunded'),
            bank.Witness('Another reachable jump',replace(cash,ira=Decimal(60_000),spending=Decimal(95_000)),
                         'Funding interval'),
            bank.Witness('Brokerage endpoint in gap',
                         replace(cash,quote=replace(cash.quote,ordinary=21_226.7999),
                                 income=Decimal('21226.7999'),brokerage=Decimal('250.0375')),
                         'Check Marketplace boundary'),
            bank.Witness('Unresolved fractional cutoff rank',
                         replace(cash,brokerage=Decimal('.000005')),'Check Marketplace boundary'),
            bank.Witness('Unresolved shortfall ordering',
                         replace(cash,brokerage=Decimal('.000067'),ira=Decimal('308.7121')),
                         'Funding interval'),
            bank.Witness('Exhausted accounts without a cutoff',replace(cash,ira=Decimal(0)),'Unfunded'),
        )
        book = WorkbookAuthor()
        book.active.title = 'Common facts'
        book.create_sheet('Confirmed facts')
        model = ModuleType('worksheet')
        model.MODULES = []
        model.cells = defaultdict(dict)
        model.put = lambda name,address,value,*_: model.cells[name].__setitem__(address,value)
        years = schedule(model,full_horizon=True)
        for index, witness in enumerate(cases):
            bank._author(model,book,years,witness,index,compiler=configure)
        for name in (DATED_SCHEDULE,*(f'Case {index}' for index in range(len(cases)))):
            sheet = book.create_sheet(name)
            for address,value in model.cells[name].items():
                self.assertLessEqual(len(value) if isinstance(value,str) else 0,8192)
                sheet[address] = value
        with TemporaryDirectory(prefix='oregon-133-proof-') as directory:
            root = Path(directory)
            path, saved = root/'source.xlsx', root/'saved'
            saved.mkdir()
            book.save(path)
            calculated = recalculate(path,saved,root/'profile',str(SOFFICE),120)
            with Workbook(calculated) as actual:
                for index,witness in enumerate(cases):
                    with self.subTest(witness=witness.label):
                        sheet = actual[f'Case {index}']
                        self.assertTrue(sheet['B6'].value.startswith(witness.expected),sheet['B6'].value)
                        if witness.expected != 'Unfunded':
                            self.assertTrue(all(sheet[f'B{row}'].value in ('',None) for row in range(7,13)))
                            continue
                        for row,value in enumerate(proof._expected(witness.cash),7):
                            self.assertAlmostEqual(sheet[f'B{row}'].value,value,places=7)
                exact = actual['Case 0']
                self.assertEqual(exact['B7'].value,16.79)
                self.assertEqual(exact[f'D{RIGHT_FIRST}'].value,16.8)
                self.assertEqual(100*exact[_at(RIGHT_FIRST,34)].value,exact['V2'].value)
                self.assertLess(exact[_at(RIGHT_FIRST,7)].value,exact[_at(17,7)].value)
                fractional_cap = actual['Case 1']
                self.assertIn(fractional_cap[f'D{RIGHT_FIRST}'].value,('',None))
                self.assertIs(fractional_cap[f'C{CAPACITY}'].value,True)
                self.assertAlmostEqual(fractional_cap[f'D{CAPACITY}'].value,16.80213781,places=10)
                self.assertEqual(actual['Case 2']['B7'].value,15_000)
                indistinguishable = actual['Case 6']
                self.assertIs(indistinguishable['V11'].value,True)
                self.assertLess(abs(indistinguishable[f'G{CAPACITY}'].value-indistinguishable['G17'].value),.00002)
                self.assertEqual(actual['Case 7']['B7'].value,0)

    def test_actual_shared_years_before_and_after_marketplace_cutoff(self) -> None:
        """Use real ordered inputs and reconcile settlement on both sides."""
        with TemporaryDirectory(prefix='oregon-shared-marketplace-cutoff-') as directory:
            root = Path(directory)
            source = build(root/'mode',OPTION)
            with self.assertRaisesRegex(ValueError,'macro-free'):
                package_macro(source,root/'refused.xlsm',state_filing_preflight=True)
            entered, confirmed = (root/f'{stage}.xlsx' for stage in ('entered','confirmed'))
            prepare_xlsx(source,entered,SINGLE.source_edits())
            refresh(entered,confirmed)

            def verify(case: tuple[str, dict, shared.Sample]) -> None:
                """Compare actual shared cells with independent repricing across both years."""
                name, changes, sample = case
                output = calculate(confirmed,root,name,changes)
                with Workbook(output) as actual:
                    shared.SharedCombinedRouteTests().reconcile(actual,sample)
                    self.check_selected_region(actual,name)

            def verify_refusal(case: tuple[str, dict, int]) -> None:
                """Withhold a failed close without losing a valid opening or quoted premiums."""
                name, edits, first_missing = case
                inputs = SINGLE.source_edits()
                inputs['Inputs'].update({'E26': 60_000, **edits})
                raw, signed = (root / f'{name}-{stage}.xlsx' for stage in ('entered','confirmed'))
                prepare_xlsx(source,raw,inputs)
                refresh(raw,signed)
                with Workbook(calculate(signed,root,name,{})) as actual:
                    self.assertEqual(actual['Oregon Credit Inputs']['B2'].value,'Current')
                    self.assertEqual(actual['Inputs']['B147'].value,'OK')
                    if first_missing == 7:
                        self.assertEqual(actual['Oregon Shared 2027']['B6'].value,'Funded')
                        self.assertAlmostEqual(actual['Projection']['BI6'].value,12_000)
                        self.assertAlmostEqual(actual['Healthcare']['S6'].value,558.015,places=6)
                        self.assertEqual(actual['Roth_Access']['T7'].value,0)
                    else:
                        self.assertIn(actual['Roth_Access']['T7'].value,('',None))
                    for row in range(first_missing,8):
                        self.assertIn(actual[f'Oregon Shared {2027+row-6}']['B14'].value,('',None))
                        for tab, columns in (('Cash_Flow', ('W',)), ('Projection', ('BF','BI','BL','BM','CF')),
                                             ('Roth_Access', ('AM','AP')), ('Healthcare', ('R','S','AC','AD','AF'))):
                            for col in columns:
                                self.assertIn(actual[tab][f'{col}{row}'].value,('',None),(name,tab,col,row))
                        self.assertGreater(actual['Healthcare'][f'P{row}'].value,0)
                        self.assertEqual(actual['Healthcare'][f'T{row}'].value,'OK')
                        self.assertEqual(actual['Cash_Flow'][f'AM{row}'].value,'Review')
                    shared.SharedCombinedRouteTests().check_no_calculation_errors(actual)

            with ThreadPoolExecutor(max_workers=2) as workers:
                tuple(workers.map(verify_refusal,(
                    ('first-cutoff',{'E37': 75_000},6), ('second-cutoff',{'C75': 75_000},7),
                )))
                tuple(workers.map(verify,(
                    ('funded-left',{},SINGLE),
                    ('funded-right',{'Inputs': {'E37': 19_200}},SINGLE_AFTER_CUTOFF),
                    ('full-shortfall',{'Inputs': {'E37': 50_000}},SINGLE_SHORTFALL),
                )))
