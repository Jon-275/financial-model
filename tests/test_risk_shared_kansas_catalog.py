"""Check state-isolated Kansas annual cash and the five-state workbook guard."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from zipfile import ZipFile

from openpyxl import Workbook as RawWorkbook, load_workbook

import input_order
from model_plan import _arguments
from oregon_native_market_fixtures import ordered_overrides
from package_macro import _require_compatible_layout
from risk_engine.scenario import workbook_has_state_catalog
from risk_engine.tax import TaxTables
import state_catalog
from state_policy import WORKBOOK_STATE_POLICY_SCHEMA_CELL
import test_risk_kansas_dated_settlement as kansas
from test_risk_ordered_state_catalog_preflight import OPTION as FOUR_STATE, build, calculate
from xlsx_read import Workbook, col_letter
from fresh_risk_fixture import fresh_risk_workbook


FIVE_STATE = '--test-ordered-five-state-preflight'
KANSAS_DETAILS = {'D17': 'Yes', 'D18': 5000}


def kansas_inputs(inputs: dict) -> dict:
    """Use Kansas detail entries outside the legacy state fact coordinates."""
    return {address: value for address, value in inputs.items() if address not in ('D148', 'D149')}


class SharedKansasCatalogTests(TestCase):
    def test_distinct_private_format(self) -> None:
        """Select the private build and explicitly reject a macro install."""
        args = _arguments([FIVE_STATE, 'template.xlsx', 'plan.json'])
        self.assertTrue(args.test_ordered_five_state_preflight)
        self.assertFalse(args.test_ordered_state_catalog_native)
        for sheet, address, marker in (
            ('Risk_Data', 'Z2', state_catalog.KANSAS_RISK_SCHEMA),
            ('Tax_Tables', WORKBOOK_STATE_POLICY_SCHEMA_CELL, state_catalog.KANSAS_WORKBOOK_SCHEMA),
        ):
            with self.subTest(sheet=sheet), closing(RawWorkbook()) as raw:
                raw.active.title = sheet
                raw.active[address] = marker
                self.assertTrue(workbook_has_state_catalog(raw))
                with self.assertRaisesRegex(ValueError, 'macro-free'):
                    _require_compatible_layout(raw, multi_state_preflight=False, state_catalog_preflight=True)

    def check_kansas(self, path: Path, inputs: dict, taxes: TaxTables) -> None:
        """Price both cash years independently and show the Kansas source."""
        reference = kansas.KansasDatedSettlementTests()
        with Workbook(path) as book:
            self.assertEqual(book['Inputs']['B129'].value, 'OK')
            self.assertEqual(book['Inputs']['B136'].value, 'KS')
            self.assertEqual(book['Inputs']['B137'].value, inputs['D137'])
            self.assertEqual(book['Risk_Trials']['C7'].value, 0)
            self.assertEqual(book['Trial_Inputs']['B70'].value, 0)
            self.assertIn('Kansas 2027 published and later nominal forecasts', book['Summary']['B7'].value)
            reference.check_settlement(book, taxes, inputs)

    def check_neighbor(self, previous: Path, current: Path) -> None:
        """Check every active cash value and the selected trial against the four-state build."""
        with Workbook(previous) as old, Workbook(current) as new:
            for address in ('B70', 'B129', 'B136', 'B137'):
                self.assertEqual(new['Inputs'][address].value, old['Inputs'][address].value)
            self.assertGreater(new['Inputs']['B70'].value, 0)
            self.assertEqual(new['Risk_Trials']['C7'].value, old['Risk_Trials']['C7'].value)
            self.assertEqual(new['Risk_Trials']['C7'].value, 1)
            self.assertEqual(new['Oregon_Market_Receipt']['B3'].value, old['Oregon_Market_Receipt']['B3'].value)
            for prefix in ('', 'Trial_'):
                through = 4 + new[f'{prefix}Inputs']['B70'].value
                for sheet, width in (('Projection', 85), ('Cash_Flow', 49), ('Roth_Access', 47), ('Healthcare', 30)):
                    for row in range(5, through + 1):
                        for column in range(2, width + 1):
                            address = f'{col_letter(column)}{row}'
                            name = prefix + sheet
                            self.assertEqual(new[name][address].value, old[name][address].value, f'{name}!{address}')

    @skipUnless(kansas.SOFFICE, 'LibreOffice Calc is required for the combined state calendar')
    def test_cash_and_dormant_state_details(self) -> None:
        """Run the same household in all states and with incomplete Kansas facts."""
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            with ThreadPoolExecutor(max_workers=2) as executor:
                older = executor.submit(build, root / 'four', FOUR_STATE)
                newer = executor.submit(build, root / 'five', FIVE_STATE)
                four, five = older.result(), newer.result()
            with ZipFile(five) as archive:
                self.assertNotIn('xl/vbaProject.bin', archive.namelist())
            with closing(load_workbook(five)) as raw:
                location = input_order.ENTRIES['D136']
                choices = [rule.formula1 for rule in raw[input_order.SHEET].data_validations.dataValidation
                           if location in rule.sqref]
                self.assertEqual(choices, ['"CA,FL,TX,OR,KS"'])
                self.assertFalse(raw['State Details']['D17'].protection.locked)
                self.assertTrue(raw['Inputs']['B156'].protection.locked)
            with Workbook(fresh_risk_workbook()) as released:
                federal = {cell.coordinate: cell.value for row in released['Tax_Tables'].iter_rows()
                           for cell in row if type(cell.value) in (int, float)}
                tables = TaxTables.from_cells(federal, state_policy=state_catalog.KANSAS_PREVIEW_POLICIES[-1])

            common = {'Asset_Allocation': kansas.COMMON['Asset_Allocation'], 'Risk_Trials': {'B3': 1}}
            invalid_details = {'D17': 'Not confirmed', 'D18': -1, 'E17': 'Not confirmed', 'E18': -1}
            cases = tuple((case, inputs) for case, inputs in (('single', kansas.BASE), ('joint', kansas.JOINT)))
            oregon = ordered_overrides('single', 5)
            oregon['Inputs']['E53'] = 63
            oregon['Risk_Trials']['B3'] = 1
            neighbors = {state: common | {'Inputs': kansas_inputs(kansas.BASE) | {'D136': state,
                                                                                 'D11': 1, 'D139': 'Single'}}
                         for state in ('CA', 'FL', 'TX')}
            neighbors['OR'] = oregon
            with ThreadPoolExecutor(max_workers=2) as executor:
                def start(book: Path, name: str, facts: dict):
                    return executor.submit(calculate, book, root, name, facts)

                accepted = {case: start(five, case, common | {'Inputs': kansas_inputs(inputs),
                                                              'State Details': KANSAS_DETAILS}) for case, inputs in cases}
                refused = start(five, 'missing-exemption', common | {'Inputs': kansas_inputs(kansas.BASE),
                                                                      'State Details': {'D17': 'Yes'}})
                parity = {
                    state: (start(four, f'{state}-old', facts),
                            start(five, f'{state}-new', facts | {
                                'State Details': facts.get('State Details', {}) | invalid_details,
                            }))
                    for state, facts in neighbors.items()
                }
                for case, inputs in cases:
                    with self.subTest(case=case):
                        self.check_kansas(accepted[case].result(), inputs, tables)
                with Workbook(refused.result()) as book:
                    self.assertIn('Classify Kansas-exempt retirement', book['Inputs']['B129'].value)
                    self.assertEqual(book['Inputs']['B70'].value, 0)
                    self.assertIsNone(book['Cash_Flow']['N6'].value)
                for state, (previous, current) in parity.items():
                    with self.subTest(state=state):
                        self.check_neighbor(previous.result(), current.result())
