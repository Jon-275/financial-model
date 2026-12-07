"""Stage, audit and assemble the native Mac evidence for a six-state release."""

from argparse import ArgumentParser
from decimal import Decimal, ROUND_DOWN
from json import loads
from math import isfinite
from pathlib import Path
import re
from shutil import copyfile
from subprocess import Popen, PIPE, STDOUT
from tempfile import NamedTemporaryFile, TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree
from openpyxl.formula.tokenizer import Tokenizer
from openpyxl.formula.translate import Translator

from check_workbook_commit import check_native_package, risk_snapshot_digest
from desktop_benchmark import digest, read_json, write_json
from desktop_evidence import vba_identity
import input_order
from multi_state_native_acceptance import _completed_batch
from native_excel_acceptance import positions, same_saved_value
from risk_engine.paths import TrialOutcome
from risk_engine.report import _representative_trials
from six_state_workbook_acceptance import verify as verify_active_workbook
from workbook_privacy import audit_package
import workbook_metadata
from xlsx_read import Cell, Workbook, q, scan_errors, sheet_parts
from xlsx_values import write_values


STATES = ('CA', 'FL', 'TX', 'KS', 'OR', 'MO')
STATE_NAMES = dict(zip(STATES, ('California', 'Florida', 'Texas', 'Kansas', 'Oregon', 'Missouri'), strict=True))
FILINGS = ('Single', 'Joint')
CASES = tuple(f'{state.lower()}-{filing.lower()}' for state in STATES for filing in FILINGS)
SCHEMA = 'SixStateReleaseEvidence/v1'
SHARED_FIXTURE_MODE = 'shared-state-v1'
SHARED_BASE_YEARS = 43
SHARED_MARKET_TAPES = ('return_tape_sha256', 'inflation_tape_sha256')
SHARED_ASSETS = (
    (.06, .16, 0, .015), (.055, .18, 0, .018), (.04, .07, .025, 0),
    (.025, .005, .025, 0), (.05, .12, .005, .01),
)
SHARED_PROFILE_WEIGHTS = (
    (.45, .25, .25, .05, 0), (.35, .20, .35, .10, 0), (.25, .15, .35, .25, 0),
)
SHARED_STRESS_RETURNS = (-.20, -.18, -.16, -.14, -.12, -.10, -.08, -.06, -.04, -.02, 0, .03, .06)
PAIRS = 1000
STRESSES = 33
OUTCOMES = 2 * PAIRS + STRESSES
EDITOR_SHEETS = ('Plan Inputs', 'Inputs', 'State Details', 'Asset_Allocation', 'Risk_Settings',
                 'Income_Targeting', 'Summary', 'Tax_Tables')
PUBLISHED_REPORT_SHEETS = (*EDITOR_SHEETS, 'Report_Data')
SIMPLE_SHEET = re.compile(r"^'([A-Za-z_][A-Za-z0-9_.]*)'(?=!)")
METADATA_PARTS = ('xl/workbook.xml', 'docProps/app.xml', '[Content_Types].xml', 'xl/_rels/workbook.xml.rels')


def case_route(name: str) -> tuple[str, str]:
    """Map the short evidence directory name to workbook-facing values."""
    state, filing = name.split('-')
    return state.upper(), filing.title()


def validate_spec(spec: dict) -> None:
    """Require exact scope and executable verifier recipes from the release operator."""
    if not isinstance(spec, dict) or set(spec) - {'fixture_mode'} != {'candidate_sha256', 'seed', 'cases'}:
        raise ValueError('Supply the reviewed candidate SHA-256, common seed and cases.')
    if 'fixture_mode' in spec and spec['fixture_mode'] != SHARED_FIXTURE_MODE:
        raise ValueError('Use the recognized shared-state fixture mode.')
    sha, seed, cases = (spec[key] for key in ('candidate_sha256', 'seed', 'cases'))
    if (not isinstance(sha, str) or not re.fullmatch(r'[a-f0-9]{64}', sha)
            or type(seed) is not int or not 0 <= seed < 2**32):
        raise ValueError('Use a reviewed candidate SHA-256 and a valid native seed.')
    if not isinstance(cases, dict) or set(cases) != set(CASES):
        raise ValueError('Supply all 12 state and filing combinations.')
    for name, case in cases.items():
        if not isinstance(case, dict) or not set(case) <= {'slot', 'verify', 'overrides'}:
            raise ValueError(f'{name}: provide a slot, verifier and optional literal overrides.')
        slot, verify = case.get('slot'), case.get('verify')
        if type(slot) is not int or slot not in (1, 2, 3):
            raise ValueError(f'{name}: select one of the three scenario slots.')
        if (not isinstance(verify, list) or not verify
                or not all(isinstance(arg, str) and arg for arg in verify)
                or verify.count('{saved}') != 1 or verify[0] in ('{saved}', '{input}', '{bundle}')):
            raise ValueError(f'{name}: provide an independent verifier command with one {{saved}} argument.')
        case_inputs(spec['seed'], name, case)


def case_inputs(seed: int, name: str, case: dict) -> dict[str, dict]:
    """Allow only fixture inputs and pin the actual active route and run settings."""
    stated = case.get('overrides', {})
    allowed = {'Inputs', 'Plan Inputs', 'Asset_Allocation', 'Risk_Settings', 'Risk_Trials', 'State Details'}
    if (not isinstance(stated, dict) or not set(stated) <= allowed
            or not all(isinstance(cells, dict) for cells in stated.values())):
        raise ValueError(f'{name}: use literal editor and market fixture overrides.')
    values = input_order.route_entries(stated, ordered=True)
    if 'Inputs' in values:
        raise ValueError(f'{name}: use an editable Plan Inputs address.')
    if set(values.get('Plan Inputs', {})) - set(input_order.ENTRIES.values()):
        raise ValueError(f'{name}: use an editable Plan Inputs address.')
    if set(values.get('Risk_Trials', {})) - {'B3'}:
        raise ValueError(f'{name}: only the original trial selector may be staged on Risk_Trials.')
    values = {tab: dict(cells) for tab, cells in values.items()}
    column = 'DEF'[case['slot'] - 1]
    state, filing = case_route(name)
    fixed = {
        'Plan Inputs': {'B4': case['slot'], input_order.ENTRIES[f'{column}136']: state,
                        input_order.ENTRIES[f'{column}137']: filing},
        'Risk_Settings': {'B29': PAIRS, 'B30': seed},
    }
    for tab, controls in fixed.items():
        entries = values.setdefault(tab, {})
        for address, expected in controls.items():
            if address in entries and entries[address] != expected:
                raise ValueError(f'{name}: {tab}!{address} conflicts with the case identity.')
        entries.update(controls)
    return values


def _fixture_value(cell: Cell) -> tuple[str, object]:
    """Compare decoded text regardless of its Excel storage representation."""
    if cell.formula is not None:
        return 'formula', cell.formula
    kind = 'text' if cell.data_type in ('s', 'inlineStr', 'str') else cell.data_type
    return kind, cell.value


def shared_household_cells(book: Workbook, slot: int) -> dict[tuple[str, str], tuple[str, object]]:
    """Read the effective common cells with a slot-independent comparison key."""
    column = 'DEF'[slot - 1]
    plan = book['Plan Inputs']
    cells = {}
    for logical, physical in input_order.ENTRIES.items():
        if logical[0] in 'DEF':
            if logical[0] != column or logical[1:] in ('7', '136', '137'):
                continue
            key = 'scenario-' + logical[1:]
        elif logical == 'B4':
            continue
        else:
            key = logical
        cell = plan[physical]
        if cell.formula is not None or cell.data_type == 'e':
            raise ValueError(f'Plan Inputs!{physical} must be a literal household value.')
        row = int(logical[1:])
        optional_blank = 75 <= row <= 82 or 138 <= row <= 141
        fact = ('blank', None) if optional_blank and cell.value in (None, '') else _fixture_value(cell)
        cells[('Plan Inputs', key)] = (physical, fact)
    for sheet in ('Asset_Allocation', 'Risk_Settings'):
        for row in book[sheet].iter_rows():
            for cell in row:
                cells[(sheet, cell.coordinate)] = (cell.coordinate, _fixture_value(cell))
    selector = book['Risk_Trials']['B3']
    cells[('Risk_Trials', 'B3')] = ('B3', _fixture_value(selector))
    return cells


def _ordinary_controls(profile: str, column: str) -> dict[str, dict[str, int | float | None]]:
    """Pin common workbook controls. The independent audit must verify owner and state facts."""
    household = {
        8: 62, 10: 67, 13: .03, 14: .02, 15: 1, 16: 2, 28: 1, 29: 2015, 31: 0, 34: 0,
        38: 12000, 39: 2030, 40: 5, 41: .04, 45: 68, 46: 0, 47: 0, 48: 1, 52: 0,
        53: 105, 54: 999, 58: 999, 59: 0, 60: 0, 61: .20, 67: 75, 68: 0, 93: 0, 94: 0, 95: 126, 96: 126,
        97: 1, 98: 1, 101: 0, 116: 0, 117: 0, 122: -1, 123: -1, 127: 0, 128: 0,
    }
    if profile == 'Joint':
        household.update({
            9: 60, 11: 2, 12: 150000, 25: 140000, 26: 240000, 27: 60000, 30: 50000,
            32: 9000, 33: 3200, 35: 6000, 36: 76000, 37: 84000, 42: 14000, 43: 12000,
            44: 48000, 51: 100000, 90: .7, 91: .6, 92: 2015, 126: .6,
        })
    else:
        household.update({
            11: 1, 12: 96000, 25: 80000, 26: 110000, 27: 26000, 30: 18000,
            32: 6000, 33: 2000, 35: 3000, 36: 52000, 37: 54000, 42: 8000, 43: 6000,
            44: 30000, 51: 60000, 90: 1, 91: 1, 126: 1,
        })
    return {
        'Plan Inputs': input_order.fixture_entries({
            'B130': 2026, 'B131': 0, 'B132': .02,
            **{f'{column}{row}': value for row, value in household.items()},
            **{f'{column}{row}': None for row in (138, 139, 140, 141)},
            **{f'{letter}{row}': None for row in range(75, 83) for letter in 'ABC'},
        }),
        'Asset_Allocation': {
            **{f'{letter}{row}': value for row, values in enumerate(SHARED_ASSETS, 6)
               for letter, value in zip('BCDE', values, strict=True)},
            **{f'{letter}{16 + row}': int(row == index)
               for row in range(5) for index, letter in enumerate('BCDEF')},
            **{f'{letter}{row}': weight for first, weights in zip((26, 35, 44), SHARED_PROFILE_WEIGHTS, strict=True)
               for row, weight in enumerate(weights, first) for letter in 'BCDE'},
        },
        'Risk_Settings': {
            'B5': 5, 'B6': .8, 'B7': .15, 'B8': .3, 'B9': 1,
            **{f'B{row}': value for row, value in enumerate(SHARED_STRESS_RETURNS, 14)},
            'B29': PAIRS, 'B30': 2026, 'B31': 1, 'B32': 1, 'B33': .015,
            'B34': .5, 'B35': -.02, 'B36': .1,
        },
    }


def verify_shared_households(bundle: Path, spec: dict) -> None:
    """Require frozen common assumptions and matching effective controls across states."""
    plans = {}
    market = None
    for name in CASES:
        _, profile = case_route(name)
        slot = spec['cases'][name]['slot']
        column = 'DEF'[slot - 1]
        with Workbook(bundle / name / 'input.xlsm') as book:
            for sheet, expectations in _ordinary_controls(profile, column).items():
                for address, expected in expectations.items():
                    cell = book[sheet][address]
                    valid = (cell.value in (None, '') if expected is None
                             else type(cell.value) in (int, float) and cell.value == expected)
                    if cell.formula is not None or not valid:
                        raise ValueError(f'{name}: {sheet}!{address} differs from the approved ordinary matrix.')
            cells = shared_household_cells(book, slot)
        common_plan = {key: fact for key, fact in cells.items() if key[0] == 'Plan Inputs'}
        common_market = {key: fact for key, fact in cells.items() if key[0] != 'Plan Inputs'}
        if market is None:
            market = common_market
        references = (plans.setdefault(profile, common_plan), market)
        for current, reference in zip((common_plan, common_market), references, strict=True):
            for key in sorted(current.keys() | reference.keys()):
                address, value = current.get(key, (key[1], None))
                if value != reference.get(key, (address, None))[1]:
                    raise ValueError(f'{name}: {key[0]}!{address} differs from the matched {profile} matrix.')


def verify_shared_editor(candidate: Path, spec: dict) -> None:
    """Allow the fixture writer to change only editable controls on the shared package."""
    from shared_state_editable_layout import verify_layout

    verify_layout(candidate)
    proposed = {name: case_inputs(spec['seed'], name, case) for name, case in spec['cases'].items()}
    sheets = {sheet for entries in proposed.values() for sheet, values in entries.items() if values}
    editable = {}
    with ZipFile(candidate) as archive:
        parts = sheet_parts(archive)
        formats = etree.fromstring(archive.read('xl/styles.xml')).find(q('cellXfs'))
        if formats is None:
            raise ValueError('The candidate needs its original editor formats.')
        unlocked = {str(index) for index, style in enumerate(formats)
                    if style.get('applyProtection') in ('true', '1')
                    and (protection := style.find(q('protection'))) is not None
                    and protection.get('locked') in ('false', '0')}
        for sheet in sheets:
            if sheet not in parts:
                raise ValueError(f'The candidate does not have the {sheet} editor.')
            root = etree.fromstring(archive.read(parts[sheet]))
            editable[sheet] = {cell.get('r') for cell in root.iter(q('c'))
                               if cell.find(q('f')) is None and cell.get('s', '0') in unlocked}
    for name, entries in proposed.items():
        for sheet, values in entries.items():
            if blocked := values.keys() - editable.get(sheet, set()):
                address = min(blocked)
                raise ValueError(f'{name}: {sheet}!{address} is not an editable literal input.')


def equal_package(first: Path, second: Path) -> bool:
    """Compare every uncompressed package member without container timestamps."""
    with ZipFile(first) as left, ZipFile(second) as right:
        names = set(left.namelist())
        return (names == set(right.namelist()) and len(names) == len(left.infolist()) == len(right.infolist())
                and all(left.read(name) == right.read(name) for name in names))


def candidate_and_spec(bundle: Path) -> tuple[Path, dict]:
    """Return the original workbook and check it against the copied spec."""
    candidate = bundle / 'candidate.xlsm'
    spec = read_json(bundle / 'spec.json')
    validate_spec(spec)
    if digest(candidate) != spec['candidate_sha256']:
        raise ValueError('The bundle candidate differs from its reviewed input.')
    return candidate, spec


def stage(candidate: Path, spec_file: Path, bundle: Path) -> None:
    """Derive each disposable input from a single exact macro-enabled build."""
    spec = read_json(spec_file)
    validate_spec(spec)
    if candidate.suffix != '.xlsm' or digest(candidate) != spec['candidate_sha256']:
        raise ValueError('Use the exact reviewed macro-enabled workbook candidate.')
    check_native_package(candidate)
    if spec.get('fixture_mode') == SHARED_FIXTURE_MODE:
        verify_shared_editor(candidate, spec)
    if bundle.exists() or bundle.is_symlink():
        raise ValueError('Use a new qualification bundle path.')
    with TemporaryDirectory(dir=bundle.parent) as temporary:
        staged = Path(temporary) / bundle.name
        staged.mkdir()
        copyfile(candidate, staged / 'candidate.xlsm')
        write_json(staged / 'spec.json', spec)
        for name in CASES:
            directory = staged / name
            directory.mkdir()
            write_values(staged / 'candidate.xlsm', directory / 'input.xlsm',
                         case_inputs(spec['seed'], name, spec['cases'][name]))
        candidate_and_spec(staged)
        if spec.get('fixture_mode') == SHARED_FIXTURE_MODE:
            verify_shared_households(staged, spec)
        staged.rename(bundle)


def verified_fixture(bundle: Path, name: str) -> tuple[Path, dict]:
    """Check the exact tested inputs before running any workbook macro."""
    source, spec = candidate_and_spec(bundle)
    if spec.get('fixture_mode') == SHARED_FIXTURE_MODE:
        verify_shared_editor(source, spec)
        verify_shared_households(bundle, spec)
    fixture = bundle / name / 'input.xlsm'
    case = spec['cases'][name]
    with TemporaryDirectory() as temporary:
        recreated = Path(temporary) / fixture.name
        write_values(source, recreated, case_inputs(spec['seed'], name, case))
        if not equal_package(fixture, recreated):
            raise ValueError(f'{name}: the native fixture differs from the approved candidate and literal overlays.')
    return fixture, spec


def observations(before: str, reopened: str, name: str, slot: int, seed: int, ranked: tuple[int, ...]) -> None:
    """Verify before-close and reopened observations against the saved result."""
    if before != reopened:
        raise ValueError(f'{name}: the reopen observation differs from the saved Excel session.')
    state, filing = case_route(name)
    expected = (slot, state, filing, PAIRS, seed, 'current', 'complete', OUTCOMES, *ranked)
    if reopened.splitlines() != list(map(str, expected)):
        raise ValueError(f'{name}: the native observations differ from the requested completed capture.')


def independent_result(output: str, *, shared: bool = False) -> dict:
    """Require a machine-readable result covering all paths after financial comparison."""
    lines = output.strip().splitlines()
    try:
        result = loads(lines[-1]) if lines else {}
    except ValueError:
        result = {}
    if (not isinstance(result, dict)
            or any(type(result.get(key)) is not int or result[key] != count
                   for key, count in (('outcomes', OUTCOMES), ('ranked_histories', 3)))
            or type(result.get('compared_fields')) is not int or result['compared_fields'] <= 0):
        raise ValueError('Independent verification must report 2,033 outcomes, three ranked histories and compared fields.')
    if shared and (type(result.get('base_years')) is not int or result['base_years'] != SHARED_BASE_YEARS
                   or type(result.get('base_compared_fields')) is not int
                   or result['base_compared_fields'] < SHARED_BASE_YEARS):
        raise ValueError('Independent verification must cover all 43 years of the shared base projection.')
    if shared and any(not isinstance(result.get(key), str) or not re.fullmatch(r'[a-f0-9]{64}', result[key])
                      for key in SHARED_MARKET_TAPES):
        raise ValueError('Independent verification must identify the compared return and inflation tapes.')
    return result


def worksheet_formulas(archive: ZipFile, part: str) -> dict[str, tuple[str, str | None, str]]:
    """Expand shared formula groups and omit the serialized formula caches."""
    root = etree.fromstring(archive.read(part), etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True))
    shared: dict[str, Translator] = {}
    result = {}
    for cell in root.iter(q('c')):
        formula = cell.find(q('f'))
        if formula is None:
            continue
        address, kind, text = cell.get('r'), formula.get('t', 'normal'), formula.text or ''
        if kind == 'shared':
            group = formula.get('si')
            if text:
                shared[group] = Translator('=' + text, origin=address)
            else:
                text = shared[group].translate_formula(dest=address)[1:]
            kind = 'normal'
        result[address] = kind, formula.get('ref') if kind != 'normal' else None, text
    return result


def formula_tokens(formula: str) -> tuple[tuple[str, str, str], ...]:
    """Allow Excel's optional sheet quotes while preserving text literals."""
    result = []
    for token in Tokenizer('=' + formula).items:
        value = token.value
        if token.type == 'OPERAND' and token.subtype == 'RANGE':
            value = SIMPLE_SHEET.sub(r'\1', value)
        result.append((token.type, token.subtype, value))
    return tuple(result)


def same_formula(before: str, after: str) -> bool:
    """Allow Mac Excel's observed rounding or truncation of long numeric literals."""
    first, second = formula_tokens(before), formula_tokens(after)
    if len(first) != len(second):
        return False
    for a, b in zip(first, second, strict=True):
        if a == b:
            continue
        if a[:2] != ('OPERAND', 'NUMBER') or b[:2] != a[:2]:
            return False
        original, saved = Decimal(a[2]), Decimal(b[2])
        precision = Decimal(1).scaleb(original.adjusted() - 14)
        if original.quantize(precision, rounding=ROUND_DOWN) != saved and not same_saved_value(float(original), float(saved)):
            return False
    return True


def verify_workbook_contents(source: Path, saved: Path) -> None:
    """Reject changes to worksheet definitions and editor literals beyond a native save."""
    with ZipFile(source) as before, ZipFile(saved) as after:
        left, right = sheet_parts(before), sheet_parts(after)
        if left.keys() != right.keys():
            raise ValueError('The reopened workbook has a different worksheet set.')
        for name, part in left.items():
            original = worksheet_formulas(before, part)
            reopened = worksheet_formulas(after, right[name])
            for address in original.keys() | reopened.keys():
                a, b = original.get(address), reopened.get(address)
                if a == b:
                    continue
                if a is None or b is None or a[:2] != b[:2] or not same_formula(a[2], b[2]):
                    raise ValueError(f'The reopened workbook changed the formula at {name}!{address}.')
    with Workbook(source) as before, Workbook(saved) as after:
        for name in (*EDITOR_SHEETS, 'Risk_Trials'):
            first, second = before[name], after[name]
            literals = {'B3'} if name == 'Risk_Trials' else {
                cell.coordinate for sheet in (first, second) for row in sheet.iter_rows() for cell in row
                if cell.formula is None and cell.value not in (None, '')
            }
            for address in literals - ({'A44'} if name == 'Risk_Settings' else set()):
                a, b = first[address].value, second[address].value
                if not (a in (None, '') and b in (None, '')) and not same_saved_value(a, b):
                    raise ValueError(f'The reopened workbook changed an editor value at {name}!{address}.')


def verify_batch(source: Path, saved: Path, state: str, filing: str, slot: int, seed: int,
                 *, fixture_inputs: dict[str, dict] | None = None) -> tuple[int, ...]:
    """Verify exact state, current outcome IDs, context and three ranked rows."""
    if vba_identity(source) != vba_identity(saved):
        raise ValueError('The reopened workbook differs from the candidate runner source or libraries.')
    verify_workbook_contents(source, saved)
    with Workbook(source) as before, Workbook(saved) as book:
        scan_errors(book)
        schema = before['Risk_Data']['Z2'].value
        batch = _completed_batch(saved, schema=schema)
        inputs, data = book['Inputs'], book['Risk_Data']
        if (inputs['B136'].value, inputs['B137'].value, inputs['B4'].value,
                book['Plan Inputs']['B4'].value, batch.count, batch.seed) != (state, filing, slot, slot, PAIRS, seed):
            raise ValueError('The completed workbook uses a different state, profile, slot or market setup.')
        column = 'DEF'[slot - 1]
        controls = {
            'Plan Inputs': {'B4': slot, input_order.ENTRIES[f'{column}136']: state,
                            input_order.ENTRIES[f'{column}137']: filing},
            'Risk_Settings': {'B29': PAIRS, 'B30': seed},
        }
        for tab, values in controls.items():
            for address, expected in values.items():
                cell = book[tab][address]
                if cell.formula is not None or type(cell.value) is not type(expected) or cell.value != expected:
                    raise ValueError(f'{tab}!{address} does not contain the required literal fixture input.')
        for tab, values in (fixture_inputs or {}).items():
            for address, expected in values.items():
                cell = book[tab][address]
                matches = cell.value in (None, '') if expected in (None, '') else same_saved_value(expected, cell.value)
                if cell.formula is not None or not matches:
                    raise ValueError(f'{tab}!{address} differs from an approved scenario fixture input.')
        old, stamp = before['Risk_Data']['Z7'].value, data['Z7'].value
        if old not in (None, '') and (type(old) not in (int, float) or not isfinite(old) or stamp <= old):
            raise ValueError('The reopened workbook needs a new completed native batch.')
        if book['Market_Paths']['AL3'].value != 'OK':
            raise ValueError('The reopened workbook has no admitted route.')
        rows, trial_sheet = positions(book), book['Risk_Trials']
        fixed = [TrialOutcome(code, trial_sheet[f'E{rows[code]}'].value,
                              trial_sheet[f'G{rows[code]}'].value, trial_sheet[f'F{rows[code]}'].value)
                 for code in range(1, PAIRS + 1)]
        ranked = tuple(code for _, _, code in _representative_trials(fixed))
        if tuple(book['Funding_Path_Data'][f'A{row}'].value for row in range(8, 11)) != ranked:
            raise ValueError('A stored funding history does not match its fixed-path rank.')
        return ranked


def run_comparison(bundle: Path, directory: Path, recipe: list[str], log: Path, *, shared: bool = False) -> dict:
    """Capture a reviewed verifier's actual exit code and complete output."""
    arguments = {'{saved}': str(directory / 'reopened.xlsm'), '{input}': str(directory / 'input.xlsm'),
                 '{bundle}': str(bundle)}
    with NamedTemporaryFile(mode='w', encoding='utf-8', dir=directory, prefix='financial-attempt-',
                            suffix='.txt', delete=False) as transcript:
        attempt = Path(transcript.name)
        with Popen([arguments.get(arg, arg) for arg in recipe], stdout=PIPE, stderr=STDOUT,
                   text=True, errors='replace') as verifier:
            assert verifier.stdout is not None
            for line in verifier.stdout:
                print(line, end='', flush=True)
                transcript.write(line)
                transcript.flush()
            if verifier.wait() != 0:
                raise ValueError(f'The independent financial comparison failed. See {attempt.name}.')
    result = independent_result(attempt.read_text(encoding='utf-8'), shared=shared)
    log.hardlink_to(attempt)
    attempt.unlink()
    return result


def audit(bundle: Path, name: str) -> dict:
    """Bind one physical native capture and its comparison to the common candidate."""
    bundle = bundle.resolve()
    fixture, spec = verified_fixture(bundle, name)
    directory = bundle / name
    saved = directory / 'reopened.xlsm'
    if (directory / 'evidence.json').exists() or (directory / 'financial-audit.txt').exists():
        raise ValueError(f'{name} already has a recorded independent audit.')
    case, seed = spec['cases'][name], spec['seed']
    native = read_json(directory / 'native.json')
    if native.get('input_sha256') != digest(fixture) or native.get('saved_sha256') != digest(saved):
        raise ValueError(f'{name}: the native session receipt does not identify these workbook bytes.')
    timing = native.get('seconds')
    if type(timing) not in (int, float) or not isfinite(timing) or timing <= 0 or not native.get('excel_build'):
        raise ValueError(f'{name}: record the real Mac Excel build and elapsed run time.')
    before, reopened = (directory / evidence for evidence in ('before.txt', 'reopened.txt'))
    ranked = verify_batch(fixture, saved, *case_route(name), case['slot'], seed,
                          fixture_inputs=case_inputs(seed, name, case))
    observations(before.read_text(encoding='utf-8'), reopened.read_text(encoding='utf-8'),
                 name, case['slot'], seed, ranked)
    log = directory / 'financial-audit.txt'
    finance = run_comparison(bundle, directory, case['verify'], log, shared=spec.get('fixture_mode') == SHARED_FIXTURE_MODE)
    evidence = {'case': name, 'candidate_sha256': spec['candidate_sha256'], 'slot': case['slot'],
                'pairs': PAIRS, 'seed': seed, 'stresses': STRESSES, 'outcomes': OUTCOMES,
                'ranked_ids': list(ranked), 'seconds': timing, 'excel_build': native['excel_build'],
                'independent': finance, 'spec_sha256': digest(bundle / 'spec.json'),
                'artifact_sha256': {path.name: digest(path) for path in
                                    (fixture, saved, before, reopened, log, directory / 'native.json')}}
    write_json(directory / 'evidence.json', evidence)
    return evidence


def report_match(example: Path, workbook: Path) -> None:
    """Allow privacy cleanup while requiring the exact verified report and capture values."""
    audit_package(workbook)
    check_native_package(workbook)
    if vba_identity(example) != vba_identity(workbook):
        raise ValueError('The release workbook has a different runner from the qualified example.')
    with Workbook(example) as before, Workbook(workbook) as after:
        if risk_snapshot_digest(before) != risk_snapshot_digest(after):
            raise ValueError('The release workbook has a different saved market batch from the qualified example.')
        for sheet in PUBLISHED_REPORT_SHEETS:
            if before[sheet].rows != after[sheet].rows:
                raise ValueError(f'The release workbook changed {sheet} from the qualified example.')
    with ZipFile(example) as before, ZipFile(workbook) as after:
        if before.read('xl/styles.xml') != after.read('xl/styles.xml'):
            raise ValueError('The release workbook changed its cell styles or locks.')
        left, right = sheet_parts(before), sheet_parts(after)
        for name in EDITOR_SHEETS:
            left_controls, left_styles = editor_controls(before, left[name])
            right_controls, right_styles = editor_controls(after, right[name])
            if left_controls != right_controls:
                raise ValueError(f'The release workbook changed the protection or validation on {name}.')
            if left_styles != right_styles:
                raise ValueError(f'The release workbook changed the style assignments on {name}.')


def editor_controls(archive: ZipFile, part: str) -> tuple[tuple[bytes, ...], dict[str, tuple]]:
    """Read editor protection, dropdowns, and style references including blank cells."""
    root = etree.fromstring(archive.read(part))
    control_elements = {q('sheetProtection'), q('dataValidations')}
    controls = tuple(etree.tostring(node, method='c14n', exclusive=True)
                     for node in root if node.tag in control_elements)
    data = root.find(q('sheetData'))
    styles = {
        'cells': tuple((cell.get('r'), cell.get('s'))
                       for cell in data.iter(q('c')) if 's' in cell.attrib),
        'rows': tuple((row.get('r'), row.get('s'), row.get('customFormat'))
                      for row in data.iter(q('row')) if 's' in row.attrib),
        'columns': tuple((col.get('min'), col.get('max'), col.get('style'))
                         for col in root.iter(q('col')) if 'style' in col.attrib),
    }
    return controls, styles


def checked_matrix(bundle: Path) -> tuple[dict, list[dict]]:
    """Require all 12 current receipts with their exact supporting files."""
    candidate, spec = candidate_and_spec(bundle)
    shared = spec.get('fixture_mode') == SHARED_FIXTURE_MODE
    if shared:
        verify_shared_editor(candidate, spec)
        verify_shared_households(bundle, spec)
    spec_sha = digest(bundle / 'spec.json')
    records = []
    for name in CASES:
        directory = bundle / name
        path = directory / 'evidence.json'
        if not path.is_file():
            raise ValueError(f'The six-state matrix is incomplete. Missing audited case {name}.')
        receipt = read_json(path)
        expected = {'case': name, 'candidate_sha256': spec['candidate_sha256'], 'spec_sha256': spec_sha,
                    'seed': spec['seed'], 'slot': spec['cases'][name]['slot'], 'pairs': PAIRS,
                    'stresses': STRESSES, 'outcomes': OUTCOMES}
        if any(receipt.get(key) != value for key, value in expected.items()):
            raise ValueError(f'{name}: the audit receipt differs from the approved matrix.')
        artifacts = receipt.get('artifact_sha256', {})
        if (set(artifacts) != {'input.xlsm', 'reopened.xlsm', 'before.txt', 'reopened.txt',
                               'financial-audit.txt', 'native.json'}
                or any(digest(directory / file) != sha for file, sha in artifacts.items())):
            raise ValueError(f'{name}: an audited artifact differs from the recorded bytes.')
        financial = independent_result((directory / 'financial-audit.txt').read_text(encoding='utf-8'), shared=shared)
        if receipt.get('independent') != financial:
            raise ValueError(f'{name}: the audit receipt differs from the independent comparison output.')
        if shared:
            case = spec['cases'][name]
            fixture, saved = directory / 'input.xlsm', directory / 'reopened.xlsm'
            ranked = verify_batch(fixture, saved, *case_route(name), case['slot'], spec['seed'],
                                  fixture_inputs=case_inputs(spec['seed'], name, case))
            before, reopened = (directory / file for file in ('before.txt', 'reopened.txt'))
            observations(before.read_text(encoding='utf-8'), reopened.read_text(encoding='utf-8'),
                         name, case['slot'], spec['seed'], ranked)
            if receipt.get('ranked_ids') != list(ranked):
                raise ValueError(f'{name}: the audit receipt differs from the verified ranked histories.')
        records.append(receipt)
    if (len({r['excel_build'] for r in records}) != 1
            or len({r['artifact_sha256']['reopened.xlsm'] for r in records}) != len(CASES)):
        raise ValueError('Use one exact Mac Excel build and separate reopened files for all twelve cases.')
    if shared:
        for profile in FILINGS:
            for tape in SHARED_MARKET_TAPES:
                hashes = {record['independent'][tape] for record in records if case_route(record['case'])[1] == profile}
                if len(hashes) != 1:
                    raise ValueError(f'The {profile} state cases used different {tape.removesuffix("_sha256").replace("_", " ")}s.')
    return spec, records


def qualified_report_source(bundle: Path, example: str, workbook: Path) -> str:
    """Verify the full matrix and return the report scope from the qualified example."""
    if example not in CASES:
        raise ValueError('Select an example from the six-state evidence matrix.')
    checked_matrix(bundle)
    match_recorded_report(bundle, example, workbook)
    state, filing = case_route(example)
    profile = 'Single filer' if filing == 'Single' else 'Joint filers'
    if state in ('FL', 'TX'):
        residents = 'resident' if filing == 'Single' else 'residents'
        return f'{profile} · US federal taxes · {STATE_NAMES[state]} {residents}'
    return f'{profile} · US federal and {STATE_NAMES[state]} taxes'


def match_recorded_report(bundle: Path, example: str, workbook: Path) -> None:
    """Bind the report to the audited native save and any subsequent metadata cleanup."""
    reopened = bundle / example / 'reopened.xlsm'
    source_sha, release_sha = digest(reopened), digest(workbook)
    if source_sha != release_sha:
        receipt = read_json(bundle / 'report-workbook.json')
        expected = {'case': example, 'reopened_sha256': source_sha, 'workbook_sha256': release_sha}
        if receipt != expected:
            raise ValueError('The release workbook must match the recorded cleaned and verified example.')
    report_match(reopened, workbook)


def clean_qualified_example(candidate: Path, source: Path, cleaned: Path, example: str) -> None:
    """Clean one audited sample and restore its exact source-built VBA project."""
    from package_macro import retirement_publication_project

    with Workbook(candidate) as reviewed:
        identity = reviewed['Risk_Data']['Z13']
        source_sha256 = identity.value
        if identity.formula is not None or not isinstance(source_sha256, str):
            raise ValueError('The reviewed candidate needs its literal source SHA-256.')
    project = retirement_publication_project(candidate, source, source_sha256)
    with ZipFile(source) as original:
        metadata = {name: etree.fromstring(original.read(name)) for name in METADATA_PARTS}
        changes = {'xl/vbaProject.bin': project}
        removed = workbook_metadata.clean_metadata(original, *metadata.values(), changes)
        workbook_metadata.compact_shared_strings(original, sheet_parts(original).values(), changes)
        changes.update({name: workbook_metadata._pack(tree) for name, tree in metadata.items()})
        with ZipFile(cleaned, 'x', ZIP_DEFLATED, compresslevel=5) as saved:
            for item in original.infolist():
                if item.filename not in removed:
                    saved.writestr(item, changes.get(item.filename, original.read(item)))
    verify_active_workbook(cleaned, source_sha256, example)
    report_match(source, cleaned)


def report_workbook(bundle: Path, example: str, output: Path) -> None:
    """Prepare a checked sample only after the complete matrix has been verified."""
    if example not in CASES:
        raise ValueError('Select an example from the six-state evidence matrix.')
    if output.suffix != '.xlsm' or output.exists() or output.is_symlink():
        raise ValueError('Use a new .xlsm release workbook path.')
    record = bundle / 'report-workbook.json'
    if record.exists() or record.is_symlink():
        raise ValueError('A report workbook is already recorded for this qualification bundle.')
    spec, records = checked_matrix(bundle)
    candidate = bundle / 'candidate.xlsm'
    source = bundle / example / 'reopened.xlsm'
    approved_save = next(row['artifact_sha256']['reopened.xlsm'] for row in records if row['case'] == example)
    with TemporaryDirectory(dir=output.parent) as scratch, TemporaryDirectory(dir=bundle) as receipts:
        cleaned = Path(scratch) / 'cleaned.xlsm'
        clean_qualified_example(candidate, source, cleaned, example)
        if digest(source) != approved_save or digest(candidate) != spec['candidate_sha256']:
            raise ValueError('The native save or candidate changed during release cleanup.')
        evidence = {'case': example, 'reopened_sha256': approved_save, 'workbook_sha256': digest(cleaned)}
        pending = Path(receipts) / record.name
        write_json(pending, evidence)
        output.hardlink_to(cleaned)
        try:
            record.hardlink_to(pending)
        except OSError:
            if output.exists() and output.samefile(cleaned):
                output.unlink()
            raise


def assemble(bundle: Path, workbook: Path, pdf: Path, example: str) -> dict:
    """Qualify the pair only after proving the complete same-candidate Mac matrix."""
    from example_pdf_acceptance import check

    spec, records = checked_matrix(bundle)
    match_recorded_report(bundle, example, workbook)
    check(workbook, pdf)
    result = {'schema': SCHEMA, 'candidate_sha256': spec['candidate_sha256'], 'example': example,
              'reconciled_runs': len(records), 'windows': 'unverified', 'mac_excel_build': records[0]['excel_build'],
              'workbook_sha256': digest(workbook), 'pdf_sha256': digest(pdf), 'cases': records}
    write_json(bundle / 'release-evidence.json', result)
    return result


def main() -> None:
    """Run a single stage, native evidence audit or release-assembly check."""
    parser = ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    prepare = sub.add_parser('stage')
    prepare.add_argument('candidate', type=Path)
    prepare.add_argument('spec', type=Path)
    prepare.add_argument('bundle', type=Path)
    ready = sub.add_parser('ready')
    ready.add_argument('bundle', type=Path)
    ready.add_argument('case', choices=CASES)
    verify = sub.add_parser('audit')
    verify.add_argument('bundle', type=Path)
    verify.add_argument('case', choices=CASES)
    matrix = sub.add_parser('verify-matrix')
    matrix.add_argument('bundle', type=Path)
    report = sub.add_parser('report-workbook')
    report.add_argument('bundle', type=Path)
    report.add_argument('case', choices=CASES)
    report.add_argument('output', type=Path)
    complete = sub.add_parser('assemble')
    complete.add_argument('bundle', type=Path)
    complete.add_argument('workbook', type=Path)
    complete.add_argument('pdf', type=Path)
    complete.add_argument('--example', choices=CASES, required=True)
    args = parser.parse_args()
    if args.command == 'stage':
        stage(args.candidate, args.spec, args.bundle)
    elif args.command == 'ready':
        fixture, spec = verified_fixture(args.bundle, args.case)
        print(*case_route(args.case), spec['cases'][args.case]['slot'], spec['seed'], digest(fixture))
    elif args.command == 'audit':
        audit(args.bundle, args.case)
    elif args.command == 'verify-matrix':
        _, records = checked_matrix(args.bundle)
        print(f'Verified {len(records)} audited state and filing cases.')
    elif args.command == 'report-workbook':
        report_workbook(args.bundle, args.case, args.output)
    else:
        assemble(args.bundle, args.workbook, args.pdf, args.example)


if __name__ == '__main__':
    main()
