"""Reconcile the included 400% Marketplace boundary in actual shared cash paths."""

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType
from unittest import TestCase, skipUnless
from zipfile import ZipFile

from lxml import etree
from openpyxl import Workbook as WorkbookAuthor

from oregon_combined_credit_bound import refresh
from oregon_dated_settlement import DATED_SCHEDULE, configure as schedule
from oregon_shared_exhaustive_search import _at
from oregon_shared_marketplace_cutoff import CAPACITY, RIGHT_FIRST, configure
from package_macro import package_macro
from test_risk_oregon_combined_ordered_intake import SINGLE, SOFFICE, Sample, build, calculate, prepare_xlsx
import test_risk_oregon_shared_combined_route as combined
import test_risk_oregon_shared_exhaustive_search as bank
import test_risk_oregon_shared_market_trial as trial
import test_risk_oregon_shared_wide_prefix as proof
from workbook_recalc import recalculate
from xlsx_read import Workbook, sheet_parts


OPTION = '--test-ordered-state-catalog-shared-combined-credit-upper'
_XML = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'


def _sample(cpi: Decimal) -> Sample:
    """Use a confirmed Single with enough retirement funds to cross 400%."""
    years = []
    for elapsed in (1,2):
        index = (1+cpi)**elapsed
        years.append(tuple(map(float,(31_000*index,(64_100+(30 if elapsed==2 else 0))*index,
                                      12_000*index,12_000*index)))+(0,))
    return replace(SINGLE,ira=65_000,yearly=tuple(years))


@skipUnless(SOFFICE,'LibreOffice verifies the Oregon upper Marketplace cutoff')
class SharedMarketplaceUpperTests(TestCase):
    def check_errors(self, path: Path) -> None:
        """Require every worksheet, including dormant banks, to calculate without errors."""
        with ZipFile(path) as archive:
            errors = []
            for sheet, part in sheet_parts(archive).items():
                xml = etree.fromstring(archive.read(part))
                errors.extend((sheet,cell.get('r'),cell.findtext(_XML+'v'))
                              for cell in xml.iter(_XML+'c') if cell.get('t')=='e')
        self.assertFalse(errors,f'{len(errors)} formula errors. First errors {errors[:24]}')

    def test_cutoff_sides_and_exact_capacity(self) -> None:
        """Keep equality eligible and exhaust all legal candidates before a shortfall."""
        proof.signed.OregonSignedFundingTests.setUpClass()
        money = Decimal
        base = proof.search.Cash(replace(proof.quotes.SINGLE,ordinary=63_800),money(0),money('40.02'),
                                 spending=money(90_000),income=money(63_800),prior_tax=money(0))
        fractional = replace(base,quote=replace(base.quote,ordinary=63_800.0001),income=money('63800.0001'),
                             ira=money('40.0000'),brokerage=money('.00213781'))
        joint = replace(base,quote=replace(proof.quotes.JOINT,ordinary=86_520),
                        income=money(86_520),spending=money(115_000))
        wide = replace(base,quote=replace(proof.quotes.SINGLE,ordinary=21_210),
                       income=money(21_210),ira=money(60_000))
        cases = (
            bank.Witness('Single exact eligibility at equality',base,'Unfunded'),
            bank.Witness('Only exact fractional capacity is above',fractional,'Unfunded'),
            bank.Witness('Joint exact eligibility at equality',joint,'Unfunded'),
            bank.Witness('133% and 400% both reachable',wide,'Funding interval'),
        )
        book = WorkbookAuthor()
        book.active.title = 'Common facts'
        book.create_sheet('Confirmed facts')
        model = ModuleType('worksheet')
        model.MODULES = []
        model.cells = defaultdict(dict)
        model.put = lambda sheet,cell,value,*_: model.cells[sheet].__setitem__(cell,value)
        years = schedule(model,full_horizon=True)
        compiler = partial(configure,include_upper=True)
        for index, witness in enumerate(cases):
            bank._author(model,book,years,witness,index,compiler=compiler)
        for name in (DATED_SCHEDULE,*(f'Case {index}' for index in range(len(cases)))):
            sheet = book.create_sheet(name)
            for address, value in model.cells[name].items():
                self.assertLessEqual(len(value) if isinstance(value,str) else 0,8192)
                sheet[address] = value
        with TemporaryDirectory(prefix='oregon-upper-cutoff-proof-') as directory:
            root = Path(directory)
            source, output = root/'input.xlsx', root/'saved'
            output.mkdir()
            book.save(source)
            saved = recalculate(source,output,root/'profile',str(SOFFICE),120)
            with Workbook(saved) as checked:
                for index, witness in enumerate(cases):
                    with self.subTest(case=witness.label):
                        sheet = checked[f'Case {index}']
                        self.assertTrue(sheet['B6'].value.startswith(witness.expected),sheet['B6'].value)
                        if witness.expected != 'Unfunded':
                            self.assertTrue(all(sheet[f'B{row}'].value in ('',None) for row in range(7,13)))
                            continue
                        for row, value in enumerate(proof._expected(witness.cash),7):
                            self.assertAlmostEqual(sheet[f'B{row}'].value,value,places=7)
                        self.assertEqual(sheet['V1'].value,400)
                        self.assertGreater(sheet[_at(17,7)].value,0)
                        if index != 1:
                            self.assertEqual(sheet['D17'].value,40)
                            self.assertEqual(100*sheet[_at(17,34)].value,sheet['V2'].value)
                            self.assertEqual(sheet[f'D{RIGHT_FIRST}'].value,40.01)
                            self.assertEqual(sheet[_at(RIGHT_FIRST,7)].value,0)
                        else:
                            self.assertIn(sheet[f'D{RIGHT_FIRST}'].value,('',None))
                            self.assertAlmostEqual(sheet[f'D{CAPACITY}'].value,40.00213781,places=10)
                            self.assertEqual(sheet[_at(CAPACITY,7)].value,0)

    def test_actual_shared_upper_cutoff_and_trial(self) -> None:
        """Use the common cash ledger and the real 4% pathway for the same household."""
        with TemporaryDirectory(prefix='oregon-shared-upper-cutoff-') as directory:
            root = Path(directory)
            source = build(root/'mode',OPTION)
            with self.assertRaisesRegex(ValueError,'macro-free'):
                package_macro(source,root/'refused.xlsm',state_filing_preflight=True)
            entered, confirmed = (root/f'{stage}.xlsx' for stage in ('entered','confirmed'))
            base = _sample(Decimal('.01'))
            edits = base.source_edits()
            edits['Inputs'].update({'E52':31_000,'E37':52_000,'B132':.01})
            prepare_xlsx(source,entered,edits)
            refresh(entered,confirmed)
            wide_entered, wide_confirmed = (root/f'wide-{stage}.xlsx' for stage in ('entered','confirmed'))
            wide = SINGLE.source_edits()
            wide['Inputs'].update({'E26':60_000,'E37':75_000})
            prepare_xlsx(source,wide_entered,wide)
            refresh(wide_entered,wide_confirmed)
            late_entered, late_confirmed = (root/f'late-{stage}.xlsx' for stage in ('entered','confirmed'))
            late = SINGLE.source_edits()
            late['Inputs'].update({'E26':60_000,'C75':75_000})
            prepare_xlsx(source,late_entered,late)
            refresh(late_entered,late_confirmed)

            def price(workbook: Path, label: str, code: int) -> Path:
                """Use the actual confirmed sources with a chosen native-style trial."""
                return calculate(workbook,root,label,{'Risk_Trials':{'B3':code},'Risk_Settings':{'B31':0,'B32':0}})

            with ThreadPoolExecutor(max_workers=2) as workers:
                admitted = workers.submit(price,confirmed,'actual',2201)
                refused = workers.submit(price,wide_confirmed,'unproved',1)
                unsigned = workers.submit(price,entered,'unsigned',1)
                inactive = workers.submit(price,source,'inactive',1)
                late = workers.submit(price,late_confirmed,'late-cutoff',1)
                saved, blocked = admitted.result(), refused.result()
                second_year = late.result()
                results = (saved,blocked,unsigned.result(),inactive.result(),second_year)
            for workbook in results:
                with self.subTest(workbook=workbook.parent.parent.name):
                    self.check_errors(workbook)
            with Workbook(saved) as actual:
                combined.SharedCombinedRouteTests().reconcile(actual,base,trial_active=True)
                trial.SharedOregonTrialTests().check_trial(
                    actual,trial._expected(_sample(Decimal('.04')),Decimal('.04'),(Decimal(0),Decimal(0))),
                )
                for sheet in ('Oregon Shared 2027','Oregon Trial 2027'):
                    selected = actual[sheet]
                    self.assertEqual(selected['V1'].value,400)
                    self.assertEqual(selected['B6'].value,'Funded')
                    self.assertGreater(selected['B7'].value,selected[f'D{RIGHT_FIRST}'].value)
                    self.assertEqual(selected['B11'].value,0)
                self.assertGreater(actual['Cash_Flow']['Q7'].value,0)
                self.assertGreater(actual['Trial_Cash_Flow']['Q7'].value,0)
            with Workbook(blocked) as actual:
                self.assertEqual(actual['Risk_Trials']['C7'].value,0)
                self.assertEqual(actual['Report_Data']['Q2'].value,0)
                self.assertEqual(actual['Market_Paths']['J3'].value,'OK')
                for sheet in ('Oregon Shared 2027','Oregon Trial 2027'):
                    self.assertEqual(actual[sheet]['V1'].value,133)
                    self.assertIn(actual[sheet]['B7'].value,('',None))
                for row in (6,7):
                    self.assertTrue(all(actual[trial.DETAIL][f'{column}{row}'].value in ('',None)
                                        for column in 'ABCDEFGHIJKLMNOP'))
            with Workbook(second_year) as actual:
                self.assertEqual(actual['Oregon Trial 2027']['B6'].value,'Funded')
                self.assertTrue(actual['Oregon Trial 2028']['B6'].value.startswith('Funding interval'))
                self.assertEqual(actual['Risk_Trials']['C7'].value,0)
                self.assertEqual(actual['Report_Data']['Q2'].value,0)
