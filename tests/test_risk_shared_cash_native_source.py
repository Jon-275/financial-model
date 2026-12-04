"""Check unmounted six-state source inputs before any writer is installed."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree

from model_plan import _arguments
from package_macro import package_macro
from shared_cash_native_source import MOUNTED_EDITOR, OR_WITHHELD, SOURCE_EDITOR, require_source
import test_risk_oregon_live_trial as oregon
import test_risk_shared_kansas_invested_stresses as kansas
from test_risk_ordered_state_catalog_preflight import SOFFICE, build, calculate
from test_risk_oregon_ordered_marketplace import edit_state_cell
from xlsx_read import Workbook, scan_errors
from xlsx_values import write_values


OPTION = '--test-ordered-six-state-native-source'


class SharedNativeSourceOptions(TestCase):
    def test_private_flag_is_explicit(self) -> None:
        """Keep the reviewed source and prior packaging modes distinct."""
        self.assertTrue(_arguments((OPTION, 'template.xlsx', 'plan.json')).test_ordered_six_state_native_source)
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            _arguments((OPTION, '--test-ordered-five-state-invested-native', 'template.xlsx', 'plan.json'))


class SharedNativeSourceTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Build a pristine source with the same compiler used by maintainers."""
        temporary = TemporaryDirectory(prefix='shared-native-source-')
        cls.addClassCleanup(temporary.cleanup)
        cls.root = Path(temporary.name)
        cls.source = build(cls.root / 'build', OPTION)

    def test_exact_layout_is_unmounted_and_macro_free(self) -> None:
        """Require the authored source and refuse an unsupported mount or writer."""
        self.assertEqual(require_source(self.source), SOURCE_EDITOR)
        with ZipFile(self.source) as archive:
            self.assertNotIn('xl/vbaProject.bin', archive.namelist())
        for mode in ({}, {'state_filing_preflight': True}, {'ordered_five_state_invested_preflight': True}):
            with self.subTest(packager=mode), self.assertRaises(ValueError):
                package_macro(self.source, self.root / 'unexpected.xlsm', **mode)
        self.assertFalse((self.root / 'unexpected.xlsm').exists())
        wrong = self.root / 'unsupported-mount.xlsx'
        write_values(self.source, wrong, {'Plan Inputs': {'J1': MOUNTED_EDITOR}})
        with self.assertRaisesRegex(ValueError, 'Plan Inputs!J1'):
            require_source(wrong)

    def test_capture_aliases_wrong_formulas_and_nonempty_targets_are_refused(self) -> None:
        """Reject altered signatures, receipt formulas, local names and retained result data."""
        expected = self.root / 'changed-name.xlsx'
        with ZipFile(self.source) as original, ZipFile(expected, 'x', ZIP_DEFLATED) as edited:
            for part in original.namelist():
                payload = original.read(part)
                if part == 'xl/workbook.xml':
                    tree = etree.fromstring(payload)
                    node = tree.find('{*}definedNames/{*}definedName[@name="RiskTrialCurrent"]')
                    node.set('localSheetId', '0')
                    payload = etree.tostring(tree)
                edited.writestr(part, payload)
        with self.assertRaisesRegex(ValueError, 'RiskTrialCurrent'):
            require_source(expected)
        for sheet, cell, formula in (
            ('Market_Paths', 'AL3', '"OK"'), ('Market_Paths', 'BB3', '"different assumptions"'),
            ('Risk_Trials', 'H7', '100'), ('Kansas_Market_Receipt', 'B4', 'TRUE()'),
            ('Oregon_Market_Receipt', 'B2', 'TRUE()'), ('Oregon_Market_Receipt', 'B5', 'TRUE()'),
            ('Oregon_Market_Receipt', 'N6', '"tother"'),
        ):
            with self.subTest(formula=f'{sheet}!{cell}'):
                changed = self.root / f'{sheet}-{cell}.xlsx'
                edit_state_cell(self.source, changed, cell, formula=formula, sheet=sheet)
                with self.assertRaisesRegex(ValueError, f'{sheet}!{cell}'):
                    require_source(changed)
        for sheet, cell in (('Risk_Data', 'Z6'), ('Risk_Trials', 'JZ2040'), ('Funding_Path_Data', 'GBH10'),
                            ('Kansas_Market_Receipt', 'J124'), ('Oregon_Market_Receipt', 'EE131')):
            with self.subTest(saved_value=f'{sheet}!{cell}'):
                changed = self.root / f'{sheet}-{cell}-prefilled.xlsx'
                write_values(self.source, changed, {sheet: {cell: 'earlier result'}})
                with self.assertRaisesRegex(ValueError, f'{sheet}!{cell} must be a blank saved target'):
                    require_source(changed)

    @skipUnless(SOFFICE, 'LibreOffice confirms state routing from the authored formulas')
    def test_source_allows_verified_neighbors_and_separates_oregon_inspection(self) -> None:
        """Exercise all four capture-ready routes and a cash-only Oregon selected trial."""
        main = kansas.trial.fixture(kansas.SINGLE, 2201, kansas.SETTINGS)
        neighbors = {state: main | {'Inputs': main['Inputs'] | {'D136': state}} for state in ('CA', 'FL', 'TX', 'KS')}
        selected, reference = oregon.entered(oregon.oregon.JOINT, 30_500, 2001)
        neighbors['OR'] = selected | {'Risk_Data': {'Z6': 'running'}}
        with ThreadPoolExecutor(max_workers=3) as pool:
            files = {state: pool.submit(calculate, self.source, self.root, f'route-{state}', edits, compact=False)
                     for state, edits in neighbors.items()}
            for state, result in files.items():
                with self.subTest(state=state), Workbook(result.result()) as book:
                    scan_errors(book)
                    self.assertEqual(book['Inputs']['B136'].value, state)
                    self.assertEqual(book['Risk_Trials']['C7'].value, 1)
                    self.assertIsNone(book['Risk_Trials']['A8'].value)
                    self.assertIsNone(book['Funding_Path_Data']['A8'].value)
                    if state == 'OR':
                        self.assertEqual(book['Market_Paths']['AL3'].value, OR_WITHHELD)
                        self.assertEqual(book['Risk_Data']['Z1'].value, 'invalid')
                        oregon.SharedOregonLiveTrialTests().reconcile(book, reference, 2001)
                    else:
                        self.assertEqual(book['Market_Paths']['AL3'].value, 'OK')
                        self.assertEqual(book['Risk_Data']['Z1'].value, 'missing')
                        self.assertEqual(book['Risk_Trials']['B7'].value, book['Market_Paths']['BB3'].value)
