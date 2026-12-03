"""Reconcile the private Oregon mode through the actual common cash ledger."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

import input_order
from model_plan import group
from oregon_combined_credit_bound import SHEET as RECEIPT, STALE, refresh
from oregon_combined_credit_path import SETTLEMENT as SECOND
from oregon_combined_credit_settlement import SHEET as FIRST
from oregon_shared_combined_route import Selection
from package_macro import package_macro
import test_risk_oregon_combined_ordered_intake as fixtures
from test_risk_oregon_combined_ordered_intake import (
    JOINT, SINGLE, SOFFICE, Sample, Workbook, build, calculate, prepare_xlsx,
)
from test_risk_shared_oregon_marketplace import OPTION as ORDINARY_OPTION, fixture
from funding_search import ROWS, detail_address


OPTION = '--test-ordered-state-catalog-shared-combined-credit'
SINGLE_REGION = replace(SINGLE, yearly=(
    (21_412,31_532,12_240,12_240,0),
    (21_626.12,32_001.343,12_484.8,12_484.8,0),
))


@skipUnless(SOFFICE, 'LibreOffice verifies the shared settlement')
class SharedCombinedRouteTests(TestCase):
    def check_no_calculation_errors(self, actual: Workbook) -> None:
        """Inspect saved calculation errors, including in dependent worksheets."""
        errors = [(name, cell.coordinate, cell.value) for name in actual.parts
                  for _, cells in actual.iter_sheet_rows(name) for cell in cells.values() if cell.data_type == 'e']
        self.assertEqual(len(errors), 0, f'First calculation errors: {errors[:20]}')

    def reconcile(self, actual: Workbook, sample: Sample, *, trial_active: bool = False) -> None:
        """Compare final common values to both independently priced annual settlements."""
        checker = fixtures.OregonOrderedCombinedIntakeTests()
        checker.setUpClass()
        checker.reconcile(actual,sample)
        self.assertEqual(actual['Risk_Trials']['C7'].value,int(trial_active))
        self.assertEqual(actual['Inputs']['B147'].value,'OK')
        self.assertEqual(actual[RECEIPT]['B2'].value,'Current')
        for row, name in enumerate((FIRST,SECOND),6):
            project = actual['Projection']
            ledger = actual['Cash_Flow']
            health = actual['Healthcare']
            selected = actual[Selection(2027 + row - 6).sheet]
            annual = actual[name]
            agi, benefits, taxable, exempt = (project[f'{column}{row}'].value for column in ('AK','N','AI','AG'))
            magi = agi + max(0, benefits - taxable) + exempt
            poverty = health[f'O{row}'].value
            report_ratio = magi / (actual['Inputs']['B62'].value * project[f'G{row}'].value) * 4
            net = max(0, health[f'P{row}'].value - annual['B13'].value)
            self.assertEqual(ledger[f'L{row}'].value,annual['B5'].value)
            self.assertEqual(ledger[f'AM{row}'].value,'OK')
            final = group(row)+ROWS-1
            chosen = actual['Funding_Calc'][detail_address(f'A{final}')].value
            self.assertEqual(chosen,selected['B7'].value)
            for sheet, column, expected in (
                (project, 'V', selected['B8'].value), (project, 'W', annual['B34'].value),
                (project, 'AV', annual['B15'].value), (project, 'BC', annual['B31'].value),
                (project, 'BD', annual['B32'].value), (project, 'BE', annual['B35'].value),
                (ledger, 'N', annual['B17'].value), (ledger, 'O', annual['B22'].value),
                (ledger, 'Q', annual['B23'].value), (ledger, 'AS', annual['B19'].value),
                (ledger, 'AT', annual['B21'].value), (ledger, 'AC', annual['B13'].value),
                (ledger, 'AX', annual['B14'].value), (health, 'R', annual['B13'].value),
                (project, 'BL', magi), (project, 'BM', report_ratio),
                (health, 'AC', magi), (health, 'AD', magi / poverty if poverty else 0),
                (health, 'S', net), (health, 'AF', max(0, net - health[f'AE{row}'].value)),
            ):
                self.assertAlmostEqual(sheet[f'{column}{row}'].value,expected,places=6,msg=f'{name} {column}')

    def test_real_common_funding_selection_reaches_both_cash_years(self) -> None:
        """Reconcile both supported profiles and withhold a stale or unresolved case."""
        with TemporaryDirectory(prefix='oregon-shared-combined-') as directory:
            root = Path(directory)
            source = build(root/'shared', OPTION)
            blocked = root/'blocked.xlsm'
            with self.assertRaisesRegex(ValueError,'macro-free'):
                package_macro(source,blocked,state_filing_preflight=True)
            self.assertFalse(blocked.exists())
            prepared = {}
            for name, edits in (
                ('Single',SINGLE_REGION.source_edits()), ('Joint',JOINT.source_edits()),
                ('wide-uncertified',SINGLE.source_edits()),
            ):
                if name == 'Single':
                    edits['Inputs']['E52'] = 21_200
                original, ready = (root/f'{name}-{stage}.xlsx' for stage in ('entered','prepared'))
                prepare_xlsx(source,original,edits)
                refresh(original,ready)
                prepared[name] = ready
            cases = (
                ('single', 'Single', {}, SINGLE_REGION), ('joint', 'Joint', {}, JOINT),
                ('stale-owner', 'Joint', {'Inputs': {'E97': 1}}, None),
                ('crosses-cutoff', 'wide-uncertified', {}, None),
            )

            def verify(case: tuple[str, str, dict, Sample | None]) -> None:
                """Recalculate a disposable copy and inspect the actual outputs."""
                name, seed, changes, sample = case
                output = calculate(prepared[seed],root,name,changes)
                with Workbook(output) as actual:
                    if sample:
                        self.reconcile(actual,sample)
                        return
                    for row in (6,7):
                        for sheet, column in (('Projection','W'), ('Cash_Flow','AC'), ('Cash_Flow','AX')):
                            self.assertIn(actual[sheet][f'{column}{row}'].value,('',None))
                        self.assertIn(actual[Selection(2027+row-6).sheet]['B14'].value,('',None),name)
                        for column in ('R','S','AC','AD','AF'):
                            self.assertIn(actual['Healthcare'][f'{column}{row}'].value,('',None),(name,column,row))
                        for column in ('BL','BM'):
                            self.assertIn(actual['Projection'][f'{column}{row}'].value,('',None),(name,column,row))
                        for sheet, columns in (('Cash_Flow', ('W',)), ('Projection', ('BF','BI','CF')),
                                               ('Roth_Access', ('AM','AP'))):
                            for column in columns:
                                self.assertIn(actual[sheet][f'{column}{row}'].value,('',None),(name,sheet,column,row))
                        if name == 'crosses-cutoff':
                            for column in ('M','N','O','P'):
                                self.assertGreater(actual['Healthcare'][f'{column}{row}'].value,0)
                            self.assertEqual(actual['Healthcare'][f'T{row}'].value,'OK')
                    self.assertEqual(actual['Report_Data']['Q2'].value,0)
                    if name == 'stale-owner':
                        self.assertEqual(actual[RECEIPT]['B2'].value,STALE)
                        self.assertEqual(actual['Inputs']['B147'].value,STALE)
                    else:
                        self.assertEqual(actual[RECEIPT]['B2'].value,'Current')
                        self.assertEqual(actual['Inputs']['B147'].value,'OK')
                        self.assertTrue(actual[input_order.SHEET]['A3'].value.startswith('2027: Prefix crosses'))
                        self.assertEqual(actual['Cash_Flow']['AM6'].value,'Review')
                    self.check_no_calculation_errors(actual)

            with ThreadPoolExecutor(max_workers=2) as workers:
                list(workers.map(verify,cases))

    def test_ordinary_disqualification_preserves_existing_shared_settlement(self) -> None:
        """Use zero IRA and contribution inputs through the existing Oregon path."""
        with TemporaryDirectory(prefix='oregon-shared-ordinary-') as directory:
            root = Path(directory)
            inputs = fixture('Single')
            inputs['Inputs'].update({'D26': 0, 'D32': 0, 'D33': 0, 'D25': 100_000, 'D51': 100_000})
            with ThreadPoolExecutor(max_workers=2) as workers:
                candidates = list(workers.map(lambda item: build(root/item[0],item[1]),
                    (('ordinary',ORDINARY_OPTION), ('new-route',OPTION))))
                saved = list(workers.map(lambda item: calculate(item[1],root,f'case-{item[0]}',inputs),
                    enumerate(candidates)))
            with Workbook(saved[0]) as before, Workbook(saved[1]) as after:
                self.assertIs(after[RECEIPT]['B4'].value,True)
                self.assertEqual(after['Inputs']['B147'].value,'OK')
                self.assertEqual(after['Cash_Flow']['L7'].value,'Funded')
                for row in (6,7):
                    for sheet, columns in (('Projection',('V','W','AV','BC','BE','BL','BM')), ('Cash_Flow',('L','M','AC','AM')),
                                           ('Healthcare',('R','S','AC','AD','AF'))):
                        for column in columns:
                            address = f'{column}{row}'
                            self.assertEqual(before[sheet][address].value,after[sheet][address].value,(sheet,address))
