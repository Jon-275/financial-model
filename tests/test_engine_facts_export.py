"""Check the facts registry and the facts fixture the VBA engine is compared with.

The registry (``contracts/engine_facts.json``) names every fact once; the fixture is every
household's input blocks and the facts Python computes from them. All data is fictional.
Nothing here needs LibreOffice except ``FactsInLibreOffice``, whose one comparison is an
expected failure until the VBA facts modules are written.

What must hold, and the test that shows it:

1. The registry lists every field of the engine's facts in order with its kind, and the
   two generated files of constants are fresh and agree (``Registry``).
2. The household list and every count are computed by the exporter and pinned
   (``test_the_households_and_every_count_are_pinned``).
3. A fixture read back from its files gives the same inputs, and the facts recomputed
   from the files alone equal the direct computation bit for bit
   (``test_the_reloaded_fixture_gives_the_same_inputs_and_the_same_facts``).
4. The export loses nothing: it reads back into the same facts
   (``test_the_expected_file_reads_back_into_the_facts_python_computed``).
5. Every exported field varies over the fixture or is named with its reason
   (``test_every_field_varies_or_is_named_as_constant``).
6. Every value has the Python type its kind says, and the fields that are whole in one
   plan and fractional in another are numbers (``test_each_kind_holds_its_python_type``).
7. The facts read one thing from the presence of a blank row, and the blocks carry it
   (``test_only_the_history_rule_tells_an_absent_row_from_a_blank_one``).
8. Each federal policy value is read from ``TaxTables.for_year`` and none depends on the
   state policy (``test_each_policy_value_is_read_from_the_year_quote``).
9. The lines of ``facts.py`` and ``plan_inputs.py`` the fixture does not run are named by
   rule (``test_the_lines_the_fixture_does_not_run_are_named``).
"""

from __future__ import annotations

import dis
import math
import os
import sys
import warnings
from collections import Counter
from collections.abc import Iterator
from contextlib import redirect_stderr
from dataclasses import fields, replace
from hashlib import sha256
from io import StringIO
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from types import CodeType, MappingProxyType, ModuleType
from typing import Any
from unittest import TestCase, TestResult, expectedFailure, main
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import engine_fields
import engine_fixture as fixture
import engine_parity as parity
import parity_fields
from risk_engine import fact_fields, facts, plan_inputs
from risk_engine.tax import TaxTables
from vba_lint import lint_module
import vba_modules

# The counts the exporter computes for the fixture set. A changed household, plan length or registry moves them.
HOUSEHOLDS, RECORDED, OLDER, CONSTRUCTED = 56, 52, 3, 1
YEARS = 2255
CELLS = 135_759
FACT_VALUES = 238_858      # 2 paths x (2,255 years x 51 + 56 households x 79)
POLICY_VALUES = 243_540    # 2 paths x 2,255 years x 54
VALUES = 482_398
# SHA-256 of one ``name years values`` line a household, in order: the count of values of each household.
HOUSEHOLD_COUNTS_DIGEST = '995d565cb0a063a97ccab4196b2a7af321fe63ce846bb6acfe43ad4587281f8e'
# Fields that hold one number in every fixture, and why. Any other field must vary.
CONSTANT_FIELDS: dict[str, str] = {
    'Policy!ordinary_floor_1': 'a bracket table starts at zero',
    'Policy!gains_floor_1': 'a bracket table starts at zero',
    'Opening!conversions_primary': 'the engine opens every plan with no Roth conversion layer',
    'Opening!conversions_spouse': 'the engine opens every plan with no Roth conversion layer',
    'Opening!seasoned_primary': 'the engine opens every plan with no seasoned conversion',
    'Opening!seasoned_spouse': 'the engine opens every plan with no seasoned conversion',
    'Opening!tax_payable': 'the engine opens every plan with no tax payable',
    'Law!D17': 'the first capital gains rate is zero in every tax table',
    'Law!D154': 'the first capital gains rate is zero in every tax table',
    'Law!E89': 'the first Medicare surcharge tier is zero in every tax table',
}
# Number fields that are a whole number in one plan and a float in another: exported as doubles.
MIXED_FIELDS = (
    'opening.basis', 'opening.regular', 'opening.roth', 'opening.taxable', 'year.aca', 'year.dating_rate',
    'year.deferral', 'year.flexible_base', 'year.hsa_contribution', 'year.long_term_care', 'year.match',
    'year.medical', 'year.other_income', 'year.primary_wages', 'year.qualified_medical', 'year.rmd_divisor',
    'year.roth_target', 'year.savings_capacity', 'year.savings_share', 'year.social_security',
    'year.spouse_wages', 'year.wages',
)
MONITOR_TOOL = 3


class LineTracer:
    """Record which lines and which branch arms of some modules' functions run, with ``sys.monitoring``.

    Only code inside a function is counted: the lines of a module's top level and of a
    class body ran when the module was imported, before any tracer could start. A
    function's ``def`` line is not counted either. A branch is a conditional jump or a
    ``for`` step of the compiled code; its two arms are ``fall`` (the next instruction: the
    condition did not jump, or the loop took another item) and ``jump`` (anywhere else).
    A ``for`` loop that always ends by ``return`` or ``break`` leaves its ``jump`` arm untaken.
    """

    def __init__(self, modules: tuple[ModuleType, ...]) -> None:
        """Find every function, method and nested function of the modules."""
        self.codes: dict[CodeType, str] = {}
        self.seen: set[tuple[str, int]] = set()
        self.arms_seen: set[tuple[CodeType, int, int]] = set()
        for module in modules:
            for owner in vars(module).values():
                if getattr(owner, '__module__', None) != module.__name__:
                    continue
                members = vars(owner).values() if isinstance(owner, type) else (owner,)
                for member in members:
                    function = getattr(member, 'fget', None) or getattr(member, '__func__', None) or member
                    code = getattr(function, '__code__', None)
                    # A method a dataclass writes has no line in the module's file.
                    if isinstance(code, CodeType) and code.co_filename == module.__file__:
                        self.add(code, Path(code.co_filename).name)

    def add(self, code: CodeType, file: str) -> None:
        """Take one code object and the ones nested in it."""
        self.codes[code] = file
        for constant in code.co_consts:
            if isinstance(constant, CodeType):
                self.add(constant, file)

    def __enter__(self) -> 'LineTracer':
        """Start recording; raises ``RuntimeError`` when another tool holds the monitoring slot."""
        monitoring = sys.monitoring
        if monitoring.get_tool(MONITOR_TOOL) is not None:
            raise RuntimeError(f'monitoring tool {MONITOR_TOOL} is in use by {monitoring.get_tool(MONITOR_TOOL)}')
        monitoring.use_tool_id(MONITOR_TOOL, 'engine-facts-lines')
        monitoring.register_callback(MONITOR_TOOL, monitoring.events.LINE, self.line)
        monitoring.register_callback(MONITOR_TOOL, monitoring.events.BRANCH, self.branch)
        for code in self.codes:
            monitoring.set_local_events(MONITOR_TOOL, code, monitoring.events.LINE | monitoring.events.BRANCH)
        return self

    def line(self, code: CodeType, number: int) -> object:
        """Note one line, then stop watching it: once is enough."""
        self.seen.add((self.codes[code], number))
        return sys.monitoring.DISABLE

    def branch(self, code: CodeType, source: int, destination: int) -> None:
        """Note one arm of one branch; both arms of a branch stay watched."""
        self.arms_seen.add((code, source, destination))

    def __exit__(self, *_: object) -> None:
        """Stop recording."""
        for code in self.codes:
            sys.monitoring.set_local_events(MONITOR_TOOL, code, 0)
        sys.monitoring.register_callback(MONITOR_TOOL, sys.monitoring.events.LINE, None)
        sys.monitoring.register_callback(MONITOR_TOOL, sys.monitoring.events.BRANCH, None)
        sys.monitoring.free_tool_id(MONITOR_TOOL)

    def arms(self) -> dict[tuple[str, int, int, str], bool]:
        """Every arm of every branch as (file, line, offset, ``fall`` or ``jump``), and whether it ran.

        Raises ``RuntimeError`` when a recorded arm starts at no branch this method knows:
        the count would then be wrong, as it would be on another Python version.
        """
        found: dict[tuple[str, int, int, str], bool] = {}
        known: set[tuple[CodeType, int]] = set()
        for code, file in self.codes.items():
            instructions = list(dis.get_instructions(code))
            for one, after in zip(instructions, instructions[1:]):
                if one.opname.startswith('POP_JUMP_IF_') or one.opname == 'FOR_ITER':
                    known.add((code, one.offset))
                    taken = {'fall' if destination == after.offset else 'jump'
                             for seen, source, destination in self.arms_seen if seen is code and source == one.offset}
                    line = one.positions.lineno if one.positions and one.positions.lineno else 0
                    found |= {(file, line, one.offset, arm): arm in taken for arm in ('fall', 'jump')}
        unknown = {(code.co_name, source) for code, source, _ in self.arms_seen if (code, source) not in known}
        if unknown:
            raise RuntimeError(f'branch events from instructions that are not counted as branches: {sorted(unknown)}')
        return found

    def missed_arms(self) -> list[tuple[str, int, int]]:
        """Each line with an arm that did not run, as (file, line, arms not run), in file order."""
        counted = Counter((file, line) for (file, line, _, _), ran in self.arms().items() if not ran)
        return sorted((file, line, count) for (file, line), count in counted.items())

    def lines(self) -> set[tuple[str, int]]:
        """Every line of the watched functions that holds code, but for each ``def`` line."""
        found = set()
        for code, file in self.codes.items():
            found |= {(file, number) for _, _, number in code.co_lines()
                      if number is not None and number != code.co_firstlineno}
        return found

    def missed(self) -> list[tuple[str, int]]:
        """The lines that hold code and did not run."""
        return sorted(self.lines() - self.seen)


class Fixture:
    """The fixture set, loaded, computed and exported once for this module, under the line tracer."""

    households: dict[str, Any]
    folder: Path
    manifest: fixture.Manifest
    tracer: LineTracer
    scratch: TemporaryDirectory[str]
    rows: dict[str, dict[fixture.Key, float]]


def setUpModule() -> None:
    """Load every household, export the facts fixture and read the expected files back."""
    Fixture.scratch = TemporaryDirectory(prefix='engine-facts-export-')
    Fixture.folder = Path(Fixture.scratch.name).resolve() / 'fixture'
    Fixture.tracer = LineTracer((facts, plan_inputs))
    with warnings.catch_warnings(), Fixture.tracer:
        warnings.simplefilter('ignore', UserWarning)   # openpyxl names a print area it does not read
        Fixture.households = fixture.fixture_households()
        Fixture.manifest = fixture.export_facts(Fixture.folder, Fixture.households)
    Fixture.rows = {name: fixture.read_ledger(Fixture.folder / name / 'expected_facts.txt', parity_fields.FACT_FIELDS)[0]
                    for name in Fixture.households}


def tearDownModule() -> None:
    """Remove the exported fixture."""
    Fixture.scratch.cleanup()


def all_bits(rows: dict[fixture.Key, float]) -> list[tuple[fixture.Key, int]]:
    """Every value of a facts file as its key and bits, in file order."""
    return [(key, fixture.bits(value)) for key, value in rows.items()]


def with_values(inputs: Any, values: dict[int, object]) -> Any:
    """The same plan inputs with other ``Inputs`` rows."""
    return replace(inputs, values=MappingProxyType(values))


def year_fields_differing(one: Any, other: Any) -> Counter[str]:
    """Count, by field, the year facts that differ between two plans' facts; anything else that differs is named."""
    found: Counter[str] = Counter()
    if (one.opening, one.assumptions, len(one.years)) != (other.opening, other.assumptions, len(other.years)):
        found['not a year fact'] += 1
    for first, second in zip(one.years, other.years):
        found.update(field.name for field in fields(first)
                     if repr(getattr(first, field.name)) != repr(getattr(second, field.name)))
    return found


class Registry(TestCase):
    """The registry, its checks and the two files of constants written from it."""

    def test_the_registry_lists_every_fact_of_the_engine_in_order(self) -> None:
        registry = engine_fields.load()
        self.assertEqual(engine_fields.problems(registry), [])
        for group, owner in (('year', facts.YearFacts), ('opening', facts.OpeningFacts), ('assumptions', facts.Assumptions)):
            self.assertEqual([field.name for field in registry.group(group).fields], [field.name for field in fields(owner)])
        self.assertEqual({group.name: (len(group.fields), len(group.values())) for group in registry.groups},
                         {'year': (43, 51), 'policy': (28, 54), 'opening': (14, 22), 'assumptions': (5, 13), 'law': (44, 44)})
        self.assertEqual(Counter(registry.kinds().values()), {'number': 163, 'whole': 12, 'flag': 7, 'code': 2})
        self.assertEqual(len(registry.field_list()), 184)
        self.assertEqual(registry.bases(), {'year': 0, 'policy': 51, 'opening': 105, 'assumptions': 127, 'law': 140})
        self.assertEqual([name for name, kind in registry.kinds().items() if kind == 'code'],
                         ['Year!household', 'Year!filing_status'])
        self.assertEqual([name for name, kind in registry.kinds().items() if kind == 'flag'],
                         ['Year!working', 'Year!survivor', 'Year!has_spouse', 'Year!surcharge_qualifies', 'Year!irmaa_single',
                          'Year!roth_phaseout_present', 'Year!sepp_window'])
        self.assertEqual([name for name, kind in registry.kinds().items() if kind == 'whole'],
                         ['Year!year', 'Year!step', 'Year!age', 'Year!spouse_age', 'Year!owner_age', 'Year!medicare_count',
                          'Year!legacy_irmaa_count', 'Policy!senior_deduction_count', 'Opening!year',
                          'Opening!first_ira_year_primary', 'Opening!first_ira_year_spouse', 'Assume!years'])
        # The coverage a person enters is a choice 0 to 4; the engine's own table gives each its text.
        self.assertEqual(facts.COVERAGE, ('None', 'Marketplace', 'Other', 'COBRA', 'Marketplace'))
        self.assertLessEqual(set(facts.COVERAGE), set(registry.codes['coverage']))

    def test_a_registry_that_differs_from_the_engine_is_refused_by_name(self) -> None:
        registry = engine_fields.load()

        def changed(group: str, edit: Any) -> list[str]:
            """The problems of the registry with one group's fields edited."""
            groups = tuple(replace(one, fields=tuple(edit(list(one.fields)))) if one.name == group else one
                           for one in registry.groups)
            return engine_fields.problems(replace(registry, groups=groups))

        def kind_of(name: str, kind: str, unit: str) -> Any:
            """An edit that gives one field another kind."""
            return lambda found: [replace(one, kind=kind, unit=unit) if one.name == name else one for one in found]

        cases = (
            ('two fields swapped', changed('year', lambda found: [found[1], found[0], *found[2:]]),
             'group year does not list the fields of YearFacts in order'),
            ('a field dropped', changed('opening', lambda found: found[:-1]), '13 listed, 14 declared'),
            ('a whole number called a number', changed('year', kind_of('age', 'number', 'age')),
             "age is ('number', 0, False), the engine declares age ('whole', 0, False)"),
            ('a flag called a whole number', changed('year', kind_of('working', 'whole', 'count')), 'working is'),
            ('a tuple short of a part', changed('assumptions', lambda found: [
                replace(found[0], parts=found[0].parts[:3]), *found[1:]]), 'returns_working is'),
            ('an optional tuple not marked', changed('year', lambda found: [
                replace(one, optional=False) if one.name == 'roth_phaseout' else one for one in found]), 'roth_phaseout is'),
            ('a law cell dropped', changed('law', lambda found: found[1:]), 'group law must list the 44 computed law cells'),
            ('a flag with a money unit', changed('policy', kind_of('loss_limit', 'flag', 'usd_nominal')),
             'policy.loss_limit: the units flag and code'),
            ('a code with no table', changed('year', lambda found: [
                replace(one, codes='') if one.name == 'household' else one for one in found]), 'names its code table'),
            ('an unknown unit', changed('policy', kind_of('loss_limit', 'number', 'euros')), "unknown kind 'number' or unit"),
            ('a name used twice', changed('policy', lambda found: [*found, found[0]]),
             'constant POLICY_FEDERAL_DEDUCTION is used 2 times'),
        )
        for label, found, reason in cases:
            with self.subTest(label):
                self.assertTrue(any(reason in problem for problem in found), found)
        gap = replace(registry, codes={**registry.codes, 'household': {'Single': 1, 'Joint': 3}})
        self.assertIn('code table household: a lower snake case name and codes numbered from 1 with no gap',
                      engine_fields.problems(gap))
        self.assertIn('the blocks must be', engine_fields.problems(replace(registry, blocks=registry.blocks[::-1]))[0])
        self.assertIn('the groups must be', engine_fields.problems(replace(registry, groups=registry.groups[::-1]))[0])

    def test_the_committed_constants_are_a_fresh_write_of_the_registry(self) -> None:
        registry = engine_fields.load()
        self.assertEqual(engine_fields.stale(), [])
        self.assertEqual(engine_fields.main(['--check']), 0)
        self.assertEqual(engine_fields.GENERATED.read_text(encoding='ascii'), engine_fields.emit(registry))
        self.assertEqual(engine_fields.GENERATED_VBA.read_text(encoding='ascii'), engine_fields.emit_vba(registry))
        with TemporaryDirectory() as scratch:
            old = Path(scratch) / 'fact_fields.py'
            old.write_text(engine_fields.emit(registry).replace('FACT_CPI = 11', 'FACT_CPI = 12'), encoding='ascii')
            self.assertEqual(engine_fields.stale(generated=old), [str(old)])
            self.assertEqual(engine_fields.stale(generated_vba=Path(scratch) / 'Missing.bas'),
                             [str(Path(scratch) / 'Missing.bas')])
        with redirect_stderr(StringIO()) as said:
            self.assertEqual(engine_fields.main(['--write']), 2)
        self.assertIn('usage: engine_fields.py', said.getvalue())

    def test_the_vba_module_holds_constants_only_and_the_same_ones_as_python(self) -> None:
        source = engine_fields.GENERATED_VBA.read_text(encoding='ascii')
        rows = source.splitlines()
        self.assertEqual(rows[:2], ['Attribute VB_Name = "EngineFactFields"', 'Option Explicit'])
        code = [row for row in rows[2:] if row and not row.startswith("'")]
        constants: dict[str, int] = {}
        for row in code:
            self.assertRegex(row, r'^Public Const [A-Z][A-Z0-9_]* As Long = [0-9]+$')
            constants[row.split(' ')[2]] = int(row.split(' ')[-1])
        self.assertEqual(len(constants), len(code))
        module = next(module for module in vba_modules.ENGINE if module.name == 'EngineFactFields')
        self.assertEqual((module.kind, module.path), ('kernel', engine_fields.GENERATED_VBA))
        self.assertEqual([str(finding) for finding in lint_module(module, source)], [])
        python = {name: value for name, value in vars(fact_fields).items() if name.isupper() and type(value) is int}
        codes = {engine_fields.constant(f'CODE_{table}', text): code for table, names in fact_fields.CODES.items()
                 for text, code in names.items()}
        bases = {f'FACTS_BASE_{group.upper()}': base for group, base in fact_fields.BASES.items()}
        self.assertEqual(constants, {**python, **codes, **bases, 'FACTS_FIELD_TOTAL': len(fact_fields.FIELDS)})
        self.assertEqual(len(constants), 246)
        # A constant is a value's place in its group, and the base of the group finds it in the harness list.
        for group, prefix in (('year', 'FACT'), ('policy', 'POLICY'), ('opening', 'OPENING'), ('assumptions', 'ASSUME'),
                              ('law', 'LAW')):
            for place, name in enumerate(fact_fields.VALUES[group], start=1):
                self.assertEqual(constants[engine_fields.constant(prefix, name)], place)
                self.assertEqual(parity_fields.FACT_FIELDS[fact_fields.BASES[group] + place - 1],
                                 f'{fact_fields.LISTS[group]}!{name}')
            self.assertEqual(constants[f'{prefix}_TOTAL'], len(fact_fields.VALUES[group]))
        self.assertEqual((constants['FACT_CPI'], constants['OPENING_ROTH_PLAN_SPOUSE'], constants['LAW_D6'],
                          constants['LAW_E94'], constants['POLICY_ACA_BAND_6_HIGH'], constants['CODE_PHASE_PRE_MEDICARE']),
                         (11, 9, 1, 44, 54, 4))
        self.assertEqual(parity_fields.FACT_FIELDS, engine_fields.load().field_list())


class Export(TestCase):
    """The fixture set: what it holds, that it is sufficient, and that nothing in it is hidden."""

    maxDiff = None

    def test_the_households_and_every_count_are_pinned(self) -> None:
        import older_layout_baseline as older
        import python_baseline as baseline

        names = list(Fixture.households)
        self.assertEqual(names, [*(household.name for household in baseline.households()), *older.PLANS, fixture.OTHER_LAW])
        self.assertEqual((len(baseline.households()), len(older.PLANS), len(names)), (RECORDED, OLDER, HOUSEHOLDS))
        self.assertEqual(RECORDED + OLDER + CONSTRUCTED, HOUSEHOLDS)
        self.assertEqual(dict(Fixture.manifest.counts), {
            'households': HOUSEHOLDS, 'years': YEARS, 'cells': CELLS, 'fact_values': FACT_VALUES,
            'policy_values': POLICY_VALUES, 'values': VALUES})
        self.assertEqual((FACT_VALUES, POLICY_VALUES, FACT_VALUES + POLICY_VALUES),
                         (2 * (YEARS * 51 + HOUSEHOLDS * 79), 2 * YEARS * 54, VALUES))
        self.assertEqual(fixture.read_manifest(Fixture.folder, parity_fields.FACT_FIELDS), Fixture.manifest)
        self.assertEqual((Fixture.folder / 'households.txt').read_text(encoding='ascii').splitlines(), names)
        table = []
        for name, inputs in Fixture.households.items():
            years = len(facts.plan_facts(inputs).years)
            counts = fixture.value_counts(inputs, fixture.varying_path(inputs))
            # The exporter's count, the file's count and the count the plan's length gives are one number.
            self.assertEqual((counts['years'], counts['fact_values'] + counts['policy_values'], len(Fixture.rows[name])),
                             (years, 2 * (years * 105 + 79), 2 * (years * 105 + 79)), name)
            self.assertEqual(sorted(path.name for path in (Fixture.folder / name).iterdir()),
                             ['expected_facts.txt', 'identity.txt', 'inputs.txt'])
            table.append(f'{name} {years} {len(Fixture.rows[name])}\n')
        self.assertEqual(sum(len(rows) for rows in Fixture.rows.values()), VALUES)
        self.assertEqual(sha256(''.join(table).encode('ascii')).hexdigest(), HOUSEHOLD_COUNTS_DIGEST, ''.join(table))
        print(f'\nfacts fixture: {HOUSEHOLDS} households ({RECORDED} recorded, {OLDER} older-layout by '
              f'{fixture.OLDER_PLANS_ROUTE}, {CONSTRUCTED} constructed), {YEARS} plan years, {CELLS} input cells, '
              f'{FACT_VALUES} fact values and {POLICY_VALUES} policy values: {VALUES} expected values')

    def test_the_reloaded_fixture_gives_the_same_inputs_and_the_same_facts(self) -> None:
        compared = 0
        for name, inputs in Fixture.households.items():
            with self.subTest(name):
                back, path = fixture.load_household(Fixture.folder / name)
                self.assertEqual(back, inputs)
                self.assertEqual(facts.law_cells(back), facts.law_cells(inputs))
                self.assertEqual(path, fixture.varying_path(inputs))
                # Every number comes back with its bits: the blocks written again are the same blocks.
                sent = fixture.read_blocks(Fixture.folder / name / 'inputs.txt')
                self.assertEqual({block: [[repr(cell) for cell in row] for row in rows] for block, rows in sent.items()},
                                 {block: [[repr(cell) for cell in row] for row in rows]
                                  for block, rows in fixture.plan_blocks(inputs, path).items()})
                direct = all_bits(fixture.expected_facts(inputs, fixture.varying_path(inputs)))
                self.assertEqual(all_bits(Fixture.rows[name]), direct)
                # From the files alone, and from the eight blocks alone as the VBA engine has them: the
                # same facts and the same federal policy values, although the state policy is not carried.
                self.assertEqual(all_bits(fixture.expected_facts(back, path)), direct)
                alone, _ = fixture.load_household(Fixture.folder / name, identity=False)
                self.assertEqual(all_bits(fixture.expected_facts(alone, path)), direct)
                self.assertEqual((alone.state_policy.jurisdiction, alone.digest), ('FL', ''))
                compared += len(direct)
        self.assertEqual(compared, VALUES)
        self.assertEqual(Counter(inputs.state_policy.jurisdiction for inputs in Fixture.households.values()),
                         {'TX': 28, 'OR': 9, 'CA': 7, 'FL': 4, 'KS': 4, 'MO': 4})

    def test_a_changed_cell_in_a_file_changes_the_recomputed_facts(self) -> None:
        # The check above is shown failing: one unit in the last place of one cell of one file.
        name = 'texas-example'
        inputs = Fixture.households[name]
        identity = fixture.read_blocks(Fixture.folder / name / 'identity.txt')

        def moved(block: str, row: int, column: int = 0, by: float = 0.0) -> Counter[str]:
            """Count, by field, the expected values that move when one cell is one unit larger, or ``by`` larger."""
            blocks = fixture.read_blocks(Fixture.folder / name / 'inputs.txt')
            held = blocks[block][row][column]
            assert isinstance(held, float)
            blocks[block][row][column] = held + by if by else math.nextafter(held, math.inf)
            changed, path = fixture.load_blocks(blocks, identity)
            self.assertNotEqual((changed, path), (inputs, fixture.varying_path(inputs)))
            return Counter(parity_fields.FACT_FIELDS[key[3] - 1] for (key, one), (_, other) in zip(
                all_bits(fixture.expected_facts(changed, path)), all_bits(Fixture.rows[name]), strict=True) if one != other)

        # The entered inflation rate: 1 + rate absorbs the unit, so only the rate itself moves, in the 60 years
        # of the entered path. An opening balance moves in both paths; a law literal moves its computed cell
        # and every year's amount indexed from it, but for the 9 of 120 products that round the unit away;
        # a rate of the varying path moves that path's indexes.
        self.assertEqual(moved('Plan', 13), {'Year!dating_rate': 60})
        self.assertEqual(moved('Plan', 24), {'Opening!taxable': 2})
        self.assertEqual(moved('Law', 239, 1), {'Policy!payroll_wage_cap': 111})
        self.assertEqual(moved('Law', 6, 1), {'Law!D7': 2, 'Law!D8': 2})
        # The first rate of the varying path dates the published amounts, so a unit there moves the dating rate
        # of that path; a unit in a later rate is absorbed by 1 + rate. A tenth of a point there moves that
        # path's price indexes from the second year on, and every amount priced from them.
        self.assertEqual(moved('Samples', 0), {'Year!dating_rate': 60})
        self.assertEqual(moved('Samples', 1), {})
        later = moved('Samples', 1, by=0.001)
        self.assertEqual((later['Year!cpi'], later['Year!tax_index'], later['Year!medical_index']), (59, 59, 59))

    def test_the_expected_file_reads_back_into_the_facts_python_computed(self) -> None:
        years = 0
        for name, inputs in Fixture.households.items():
            for path, rates in ((fixture.ENTERED_PATH, None), (fixture.VARYING_PATH, fixture.varying_path(inputs))):
                with self.subTest(name, path=path):
                    computed = facts.plan_facts(inputs, rates)
                    back = fixture.facts_of(Fixture.rows[name], path)
                    self.assertEqual(back, computed)
                    self.assertEqual([year.year for year in back.years], [year.year for year in computed.years])
                    years += len(back.years)
        self.assertEqual(years, 2 * YEARS)
        # The text, logical and tuple fields each came back as their own type, in a year that holds every kind.
        year = fixture.facts_of(Fixture.rows['texas-example'], fixture.VARYING_PATH).years[0]
        self.assertEqual([type(getattr(year, name)) for name in ('household', 'filing_status', 'working', 'survivor', 'baseline',
                                                                 'aca', 'savings_capacity', 'roth_phaseout', 'year')],
                         [str, str, bool, bool, tuple, tuple, tuple, tuple, int])
        self.assertEqual({year.household for name in Fixture.households
                          for year in fixture.facts_of(Fixture.rows[name], 0).years}, {'Single', 'Joint', 'Survivor'})
        absent = fixture.facts_of(Fixture.rows[fixture.OTHER_LAW], 0)
        self.assertEqual({year.roth_phaseout for year in absent.years}, {None})

    def test_every_field_varies_or_is_named_as_constant(self) -> None:
        seen: dict[int, set[int]] = {}
        for rows in Fixture.rows.values():
            for key, value in rows.items():
                seen.setdefault(key[3], set()).add(fixture.bits(value))
        self.assertEqual(sorted(seen), list(range(1, len(parity_fields.FACT_FIELDS) + 1)))
        constant = [parity_fields.FACT_FIELDS[index - 1] for index, values in sorted(seen.items()) if len(values) == 1]
        self.assertEqual(constant, list(CONSTANT_FIELDS))
        self.assertEqual((len(constant), len(seen) - len(constant)), (10, 174))
        self.assertTrue(all(len(reason) > 20 for reason in CONSTANT_FIELDS.values()))
        # Without the constructed household 76 more fields would hold one number: one tax table serves every record.
        others: dict[int, set[int]] = {}
        for name, rows in Fixture.rows.items():
            if name != fixture.OTHER_LAW:
                for key, value in rows.items():
                    others.setdefault(key[3], set()).add(fixture.bits(value))
        self.assertEqual(sum(len(values) == 1 for values in others.values()), 86)
        print(f'\nfacts fixture: 174 of 184 fields vary; 10 are constant and named: {", ".join(CONSTANT_FIELDS)}')

    def test_each_kind_holds_its_python_type(self) -> None:
        types: dict[str, set[type]] = {}
        allowed = {'whole': {int}, 'flag': {bool}, 'code': {str}}
        for inputs in Fixture.households.values():
            for rates in (None, fixture.varying_path(inputs)):
                computed = facts.plan_facts(inputs, rates)
                for group, records in (('year', computed.years), ('opening', (computed.opening,)),
                                       ('assumptions', (computed.assumptions,))):
                    for name, kind, _, parts, optional, _ in fact_fields.SPECS[group]:
                        found = types.setdefault(f'{group}.{name}', set())
                        for record in records:
                            held = getattr(record, name)
                            parts_held = () if held is None and optional else held if parts else (held,)
                            found.update(type(part) for part in parts_held)
                        self.assertLessEqual(found, allowed.get(kind, {int, float}), f'{group}.{name}')
        self.assertEqual(sorted(name for name, found in types.items() if found == {int, float}), list(MIXED_FIELDS))
        self.assertEqual(len(MIXED_FIELDS), 22)
        kinds = {f'{group}.{spec[0]}': spec[1] for group in ('year', 'opening', 'assumptions') for spec in fact_fields.SPECS[group]}
        self.assertEqual({kinds[name] for name in MIXED_FIELDS}, {'number'})
        # A field that is whole in every fixture but may hold cents is still a number, never a whole number.
        self.assertEqual(sorted(name for name, found in types.items() if found == {int} and kinds[name] == 'number'),
                         ['opening.conversions', 'opening.federal_loss', 'opening.hsa', 'opening.irmaa_lookback',
                          'opening.seasoned', 'opening.state_loss', 'opening.traditional'])

    def test_only_the_history_rule_tells_an_absent_row_from_a_blank_one(self) -> None:
        rows = fixture.HISTORY_ENTRY_ROWS
        blank_rows = Counter(row for inputs in Fixture.households.values()
                             for row, value in inputs.values.items() if value is None)
        self.assertEqual(set(blank_rows), set(rows))
        dated = [name for name, inputs in Fixture.households.items() if rows[0] in inputs.values]
        self.assertEqual((len(dated), [name for name in Fixture.households if name not in dated]),
                         (53, ['older-joint-survivor', 'older-joint-both-living', 'older-single-profile']))
        told: dict[str, Counter[str]] = {}
        for name, inputs in Fixture.households.items():
            values, computed = dict(inputs.values), facts.plan_facts(inputs)
            blank = {row for row, value in values.items() if value is None}
            if name in dated:
                # A blank history row that is absent instead: the facts read only whether the first one exists.
                kept = {row: value for row, value in values.items() if row not in blank - {rows[0]}}
                gone = {row: value for row, value in values.items() if row not in blank}
            else:
                kept = {**values, **dict.fromkeys(rows[1:])}
                gone = {**values, **dict.fromkeys(rows)}
            self.assertEqual(year_fields_differing(computed, facts.plan_facts(with_values(inputs, kept))), {}, name)
            differing = year_fields_differing(computed, facts.plan_facts(with_values(inputs, gone)))
            if differing:
                told[name] = differing
            # The blocks carry it: the same Plan cells either way, and the rule says which it was.
            if blank or name not in dated:
                path = fixture.varying_path(inputs)
                self.assertEqual(fixture.plan_blocks(with_values(inputs, gone), path)['Plan'],
                                 fixture.plan_blocks(inputs, path)['Plan'], name)
            self.assertEqual(fixture.plan_blocks(inputs, (0.0,))['Rules'][3], [name in dated], name)
        # One fact reads the presence of the rows, in the years of two plans whose history rows are or would be blank.
        self.assertEqual(told, {'x-tx-single-aca': Counter({'irmaa_single': 6}),
                                'older-single-profile': Counter({'irmaa_single': 2})})
        # Any other row that is blank where a number belongs stops the engine, so the blocks refuse to write it.
        inputs = Fixture.households['texas-example']
        with self.assertRaisesRegex(ValueError, 'Inputs row 131 needs a number'):
            facts.plan_facts(with_values(inputs, {**inputs.values, 131: None}))
        with self.assertRaisesRegex(ValueError, 'None outside the history entry rows \\[131\\]'):
            fixture.plan_blocks(with_values(inputs, {**inputs.values, 131: None}), (0.0,))

    def test_each_policy_value_is_read_from_the_year_quote(self) -> None:
        inputs = Fixture.households['x-ks-joint-survivor-health']
        self.assertEqual(inputs.state_policy.jurisdiction, 'KS')
        tables = TaxTables.from_cells(facts.law_cells(inputs), state_policy=inputs.state_policy)
        year = facts.plan_facts(inputs, fixture.varying_path(inputs)).years[4]
        names = fact_fields.VALUES['policy']
        base = dict(zip(names, fixture.federal_policy(tables, year), strict=True))
        self.assertEqual((len(base), base['senior_deduction_count']), (54, 2.0))
        real = TaxTables.for_year
        scalars = [name for name, _, _, parts, _, _ in fact_fields.SPECS['policy'] if not parts]
        self.assertEqual(len(scalars), 20)
        for name in scalars:
            attribute = name if name in ('federal_deduction', 'loss_limit', 'senior_deduction_count') else f'_{name}'

            planted = 9 if name == 'senior_deduction_count' else 12345.5

            def other(self: TaxTables, *arguments: Any, attribute: str = attribute, planted: float = planted) -> Any:
                """The year's quote with one value replaced."""
                return replace(real(self, *arguments), **{attribute: planted})

            with self.subTest(name), patch.object(TaxTables, 'for_year', other):
                changed = dict(zip(names, fixture.federal_policy(tables, year), strict=True))
                self.assertEqual({one: changed[one] for one in names if changed[one] != base[one]}, {name: planted})
        # The year is priced with the year's own facts, in the order the annual model passes them.
        seen: list[tuple[Any, ...]] = []
        with patch.object(TaxTables, 'for_year', lambda self, *arguments: seen.append(arguments) or real(self, *arguments)):
            fixture.federal_policy(tables, year)
        self.assertEqual(seen, [(year.year, year.dating_rate, year.tax_index, year.filing_status, year.age, year.spouse_age)])
        # The floors and the bands are the quote's own, and the published 2027 amounts are dated by the path's first rate.
        quote = tables.for_year(*seen[0])
        self.assertEqual([base[f'ordinary_floor_{place}'] for place in range(1, 8)], list(quote._ordinary.floors))
        self.assertEqual([base[f'gains_floor_{place}'] for place in range(1, 4)], list(quote._gains.floors))
        self.assertEqual([base[f'aca_band_{band}_{part}'] for band in range(1, 7) for part in ('start', 'end', 'low', 'high')],
                         [value for band in quote._aca_bands for value in band])
        self.assertEqual(base['payroll_wage_cap'],
                         facts.law_cells(inputs)['B240'] * (year.tax_index / (1 + year.dating_rate)))
        # No plan has a year before 2027, so the amounts for 2026 are never exported: every plan year is priced
        # from the published 2027 rows.
        self.assertEqual(min(year.year for inputs in Fixture.households.values() for year in facts.plan_facts(inputs).years),
                         2027)

    def test_the_constructed_household_changes_only_the_named_law_literals(self) -> None:
        example, other = Fixture.households['texas-example'], Fixture.households[fixture.OTHER_LAW]
        self.assertEqual(replace(other, law=example.law, conventions=example.conventions, digest=example.digest), example)
        self.assertEqual((example.conventions.real_wage_growth, other.conventions.real_wage_growth), (False, True))
        self.assertEqual({inputs.conventions for name, inputs in Fixture.households.items() if name != fixture.OTHER_LAW},
                         {example.conventions})
        wages = [(one.wages, two.wages) for one, two in zip(facts.plan_facts(example).years, facts.plan_facts(other).years)]
        self.assertEqual((sum(one != two for one, two in wages), sum(one > 0 for one, _ in wages)), (24, 24))
        changed = {place for place in example.law if example.law[place] != other.law.get(place)}
        named = {f'{column}{row}' for rows, columns, _ in fixture.OTHER_LAW_RULES for row in rows for column in columns}
        # A literal that is zero stays zero under any factor: the first capital gains rates and the first surcharge tier.
        self.assertEqual((len(named), len(named - changed), set(other.law) - set(example.law)), (84, 4, set()))
        self.assertEqual(changed - named, set(fixture.OTHER_LAW_REMOVED))
        self.assertEqual({example.law[place] for place in named - changed}, {0})

    def test_the_lines_and_branches_the_fixture_does_not_run_are_named(self) -> None:
        tracer = Fixture.tracer
        total = Counter(file for file, _ in tracer.lines())
        missed = tracer.missed()
        self.assertEqual(missed, sorted((file, line) for lines in NOT_RUN.values() for file, line in lines))
        ran = {file: total[file] - sum(1 for one, _ in missed if one == file) for file in total}
        self.assertEqual((dict(total), ran), ({'facts.py': 292, 'plan_inputs.py': 137}, {'facts.py': 284, 'plan_inputs.py': 119}))
        arms = tracer.arms()
        not_taken = tracer.missed_arms()
        self.assertEqual(not_taken, sorted(arm for arms_of in NOT_TAKEN.values() for arm in arms_of))
        by_file = {file: (sum(1 for key in arms if key[0] == file), sum(1 for key, ran in arms.items()
                                                                       if key[0] == file and not ran))
                   for file in ('facts.py', 'plan_inputs.py')}
        self.assertEqual(by_file, {'facts.py': (336, 35), 'plan_inputs.py': (136, 45)})
        print(f'\ncoverage over the fixture set (sys.monitoring; coverage.py is not installed): lines facts.py '
              f'{ran["facts.py"]} of {total["facts.py"]}, plan_inputs.py {ran["plan_inputs.py"]} of '
              f'{total["plan_inputs.py"]}; branch arms facts.py {by_file["facts.py"][0] - by_file["facts.py"][1]} of '
              f'{by_file["facts.py"][0]}, plan_inputs.py {by_file["plan_inputs.py"][0] - by_file["plan_inputs.py"][1]} '
              f'of {by_file["plan_inputs.py"][0]}')


# The lines of code inside functions that no household of the fixture runs, by rule: (file, line).
NOT_RUN: dict[str, tuple[tuple[str, int], ...]] = {
    'scenario_inputs refuses an older layout with falling prices, or with an HSA return of its own and no row 134; '
    'no older plan has either': (('facts.py', 177), ('facts.py', 180)),
    '_real refuses text, a blank or a logical value where a number belongs': (('facts.py', 196),),
    'compound refuses a negative count; no plan year comes before 2026': (('facts.py', 219),),
    'plan_facts refuses a price path of the wrong length or a rate at or below -100%': (
        ('facts.py', 345), ('facts.py', 347)),
    'saved_rows, the v1.7.0 saved-cell view, is no fact and the fixture never calls it': (
        ('facts.py', 509), ('facts.py', 510)),
    'the reader refuses an override on a sheet the workbook does not have': (('plan_inputs.py', 120),),
    'the reader refuses a dated Medicare return that is not valid': (('plan_inputs.py', 142), ('plan_inputs.py', 143)),
    'the reader refuses a workbook without the opening year and the dated returns': (('plan_inputs.py', 160),),
    'a last age before the retirement age: every fixture retires before its last age': (('plan_inputs.py', 167),),
    'the reader refuses a blank scenario name': (('plan_inputs.py', 181),),
    'an unused blank entry reads as zero: no recorded scenario leaves an entry blank': (
        ('plan_inputs.py', 183), ('plan_inputs.py', 185)),
    'the reader refuses a survivor spending share outside zero to one': (('plan_inputs.py', 190),),
    'the reader refuses a fee or a healthcare inflation rate out of range': (('plan_inputs.py', 198),),
    'the reader refuses a workbook of another layout': (
        ('plan_inputs.py', 241), ('plan_inputs.py', 248), ('plan_inputs.py', 251), ('plan_inputs.py', 255)),
    'the reader turns a failed read into one refusal': (
        ('plan_inputs.py', 287), ('plan_inputs.py', 288), ('plan_inputs.py', 289), ('plan_inputs.py', 290)),
}
# The branch arms no household runs, by rule: (file, line, arms not run). A rule of facts.py
# names a condition a VBA port must still get right without a fixture year to show it.
NOT_TAKEN: dict[str, tuple[tuple[str, int, int], ...]] = {
    'facts: a refusal (older layout, non-number, negative count, wrong path)': (
        ('facts.py', 176, 3), ('facts.py', 179, 3), ('facts.py', 195, 2), ('facts.py', 218, 1), ('facts.py', 344, 1),
        ('facts.py', 346, 2)),
    'facts: saved_rows is never called': (('facts.py', 510, 2),),
    'facts: rows 130, 131 and 132 are present in every fixture, so the absent-row arms never run': (
        ('facts.py', 249, 1), ('facts.py', 339, 1), ('facts.py', 341, 1), ('facts.py', 586, 1)),
    'facts: no end_age override, no empty price path, no plan with zero opening balances': (
        ('facts.py', 260, 1), ('facts.py', 338, 1), ('facts.py', 353, 1)),
    'facts: a constant price path at a rate other than the entered one': (('facts.py', 363, 1),),
    'facts: health: a Medicare start age entered as 126 (never), Marketplace cover at 65 or later, a benchmark of zero '
    'beside a premium, a year after the guideline year A214, a Medicare owner who is the spouse in a year that is '
    'not joint': (
        ('facts.py', 423, 1), ('facts.py', 424, 1), ('facts.py', 441, 1), ('facts.py', 442, 1), ('facts.py', 443, 1),
        ('facts.py', 448, 1), ('facts.py', 450, 1), ('facts.py', 478, 1), ('facts.py', 479, 1)),
    'facts: a plan year at step 0, and an owner who has died while the budget is detailed': (
        ('facts.py', 555, 1), ('facts.py', 573, 1), ('facts.py', 575, 1)),
    'facts: early withdrawals planned from an age of 60 or later': (('facts.py', 593, 1),),
    'plan_inputs: an override read through the cell lookup': (('plan_inputs.py', 102, 1),),
    'plan_inputs: a refusal of a sheet, a dated return, a workbook layout, a share or a rate, or a failed read': (
        ('plan_inputs.py', 119, 1), ('plan_inputs.py', 141, 1), ('plan_inputs.py', 142, 2), ('plan_inputs.py', 159, 3),
        ('plan_inputs.py', 166, 1), ('plan_inputs.py', 180, 2), ('plan_inputs.py', 189, 2), ('plan_inputs.py', 197, 3),
        ('plan_inputs.py', 240, 2), ('plan_inputs.py', 242, 2), ('plan_inputs.py', 247, 1), ('plan_inputs.py', 250, 1),
        ('plan_inputs.py', 253, 2), ('plan_inputs.py', 254, 2), ('plan_inputs.py', 287, 2), ('plan_inputs.py', 289, 2)),
    'plan_inputs: a blank entry, a last age at the opening age, a survivor share entered as text or blank': (
        ('plan_inputs.py', 165, 1), ('plan_inputs.py', 182, 9), ('plan_inputs.py', 183, 2), ('plan_inputs.py', 188, 2)),
    'plan_inputs: a tax table without the direct Roth contribution table, read from a workbook': (
        ('plan_inputs.py', 209, 1),),
}


class HostDidNotFinish(Exception):
    """The red test's host run timed out or had no ``soffice``. ``tearDown`` fails or skips the test."""


class FactsInLibreOffice(TestCase):
    """The VBA facts beside the harness in headless LibreOffice: red until the facts modules are written.

    The red test already holds what the facts mode must pass: every household's file of
    actual values equal to Python's bit for bit, with the pinned count compared. Until the
    modules ``parity.FACTS_MODULES`` are in the module list it is an expected failure, and
    ``test_the_facts_mode_is_red_only_because_the_facts_modules_are_not_written`` pins why.
    A host run that does not finish is never the expected failure: ``tearDown`` skips it,
    or fails it with ``ENGINE_PARITY_REQUIRE_CALC=1``. ``RedFacts`` shows this with a
    stand-in for the host.
    """

    created: parity.Outcome
    profile: Path
    folder: Path
    did_not_finish: parity.Outcome | None = None

    @classmethod
    def setUpClass(cls) -> None:
        scratch = TemporaryDirectory(prefix='engine-facts-calc-')
        cls.addClassCleanup(scratch.cleanup)
        cls.profile = Path(scratch.name).resolve() / 'profile'
        cls.folder = Fixture.folder
        cls.created = parity.create_profile(cls.profile)
        if cls.created.status == 'done':
            parity.install_profile(cls.profile, parity.loader_sources())

    def setUp(self) -> None:
        self.did_not_finish = None
        self.settled(self.created)

    def tearDown(self) -> None:
        # Outside the expected-failure marker: a run that did not finish is failed or skipped here.
        if self.did_not_finish is not None:
            self.settled(self.did_not_finish)

    def settled(self, outcome: parity.Outcome) -> None:
        """Apply the fail-not-skip rule to an outcome that should have been ``done``."""
        verdict, reason = parity.settle(outcome, required=parity.calc_required())
        if verdict == 'fail':
            self.fail(reason)
        if verdict == 'skip':
            self.skipTest(reason)

    def run_facts(self) -> tuple[parity.Outcome, parity.FactsReport | None]:
        """Run the facts mode on the exported fixture with the pinned total."""
        return parity.run_facts(self.profile, self.folder, total=VALUES)

    def test_the_facts_mode_is_red_only_because_the_facts_modules_are_not_written(self) -> None:
        outcome, report = self.run_facts()
        self.assertIsNone(report)
        self.assertEqual((outcome.status, outcome.detail),
                         ('failed', 'the facts modules are not written: EnginePlan, EngineFacts, EnginePolicy, ParityFacts'))

    @expectedFailure
    def test_red_until_the_vba_facts_equal_python(self) -> None:
        outcome, report = self.run_facts()
        if outcome.status in ('timeout', 'missing'):
            self.did_not_finish = outcome
            raise HostDidNotFinish(f'{outcome.status}: {outcome.detail}')
        self.assertEqual((outcome.status, outcome.detail), ('done', ''))
        assert report is not None
        self.assertTrue(report.passes, '\n'.join(report.lines()))
        self.assertEqual((len(report.households), report.count('compared'), report.count('differing')),
                         (HOUSEHOLDS, VALUES, 0))


class RedFacts(TestCase):
    """The red facts test against a stand-in for the host: what is its expected failure, and what passes."""

    def result_of(self, answer: Any, *, required: bool) -> tuple[int, int, int, int, int]:
        """Run the red test with ``run_facts`` replaced; return failures, errors, skips, expected failures, successes."""
        class StandIn(FactsInLibreOffice):
            """The red test with no LibreOffice behind it."""

            created = parity.Outcome('done', 0.0)

            @classmethod
            def setUpClass(cls) -> None:
                cls.folder = Fixture.folder

            def run_facts(self) -> tuple[parity.Outcome, parity.FactsReport | None]:
                """Answer as the stand-in host does."""
                return answer()

        result = TestResult()
        with patch.dict(os.environ, {parity.REQUIRE_CALC: '1' if required else '0'}):
            StandIn('test_red_until_the_vba_facts_equal_python').run(result)
        self.assertEqual(result.testsRun, 1)
        return (len(result.failures), len(result.errors), len(result.skipped), len(result.expectedFailures),
                len(result.unexpectedSuccesses))

    def compared(self, change: Any = None) -> tuple[parity.Outcome, parity.FactsReport | None]:
        """A finished run whose output is Python's expected values, with one household's file changed."""
        scratch = TemporaryDirectory(prefix='engine-facts-red-')
        self.addCleanup(scratch.cleanup)
        folder = Path(scratch.name).resolve() / 'fixture'
        folder.mkdir()
        for name in ('manifest.txt', 'households.txt'):
            copyfile(Fixture.folder / name, folder / name)
        for name in Fixture.households:
            (folder / name).mkdir()
            copyfile(Fixture.folder / name / 'expected_facts.txt', folder / name / 'expected_facts.txt')
            copyfile(Fixture.folder / name / 'expected_facts.txt', folder / name / 'actual_facts.txt')
        if change is not None:
            change(folder)
        return parity.Outcome('done', 1.0), parity.compare_facts(folder, total=VALUES)

    def test_a_run_that_does_not_finish_is_never_the_expected_failure(self) -> None:
        for status in ('timeout', 'missing'):
            with self.subTest(status):
                unfinished = lambda status=status: (parity.Outcome(status, 300.0, 'no done-file'), None)  # noqa: E731
                self.assertEqual(self.result_of(unfinished, required=True), (1, 0, 0, 0, 0))
                self.assertEqual(self.result_of(unfinished, required=False), (0, 0, 1, 0, 0))

    def test_the_missing_modules_and_a_host_that_only_answers_done_are_both_red(self) -> None:
        not_written = lambda: (parity.Outcome('failed', 0.0, f'{parity.NOT_WRITTEN}: ParityFacts'), None)  # noqa: E731
        self.assertEqual(self.result_of(not_written, required=True), (0, 0, 0, 1, 0))

        def hollow() -> tuple[parity.Outcome, parity.FactsReport | None]:
            """A host that writes done and no file of values."""
            return self.compared(lambda folder: [path.unlink() for path in folder.glob('*/actual_facts.txt')])

        self.assertEqual(self.result_of(hollow, required=True), (0, 0, 0, 1, 0))

    def test_the_assertions_pass_only_for_every_value_of_every_household_exact(self) -> None:
        self.assertEqual(self.result_of(self.compared, required=True), (0, 0, 0, 0, 1))

        def one_unit(folder: Path) -> None:
            """One unit in the last place of one fact of the last household."""
            path = folder / fixture.OTHER_LAW / 'actual_facts.txt'
            rows, _ = fixture.read_ledger(path, parity_fields.FACT_FIELDS)
            key = next(key for key, value in rows.items() if value > 1.5)
            fixture.write_ledger(path, {**rows, key: math.nextafter(rows[key], math.inf)})

        def a_household_short(folder: Path) -> None:
            """One household is not run and is taken off the list."""
            listed = (folder / 'households.txt').read_text(encoding='ascii').splitlines()
            (folder / 'households.txt').write_text(''.join(f'{name}\n' for name in listed[:-1]), encoding='ascii')
            (folder / listed[-1] / 'actual_facts.txt').unlink()

        for change in (one_unit, a_household_short):
            with self.subTest(change.__name__):
                self.assertEqual(self.result_of(lambda change=change: self.compared(change), required=True), (0, 0, 0, 1, 0))


def missed_lines() -> Iterator[str]:
    """Each line the fixture does not run, as text to paste into ``NOT_RUN`` with its rule."""
    setUpModule()
    try:
        source = {file: (ROOT / 'tools' / 'risk_engine' / file).read_text(encoding='utf-8').splitlines()
                  for file in ('facts.py', 'plan_inputs.py')}
        for file, number in Fixture.tracer.missed():
            yield f'line {file}:{number}: {source[file][number - 1].strip()}'
        for file, number, count in Fixture.tracer.missed_arms():
            yield f'arms {file}:{number} ({count}): {source[file][number - 1].strip()}'
    finally:
        tearDownModule()


if __name__ == '__main__':
    if sys.argv[1:] == ['--missed-lines']:
        print('\n'.join(missed_lines()))
    else:
        main()
