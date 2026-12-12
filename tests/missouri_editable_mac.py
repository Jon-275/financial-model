"""Stage, run and audit editable Missouri scenarios in Excel for Mac."""

from argparse import ArgumentParser
from decimal import Decimal, InvalidOperation
from json import loads
from math import isfinite
from pathlib import Path
import re
from shutil import copyfile
from subprocess import STDOUT, check_output, run
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory
from time import perf_counter
from zipfile import ZipFile

from lxml import etree
from openpyxl.worksheet.cell_range import MultiCellRange

from check_workbook_commit import check_native_package
from desktop_benchmark import digest, read_json, write_json
from desktop_evidence import vba_identity
import input_order
from mac_funding_proof_driver import MacExcel, copy_new, discard_working_copy, excel_working_copy, same_process
from multi_state_native_acceptance import check_hidden_risk_results
from native_excel_acceptance import same_saved_value
from native_filing_desktop_acceptance import compare_retained
from six_state_release_matrix import (
    OUTCOMES, PAIRS, STRESSES, case_inputs, equal_package, observations, verify_batch, verify_workbook_contents,
)
from xlsx_read import Workbook, scan_errors
from xlsx_values import X, sheet_parts, write_values


PROFILES = ('Single', 'Joint')
BUDGET_CELL = input_order.ENTRIES['F37']
ARTIFACTS = {'fixture': 'input.xlsm', 'base': 'base.xlsm', 'first': 'first-batch.xlsm',
             'stale': 'stale.xlsm', 'saved': 'reopened.xlsm'}
OBSERVATIONS = ('before.txt', 'reopened.txt')
REQUIRED_INPUTS = {f'{{{key}}}' for key in ARTIFACTS if key != 'fixture'}
SCRIPT = Path(__file__).with_suffix('.applescript')


class MissouriMacExcel(MacExcel):
    """Dispatch only the operations for the bound fictional workbook."""

    def call(self, action: str, workbook: Path, *arguments: str) -> str:
        """Send the prepared Apple event with an exact file and typed arguments."""
        return check_output(['/usr/bin/osascript', str(SCRIPT), action, workbook.name, str(workbook),
                             *arguments], text=True).strip()


def case_directory(bundle: Path, profile: str) -> Path:
    """Resolve a known case name inside the fresh evidence bundle."""
    return bundle / f'mo-{profile.lower()}'


def fixture_values(spec: dict, profile: str, phase: str) -> dict:
    """Keep the initial edit in Excel and bind the full before and after assumptions."""
    case = spec['cases'][profile]
    values = case_inputs(spec['seed'], f'mo-{profile.lower()}', {'slot': 3, 'overrides': case['overrides']})
    if phase == 'staged':
        values['Plan Inputs'][input_order.ENTRIES['F136']] = 'FL'
        values['Plan Inputs'][input_order.ENTRIES['F137']] = next(item for item in PROFILES if item != profile)
    if phase == 'edited':
        values['Plan Inputs'][BUDGET_CELL] = case['edited_budget']
    return values


def validate_spec(spec: dict) -> None:
    """Require exact artifacts, meaningful profile-specific edits and an independent verifier."""
    if (set(spec) != {'candidate_sha256', 'seed', 'cases'}
            or not isinstance(spec['candidate_sha256'], str)
            or not re.fullmatch(r'[0-9a-f]{64}', spec['candidate_sha256'])
            or type(spec['seed']) is not int or not 0 <= spec['seed'] < 2**32
            or not isinstance(spec['cases'], dict) or set(spec['cases']) != set(PROFILES)):
        raise ValueError('Provide a reviewed workbook SHA-256, seed, and both Missouri profiles.')
    budgets = []
    for profile, case in spec['cases'].items():
        if not isinstance(case, dict) or set(case) != {'overrides', 'edited_budget', 'verify'}:
            raise ValueError(f'{profile}: supply fictional overrides, edited budget and verifier command.')
        baseline = fixture_values(spec, profile, 'base')['Plan Inputs'].get(BUDGET_CELL)
        edited = case['edited_budget']
        if (any(type(amount) not in (int, float) or not isfinite(amount) or amount <= 0
                for amount in (baseline, edited)) or baseline == edited):
            raise ValueError(f'{profile}: use unequal positive initial and edited retirement budgets.')
        budgets.append((baseline, edited))
        recipe = case['verify']
        if (not isinstance(recipe, list) or not recipe
                or not all(isinstance(arg, str) and arg for arg in recipe)
                or recipe[0].startswith('{') or any(recipe.count(key) != 1 for key in REQUIRED_INPUTS)):
            raise ValueError(f'{profile}: the verifier must receive {{base}}, {{first}}, {{stale}} and {{saved}}.')
    if budgets[0][0] == budgets[1][0]:
        raise ValueError('Use different starting retirement budgets in the two fictional plans.')


def verify_dropdowns(candidate: Path) -> None:
    """Require Missouri and both profiles in the real editable scenario dropdowns."""
    with ZipFile(candidate) as archive:
        part = sheet_parts(archive)['Plan Inputs']
        editor = etree.fromstring(archive.read(part))
    choices = [(MultiCellRange(rule.get('sqref')), rule)
               for rule in editor.iter(X + 'dataValidation')]
    for entry, wanted in (('F136', {'MO', 'CA', 'FL', 'KS', 'OR', 'TX'}), ('F137', set(PROFILES))):
        address = input_order.ENTRIES[entry]
        rules = [rule for areas, rule in choices if address in areas]
        if len(rules) == 1:
            rule = rules[0]
            operand = rule.findtext(X + 'formula1', '')
            if (rule.get('type') == 'list' and rule.get('showDropDown') not in ('1', 'true')
                    and operand.startswith('"') and operand.endswith('"')
                    and wanted <= set(operand[1:-1].split(','))):
                continue
        raise ValueError(f'Plan Inputs!{address} does not offer the required dropdown choices.')


def stage(candidate: Path, spec_path: Path, bundle: Path) -> None:
    """Create immutable fixture inputs from one reviewed macro-enabled workbook."""
    spec = read_json(spec_path)
    validate_spec(spec)
    if candidate.suffix != '.xlsm' or digest(candidate) != spec['candidate_sha256']:
        raise ValueError('Stage the exact reviewed macro-enabled workbook.')
    check_native_package(candidate)
    verify_dropdowns(candidate)
    if bundle.exists() or bundle.is_symlink():
        raise ValueError('Stage into a fresh evidence directory.')
    with TemporaryDirectory(dir=bundle.parent) as temporary:
        staging = Path(temporary) / 'bundle'
        staging.mkdir()
        pinned = staging / 'candidate.xlsm'
        copyfile(candidate, pinned)
        if digest(pinned) != spec['candidate_sha256']:
            raise ValueError('The candidate changed while preparing the evidence bundle.')
        write_json(staging / 'spec.json', spec)
        for profile in PROFILES:
            fixture = case_directory(staging, profile) / ARTIFACTS['fixture']
            write_values(pinned, fixture, fixture_values(spec, profile, 'staged'))
        staging.rename(bundle)


def verified_fixture(bundle: Path, profile: str) -> tuple[Path, dict]:
    """Recreate the fixture exactly before permitting a native run or audit."""
    spec = read_json(bundle / 'spec.json')
    validate_spec(spec)
    candidate = bundle / 'candidate.xlsm'
    if digest(candidate) != spec['candidate_sha256']:
        raise ValueError('The evidence bundle candidate differs from the reviewed workbook.')
    fixture = case_directory(bundle, profile) / ARTIFACTS['fixture']
    with TemporaryDirectory() as temporary:
        recreated = Path(temporary) / 'input.xlsm'
        write_values(candidate, recreated, fixture_values(spec, profile, 'staged'))
        if fixture.is_symlink() or not equal_package(fixture, recreated):
            raise ValueError(f'{profile}: the fixture differs from its reviewed inputs.')
    return fixture, spec


def live_observation(output: str, profile: str, seed: int, *, state: str = 'MO', slot: int = 3) -> tuple[str, str]:
    """Read the live matrix controls and two visible report captions from Excel."""
    values = output.splitlines()
    if len(values) != 13:
        raise ValueError('Expected 11 live matrix values and two Summary captions.')
    for index in (0, 3, 4, 7, 8, 9, 10):
        try:
            value = Decimal(values[index])
        except InvalidOperation as error:
            raise ValueError('Excel returned a nonnumeric market control.') from error
        if not value.is_finite() or value != value.to_integral_value() or not 0 <= value < 2**32:
            raise ValueError('Excel returned an invalid numeric market control.')
        values[index] = str(int(value))
    expected = (str(slot), state, profile, str(PAIRS), str(seed), 'current', 'complete', str(OUTCOMES))
    if (tuple(values[:8]) != expected or any(not 1 <= int(rank) <= PAIRS for rank in values[8:11])
            or not values[11] or values[12] != 'Risk results are current.'):
        raise ValueError('The live Excel result does not match the requested market run.')
    return '\n'.join(values[:11]) + '\n', '\n'.join(values[11:])



def run_case(bundle: Path, profile: str, excel: MissouriMacExcel) -> dict:
    """Perform the before, edit, stale, rerun and reopen sequence in native Excel."""
    fixture, spec = verified_fixture(bundle, profile)
    directory = fixture.parent
    receipt = directory / 'native.json'
    if any(path.exists() or path.is_symlink() for path in
           (receipt, *(directory / ARTIFACTS[key] for key in ARTIFACTS if key != 'fixture'),
            *(directory / name for name in OBSERVATIONS))):
        raise ValueError('Use a fresh fixture directory for each Excel run.')
    previous_pid = excel.pid()
    working = excel_working_copy(f'editable-mo-{profile.lower()}-session.xlsm')
    copy_new(fixture, working)
    response = excel.call('open', working, digest(fixture))
    policy, separator, application = response.partition('|')
    if policy != 'policy-unchanged' or not separator or not application:
        raise ValueError('Excel did not confirm the existing workbook-open policy.')
    pid = excel.pid()
    if pid is None or previous_pid not in (None, pid):
        raise ValueError('The workbook did not open in the original isolated Excel process.')
    build = excel.environment(Path(application), 'local Excel for Mac', 'not observed')['excel_build']

    def invoke(action: str, *arguments: str) -> str:
        """Bind each dispatch to the exact same Excel process and workbook."""
        same_process(excel, pid)
        result = excel.call(action, working, *arguments)
        same_process(excel, pid)
        return result

    def snapshot(key: str) -> None:
        """Save through Excel and copy the completed file before changing any input."""
        invoke('save')
        copy_new(working, directory / ARTIFACTS[key])

    def market_run() -> float:
        """Measure the native macro only."""
        started = perf_counter()
        invoke('run')
        return perf_counter() - started

    invoke('select', profile)
    snapshot('base')
    first_seconds = market_run()
    snapshot('first')
    if invoke('edit', BUDGET_CELL, str(spec['cases'][profile]['edited_budget'])) != 'edited|stale':
        raise ValueError('The budget edit did not make the prior risk results stale.')
    snapshot('stale')
    rerun_seconds = market_run()
    snapshot('saved')
    before = live_observation(invoke('inspect'), profile, spec['seed'])
    invoke('close')
    if invoke('open', digest(directory / ARTIFACTS['saved'])) != response:
        raise ValueError('Reopening the exact save changed the observed macro policy.')
    reopened = live_observation(invoke('inspect'), profile, spec['seed'])
    invoke('close')
    if reopened != before or digest(working) != digest(directory / ARTIFACTS['saved']):
        raise ValueError('Reopening the exact save changed the observed Excel result.')
    for name, (values, _) in zip(OBSERVATIONS, (before, reopened), strict=True):
        with (directory / name).open('x', encoding='utf-8') as stream:
            stream.write(values)
    native = {'excel_build': build, 'platform': 'mac', 'first_seconds': first_seconds,
              'rerun_seconds': rerun_seconds, 'summary_observation': reopened[1],
              'sha256': {name: digest(directory / name) for name in ARTIFACTS.values()},
              'observation_sha256': {name: digest(directory / name) for name in OBSERVATIONS}}
    write_json(receipt, native)
    discard_working_copy(working)
    return native


def verify_financial_counts(result: dict, years: int) -> dict:
    """Require both complete projection and market reconciliations from the verifier."""
    if not isinstance(result, dict):
        raise ValueError('Independent verification must report an object with comparison counts.')
    for section, required in (
        ('base', {'years': years}), ('edited_base', {'years': years}),
        ('first_batch', {'outcomes': OUTCOMES, 'ranked_histories': 3}),
        ('rerun', {'outcomes': OUTCOMES, 'ranked_histories': 3}),
    ):
        fields = result.get(section)
        count = fields.get('compared_fields') if isinstance(fields, dict) else None
        if (type(count) is not int or count < max(required.values())
                or any(type(fields.get(key)) is not int or fields[key] != amount for key, amount in required.items())):
            raise ValueError(f'Independent comparison is incomplete for {section}.')
    return result


def base_result(book: Workbook) -> tuple[str, int, tuple[float, ...]]:
    """Require a visible projection and real annual spending through the selected age."""
    caption = book['Summary']['B8'].value
    inputs = book['Inputs']
    start, end = (inputs[cell].value for cell in ('B8', 'B53'))
    if (not isinstance(caption, str)
            or not caption.startswith(('Base plan covers spending and taxes', 'First shortfall at age '))
            or type(start) is not int or type(end) is not int or end <= start):
        raise ValueError('Summary does not show a current base projection.')
    years = end - start
    annual = book['Annual Detail']
    spending = tuple(annual[f'F{row}'].value for row in range(7, 7 + years))
    if any(type(value) not in (int, float) or not isfinite(value) for value in spending):
        raise ValueError('Annual Detail does not show every projected spending year.')
    return caption, years, spending


def same_base(first: tuple[str, int, tuple[float, ...]], second: tuple[str, int, tuple[float, ...]]) -> bool:
    """Allow only the numeric precision Excel uses when serializing display amounts."""
    return first[:2] == second[:2] and all(same_saved_value(before, after)
                                          for before, after in zip(first[2], second[2], strict=True))


def verify_transition(artifacts: dict[str, Path]) -> tuple[int, str]:
    """Verify the visible base, stale preservation and a later completed market run."""
    for key in ('base', 'stale'):
        if vba_identity(artifacts['fixture']) != vba_identity(artifacts[key]):
            raise ValueError(f'The {key} save changed the embedded runner.')
        with Workbook(artifacts[key]) as workbook:
            scan_errors(workbook)
    compare_retained(artifacts['first'], artifacts['stale'])
    with (Workbook(artifacts['base']) as base, Workbook(artifacts['first']) as first,
          Workbook(artifacts['stale']) as stale, Workbook(artifacts['saved']) as saved):
        original, edited = base_result(base), base_result(stale)
        if base['Risk_Data']['Z1'].value == 'current' or not same_base(original, base_result(first)):
            raise ValueError('The first market run changed the baseline projection or was not fresh.')
        if (not same_base(edited, base_result(saved)) or edited[1] != original[1]
                or all(same_saved_value(before, after) for before, after in zip(original[2], edited[2], strict=True))
                or stale['Risk_Data']['Z1'].value != 'stale'):
            raise ValueError('The budget edit did not update the base plan and withhold the previous risk batch.')
        check_hidden_risk_results(first, stale)
        before, after = first['Risk_Data'], saved['Risk_Data']
        if (after['Z7'].value <= before['Z7'].value or after['Z8'].value == before['Z8'].value
                or stale['Market_Paths']['BB3'].value != after['Z8'].value):
            raise ValueError('The rerun does not belong to the edited assumptions.')
        summary = '\n'.join((edited[0], saved['Summary']['K22'].value))
    return original[1], summary


def audit(bundle: Path, profile: str) -> dict:
    """Emit a receipt only after saved Excel evidence and independent comparisons pass."""
    fixture, spec = verified_fixture(bundle, profile)
    directory = fixture.parent
    artifacts = {key: directory / filename for key, filename in ARTIFACTS.items()}
    evidence_path = directory / 'evidence.json'
    if evidence_path.exists() or evidence_path.is_symlink():
        raise ValueError('A completed evidence receipt already exists for this case.')
    native = read_json(directory / 'native.json')
    hashes = {path.name: digest(path) for path in artifacts.values()}
    if (native.get('platform') != 'mac' or native.get('sha256') != hashes or not native.get('excel_build')
            or any(type(native.get(key)) not in (int, float) or not isfinite(native[key]) or native[key] <= 0
                   for key in ('first_seconds', 'rerun_seconds'))):
        raise ValueError('Use exact native Mac saves and positive elapsed timings.')
    rankings: dict[str, tuple[int, ...]] = {}
    with TemporaryDirectory() as temporary:
        for phase, base_key, batch_key in (('base', 'base', 'first'), ('edited', 'stale', 'saved')):
            expected = Path(temporary) / f'{phase}.xlsm'
            values = fixture_values(spec, profile, phase)
            write_values(bundle / 'candidate.xlsm', expected, values)
            verify_workbook_contents(expected, artifacts[base_key])
            rankings[batch_key] = verify_batch(expected, artifacts[batch_key], 'MO', profile, 3, spec['seed'],
                                              fixture_inputs=values)
    years, summary = verify_transition(artifacts)
    if (native.get('summary_observation') != summary
            or native.get('observation_sha256') != {name: digest(directory / name) for name in OBSERVATIONS}):
        raise ValueError('The recorded observations differ from the native report or observation files.')
    before, reopened = ((directory / name).read_text(encoding='utf-8') for name in OBSERVATIONS)
    observations(before, reopened, f'mo-{profile.lower()}', 3, spec['seed'], rankings['saved'])
    paths = {f'{{{key}}}': str(path) for key, path in artifacts.items()}
    recipe = spec['cases'][profile]['verify']
    with NamedTemporaryFile(mode='w', dir=directory, encoding='utf-8', prefix='financial-attempt-',
                            suffix='.txt', delete=False) as log:
        checked = run([paths.get(arg, arg) for arg in recipe], stdout=log, stderr=STDOUT)
        attempt = Path(log.name)
    lines = attempt.read_text(encoding='utf-8').strip().splitlines()
    if checked.returncode != 0 or not lines:
        raise ValueError(f'The independent calculation failed. See {attempt.name}.')
    finance = verify_financial_counts(loads(lines[-1]), years)
    financial_log = directory / 'financial-audit.txt'
    financial_log.hardlink_to(attempt)
    attempt.unlink()
    evidence = {**native, 'profile': profile, 'slot': 3, 'seed': spec['seed'], 'pairs': PAIRS,
                'stresses': STRESSES, 'candidate_sha256': spec['candidate_sha256'],
                'spec_sha256': digest(bundle / 'spec.json'), 'independent': finance,
                'ranked_ids': {name: list(ranks) for name, ranks in rankings.items()},
                'financial_log_sha256': digest(financial_log)}
    write_json(evidence_path, evidence)
    return evidence


def main() -> None:
    """Use one reviewed staged bundle for both Mac cases and their audits."""
    parser = ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action', required=True)
    staging = actions.add_parser('stage')
    staging.add_argument('candidate', type=Path)
    staging.add_argument('spec', type=Path)
    staging.add_argument('bundle', type=Path)
    for action in ('run', 'audit'):
        command = actions.add_parser(action)
        command.add_argument('bundle', type=Path)
        command.add_argument('profile', choices=PROFILES)
    args = parser.parse_args()
    bundle = args.bundle.resolve()
    if args.action == 'stage':
        stage(args.candidate, args.spec, bundle)
    elif args.action == 'run':
        if sys.platform != 'darwin':
            parser.error('The native run requires desktop Excel for Mac.')
        run_case(bundle, args.profile, MissouriMacExcel())
    else:
        audit(bundle, args.profile)


if __name__ == '__main__':
    main()
