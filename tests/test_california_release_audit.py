"""Exercise release admission and the fictional state-policy audits off desktop."""

from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import StringIO
from pathlib import Path
import os
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from check_workbook_commit import audit_candidate_file, audit_sample_workbook, check_sample_workbook
from release_workbook import APPROVED_WORKBOOKS, ReleaseWorkbookReceipt
from state_filing import BATCH_STATUS_FORMULA
from xlsx_read import Cell, Sheet, address_parts, col_letter


SCOPE = 'Opening year 2026 • State tax CA • ca-individual-v2 • Published tables (2026 income / 2027 SDI)'
RECORD = 'native-risk-v2|n1|tCA|tworkbook-state-policy-v1|tca-individual-v2|'
ROOT = Path(__file__).resolve().parents[1]


def put(sheet: Sheet, coordinate: str, value: str | int | float | None, formula: str | None = None) -> None:
    """Set a literal or a cached formula result in the fixture."""
    row, column = address_parts(coordinate)
    sheet.rows.setdefault(row, {})[column] = Cell(coordinate, value, 's' if isinstance(value, str) else 'n', formula)


class AuditWorkbook(dict[str, Sheet]):
    @property
    def parts(self):
        return self.keys()


def fixture() -> AuditWorkbook:
    """Make the expected release fields and a complete saved batch."""
    book = AuditWorkbook((name, Sheet(name)) for name in (
        'Inputs', 'Tax_Tables', 'Income_Targeting', 'Risk_Settings', 'Risk_Data',
        'Market_Paths', 'Summary', 'Annual Detail', 'Risk Results', 'Risk_Trials', 'Funding_Path_Data',
    ))
    values = {
        'Inputs': {'B4': 1, 'D7': 'Example plan', 'D8': 93, 'D53': 95, 'B130': 2026, 'A136': 'State tax jurisdiction',
                   'D136': 'CA', 'E136': 'CA', 'F136': 'CA', 'G136': 'Use CA for a full-year California household.'},
        'Tax_Tables': {'B219': 1, 'A266': 'State tax workbook schema', 'B266': 'workbook-state-policy-v1',
                       'A267': 'California state tax policy version', 'B267': 'ca-individual-v2'},
        'Income_Targeting': {'B5': 0, 'B21': 0, 'B36': 250000},
        'Risk_Settings': {f'B{row}': value for row, value in enumerate((1000, 2026, 1, 0, .015, .5, -.02, .10), 29)},
        'Risk_Data': {'Z1': 'current', 'Z2': 'retirement-risk-native-v2', 'Z4': 'Excel 1.0', 'Z5': 'current',
                      'Z6': 'complete', 'Z7': 46354, 'Z8': RECORD, 'Z10': 1000, 'Z11': 2026, 'AB3': 2033},
    }
    for name, cells in values.items():
        for address, value in cells.items():
            put(book[name], address, value)
    put(book['Inputs'], 'B7', 'Example plan', 'INDEX(D7:F7,1,B4)')
    put(book['Inputs'], 'B136', 'CA', 'IFERROR(IF(ISBLANK(INDEX($D$136:$F$136,1,$B$4)),"",INDEX($D$136:$F$136,1,$B$4)),"")')
    put(book['Inputs'], 'B129', 'OK',
        'IF(AND(EXACT($B$136,"CA"),EXACT(INDEX($D$136:$F$136,1,$B$4),"CA")),"OK","Check state tax jurisdiction")')
    put(book['Market_Paths'], 'BB3', RECORD, '"native-risk-v2|"&BD5')
    put(book['Summary'], 'B7', SCOPE, 'PolicyCaption')
    put(book['Annual Detail'], 'B3', SCOPE + ' • Scenario: Example plan', 'PolicyCaption')
    put(book['Risk Results'], 'B9', SCOPE, 'PolicyCaption')
    codes = [*range(1, 2014), *range(2101, 2114), *range(2201, 2208)]
    for name, ids in (('Risk_Trials', codes), ('Funding_Path_Data', [123, 456, 789])):
        for row, identifier in enumerate(ids, 8):
            for column, value in zip('ABC', (identifier, RECORD, 1), strict=True):
                put(book[name], f'{column}{row}', value)
    trials = book['Risk_Trials']
    for row, code in enumerate(codes, 8):
        end_age = {2203: 100, 2204: 105, 2205: 105}.get(code, 95)
        for column, value in {'D': int(code != 1), 'F': 0, 'G': 10, 'H': 10, 'I': 0, 'J': 0, 'AB': 46354,
                              'AC': 0, 'AD': 0, 'AE': 1, 'AG': end_age, 'JZ': RECORD}.items():
            put(trials, f'{column}{row}', value)
        if code == 1:
            for column in (5, *range(11, 28), 32):
                put(trials, f'{col_letter(column)}{row}', {5: 94, 11: 2027}.get(column, 1))
        for start in (34, 160):
            for offset in range(end_age - 93 + 1):
                put(trials, f'{col_letter(start + offset)}{row}', 10)
    paths = book['Funding_Path_Data']
    for row in range(8, 11):
        for period in range(3):
            for offset in range(38):
                value = {0: 2026 + period, 1: 93 + period, 2: 1, 27: 10}.get(offset, 0)
                put(paths, f'{col_letter(4 + 38 * period + offset)}{row}', value)
        put(paths, f'GBH{row}', RECORD)
    return book


def florida_fixture() -> dict[str, Sheet]:
    """Apply the exact Florida policy and v4 record to the common saved batch."""
    book = fixture()
    record = ('native-risk-v4|n1.00000000000000E+00|n0.00000000000000E+00|tFL|'
              'tworkbook-state-policy-v2|tca-individual-v2|tfl-individual-v1|')
    inputs = book['Inputs']
    put(inputs, 'D10', 94)
    put(inputs, 'D136', 'FL')
    put(inputs, 'G136', 'Use CA for California or FL for Florida. The household must live there all year.')
    put(inputs, 'B136', 'FL', inputs['B136'].formula)
    put(inputs, 'B129', 'OK', 'IF(EXACT($B$136,"FL"),"OK","Check state tax jurisdiction")')
    put(inputs, 'B128', 0, 'IF(EXACT(Inputs!$B$136,"CA"),INDEX($D128:$F128,1,$B$4),0)')
    put(book['Tax_Tables'], 'B266', 'workbook-state-policy-v2')
    put(book['Tax_Tables'], 'A269', 'Florida state tax policy version')
    put(book['Tax_Tables'], 'B269', 'fl-individual-v1')
    put(book['Risk_Data'], 'Z2', 'retirement-risk-native-v4')
    put(book['Risk_Data'], 'Z8', record)
    put(book['Market_Paths'], 'BB3', record, '"native-risk-v4|"&BD5')
    put(book['Market_Paths'], 'AL3', 'OK', 'Inputs!B129')
    put(book['Summary'], 'B6', 'Retire at age 94 • Plan through age 95 • US federal taxes • Florida resident'
        ' • Prepared Nov 28, 2026', 'StateScope')
    scope = 'Opening year 2026 • State tax FL • fl-individual-v1 • No Florida individual income tax'
    put(book['Summary'], 'B7', scope, 'PolicyCaption')
    put(book['Annual Detail'], 'B3', scope + ' • Scenario: Example plan', 'PolicyCaption')
    put(book['Risk Results'], 'B9', scope, 'PolicyCaption')
    for name in ('Risk_Trials', 'Funding_Path_Data'):
        for row in book[name].rows.values():
            for cell in row.values():
                if cell.value == RECORD:
                    put(book[name], cell.coordinate, record)
    return book


def texas_fixture() -> dict[str, Sheet]:
    """Apply the Texas Single selection to the release, which ships with empty market results (R1)."""
    book = florida_fixture()
    old_record = book['Risk_Data']['Z8'].value
    record = ('native-risk-v6|n1.00000000000000E+00|n0.00000000000000E+00|'
              'tSingle|b|b|b|b|tworkbook-filing-profile-v2|tTX|tworkbook-state-policy-v3|'
              'tstate-policy-catalog-table-v1|n6.00000000000000E+00|tCA|tca-individual-v2|'
              'tFL|tfl-individual-v1|tTX|ttx-individual-v1|tKS|tks-individual-v1|tOR|tor-individual-v1|'
              'tMO|tmo-individual-v1|')
    inputs = book['Inputs']
    put(inputs, 'D136', 'TX')
    put(inputs, 'G136', 'Choose CA, FL, TX, KS, OR or MO for a full-year resident.')
    put(inputs, 'B136', 'TX', inputs['B136'].formula)
    put(inputs, 'B129', 'OK', 'IF(SUMPRODUCT(--EXACT($B$136,Tax_Tables!$B$282:$G$282))=1,"OK","Check state")')
    for address, value in {'A137': 'Household filing profile', 'D137': 'Single', 'E137': 'Joint', 'F137': 'Joint'}.items():
        put(inputs, address, value)
    put(inputs, 'B137', 'Single', 'INDEX($D$137:$F$137,1,$B$4)')
    put(inputs, 'B142', 'OK', 'ReturnHistory')
    book['Projection'] = Sheet('Projection')
    put(book['Projection'], 'CH5', 'Single', 'Household')
    for address, value in {'B266': 'workbook-state-policy-v3', 'A268': 'Household filing workbook schema',
                           'B268': 'workbook-filing-profile-v2', 'A270': 'State tax policy catalog',
                           'B270': 'state-policy-catalog-table-v1', 'A271': 'State tax policy count', 'B271': 6,
                           'A272': 'State tax policy states', 'B272': 'CA,FL,TX,KS,OR,MO'}.items():
        put(book['Tax_Tables'], address, value)
    put(book['Risk_Data'], 'Z2', 'retirement-risk-native-v6')
    put(book['Risk_Data'], 'Z8', record)
    put(book['Market_Paths'], 'BB3', record, '"native-risk-v6|"&BD5')
    put(book['Market_Paths'], 'AL3', 'OK', BATCH_STATUS_FORMULA[1:])
    put(book['Summary'], 'B5', 'Scenario: Example plan • Opening filing: Single', 'FilingCaption')
    put(book['Summary'], 'B6', book['Summary']['B6'].value.replace('Florida', 'Texas'), 'StateScope')
    put(book['Summary'], 'B7', 'Opening year 2026 • State tax TX • tx-individual-v1 • No Texas individual income tax',
        'PolicyCaption')
    profile = 'Single • State TX • tx-individual-v1'
    put(book['Annual Detail'], 'B3', f'Scenario: Example plan • {profile}', 'PolicyCaption')
    put(book['Risk Results'], 'B9', f'Opening year 2026 • {profile}', 'PolicyCaption')
    for name in ('Risk_Trials', 'Funding_Path_Data'):
        for row in book[name].rows.values():
            for cell in row.values():
                if cell.value == old_record:
                    put(book[name], cell.coordinate, record)
    results = book['Risk_Data']
    for row in range(6, 12):
        results.rows.get(row, {}).pop(26, None)
    put(results, 'Z1', 'missing', 'RunStatus')
    put(results, 'Z5', 'incomplete', 'BatchStatus')
    put(results, 'AB3', 0, 'COUNTIF(Risk_Trials!C8:C2040,1)')
    put(results, 'BB2', '', 'RunStamp')
    for name in ('Risk_Trials', 'Funding_Path_Data'):
        book[name].rows.clear()
    not_run = 'Market risk has not been run. Run market risk to include results.'
    put(book['Summary'], 'B31', not_run, 'RiskStatus')
    put(book['Risk Results'], 'B3', not_run, 'RiskStatus')
    put(book['Summary'], 'K24', '', 'RunStamp')
    put(book['Risk Results'], 'N5', '', 'RunStamp')
    put(book['Risk Results'], 'B9', '', 'PolicyCaption')
    return book


def audit(book: dict[str, Sheet], *, candidate: bool = True, florida: bool = False, catalog: bool = False) -> str:
    """Run the public audit with the archive and unchanged privacy checks isolated."""
    with (patch('check_workbook_commit.Workbook') as workbook,
          patch('check_workbook_commit.check_release_package'),
          patch('check_workbook_commit.check_native_package'),
          patch('check_workbook_commit.audit_package'),
          patch('check_workbook_commit.audit_fixture')):
        workbook.return_value.__enter__.return_value = book
        return audit_sample_workbook(Path('candidate.xlsm'), california_candidate=candidate, florida_candidate=florida,
                                     state_catalog_candidate=catalog)


class CaliforniaReleaseAuditTests(unittest.TestCase):
    def test_tracked_release_selects_the_audit_from_the_approved_bytes(self) -> None:
        """Only approved bytes with the catalog runner are admitted, through the empty-results audit (R1)."""
        with TemporaryDirectory() as folder:
            workbook = Path(folder) / 'release.xlsm'
            for label, california, florida, combined, catalog in (
                    ('legacy', False, False, False, False), ('California', True, False, False, False),
                    ('Florida', False, True, False, False), ('combined', False, False, True, False),
                    ('Texas', False, False, False, True)):
                with self.subTest(profile=label):
                    content = f'audited {label} workbook'.encode()
                    release = sha256(content).hexdigest()
                    workbook.write_bytes(content)
                    with (patch.dict('release_workbook.APPROVED_WORKBOOKS', {
                            release: ReleaseWorkbookReceipt(
                                california, multi_state_preflight=florida,
                                state_filing_preflight=combined, state_catalog_preflight=catalog,
                            ),
                    }, clear=True), patch('check_workbook_commit.audit_sample_workbook') as audit_contents):
                        if not catalog:
                            # A release with a saved example run is no longer admitted.
                            with self.assertRaisesRegex(ValueError, 'empty market results'):
                                check_sample_workbook(workbook)
                            audit_contents.assert_not_called()
                            continue
                        check_sample_workbook(workbook)
                        audit_contents.assert_called_once_with(workbook, state_catalog_candidate=True)

                        audit_contents.reset_mock()
                        workbook.write_bytes(content + b' modified')
                        with self.assertRaisesRegex(ValueError, 'approved synthetic artifact'):
                            check_sample_workbook(workbook)
                        audit_contents.assert_not_called()

    def test_receipt_cannot_mix_california_and_v4_runners(self) -> None:
        """Reject a configuration that asks for two incompatible runners."""
        with self.assertRaisesRegex(ValueError, 'one workbook runner'):
            ReleaseWorkbookReceipt(True, multi_state_preflight=True)

    def test_exact_texas_release_receipt(self) -> None:
        """Approve only the tracked release workbook, with its catalog runner and no saved market run."""
        release = sha256((ROOT / 'workbook/retirement-model.xlsm').read_bytes()).hexdigest()
        self.assertEqual(release, '34e7559b0c170fa1c2d9f5f9e783768b1017eaa444c6f4eada6f19d467e02905')
        self.assertEqual(list(APPROVED_WORKBOOKS), [release])
        receipt = APPROVED_WORKBOOKS[release]
        self.assertTrue(receipt.state_catalog_preflight)
        # The earlier Texas workbooks, which shipped a saved run, and the v1.6.0 download are no longer approved.
        for old in ('7ea111a1111afe9533c5158f5706282971feb5187ef0a13a65e07fdc97641311',
                    '8607700f2d45a42551abcd093f69008b7b659dcb5ce807dd8a3ba83ca292740b',
                    'e474699f1b745fc4a56700aeaa5984b5e5e2001101abe2c8e82ef8fbe71fdd00',
                    # The first v1.7 release candidate, whose first shortfall year showed #N/A in Excel.
                    '5c48442f07e7a2335d95228bf6378728d8e97143bdb12a6753fb3082de5e0ab2',
                    # The second, whose Roth layers kept float residue that reordered Excel's ranked paths.
                    'b4b883f4d695542adaeb1c95ce33aea936821fcc035f1f4872fe7a8085ec4f19',
                    # The third, whose runner could publish a stale unpaid balance from the previous trial.
                    'f84aa30dead5ea5b031806b8e747683f401a1b256a1f38c9d8b89dd2b16650ae',
                    # The fourth, whose ranked funding paths skipped the unpaid chain check.
                    '5e9b8de5ae1505984b27f4e67aa445aa0bf3dc07f05bf440e3b9165ff1b2ef09',
                    # The fifth, whose search missed a draw just below a state tax step under full capacity.
                    '046192e0e7a4588b45033f08ae8094f4ab03b68bd5fdc6f761c8df63b9842495'):
            self.assertNotIn(old, APPROVED_WORKBOOKS)
        with self.assertRaisesRegex(ValueError, 'one workbook runner'):
            ReleaseWorkbookReceipt(False, state_filing_preflight=True, state_catalog_preflight=True)

    def test_texas_catalog_rejects_nonrelease_scope_and_stale_results(self) -> None:
        """Keep the exact three-state registry and the current saved result binding."""
        book = texas_fixture()
        self.assertIsNone(audit(book, candidate=False, catalog=True))
        for sheet, address, value, error in (
            ('Risk_Data', 'Z2', 'retirement-risk-native-v7', 'policy markers'),
            ('Inputs', 'E136', 'OR', 'policy markers'),
            ('Tax_Tables', 'B271', 4, 'policy markers'),
            ('Tax_Tables', 'B272', 'CA,FL,TX', 'policy markers'),
            ('Tax_Tables', 'B273', 'or-annual-preview-v1', 'unexpected state policy data'),
            ('Market_Paths', 'AL3', 'Disabled preview', 'assumption record'),
            ('Market_Paths', 'BB3', book['Market_Paths']['BB3'].value.replace('tTX|ttx-', 'tOR|ttx-'),
             'assumption record'),
            ('Summary', 'B7', SCOPE, 'policy caption'),
        ):
            row, _ = address_parts(address)
            with self.subTest(address=address), patch.dict(book[sheet].rows):
                previous = book[sheet][address]
                book[sheet].rows[row] = dict(book[sheet].rows.get(row, {}))
                put(book[sheet], address, value, previous.formula)
                with self.assertRaisesRegex(ValueError, error):
                    audit(book, candidate=False, catalog=True)
        put(book['Market_Paths'], 'AL3', 'OK', '"OK"')
        with self.assertRaisesRegex(ValueError, 'assumption record'):
            audit(book, candidate=False, catalog=True)

    def test_release_audit_rejects_a_stored_market_run(self) -> None:
        """R1: a saved run, its stamps or any stored path fails the release audit."""
        record = texas_fixture()['Market_Paths']['BB3'].value
        for sheet, address, value, formula, error in (
            ('Risk_Data', 'Z6', 'complete', None, 'Risk_Data!Z6 must be empty'),
            ('Risk_Data', 'Z7', 46368.5, None, 'Risk_Data!Z7 must be empty'),
            ('Risk_Data', 'Z8', record, None, 'Risk_Data!Z8 must be empty'),
            ('Risk_Data', 'Z10', 1000, None, 'Risk_Data!Z10 must be empty'),
            ('Risk_Data', 'Z1', 'current', 'RunStatus', 'Risk_Data!Z1'),
            ('Risk_Data', 'AB3', 2033, 'COUNTIF(Risk_Trials!C8:C2040,1)', 'Risk_Data!AB3'),
            ('Risk_Data', 'BB2', '2026-12-12 12:29', 'RunStamp', 'Risk_Data!BB2'),
            ('Risk_Trials', 'A8', 1, None, 'Risk_Trials row 8 holds a stored market path'),
            ('Risk_Trials', 'JZ2040', record, None, 'Risk_Trials row 2040 holds a stored market path'),
            ('Funding_Path_Data', 'B10', record, None, 'Funding_Path_Data row 10 holds a stored market path'),
            ('Summary', 'B31', 'Risk results are current. Run 2026-12-12 12:29', 'RiskStatus', 'Summary!B31'),
            ('Summary', 'K24', 'Last completed: 2026-12-12 12:29', 'RunStamp', 'Summary!K24'),
            ('Risk Results', 'B3', '#N/A', 'RiskStatus', 'Risk Results!B3'),
            ('Risk Results', 'N5', '2026-12-12 12:29', 'RunStamp', 'Risk Results!N5'),
            ('Risk Results', 'B9', 'Opening year 2026 • Single • State TX • tx-individual-v1', 'PolicyCaption',
             'Risk Results!B9 must be blank'),
        ):
            with self.subTest(cell=f'{sheet}!{address}'):
                book = texas_fixture()
                put(book[sheet], address, value, formula)
                with self.assertRaisesRegex(ValueError, error):
                    audit(book, candidate=False, catalog=True)

    def test_florida_audit_requires_both_versions_and_a_matching_saved_batch(self) -> None:
        """Reject cross-state signatures, damaged registry markers and false report scope."""
        book = florida_fixture()
        self.assertRegex(audit(book, candidate=False, florida=True), '^[0-9a-f]{64}$')
        for name, address, value, error in (
            ('Tax_Tables', 'B267', 'ca-individual-v3', 'policy markers'),
            ('Tax_Tables', 'B269', 'fl-individual-v2', 'policy markers'),
            ('Market_Paths', 'AL3', 'Disabled preview', 'assumption record'),
            ('Funding_Path_Data', 'B8', RECORD, 'saved ranked funding path'),
            ('Summary', 'B7', SCOPE, 'policy caption'),
        ):
            row, _ = address_parts(address)
            with self.subTest(address=address), patch.dict(book[name].rows[row]):
                put(book[name], address, value, book[name][address].formula)
                with self.assertRaisesRegex(ValueError, error):
                    audit(book, candidate=False, florida=True)

    def test_v2_requires_the_explicit_candidate_audit(self) -> None:
        """Qualify the complete candidate only through the opt-in path."""
        book = fixture()
        self.assertRegex(audit(book), '^[0-9a-f]{64}$')
        with self.assertRaisesRegex(ValueError, '1,000-pair run'):
            audit(book, candidate=False)

    def test_candidate_rejects_mixed_policy_private_scenarios_and_incomplete_run(self) -> None:
        """Reject unsupported schema mixtures and spoofed batch or caption caches."""
        for sheet, address, value, formula, error in (
            ('Risk_Data', 'Z2', 'retirement-risk-native-v1', None, 'policy markers'),
            ('Risk_Data', 'Z2', 'retirement-risk-native-v2', '=SomeOtherSchema', 'policy markers'),
            ('Tax_Tables', 'B267', 'personal marker', None, 'policy markers'),
            ('Inputs', 'E136', 'personal address', None, 'policy markers'),
            ('Inputs', 'F136', 'CA', '="CA"', 'policy markers'),
            ('Inputs', 'H136', 'additional private input', None, 'unexpected state policy data'),
            ('Inputs', 'B136', 'CA', '"CA"', 'state selection'),
            ('Inputs', 'B129', 'OK', '"OK"', 'state selection'),
            ('Inputs', 'B7', 'personal scenario', '"personal scenario"', 'state selection'),
            ('Inputs', 'D8', 93, '93', 'literal whole ages'),
            ('Inputs', 'D53', 95, '95', 'literal whole ages'),
            ('Inputs', 'B130', 2026, '2026', 'literal whole ages'),
            ('Tax_Tables', 'B219', 0, None, 'policy markers'),
            ('Market_Paths', 'BB3', RECORD, '"native-risk-v1|"&BD5', 'assumption record'),
            ('Risk_Data', 'Z8', RECORD.replace('tCA|', 'tFL|'), None, 'assumption record'),
            ('Risk_Settings', 'B29', 100, None, 'fictional run'),
            ('Risk_Trials', 'A2040', 2206, None, 'saved native trial'),
            ('Funding_Path_Data', 'C10', 0, None, 'saved ranked funding'),
            ('Summary', 'B7', 'personal caption', 'SomeFormula', 'policy caption'),
        ):
            with self.subTest(sheet=sheet, address=address):
                book = fixture()
                put(book[sheet], address, value, formula)
                with self.assertRaisesRegex(ValueError, error) as rejected:
                    audit(book)
                if isinstance(value, str) and ('private' in value or 'personal' in value):
                    self.assertNotIn(value, str(rejected.exception))

    def test_candidate_audit_output_hides_untrusted_package_diagnostics(self) -> None:
        """A malformed or private candidate produces neither values nor digests."""
        output, errors = StringIO(), StringIO()
        with (patch('check_workbook_commit.audit_sample_workbook', side_effect=AssertionError('private sheet name')),
              redirect_stdout(output), redirect_stderr(errors)):
            self.assertEqual(audit_candidate_file(Path('private sample.xlsm')), 1)
        self.assertEqual(output.getvalue(), '')
        self.assertEqual(errors.getvalue(), 'The California candidate failed the fictional release audit.\n')

    def test_capture_audit_requires_complete_trial_and_funding_rows(self) -> None:
        """Require active results, intentional blanks, and both closing records."""
        book = fixture()
        for sheet, address, value, formula in (
            ('Risk_Trials', 'JZ2040', None, None),
            ('Risk_Trials', 'JZ8', 'different closing record', None),
            ('Risk_Trials', 'G8', None, None),
            ('Risk_Trials', 'G8', 11, None),
            ('Risk_Trials', 'K8', None, None),  # First-shortfall results are required for trial 1.
            ('Risk_Trials', 'K8', 2050, None),
            ('Risk_Trials', 'E9', 94, None),  # They stay blank for a successful trial.
            ('Risk_Trials', 'I9', .5, None),
            ('Risk_Trials', 'AG2038', 95, None),  # Stress 2205 extends the horizon to 105.
            ('Risk_Trials', 'AL9', 0, None),  # Inactive annual values are genuinely blank.
            ('Risk_Trials', 'AE9', float('nan'), None),
            ('Risk_Trials', 'AH9', 10, '10'),
            ('Funding_Path_Data', 'GBH10', None, None),
            ('Funding_Path_Data', 'GBH8', 'different closing record', None),
            ('Funding_Path_Data', 'H10', 'unapproved result text', None),
            ('Funding_Path_Data', 'AO9', None, None),
            ('Funding_Path_Data', 'DN9', 0, None),  # First cell beyond the three modeled years.
            ('Funding_Path_Data', 'BQ8', 0, None),  # An agreed closing balance is required.
        ):
            with self.subTest(sheet=sheet, address=address):
                row, _ = address_parts(address)
                with patch.dict(book[sheet].rows[row]):
                    put(book[sheet], address, value, formula)
                    with self.assertRaisesRegex(ValueError, rf'{sheet}!{address}'):
                        audit(book)

    def test_build_projects_flags_and_does_not_publish_a_failed_audit(self) -> None:
        """Exercise the shell sequence without recalculating a 1,000-pair model."""
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            baseline, log, tool, driver = (folder / name for name in ('baseline.xlsx', 'commands.txt', 'python', 'stub.py'))
            baseline.touch()
            tool.write_text('#!/bin/sh\nexec "$BUILD_PYTHON" "$BUILD_DRIVER" "$@"\n', encoding='utf-8')
            driver.write_text("""import os
from pathlib import Path
import sys

arguments = sys.argv[1:]
if arguments[0] == '-c':
    os.link(arguments[-2], arguments[-1])
else:
    script = Path(arguments[2] if arguments[0] == '-S' else arguments[0]).name
    with open(os.environ['BUILD_COMMANDS'], 'a') as log:
        flags = ' '.join(argument for argument in arguments if argument.startswith('--'))
        print(script + ' ' + flags, file=log)
    if script == 'package_macro.py':
        Path(arguments[-1]).write_bytes(b'candidate')
    if script == 'check_workbook_commit.py' and os.environ['FAIL_CANDIDATE_AUDIT'] == '1':
        raise SystemExit(1)
""", encoding='utf-8')
            tool.chmod(0o700)
            env = dict(os.environ, PYTHON_BIN=str(tool), BUILD_PYTHON=sys.executable, BUILD_DRIVER=str(driver),
                       BUILD_COMMANDS=str(log))
            # With no flag the build is the release: the plain six-state engine and its catalog runner.
            for candidate, reject in ((False, False), (False, True), (True, False), (True, True)):
                with self.subTest(candidate=candidate, reject=reject):
                    env['FAIL_CANDIDATE_AUDIT'] = '1' if reject else '0'
                    options = ['--california-candidate'] if candidate else []
                    output = folder / f'{candidate}-{reject}.xlsm'
                    log.write_text('', encoding='utf-8')
                    result = subprocess.run(
                        ['bash', str(ROOT / 'tools/build_model.sh'), *options, str(baseline), str(output)],
                        env=env, check=False, capture_output=True, text=True,
                    )
                    self.assertEqual(result.returncode, int(reject), result.stderr)
                    self.assertEqual(output.exists(), not reject)
                    commands = log.read_text(encoding='utf-8').splitlines()
                    self.assertEqual(commands[0].strip(), 'model_plan.py ' + (
                        '--test-california-policy' if candidate else '--test-ordered-state-catalog-runtime'))
                    package = 'package_macro.py ' + ('--state-policy-preflight' if candidate else '--release')
                    self.assertIn(package, (line.strip() for line in commands))
                    audit = '--california-candidate' if candidate else '--state-catalog-candidate'
                    self.assertIn(f'check_workbook_commit.py {audit}', commands)
                    if not candidate:
                        self.assertIn('native_bootstrap.py --soffice --test-state-catalog-runtime --empty-market-results',
                                      commands)
