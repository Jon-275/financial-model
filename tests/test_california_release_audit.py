"""Exercise the audit without depending on a distributable v2 workbook."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import os
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from check_workbook_commit import audit_candidate_file, audit_sample_workbook
from xlsx_read import Cell, Sheet, address_parts


SCOPE = 'Opening year 2026 • State tax CA • ca-individual-v1 • Published tables (2026 income / 2027 SDI)'
RECORD = 'native-risk-v2|n1|tCA|tworkbook-state-policy-v1|tca-individual-v1|'
ROOT = Path(__file__).resolve().parents[1]


def put(sheet: Sheet, coordinate: str, value: str | int | float | None, formula: str | None = None) -> None:
    """Set a literal or a cached formula result in the fixture."""
    row, column = address_parts(coordinate)
    sheet.rows.setdefault(row, {})[column] = Cell(coordinate, value, 's' if isinstance(value, str) else 'n', formula)


def fixture() -> dict[str, Sheet]:
    """Make the expected release fields and a complete saved batch."""
    book = {name: Sheet(name) for name in ('Inputs', 'Tax_Tables', 'Income_Targeting', 'Risk_Settings', 'Risk_Data',
                                           'Market_Paths', 'Summary', 'Annual Detail', 'Risk Results',
                                           'Risk_Trials', 'Funding_Path_Data')}
    values = {
        'Inputs': {'B4': 1, 'D7': 'Example plan', 'B130': 2026, 'A136': 'State tax jurisdiction',
                   'D136': 'CA', 'E136': 'CA', 'F136': 'CA', 'G136': 'Use CA for a full-year California household.'},
        'Tax_Tables': {'B219': 1, 'A266': 'State tax workbook schema', 'B266': 'workbook-state-policy-v1',
                       'A267': 'California state tax policy version', 'B267': 'ca-individual-v1'},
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
    return book


def audit(book: dict[str, Sheet], *, candidate: bool = True) -> str:
    """Run the public audit with the archive and unchanged privacy checks isolated."""
    with (patch('check_workbook_commit.Workbook') as workbook,
          patch('check_workbook_commit.check_release_package'),
          patch('check_workbook_commit.check_native_package'),
          patch('check_workbook_commit.audit_package'),
          patch('check_workbook_commit.audit_fixture')):
        workbook.return_value.__enter__.return_value = book
        return audit_sample_workbook(Path('candidate.xlsm'), california_candidate=candidate)


class CaliforniaReleaseAuditTests(unittest.TestCase):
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
            for candidate, reject in ((False, False), (True, False), (True, True)):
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
                    self.assertEqual(commands[0].strip(), 'model_plan.py' + (' --test-california-policy' if candidate else ''))
                    package = 'package_macro.py' + (' --state-policy-preflight' if candidate else '')
                    self.assertIn(package, (line.strip() for line in commands))
                    self.assertEqual('check_workbook_commit.py --california-candidate' in commands, candidate)
