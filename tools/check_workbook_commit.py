"""Check staged Excel workbooks before a repository commit."""

import argparse
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
from posixpath import normpath
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from workbook_privacy import audit_fixture, audit_package


ROOT = Path(__file__).resolve().parents[1]
RELEASE = 'workbook/retirement-model.xlsm'
RELEASE_SHA256 = '5fd56b2259bac7afe740b1b8cf789aebd919e45d3443f588a1e6261d5db24d45'
TEMPLATE = 'workbook/build-template.xlsx'
TEMPLATE_SHA256 = 'fdf966bd8556733b946ce6c1ee36b812c8a1b1abe901c17fc94bb76b90e45221'
EXAMPLE_RISK_SHA256 = 'f021badb93e9187aa75c34539e1534e56e6f70869bfa219457f4672def5ed214'
SPREADSHEET_EXTENSIONS = {'.xlsx', '.xls', '.xlsb', '.xlsm', '.ods'}
sys.path.insert(0, str(ROOT / 'tests'))

from model_acceptance import check_release_package
from xlsx_read import REL, Sheet, Workbook, q, sheet_parts


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT)


def risk_snapshot_digest(workbook):
    """Fingerprint the saved report, every trial and the three full funding paths."""
    digest = sha256()
    for name in ('Risk_Data', 'Risk_Trials', 'Funding_Path_Data'):
        digest.update(name.encode('ascii') + b'\0')
        for number, row in sorted(workbook[name].rows.items()):
            for column, cell in sorted(row.items()):
                if name != 'Risk_Data' and (number < 8 or cell.formula is not None):
                    continue
                record = [number, column, cell.data_type, cell.formula, cell.value]
                digest.update(json.dumps(record, separators=(',', ':'), allow_nan=False).encode('utf-8'))
                digest.update(b'\n')
    return digest.hexdigest()


def check_native_package(path):
    """Verify the file type, VBA relationship and the two on-demand Summary actions."""
    with ZipFile(path) as archive:
        types = ElementTree.fromstring(archive.read('[Content_Types].xml'))
        main = types.find("{*}Override[@PartName='/xl/workbook.xml']")
        if main is None or main.get('ContentType') != 'application/vnd.ms-excel.sheet.macroEnabled.main+xml':
            raise ValueError('The shared workbook must use the macro-enabled Excel file format.')
        rels = ElementTree.fromstring(archive.read('xl/_rels/workbook.xml.rels'))
        projects = [item for item in rels if item.get('Type') == 'http://schemas.microsoft.com/office/2006/relationships/vbaProject']
        if len(projects) != 1 or projects[0].get('Target') != 'vbaProject.bin' or 'xl/vbaProject.bin' not in archive.namelist():
            raise ValueError('The workbook is missing its embedded VBA project.')
        summary = PurePosixPath(sheet_parts(archive)['Summary'])
        sheet = ElementTree.fromstring(archive.read(str(summary)))
        drawing_ref = sheet.find(q('drawing'))
        if drawing_ref is None:
            raise ValueError('Summary is missing its button drawing.')
        identifier = drawing_ref.get(f'{{{REL}}}id')
        rel_part = summary.parent / '_rels' / (summary.name + '.rels')
        sheet_rels = ElementTree.fromstring(archive.read(str(rel_part)))
        targets = [rel.get('Target') for rel in sheet_rels if rel.get('Id') == identifier
                   and rel.get('Type') == REL + '/drawing' and rel.get('TargetMode', 'Internal') == 'Internal']
        if len(targets) != 1 or not targets[0]:
            raise ValueError('Summary must link to one local button drawing.')
        drawing_part = normpath(str(summary.parent / targets[0])).lstrip('/')
        drawing = ElementTree.fromstring(archive.read(drawing_part))
        actions = []
        for shape in drawing.findall('.//{*}sp'):
            if shape.get('macro'):
                label = ''.join(node.text or '' for node in shape.findall('{*}txBody//{*}t'))
                properties = shape.find('{*}nvSpPr/{*}cNvPr')
                if properties is None or properties.get('hidden') in ('1', 'true'):
                    raise ValueError('Summary must show both market risk buttons.')
                actions.append((label, shape.get('macro')))
        expected = [('Cancel', '[0]!CancelMarketRisk'), ('Run market risk', '[0]!RunMarketRisk')]
        if sorted(actions) != expected:
            raise ValueError('Each market risk button on Summary must call the macro named by its label.')


def _audit_california_candidate(workbook: Workbook) -> None:
    """Require complete, literal policy identity and a matching saved v2 run."""
    # The default hook retains its original imports and approved release path.
    from state_policy import (
        CALIFORNIA_POLICY, WORKBOOK_CA_POLICY_VERSION_CELL, WORKBOOK_JURISDICTION_LABEL,
        WORKBOOK_JURISDICTION_NOTE, WORKBOOK_JURISDICTION_ROW, WORKBOOK_STATE_POLICY_NATIVE_CONTEXT,
        WORKBOOK_STATE_POLICY_NATIVE_SCHEMA, WORKBOOK_STATE_POLICY_NATIVE_SUFFIX,
        WORKBOOK_STATE_POLICY_SCHEMA, WORKBOOK_STATE_POLICY_SCHEMA_CELL, WORKBOOK_STATE_POLICY_TABLE_LABELS,
        WORKBOOK_STATE_POLICY_SELECTION, WORKBOOK_STATE_POLICY_SELECTOR_FORMULA,
    )

    row, policy = WORKBOOK_JURISDICTION_ROW, CALIFORNIA_POLICY
    inputs, tables, results = (workbook[name] for name in ('Inputs', 'Tax_Tables', 'Risk_Data'))
    literals = (
        (inputs, f'A{row}', WORKBOOK_JURISDICTION_LABEL),
        (inputs, f'G{row}', WORKBOOK_JURISDICTION_NOTE),
        *((inputs, f'{col}{row}', policy.jurisdiction) for col in 'DEF'),
        (tables, 'B219', 1),
        *((tables, address, label) for address, label in WORKBOOK_STATE_POLICY_TABLE_LABELS),
        (tables, WORKBOOK_STATE_POLICY_SCHEMA_CELL, WORKBOOK_STATE_POLICY_SCHEMA),
        (tables, WORKBOOK_CA_POLICY_VERSION_CELL, policy.version),
        (results, 'Z2', WORKBOOK_STATE_POLICY_NATIVE_SCHEMA),
    )
    for sheet, address, expected in literals:
        cell = sheet[address]
        if cell.formula is not None or isinstance(cell.value, bool) or cell.value != expected:
            raise ValueError(f'{sheet.title}!{address} differs from the California candidate policy markers.')
    policy_rows = ((inputs, row, {f'{column}{row}' for column in 'ABDEFG'}),
                   *((tables, int(address[1:]), {address, 'B' + address[1:]})
                     for address, _ in WORKBOOK_STATE_POLICY_TABLE_LABELS))
    for sheet, number, allowed in policy_rows:
        if any(cell.coordinate not in allowed for cell in sheet.rows.get(number, {}).values()):
            raise ValueError(f'{sheet.title} row {number} contains unexpected state policy data.')

    selector, gate = inputs[f'B{row}'], inputs['B129']
    if (selector.value != policy.jurisdiction or selector.formula != WORKBOOK_STATE_POLICY_SELECTOR_FORMULA
            or gate.value != 'OK' or not gate.formula
            or f'EXACT($B${row},"{policy.jurisdiction}")' not in gate.formula
            or f'EXACT({WORKBOOK_STATE_POLICY_SELECTION},"{policy.jurisdiction}")' not in gate.formula
            or not inputs['B7'].formula or inputs['B7'].value != inputs['D7'].value):
        raise ValueError('The California candidate state selection does not match the saved policy.')

    prefix, suffix = WORKBOOK_STATE_POLICY_NATIVE_CONTEXT, WORKBOOK_STATE_POLICY_NATIVE_SUFFIX
    current = workbook['Market_Paths']['BB3']
    saved = results['Z8']
    record = saved.value
    if (not isinstance(record, str) or not record.startswith(prefix) or not record.endswith(suffix)
            or not len(prefix) + len(suffix) < len(record) <= 32767 or saved.formula is not None
            or current.value != record
            or not current.formula or not current.formula.startswith(f'"{prefix}"&')):
        raise ValueError('The California candidate has a different saved and live policy assumption record.')

    coverage = (f'Opening year {inputs["B130"].value} • State tax {policy.jurisdiction} • {policy.version}'
                f' • Published tables ({policy.published_income_year} income / {policy.published_sdi_year} SDI)')
    for name, address, expected in (
        ('Summary', 'B7', coverage), ('Annual Detail', 'B3', coverage + f' • Scenario: {inputs["B7"].value}'),
        ('Risk Results', 'B9', coverage),
    ):
        caption = workbook[name][address]
        if not caption.formula or caption.value != expected:
            raise ValueError(f'{name}!{address} is missing the California candidate policy caption.')

    stamp = results['Z7']
    if (stamp.formula is not None or type(stamp.value) not in (int, float)
            or not 0 < stamp.value < 2958466):
        raise ValueError('The California candidate needs a saved run date.')
    trials = workbook['Risk_Trials']
    codes = (*range(1, 2001), *range(2001, 2014), *range(2101, 2114), *range(2201, 2208))
    for number, identifier in enumerate(codes, 8):
        _audit_capture(trials, number, record, range(identifier, identifier + 1), 'native trial')
    ranked = workbook['Funding_Path_Data']
    for number in range(8, 11):
        _audit_capture(ranked, number, record, range(1, 1001), 'ranked funding path')


def _audit_capture(sheet: Sheet, row: int, record: str, identifiers: range, label: str) -> None:
    """Confirm one stored trial or path belongs to the complete release run."""
    code, context, valid = (sheet[f'{column}{row}'] for column in 'ABC')
    if (any(cell.formula is not None for cell in (code, context, valid))
            or type(code.value) not in (int, float) or code.value not in identifiers or context.value != record
            or type(valid.value) not in (int, float) or valid.value != 1):
        raise ValueError(f'{sheet.title} row {row} differs from the saved {label}.')


def audit_sample_workbook(path: Path, *, california_candidate: bool = False) -> str:
    """Check package and example content independently of the approved checksums."""
    check_release_package(path)
    check_native_package(path)
    audit_package(path)
    with Workbook(path) as workbook:
        audit_fixture(workbook)
        for address, expected in {'B5': 0, 'B21': 0, 'B36': 250000}.items():
            cell = workbook['Income_Targeting'][address]
            if cell.formula is not None or type(cell.value) is bool or cell.value != expected:
                raise ValueError(f'Income_Targeting!{address} differs from the example settings.')
        settings = workbook['Risk_Settings']
        for row, expected in enumerate((1000, 2026, 1, 0, .015, .5, -.02, .10), 29):
            cell = settings[f'B{row}']
            if cell.formula is not None or type(cell.value) not in (int, float) or cell.value != expected:
                raise ValueError(f'Risk_Settings!B{row} differs from the fictional run.')
        results = workbook['Risk_Data']
        expected_run = {'Z1': 'current', 'Z4': 'Excel 1.0', 'Z5': 'current',
                        'Z6': 'complete', 'Z10': 1000, 'Z11': 2026, 'AB3': 2033}
        if not california_candidate:
            expected_run['Z2'] = 'retirement-risk-native-v1'
        if any(results[address].value != value for address, value in expected_run.items()):
            raise ValueError('The fictional example requires a current, complete 1,000-pair run.')
        if california_candidate:
            _audit_california_candidate(workbook)
        return risk_snapshot_digest(workbook)


def audit_candidate_file(path: Path) -> int:
    """Print digests for an audited fictional candidate or a redacted error."""
    try:
        risk = audit_sample_workbook(path, california_candidate=True)
        release = sha256(path.read_bytes()).hexdigest()
    except (AssertionError, BadZipFile, ElementTree.ParseError, IndexError, KeyError, OSError, ValueError):
        print('The California candidate failed the fictional release audit.', file=sys.stderr)
        return 1
    print(f'EXAMPLE_RISK_SHA256 {risk}')
    print(f'RELEASE_SHA256 {release}')
    return 0


def check_sample_workbook(path):
    if audit_sample_workbook(path) != EXAMPLE_RISK_SHA256:
        raise ValueError('The saved trial and funding results differ from the verified fictional example.')
    if sha256(path.read_bytes()).hexdigest() != RELEASE_SHA256:
        raise ValueError('The release workbook differs from the approved synthetic artifact.')


def main(*, tracked=False):
    data = (git('ls-files', '--cached', '-z') if tracked else
            git('diff', '--cached', '--name-only', '--diff-filter=AMT', '--no-renames', '-z'))
    names = set(filter(None, data.split(b'\0')))
    if tracked and not {RELEASE.encode(), TEMPLATE.encode()} <= names:
        print('The index must contain both the shared workbook and its build template.', file=sys.stderr)
        return 1
    checked = 0
    for raw_path in sorted(names):
        name = raw_path.decode('utf-8', errors='surrogateescape')
        if Path(name).suffix.lower() not in SPREADSHEET_EXTENSIONS:
            continue
        try:
            if name not in (RELEASE, TEMPLATE):
                raise ValueError('Keep extra workbook copies under the ignored private/ directory.')
            files = git('ls-files', '--stage', '--', name).splitlines()
            if len(files) != 1 or files[0].split(b' ', 1)[0] != b'100644':
                raise ValueError('Expected a regular workbook file.')
            content = git('show', f':{name}')
            with TemporaryDirectory(prefix='retirement-workbook-check-') as directory:
                staged = Path(directory) / Path(name).name
                staged.write_bytes(content)
                if name == TEMPLATE:
                    check_release_package(staged)
                    audit_package(staged, template=True)
                    with Workbook(staged) as workbook:
                        audit_fixture(workbook)
                    if sha256(content).hexdigest() != TEMPLATE_SHA256:
                        raise ValueError('The audited build template differs from its approved checksum.')
                else:
                    check_sample_workbook(staged)
            checked += 1
        except (AssertionError, BadZipFile, ElementTree.ParseError, KeyError, ValueError) as exc:
            print(f'{name}: {exc}', file=sys.stderr)
            return 1
    if tracked:
        print(f'Verified {checked} tracked workbook files.')
    return 0


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--tracked', action='store_true',
                      help='Audit every workbook in the Git index, including unchanged files.')
    mode.add_argument('--california-candidate', type=Path, metavar='WORKBOOK',
                      help='Audit a fictional v2 candidate and print its digests.')
    args = parser.parse_args()
    if args.california_candidate is not None:
        raise SystemExit(audit_candidate_file(args.california_candidate))
    raise SystemExit(main(tracked=args.tracked))
