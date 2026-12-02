"""Keep native release admission bound to an exact registered artifact."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl import Workbook as NewWorkbook

import input_order
from check_workbook_commit import audit_retirement_workbook, check_sample_workbook
from model_acceptance import check_release_package, check_release_sheet_view, check_retirement_sheet_visibility
from release_workbook import ReleaseWorkbookReceipt, approved_workbook_receipt
from state_catalog import ORDERED_OREGON_COMMON_MEDICARE_SCHEMA
from test_california_release_audit import AuditWorkbook, fixture, put
from xlsx_read import Sheet, address_parts, q, sheet_parts


ROOT = Path(__file__).resolve().parents[1]
CURRENT = ROOT / 'workbook' / 'retirement-model.xlsm'
SOURCE = '0' * 64
RISK = '1' * 64


def saved_six_state_fixture() -> AuditWorkbook:
    """Reuse the complete fictional batch with the six-state writer's registration and controls."""
    book = fixture()
    record = 'native-risk-six-state-retirement|tTX|tSingle|'
    previous = book['Risk_Data']['Z8'].value
    for name in ('Risk_Trials', 'Funding_Path_Data'):
        for row in book[name].rows.values():
            for cell in row.values():
                if cell.value == previous:
                    put(book[name], cell.coordinate, record)
    plan = book['Plan Inputs'] = Sheet('Plan Inputs')
    put(plan, 'B4', 3)
    for address, value in {'F136': 'TX', 'F137': 'Single', 'F8': 93, 'F53': 95, 'B130': 2026}.items():
        put(plan, input_order.ENTRIES[address], value)
    inputs = book['Inputs']
    put(inputs, 'B4', 3, "'Plan Inputs'!B4")
    put(inputs, 'B136', 'TX', 'INDEX(D136:F136,1,B4)')
    put(inputs, 'B137', 'Single', 'INDEX(D137:F137,1,B4)')
    results = book['Risk_Data']
    for address, value in {
        'Z2': ORDERED_OREGON_COMMON_MEDICARE_SCHEMA, 'Z8': record,
        'Z12': 'retirement-risk-six-state-retirement-writer-v1', 'Z13': SOURCE,
        'Z15': 'retirement-risk-six-state-retirement-report-v1',
    }.items():
        put(results, address, value)
    for address, value, formula in (
        ('Z1', 'current', 'IF(AA6,"current","stale")'), ('Z5', 'current', 'Z1'),
        ('AA5', True, 'AB3=2033'), ('AA6', True, 'AND(AA5,Z8=Market_Paths!BB3)'),
        ('AB3', 2033, 'COUNT(Risk_Trials!A8:A2040)'),
    ):
        put(results, address, value, formula)
    put(book['Market_Paths'], 'AL3', 'OK', 'Inputs!B129')
    put(book['Market_Paths'], 'BB3', record, 'BD5')
    return book


def write_saved_six_state_fixture(path: Path, book: AuditWorkbook) -> None:
    """Write a real OOXML archive with typed cached calculations and complete trial rows."""
    template = NewWorkbook()
    template.remove(template.active)
    for name in book:
        template.create_sheet(name)
    buffer = BytesIO()
    template.save(buffer)
    template.close()
    with ZipFile(buffer) as original, ZipFile(path, 'x', ZIP_DEFLATED) as output:
        worksheets = {part: book[name] for name, part in sheet_parts(original).items()}
        for entry in original.namelist():
            if entry not in worksheets:
                output.writestr(entry, original.read(entry))
                continue
            sheet = Element(q('worksheet'))
            data = SubElement(sheet, q('sheetData'))
            for number, cells in sorted(worksheets[entry].rows.items()):
                row = SubElement(data, q('row'), r=str(number))
                for cell in (cells[col] for col in sorted(cells)):
                    value = cell.value
                    if value is None and cell.formula is None:
                        continue
                    kind = 'b' if type(value) is bool else cell.data_type
                    node = SubElement(row, q('c'), r=cell.coordinate, t=kind if kind != 's' else 'str')
                    if cell.formula is not None:
                        SubElement(node, q('f')).text = cell.formula
                    if value is not None:
                        SubElement(node, q('v')).text = str(int(value)) if kind == 'b' else str(value)
            output.writestr(entry, tostring(sheet, encoding='utf-8'))


def audit_saved_six_state_fixture(path: Path) -> str:
    """Exercise the real saved-cell audit independently of the release package and privacy checks."""
    with (patch('check_workbook_commit.check_release_package'),
          patch('check_workbook_commit.check_native_package'), patch('check_workbook_commit.audit_package')):
        return audit_retirement_workbook(path, SOURCE, 'tx-single')


class SixStateReleaseRegistrationTests(TestCase):
    """Check synthetic saves and keep the maintained public release pinned."""

    def test_pair_exact_source_and_example_exclusively(self) -> None:
        """A six-state receipt pins one source, one example and a full saved digest."""
        receipt = ReleaseWorkbookReceipt(RISK, False, retirement_source_sha256=SOURCE,
                                         retirement_example='tx-single')
        self.assertEqual(receipt.retirement_source_sha256, SOURCE)
        self.assertEqual(receipt.retirement_example, 'tx-single')
        for options in ({'retirement_source_sha256': SOURCE},
                        {'retirement_example': 'tx-single'},
                        {'retirement_source_sha256': 'edited source', 'retirement_example': 'tx-single'},
                        {'retirement_source_sha256': SOURCE, 'retirement_example': 'wa-single'},
                        {'retirement_source_sha256': SOURCE, 'retirement_example': 'tx-single',
                         'state_catalog_preflight': True}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                ReleaseWorkbookReceipt(RISK, False, **options)
        with self.assertRaises(ValueError):
            ReleaseWorkbookReceipt('edited risk', False, retirement_source_sha256=SOURCE,
                                   retirement_example='tx-single')

    def test_actual_public_release_is_still_accepted(self) -> None:
        """The existing pinned workbook and its stored financial records still pass."""
        self.assertIsInstance(approved_workbook_receipt(CURRENT), ReleaseWorkbookReceipt)
        check_release_package(CURRENT)
        check_sample_workbook(CURRENT)

    def test_exact_missouri_internal_sheet_roster_stays_hidden(self) -> None:
        """Hide both complete reviewed preset calculations and keep the editor visible."""
        names = ['Inputs', 'Missouri Retirement Receipt',
                 *(f'MS {number:03d}' for number in range(1, 187)),
                 *(f'MJ {number:03d}' for number in range(1, 191))]
        sheets = [Element('sheet', {'name': 'Plan Inputs'}),
                  *(Element('sheet', {'name': name, 'state': 'hidden'}) for name in names)]
        check_retirement_sheet_visibility(sheets)

        changed = sheets[-1]
        changed.set('state', 'visible')
        with self.assertRaisesRegex(AssertionError, 'Expected hidden:.*MJ 190'):
            check_retirement_sheet_visibility(sheets)
        changed.set('state', 'hidden')

        sheets.append(Element('sheet', {'name': 'MS 187'}))
        for state in ('visible', 'hidden'):
            with self.subTest(state=state), self.assertRaisesRegex(AssertionError, 'Unexpected tabs:.*MS 187'):
                sheets[-1].set('state', state)
                check_retirement_sheet_visibility(sheets)
        sheets[-1].set('name', 'Summary')
        with self.assertRaisesRegex(AssertionError, 'Unexpected tabs:.*Summary'):
            check_retirement_sheet_visibility(sheets)

    def test_native_six_state_save_can_omit_only_the_default_zoom(self) -> None:
        """Accept Excel's default zoom serialization with the intended sheet view."""
        view = Element('sheetView', {'showGridLines': '0', 'zoomScaleNormal': '100'})
        check_release_sheet_view(view, 'Start Here', retirement=True)
        with self.assertRaises(AssertionError):
            check_release_sheet_view(view, 'Plan Inputs', retirement=True)
        with self.assertRaises(AssertionError):
            check_release_sheet_view(view, 'Start Here', retirement=False)
        view.set('zoomScale', '90')
        check_release_sheet_view(view, 'Plan Inputs', retirement=True)
        view.set('showGridLines', '1')
        with self.assertRaises(AssertionError):
            check_release_sheet_view(view, 'Plan Inputs', retirement=True)

    def test_identical_cells_with_a_different_file_hash_do_not_register(self) -> None:
        """A ZIP copy retaining its original cells cannot inherit release approval."""
        with TemporaryDirectory() as folder:
            snapshot = Path(folder) / 'unregistered.xlsm'
            snapshot.write_bytes(CURRENT.read_bytes() + b'\n')
            with self.assertRaisesRegex(ValueError, 'differs from the approved'):
                check_sample_workbook(snapshot)

    def test_registered_retirement_receipt_dispatches_and_matches_exact_risk(self) -> None:
        """The reopened route still requires the financial digest approved for this file."""
        artifact_sha = sha256(CURRENT.read_bytes()).hexdigest()
        receipt = ReleaseWorkbookReceipt(RISK, False, retirement_source_sha256=SOURCE,
                                         retirement_example='tx-single')
        with patch.dict('release_workbook.APPROVED_WORKBOOKS', {artifact_sha: receipt}), (
            patch('check_workbook_commit.audit_retirement_workbook', return_value=RISK)
        ) as workbook_audit:
            check_sample_workbook(CURRENT)
            workbook_audit.assert_called_once_with(CURRENT, SOURCE, 'tx-single')
            workbook_audit.return_value = '2' * 64
            with self.assertRaisesRegex(ValueError, 'saved trial and funding results differ'):
                check_sample_workbook(CURRENT)

    def test_saved_six_state_fixture_passes_the_real_audit(self) -> None:
        """Read the complete fictional save and compute its financial digest from the stored rows."""
        with TemporaryDirectory() as folder:
            workbook = Path(folder) / 'complete.xlsx'
            write_saved_six_state_fixture(workbook, saved_six_state_fixture())
            self.assertEqual(audit_saved_six_state_fixture(workbook), '4003b90799a1e05c9e7606282d2b52bd66ec7418d7fd52fbf1d3801304e2088e')

    def test_saved_six_state_fixture_rejects_changed_source_context_and_rows(self) -> None:
        """Reject wrong native lineage, changed assumptions, and missing trial or ranked results."""
        book = saved_six_state_fixture()
        cases = (
            ('Risk_Data', 'Z13', '2' * 64, None, 'Risk_Data!Z13'),
            ('Market_Paths', 'BB3', 'different live assumptions', 'BD5', 'must match the live assumptions'),
            ('Risk_Data', 'AB3', 2032, 'COUNT(Risk_Trials!A8:A2040)', 'Risk_Data!AB3'),
            ('Risk_Trials', 'JZ2040', None, None, 'Risk_Trials!JZ2040'),
            ('Funding_Path_Data', 'GBH10', None, None, 'Funding_Path_Data!GBH10'),
        )
        for sheet, address, value, formula, message in cases:
            with self.subTest(sheet=sheet, address=address), TemporaryDirectory() as folder:
                row, _ = address_parts(address)
                workbook = Path(folder) / 'edited.xlsx'
                with patch.dict(book[sheet].rows[row]):
                    put(book[sheet], address, value, formula)
                    write_saved_six_state_fixture(workbook, book)
                    with self.assertRaisesRegex(ValueError, message):
                        audit_saved_six_state_fixture(workbook)

    def test_unrelated_binary_does_not_qualify_under_six_state_cli(self) -> None:
        """A historical or unrelated release source cannot produce six-state registration digests."""
        outcome = subprocess.run([sys.executable, '-S', str(ROOT / 'tools' / 'check_workbook_commit.py'),
                                  '--six-state-candidate', str(CURRENT), '--retirement-source-sha256', SOURCE,
                                  '--retirement-example', 'tx-single'],
                                 cwd=ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(outcome.returncode, 1)
        self.assertIn('failed the fictional release audit', outcome.stderr)
        self.assertNotIn('RELEASE_SHA256', outcome.stdout)
