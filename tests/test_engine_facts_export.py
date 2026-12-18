"""Check the facts registry and the facts fixture the VBA engine is compared with.

The registry (``contracts/engine_facts.json``) names every fact once; the fixture is every
household's input blocks and the facts Python computes from them. All data is fictional.
Nothing here needs LibreOffice except ``FactsInLibreOffice``, which runs the VBA facts
(``EnginePlan``, ``EngineFacts``, ``EnginePolicy`` and the harness module ``ParityFacts``)
on every household and compares every value with Python's bit for bit.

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
9. The lines and branches of ``facts.py`` and ``plan_inputs.py`` the fixture does not run
   are named by rule (``test_the_lines_and_branches_the_fixture_does_not_run_are_named``).
10. The constructed households change only what they name, and between them the fixture
    holds negative zero, subnormal and extreme values, and every value of the text code
    tables and coverage choices (``test_the_constructed_households_change_only_what_they_name``,
    ``test_the_fixture_holds_signed_zeros_extremes_and_every_code``).
11. The VBA facts equal Python's: every value of every household, none missing, extra or
    repeated, the pinned count compared, in under the time limit (``FactsInLibreOffice``);
    and a port that is wrong by one seeded change fails by the field it moves (``FactsVerdict``
    shows the verdict against a stand-in host).
"""

from __future__ import annotations

import dis
import math
import os
import re
import sys
import warnings
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import fields, replace
from hashlib import sha256
from io import StringIO
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from types import CodeType, MappingProxyType, ModuleType
from typing import Any
from unittest import TestCase, TestResult, main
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
HOUSEHOLDS, RECORDED, OLDER, CONSTRUCTED, PAYROLL = 65, 52, 3, 7, 3
YEARS = 2710
CONFIRMED_YEARS = 30       # 24, 5 and 1 working years of the three payroll households
CELLS = 158_724
FACT_VALUES = 286_690      # 2 paths x (2,710 years x 51 + 65 households x 79)
POLICY_VALUES = 292_680    # 2 paths x 2,710 years x 54
PAYROLL_VALUES = 840       # 2 paths x 30 confirmed years x 14
VALUES = 580_210
# SHA-256 of one ``name years values`` line a household, in order: the count of values of each household.
HOUSEHOLD_COUNTS_DIGEST = '8ae2bf13f9123718989fe3655f247c8e1b0456c4f2f8dc54afef27b121b1a969'
# The same over the 62 households that have no confirmed payroll: the digest they had before the payroll group.
UNCONFIRMED_COUNTS_DIGEST = '88921b9bc61becbf0940aa7cda92c449d6e79e2a104d466d60519760c68725bf'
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
    'opening.basis', 'opening.federal_loss', 'opening.hsa', 'opening.irmaa_lookback', 'opening.regular', 'opening.roth',
    'opening.state_loss', 'opening.taxable', 'opening.traditional', 'year.aca', 'year.dating_rate',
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


def expected(name: str, inputs: Any, path: Any = None, *, payroll: bool = True) -> dict[fixture.Key, float]:
    """A household's expected values on its own price path, with its confirmed payroll unless told not to."""
    return fixture.expected_facts(inputs, fixture.price_path(name, inputs) if path is None else path,
                                  fixture.confirmed_payroll(name, inputs) if payroll else None)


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
                         {'year': (43, 51), 'policy': (28, 54), 'opening': (14, 22), 'assumptions': (5, 13), 'law': (44, 44),
                          'payroll': (11, 14)})
        self.assertEqual(Counter(registry.kinds().values()), {'number': 174, 'whole': 14, 'flag': 8, 'code': 2})
        self.assertEqual(len(registry.field_list()), 198)
        # The payroll group is last, so no older value moved in the field list.
        self.assertEqual(registry.bases(), {'year': 0, 'policy': 51, 'opening': 105, 'assumptions': 127, 'law': 140,
                                            'payroll': 184})
        self.assertEqual([name for name, kind in registry.kinds().items() if kind == 'code'],
                         ['Year!household', 'Year!filing_status'])
        self.assertEqual([name for name, kind in registry.kinds().items() if kind == 'flag'],
                         ['Year!working', 'Year!survivor', 'Year!has_spouse', 'Year!surcharge_qualifies', 'Year!irmaa_single',
                          'Year!roth_phaseout_present', 'Year!sepp_window', 'Pay!fixed_employer_cents_by_owner_present'])
        self.assertEqual([name for name, kind in registry.kinds().items() if kind == 'whole'],
                         ['Year!year', 'Year!step', 'Year!age', 'Year!spouse_age', 'Year!owner_age', 'Year!medicare_count',
                          'Year!legacy_irmaa_count', 'Policy!senior_deduction_count', 'Opening!year',
                          'Opening!first_ira_year_primary', 'Opening!first_ira_year_spouse', 'Assume!years',
                          'Pay!fixed_employer_cents_by_owner_primary', 'Pay!fixed_employer_cents_by_owner_spouse'])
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
        payroll = dict(registry.blocks[-1])
        payroll['layout'] = [name for name in payroll['layout'] if name != 'spouse_hsa']
        self.assertIn('the Payroll block must give the spouse the columns of the primary, in the same order',
                      engine_fields.problems(replace(registry, blocks=(*registry.blocks[:-1], payroll))))
        self.assertIn('group payroll must list the 11 fields of AnnualPay in order',
                      changed('payroll', lambda found: found[:-1]))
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
        self.assertEqual(len(constants), 287)
        # A constant is a value's place in its group, and the base of the group finds it in the harness list.
        for group, prefix in (('year', 'FACT'), ('policy', 'POLICY'), ('opening', 'OPENING'), ('assumptions', 'ASSUME'),
                              ('law', 'LAW'), ('payroll', 'PAY')):
            for place, name in enumerate(fact_fields.VALUES[group], start=1):
                self.assertEqual(constants[engine_fields.constant(prefix, name)], place)
                self.assertEqual(parity_fields.FACT_FIELDS[fact_fields.BASES[group] + place - 1],
                                 f'{fact_fields.LISTS[group]}!{name}')
            self.assertEqual(constants[f'{prefix}_TOTAL'], len(fact_fields.VALUES[group]))
        self.assertEqual((constants['FACT_CPI'], constants['OPENING_ROTH_PLAN_SPOUSE'], constants['LAW_D6'],
                          constants['LAW_E94'], constants['POLICY_ACA_BAND_6_HIGH'], constants['CODE_PHASE_PRE_MEDICARE']),
                         (11, 9, 1, 44, 54, 4))
        self.assertEqual(parity_fields.FACT_FIELDS, engine_fields.load().field_list())

    def test_the_plan_loader_takes_the_blocks_in_the_generated_order(self) -> None:
        source = (ROOT / 'tools' / 'vba' / 'engine' / 'EnginePlan.bas').read_text(encoding='ascii')
        places = {name: int(place) for name, place in re.findall(r'Private Const BLOCK_(\w+) As Long = (\d+)', source)}
        named = dict(re.findall(r'BlockAt\(BLOCK_(\w+), "(\w+)"\)', source))
        self.assertEqual(places.pop('TOTAL'), len(fact_fields.BLOCKS))
        self.assertEqual(sorted(named), sorted(places))
        self.assertEqual([named[constant] for constant in sorted(places, key=places.__getitem__)],
                         [*fact_fields.BLOCKS, *fact_fields.OPTIONAL_BLOCKS])

    def test_every_test_this_module_names_exists(self) -> None:
        cited = set(re.findall(r'``(test_\w+)``', __doc__ or ''))
        held = {name for value in globals().values() if isinstance(value, type) for name in vars(value)}
        self.assertEqual(len(cited), 10)
        self.assertEqual(sorted(cited - held), [])


class Export(TestCase):
    """The fixture set: what it holds, that it is sufficient, and that nothing in it is hidden."""

    maxDiff = None

    def test_the_households_and_every_count_are_pinned(self) -> None:
        import older_layout_baseline as older
        import python_baseline as baseline

        names = list(Fixture.households)
        self.assertEqual(names, [*(household.name for household in baseline.households()), *older.PLANS, *fixture.CONSTRUCTED,
                                 *fixture.PAYROLL])
        self.assertEqual((len(baseline.households()), len(older.PLANS), len(names)), (RECORDED, OLDER, HOUSEHOLDS))
        self.assertEqual(RECORDED + OLDER + CONSTRUCTED + PAYROLL, HOUSEHOLDS)
        self.assertEqual(dict(Fixture.manifest.counts), {
            'households': HOUSEHOLDS, 'years': YEARS, 'cells': CELLS, 'fact_values': FACT_VALUES,
            'policy_values': POLICY_VALUES, 'payroll_values': PAYROLL_VALUES, 'values': VALUES})
        self.assertEqual((FACT_VALUES, POLICY_VALUES, PAYROLL_VALUES, FACT_VALUES + POLICY_VALUES + PAYROLL_VALUES),
                         (2 * (YEARS * 51 + HOUSEHOLDS * 79), 2 * YEARS * 54, 2 * CONFIRMED_YEARS * 14, VALUES))
        self.assertEqual(fixture.read_manifest(Fixture.folder, parity_fields.FACT_FIELDS), Fixture.manifest)
        self.assertEqual((Fixture.folder / 'households.txt').read_text(encoding='ascii').splitlines(), names)
        table = []
        for name, inputs in Fixture.households.items():
            years = len(facts.plan_facts(inputs).years)
            confirmed = len(fixture.confirmed_payroll(name, inputs) or ())
            counts = fixture.value_counts(inputs, fixture.price_path(name, inputs), confirmed)
            # The exporter's count, the file's count and the count the plan's length gives are one number.
            self.assertEqual((counts['years'], sum(counts[key] for key in counts if key != 'years'), len(Fixture.rows[name])),
                             (years, 2 * (years * 105 + 79 + confirmed * 14), 2 * (years * 105 + 79 + confirmed * 14)), name)
            self.assertEqual(confirmed > 0, name in fixture.PAYROLL, name)
            self.assertEqual(sorted(path.name for path in (Fixture.folder / name).iterdir()),
                             ['expected_facts.txt', 'identity.txt', 'inputs.txt'])
            table.append(f'{name} {years} {len(Fixture.rows[name])}\n')
        self.assertEqual(sum(len(rows) for rows in Fixture.rows.values()), VALUES)
        self.assertEqual(sha256(''.join(table).encode('ascii')).hexdigest(), HOUSEHOLD_COUNTS_DIGEST, ''.join(table))
        self.assertEqual(sha256(''.join(table[:-PAYROLL]).encode('ascii')).hexdigest(), UNCONFIRMED_COUNTS_DIGEST)
        print(f'\nfacts fixture: {HOUSEHOLDS} households ({RECORDED} recorded, {OLDER} older-layout by '
              f'{fixture.OLDER_PLANS_ROUTE}, {CONSTRUCTED} constructed, {PAYROLL} with confirmed payroll), {YEARS} plan '
              f'years ({CONFIRMED_YEARS} confirmed), {CELLS} input cells, {FACT_VALUES} fact values, {POLICY_VALUES} '
              f'policy values and {PAYROLL_VALUES} payroll values: {VALUES} expected values')

    def test_the_reloaded_fixture_gives_the_same_inputs_and_the_same_facts(self) -> None:
        compared = 0
        for name, inputs in Fixture.households.items():
            with self.subTest(name):
                back, path = fixture.load_household(Fixture.folder / name)
                self.assertEqual(back, inputs)
                self.assertEqual(facts.law_cells(back), facts.law_cells(inputs))
                self.assertEqual(path, fixture.price_path(name, inputs))
                # Every number comes back with its bits: the blocks written again are the same blocks.
                sent = fixture.read_blocks(Fixture.folder / name / 'inputs.txt')
                self.assertEqual({block: [[repr(cell) for cell in row] for row in rows] for block, rows in sent.items()
                                  if block != 'Payroll'},
                                 {block: [[repr(cell) for cell in row] for row in rows]
                                  for block, rows in fixture.plan_blocks(inputs, path).items()})
                self.assertEqual('Payroll' in sent, name in fixture.PAYROLL)
                direct = all_bits(expected(name, inputs))
                self.assertEqual(all_bits(Fixture.rows[name]), direct)
                # From the files alone, and from the eight blocks alone as the VBA engine has them: the
                # same facts and the same federal policy values, although the state policy is not carried.
                # test_engine_payroll_facts recomputes the payroll values from the ninth block alone.
                self.assertEqual(all_bits(expected(name, back, path)), direct)
                alone, _ = fixture.load_household(Fixture.folder / name, identity=False)
                unconfirmed = all_bits(expected(name, inputs, payroll=False))
                self.assertEqual(all_bits(fixture.expected_facts(alone, path)), unconfirmed)
                self.assertEqual((alone.state_policy.jurisdiction, alone.digest), ('FL', ''))
                compared += len(unconfirmed)
        self.assertEqual(compared, VALUES - PAYROLL_VALUES)
        self.assertEqual(Counter(inputs.state_policy.jurisdiction for inputs in Fixture.households.values()),
                         {'TX': 29, 'OR': 10, 'CA': 9, 'FL': 5, 'KS': 7, 'MO': 5})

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
            for path, rates in ((fixture.ENTERED_PATH, None), (fixture.VARYING_PATH, fixture.price_path(name, inputs))):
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
        self.assertEqual((len(constant), len(seen) - len(constant)), (10, 188))
        self.assertTrue(all(len(reason) > 20 for reason in CONSTANT_FIELDS.values()))
        # Without the constructed household 76 more fields would hold one number: one tax table serves every record.
        others: dict[int, set[int]] = {}
        for name, rows in Fixture.rows.items():
            if name != fixture.OTHER_LAW:
                for key, value in rows.items():
                    others.setdefault(key[3], set()).add(fixture.bits(value))
        self.assertEqual(sum(len(values) == 1 for values in others.values()), 86)
        print(f'\nfacts fixture: 188 of 198 fields vary; 10 are constant and named: {", ".join(CONSTANT_FIELDS)}')

    def test_each_kind_holds_its_python_type(self) -> None:
        types: dict[str, set[type]] = {}
        allowed = {'whole': {int}, 'flag': {bool}, 'code': {str}}
        for household, inputs in Fixture.households.items():
            for rates in (None, fixture.price_path(household, inputs)):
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
        self.assertEqual(len(MIXED_FIELDS), 27)
        kinds = {f'{group}.{spec[0]}': spec[1] for group in ('year', 'opening', 'assumptions') for spec in fact_fields.SPECS[group]}
        self.assertEqual({kinds[name] for name in MIXED_FIELDS}, {'number'})
        # A field that is whole in every fixture but may hold cents is still a number, never a whole number.
        self.assertEqual(sorted(name for name, found in types.items() if found == {int} and kinds[name] == 'number'),
                         ['opening.conversions', 'opening.seasoned'])

    def test_only_the_history_rule_tells_an_absent_row_from_a_blank_one(self) -> None:
        rows = fixture.HISTORY_ENTRY_ROWS
        blank_rows = Counter(row for inputs in Fixture.households.values()
                             for row, value in inputs.values.items() if value is None)
        self.assertEqual(set(blank_rows), set(rows))
        dated = [name for name, inputs in Fixture.households.items() if rows[0] in inputs.values]
        self.assertEqual((len(dated), [name for name in Fixture.households if name not in dated]),
                         (62, ['older-joint-survivor', 'older-joint-both-living', 'older-single-profile']))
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
                path = fixture.price_path(name, inputs)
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

    def test_the_constructed_households_change_only_what_they_name(self) -> None:
        built = {name: Fixture.households[name] for name in fixture.CONSTRUCTED}
        self.assertEqual(built, fixture.constructed_households(Fixture.households))
        sources = {fixture.ABSENT_ROWS: 'tx-joint', fixture.LATE_MARKETPLACE: 'x-mo-joint-o2-conv-aca',
                   fixture.OWNER_DIES: 'x-ks-joint-survivor-health', fixture.CONSTANT_PATH: 'ca-joint',
                   fixture.SIGNED_ZERO: 'or-joint', fixture.CARE_AND_FIXED: 'x-ks-joint-survivor-health'}
        found = {}
        for name, source in sources.items():
            one, other = Fixture.households[source], built[name]
            # repr tells negative zero from zero, and an absent row from a blank one.
            rows = sorted(row for row in {*one.values, *other.values}
                          if repr(one.values.get(row, 'absent')) != repr(other.values.get(row, 'absent')))
            law = sorted(place for place in {*one.law, *other.law} if one.law.get(place) != other.law.get(place))
            found[name] = (rows, law, one.one_offs != other.one_offs)
            self.assertEqual(replace(other, values=one.values, law=one.law, one_offs=one.one_offs, digest=one.digest), one)
        self.assertEqual(found, {
            fixture.ABSENT_ROWS: ([130, 131, 132], [], False),
            fixture.LATE_MARKETPLACE: ([72, 102, 104, 105, 119], ['A214'], False),
            fixture.OWNER_DIES: ([8, 9, 10, 11, 12, 13, 32, 33, 34, 53, 54, 67, 68, 103, 105, 121, 126], [], False),
            fixture.CONSTANT_PATH: ([], [], False),
            fixture.SIGNED_ZERO: ([10, 12, 25, 26, 27, 29, 30, 31, 32, 33, 34, 35, 36, 44, 46, 51, 52, 88, 92, 103,
                                   106, 112, 122, 123, 127, 128], [], True),
            fixture.CARE_AND_FIXED: ([37, 38, 39, 40, 58, 59, 60, 124], [], False)})
        # The constant path: one rate in every year, and not the entered one.
        inputs = built[fixture.CONSTANT_PATH]
        path = fixture.price_path(fixture.CONSTANT_PATH, inputs)
        self.assertEqual((len(set(path)), path[0]), (1, inputs.values[14] + fixture.CONSTANT_PATH_SHIFT))
        self.assertNotEqual(path[0], inputs.values[14])
        self.assertNotEqual(path, fixture.varying_path(inputs))

    def test_every_household_a_seeded_mutant_needs_is_in_the_fixture(self) -> None:
        # Without LibreOffice: a household the mutant test requires cannot leave the fixture unnoticed.
        self.assertLessEqual(set(MUTANT_HOUSEHOLDS), set(Fixture.households))
        self.assertEqual(len(set(MUTANT_HOUSEHOLDS)), len(MUTANT_HOUSEHOLDS))
        needed = {name for *_, expected in MUTANTS.values() for name in expected}
        self.assertEqual(needed, set(MUTANT_HOUSEHOLDS) - {'texas-example'})
        # Every payroll value is moved by some mutant.
        payroll = {name for name in parity_fields.FACT_FIELDS if name.startswith('Pay!')}
        self.assertEqual((len(payroll), payroll - {field for *_, expected in MUTANTS.values()
                                                   for moved in expected.values() for field in moved}), (14, set()))
        sources = parity.loader_sources()
        for label, (module, text, replacement, expected) in {**MUTANTS, 'short': (*SHORT_INDEX, {'-': []})}.items():
            with self.subTest(label):
                self.assertEqual(sources[module].count(text), 1)
                self.assertNotEqual(text, replacement)
                self.assertTrue(expected)
        self.assertFalse(set(EQUIVALENT_MUTANTS) & set(SURVIVING_MUTANTS))

    def test_the_fixture_holds_signed_zeros_extremes_and_every_code(self) -> None:
        def where(test: Callable[[float], bool]) -> dict[str, int]:
            """The count of expected values that pass the test, by household, where there are any."""
            found = {name: sum(1 for value in rows.values() if test(value)) for name, rows in Fixture.rows.items()}
            return {name: count for name, count in found.items() if count}

        self.assertEqual(where(lambda value: value == 0 and math.copysign(1.0, value) < 0), {fixture.SIGNED_ZERO: 44})
        self.assertEqual(where(lambda value: 0 < abs(value) < sys.float_info.min), {fixture.SIGNED_ZERO: 84})
        self.assertEqual(where(lambda value: abs(value) >= 1e300), {fixture.SIGNED_ZERO: 142})
        magnitudes = [abs(value) for rows in Fixture.rows.values() for value in rows.values() if value]
        self.assertEqual((max(magnitudes), min(magnitudes)), (fixture.LARGEST, fixture.SMALLEST))
        # Every value of each code table a fact holds, and every entered coverage choice for each person.
        codes = {field: {value for rows in Fixture.rows.values() for key, value in rows.items()
                         if parity_fields.FACT_FIELDS[key[3] - 1] == field}
                 for field in ('Year!household', 'Year!filing_status')}
        self.assertEqual(codes, {'Year!household': set(map(float, fact_fields.CODES['household'].values())),
                                 'Year!filing_status': set(map(float, fact_fields.CODES['filing_status'].values()))})
        choices = {row: {inputs.values.get(row) for inputs in Fixture.households.values()} for row in (102, 103)}
        self.assertEqual(choices, {102: {0, 1, 2, 3, 4}, 103: {0, 1, 2, 3, 4}})

    def test_no_fact_of_the_extreme_household_can_overflow(self) -> None:
        """Excel's VBA stops with error 6 where a Double overflows; Python and LibreOffice give infinity.

        So no computation the fixture's extreme values reach may overflow. They reach these, and
        each is bounded here from the facts themselves:

        - the largest double (Inputs row 127) and its negative (row 122) are copied into the
          opening facts with no arithmetic: the values hold their bits;
        - 10^300 (working spending, row 36; the benefit, row 44; the one-time expense of 2031) is
          multiplied by one index, a share of at least one half divides nothing, and at most one
          amount of that size enters a sum: core spending, flexible spending, Social Security,
          cash income and the one-time expense. The largest index is below 2, so each stays
          below 10^301, far from 1.8 x 10^308;
        - the smallest double (rows 46, 51, 112; the one-time expense of 2032) and negative zero
          only become smaller: an underflow is not an error in VBA.
        """
        rows = Fixture.rows[fixture.SIGNED_ZERO]
        entered = Fixture.households[fixture.SIGNED_ZERO].values
        self.assertTrue(all(math.isfinite(value) for name in Fixture.rows for value in Fixture.rows[name].values()))
        large: dict[str, float] = {}
        for key, value in rows.items():
            if abs(value) >= 1e299:
                field = parity_fields.FACT_FIELDS[key[3] - 1]
                large[field] = max(large.get(field, 0.0), abs(value))
        copied = {'Opening!federal_loss': 127, 'Opening!irmaa_lookback_prior_year': 122}
        self.assertEqual(sorted(large), sorted({*copied, 'Year!core_spending', 'Year!flexible_base',
                                                'Year!social_security', 'Year!cash_income', 'Year!one_off'}))
        for field, row in copied.items():
            place = parity_fields.FACT_FIELDS.index(field) + 1
            self.assertEqual({fixture.bits(value) for key, value in rows.items() if key[3] == place},
                             {fixture.bits(float(entered[row]))})
        self.assertEqual(sorted(abs(entered[row]) for row in (122, 127)), [fixture.LARGEST] * 2)
        self.assertLess(max(value for field, value in large.items() if field not in copied), 1e301)
        cpi = parity_fields.FACT_FIELDS.index('Year!cpi') + 1
        self.assertLess(max(value for key, value in rows.items() if key[3] == cpi), 2)
        self.assertGreaterEqual(entered[56], 0.5)
        self.assertEqual({row: entered[row] for row in (36, 44)}, {36: 1e300, 44: 1e300})
        others = [abs(value) for name, held in Fixture.rows.items() if name != fixture.SIGNED_ZERO
                  for value in held.values()]
        self.assertLess(max(others), 1e15)

    def test_the_lines_and_branches_the_fixture_does_not_run_are_named(self) -> None:
        tracer = Fixture.tracer
        total = Counter(file for file, _ in tracer.lines())
        missed = tracer.missed()
        self.assertEqual(missed, sorted((file, line) for lines in NOT_RUN.values() for file, line in lines))
        ran = {file: total[file] - sum(1 for one, _ in missed if one == file) for file in total}
        self.assertEqual((dict(total), ran), ({'facts.py': 297, 'plan_inputs.py': 137}, {'facts.py': 288, 'plan_inputs.py': 119}))
        arms = tracer.arms()
        not_taken = tracer.missed_arms()
        self.assertEqual(not_taken, sorted(arm for arms_of in NOT_TAKEN.values() for arm in arms_of))
        by_file = {file: (sum(1 for key in arms if key[0] == file), sum(1 for key, ran in arms.items()
                                                                       if key[0] == file and not ran))
                   for file in ('facts.py', 'plan_inputs.py')}
        self.assertEqual(by_file, {'facts.py': (340, 18), 'plan_inputs.py': (136, 45)})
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
    'the coverage reader refuses a choice that is not 0 to 4: every entered choice is one': (('facts.py', 434),),
    'saved_rows, the v1.7.0 saved-cell view, is no fact and the fixture never calls it': (
        ('facts.py', 514), ('facts.py', 515)),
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
    'facts: every entered coverage choice is a whole number from 0 to 4': (('facts.py', 433, 1),),
    'facts: saved_rows is never called': (('facts.py', 515, 2),),
    'facts: no end_age override; no empty price path, which only a plan with no years would have (the reader '
    'refuses one); every plan year has a step of 1 or more, so step > 0 never fails': (
        ('facts.py', 338, 1), ('facts.py', 353, 1), ('facts.py', 560, 1)),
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


# The seeded VBA mutants: (module, text, replacement), and, for each household of ``MUTANT_HOUSEHOLDS``
# the mutant moves, fields it must move there. Each is one wrong port a reviewer could miss, and the
# households a mutant moves are exactly those named. Most are caught by one or two households of the
# whole fixture; naming them here makes each such household required: a household removed from the
# fixture, or changed so it no longer takes the arm, fails this test. One mutant at least for each rule
# class of the K-3 design: a year off by one, Int for Fix, negative zero, a swapped spouse row, a dropped
# Rules flag, a present flag ignored, a division regrouped, a Long where a Double is needed, a constant
# of the wrong group, a sum in another order and a wrong code.
CARE = fixture.CARE_AND_FIXED
KS_SURVIVOR = 'x-ks-joint-survivor-health'
LATE_OPEN = 'x-tx-single-late-open'
MUTANT_HOUSEHOLDS = ('texas-example', fixture.ABSENT_ROWS, fixture.SIGNED_ZERO, KS_SURVIVOR, fixture.LATE_MARKETPLACE,
                     'older-joint-survivor', LATE_OPEN, 'x-fl-joint-hsa-limit-aca', 'older-single-profile', CARE,
                     *fixture.PAYROLL)
PAY_CA, PAY_KS, PAY_FIXED = fixture.PAYROLL
MEDICAL_SUM = ('        medical = 0\n        medical = medical + mCell(H_OWN)\n        medical = medical + mCell(H_PARTNER)\n'
               '        medical = medical + mCell(H_DENTAL)\n        medical = medical + mCell(H_PARTNER_DENTAL)\n'
               '        medical = medical + mCell(H_OUT_OF_POCKET)\n        medical = medical + mCell(H_CARE)\n')
MUTANTS: dict[str, tuple[str, str, str, dict[str, list[str]]]] = {
    'Int, not Fix, makes a fraction whole': (
        'EnginePlan', 'w = Fix(x)', 'w = Int(x)',
        {fixture.SIGNED_ZERO: ['Opening!first_ira_year_primary', 'Opening!first_ira_year_spouse']}),
    'the whole-number rule keeps a negative zero': (
        'EnginePlan', '    If w = 0 Then w = 0\n', '', {fixture.SIGNED_ZERO: ['Opening!first_ira_year_primary']}),
    'max keeps its second argument on a tie': (
        'EngineFacts', 'If b > a Then MaxOf = b', 'If b >= a Then MaxOf = b', {fixture.SIGNED_ZERO: ['Year!deferral']}),
    "the spouse's dental premium priced for the primary": (
        'EngineFacts', 'mCell(H_DENTAL) = Entered(112) * index', 'mCell(H_DENTAL) = Entered(113) * index',
        {name: ['Year!medical', 'Year!qualified_medical']
         for name in (KS_SURVIVOR, 'older-joint-survivor', 'older-single-profile', CARE)}),
    "the spouse's flag dropped from the legacy Medicare count": (
        'EngineFacts', 'If age >= 65 Then legacy = 1 + OneIf(hasSpouse And spouseAge >= 65)',
        'If age >= 65 Then legacy = 1', {fixture.ABSENT_ROWS: ['Year!legacy_irmaa_count']}),
    'the guideline table is read only before its own year': (
        'EngineFacts', 'If mYearOf(k) <= EnginePlan_Law(214, COLUMN_A) Then',
        'If mYearOf(k) < EnginePlan_Law(214, COLUMN_A) Then', {fixture.LATE_MARKETPLACE: ['Year!aca_guideline']}),
    'the older single-filer test one year late': (
        'EngineFacts', '(EnginePlan_Whole(Entered(8)) + stepAt - 2 > ', '(EnginePlan_Whole(Entered(8)) + stepAt - 1 > ',
        {'older-joint-survivor': ['Year!irmaa_single']}),
    'the projected single-filer test one year late': (
        'EngineFacts', '(EnginePlan_Whole(Entered(8)) + (stepAt - 2) > ',
        '(EnginePlan_Whole(Entered(8)) + (stepAt - 1) > ',
        {KS_SURVIVOR: ['Year!irmaa_single'], CARE: ['Year!irmaa_single']}),
    'the fixed expense paid in full in its last year': (
        'EngineFacts', 'If mYearOf(k) < Entered(39) Then', 'If mYearOf(k) <= Entered(39) Then',
        {LATE_OPEN: ['Year!core_spending', 'Year!flexible_base'], CARE: ['Year!core_spending', 'Year!flexible_base']}),
    'the opening price index one year short': (
        'EngineFacts', 'openingIndex = EngineFacts_Compound(1 + baseRate, openingYear - BASE_YEAR)',
        'openingIndex = EngineFacts_Compound(1 + baseRate, MaxOf(0, openingYear - BASE_YEAR - 1))',
        {LATE_OPEN: ['Year!tax_index', 'Policy!federal_deduction']}),
    "the spouse's exchange flag read from the primary's row": (
        'EngineFacts', 'If Entered(117) = 1 Then', 'If Entered(116) = 1 Then',
        {'x-fl-joint-hsa-limit-aca': ['Year!aca_actual', 'Year!aca_benchmark', 'Year!aca_guideline']}),
    "the spouse's Part A premium read from the primary's row": (
        'EngineFacts', 'partner = Premium(k, spouse, 109, 111, 103, 107)',
        'partner = Premium(k, spouse, 108, 111, 103, 107)', {KS_SURVIVOR: ['Year!medical'], CARE: ['Year!medical']}),
    "the spouse's Medicare age read from the primary's row": (
        'EngineFacts', 'If mSpouseAge(k) >= Entered(105) Then spouse = 1',
        'If mSpouseAge(k) >= Entered(104) Then spouse = 1',
        {'older-joint-survivor': ['Year!medical', 'Year!medicare_count', 'Year!qualified_medical']}),
    'the dated-history Rules flag dropped': (
        'EngineFacts', 'If EnginePlan_Rule(RULE_DATED_HISTORY) Then', 'If True Then',
        {'older-single-profile': ['Year!irmaa_single']}),
    'the healthcare inflation row ignored when it is present': (
        'EngineFacts', 'If EnginePlan_Has(132) Then', 'If False Then',
        {LATE_OPEN: ['Year!medical', 'Year!medical_index', 'Year!qualified_medical']}),
    'the part-year fixed spending regrouped': (
        'EngineFacts', 'fixed = Entered(38) * Entered(40) / MonthsInYear()',
        'fixed = Entered(38) * (Entered(40) / MonthsInYear())', {CARE: ['Year!core_spending', 'Year!flexible_base']}),
    'the part-year fixed fact regrouped': (
        'EngineFacts', 'fixed = Entered(38) * fixedFactor\n',
        'fixed = Entered(38) * fixedFactor: If mCell(P_YEAR) = Entered(39) Then fixed = Entered(38) * Entered(40) / '
        'MonthsInYear()\n', {CARE: ['Year!fixed_spending', 'Year!flexible_base']}),
    'the part-year fixed factor held in a Long': (
        'EngineFacts', '    Dim fixedFactor As Double', '    Dim fixedFactor As Long',
        {LATE_OPEN: ['Year!fixed_spending', 'Year!flexible_base'], CARE: ['Year!fixed_spending', 'Year!flexible_base']}),
    'the state loss stored at a constant of the assumptions group': (
        'EngineFacts', 'mOpening(OPENING_STATE_LOSS) = Entered(128)', 'mOpening(ASSUME_YEARS) = Entered(128)',
        {fixture.SIGNED_ZERO: ['Opening!state_loss']}),
    'long-term care added first to the medical sum': (
        'EngineFacts', MEDICAL_SUM, MEDICAL_SUM.replace('        medical = medical + mCell(H_CARE)\n', '').replace(
            '        medical = 0\n', '        medical = 0\n        medical = medical + mCell(H_CARE)\n'),
        {CARE: ['Year!medical']}),
    'the qualified medical sum regrouped': (
        'EngineFacts', 'qualified = mCell(H_DENTAL) + mCell(H_PARTNER_DENTAL) + mCell(H_CARE) * Entered(124)',
        'qualified = mCell(H_DENTAL) + (mCell(H_PARTNER_DENTAL) + mCell(H_CARE) * Entered(124))',
        {CARE: ['Year!qualified_medical']}),
    'coverage choice 4 coded as Other, not Marketplace': (
        'EngineFacts', '        ElseIf choice = 4 Then\n            Coverage = CODE_COVERAGE_MARKETPLACE',
        '        ElseIf choice = 4 Then\n            Coverage = CODE_COVERAGE_OTHER',
        {fixture.LATE_MARKETPLACE: ['Year!aca_actual', 'Year!aca_benchmark']}),
    # Confirmed payroll (K-3p): one for each amount AnnualPay.from_quote computes. A change that breaks a
    # check stops the household instead: test_engine_payroll_facts.STOPPING_MUTANTS.
    'the direct health savings deduction left in ordinary wages': (
        'EngineFacts', 'ordinary = federal - EnginePlan_PayrollWhole(r, PAYROLL_COLUMN_DIRECT_HSA)', 'ordinary = federal',
        {PAY_CA: ['Pay!california_addback', 'Pay!federal_income']}),
    'payroll tax without the additional Medicare tax': (
        'EngineFacts', 'EnginePlan_PayrollWhole(r, PAYROLL_COLUMN_MEDICARE) _\n        '
        '+ EnginePlan_PayrollWhole(r, PAYROLL_COLUMN_ADDITIONAL_MEDICARE)',
        'EnginePlan_PayrollWhole(r, PAYROLL_COLUMN_MEDICARE)',
        {name: ['Pay!federal_payroll_tax', 'Pay!pre_tax_cash'] for name in (PAY_CA, PAY_KS)}),
    'the state disability charge left out of pre-tax cash': (
        'EngineFacts', '+ payroll + sdi)', '+ payroll)', {PAY_CA: ['Pay!pre_tax_cash']}),
    'the California add-back computed outside California': (
        'EngineFacts', 'If california Then mPay(k, PAY_CALIFORNIA_ADDBACK)', 'If True Then mPay(k, PAY_CALIFORNIA_ADDBACK)',
        {name: ['Pay!california_addback'] for name in (PAY_KS, PAY_FIXED)}),
    "the spouse's Roth deferral stored as the primary's": (
        'EngineFacts', 'mPay(k, PAY_WORKPLACE_ROTH_PRIMARY + owner - 1) = ', 'mPay(k, PAY_WORKPLACE_ROTH_PRIMARY) = ',
        {PAY_KS: ['Pay!workplace_roth_primary', 'Pay!workplace_roth_spouse']}),
    "the spouse's fixed deposit stored as the primary's": (
        'EngineFacts', 'mPay(k, PAY_FIXED_EMPLOYER_CENTS_BY_OWNER_PRIMARY + owner - 1) = _',
        'mPay(k, PAY_FIXED_EMPLOYER_CENTS_BY_OWNER_PRIMARY) = _',
        {PAY_FIXED: ['Pay!fixed_employer_cents_by_owner_primary', 'Pay!fixed_employer_cents_by_owner_spouse']}),
    'the fixed-deposit flag never set': (
        'EngineFacts', 'mPay(k, PAY_FIXED_EMPLOYER_CENTS_BY_OWNER_PRESENT) = OneIf(hasFixed)',
        'mPay(k, PAY_FIXED_EMPLOYER_CENTS_BY_OWNER_PRESENT) = 0', {PAY_FIXED: ['Pay!fixed_employer_cents_by_owner_present']}),
    'cents passed on as dollars': (
        'EngineFacts', 'Dollars = cents / 100', 'Dollars = cents',
        {name: ['Pay!federal_compensation', 'Pay!pre_tax_cash', *(['Pay!sdi'] if name == PAY_CA else [])]
         for name in fixture.PAYROLL}),
    'the employer match added to the deferral': (
        'EngineFacts', 'match = match + OwnerCents(r, owner, PAYROLL_COLUMN_PRIMARY_MATCH)',
        'traditional = traditional + OwnerCents(r, owner, PAYROLL_COLUMN_PRIMARY_MATCH)',
        {name: ['Pay!employer_match', 'Pay!traditional_deferral'] for name in (PAY_CA, PAY_KS)}),
    "only the primary's health savings deposit counted": (
        'EngineFacts', 'hsa = hsa + OwnerCents(r, owner, PAYROLL_COLUMN_PRIMARY_HSA_DEPOSIT)',
        'hsa = hsa + OwnerCents(r, 1, PAYROLL_COLUMN_PRIMARY_HSA_DEPOSIT)', {PAY_KS: ['Pay!hsa_deposit']}),
    "only the primary's federal wages counted": (
        'EngineFacts', 'federal = federal + OwnerCents(r, owner, PAYROLL_COLUMN_PRIMARY_FEDERAL_WAGES)',
        'federal = federal + OwnerCents(r, 1, PAYROLL_COLUMN_PRIMARY_FEDERAL_WAGES)',
        {name: ['Pay!federal_compensation', 'Pay!federal_income'] for name in (PAY_KS, PAY_FIXED)}),
}
# A price index compounded one year short moves the indexes of every household. It also moves the
# projected wages, so a household with confirmed payroll stops with a refusal instead of comparing;
# test_engine_payroll_facts.STOPPING_MUTANTS holds that, and the households below are the others.
SHORT_INDEX = ('EngineFacts', '    For k = 1 To times\n        result = result * factor',
               '    For k = 2 To times\n        result = result * factor')
# Seeded changes the whole fixture does not catch, measured once in LibreOffice on all households, by
# reason. An equivalent change cannot be caught by any fixture; the others are gaps a wrong port could
# pass through.
EQUIVALENT_MUTANTS = {
    'x * y for y * x in the compound loop': 'IEEE multiplication commutes',
    'a running product for compound off the entered rate': 'the design makes the two equal',
    "the primary's and the spouse's premiums added in the other order": 'the first two adds from zero are exact',
    'Bridge for Pre-Medicare, and the phase boundary at 60 moved': 'no fact reads a phase other than Working',
    'Not covered for None': 'no fact reads either code; only Marketplace and COBRA are read',
    'the opening year held in a Long': 'the opening year is whole',
    'ASSUME_YEARS for OPENING_YEAR + 12, and FACT_STEP for POLICY_LOSS_LIMIT': (
        'each group is its own array, and the two constants have the same value'),
    'a never-enrolled age compared with <=': 'no plan reaches age 126',
    'the best benefit index replaced on a tie': 'a tie keeps the same value',
    'the last one-off match, not the first': 'the exporter refuses duplicate years',
}
SHORT_HOUSEHOLDS = tuple(name for name in MUTANT_HOUSEHOLDS if name not in fixture.PAYROLL)
SURVIVING_MUTANTS = {
    'the asset mix summed from the last class': 'no mix rounds differently in reverse order',
    'max(core - fixed, 0) for max(0, core - fixed)': 'no year has core spending of negative zero',
    'a dropped + 0 that turns a negative zero positive (out-of-pocket, Marketplace, capacity, budget)': (
        'no negative zero reaches those four sums'),
    'a law rate step written -(prior - rate)': 'no law step is a tie, where the sign of zero would differ',
    'a surcharge tier times 12 regrouped': 'every surcharge tier is exact in either grouping',
    'the SEPP age test with <= 60': 'no SEPP owner is exactly 60 in a plan year',
    'text compared without case': 'no text input differs only in case',
    'an uncovered older single filer counted as single': 'no older-layout plan reaches that arm',
}


class FactsInLibreOffice(TestCase):
    """The VBA facts beside the harness in headless LibreOffice, compared with Python bit for bit.

    The modules ``parity.FACTS_MODULES`` run every household of the fixture: every value
    of each household's file of actual values must equal Python's, none missing, extra or
    repeated, with the pinned count compared, within ``parity.FACTS_LIMIT`` seconds. A
    host run that does not finish is skipped, or failed with ``ENGINE_PARITY_REQUIRE_CALC=1``.
    ``FactsVerdict`` runs the same test against a stand-in for the host.
    """

    created: parity.Outcome
    profile: Path
    folder: Path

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
        self.settled(self.created)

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

    def test_the_vba_facts_equal_python_for_every_value_of_every_household(self) -> None:
        outcome, report = self.run_facts()
        if outcome.status in ('timeout', 'missing'):
            self.settled(outcome)
        self.assertEqual((outcome.status, outcome.detail), ('done', ''))
        assert report is not None
        self.assertTrue(report.passes, '\n'.join(report.lines()))
        self.assertEqual((len(report.households), report.count('compared'), report.count('differing'),
                          report.count('missing'), report.count('extra'), report.count('repeated')),
                         (HOUSEHOLDS, VALUES, 0, 0, 0, 0))
        self.assertLess(outcome.seconds, parity.FACTS_LIMIT)
        print(f'\nfacts parity in LibreOffice: {report.summary()}, in {outcome.seconds:.1f} s '
              f'(limit {parity.FACTS_LIMIT:.0f} s)')

    def test_a_port_wrong_by_one_seeded_change_fails_by_the_field_it_moves(self) -> None:
        scratch = TemporaryDirectory(prefix='engine-facts-mutants-')
        self.addCleanup(scratch.cleanup)
        folder = Path(scratch.name).resolve() / 'fixture'
        folder.mkdir()
        copyfile(Fixture.folder / 'manifest.txt', folder / 'manifest.txt')
        (folder / 'households.txt').write_text(''.join(f'{name}\n' for name in MUTANT_HOUSEHOLDS), encoding='ascii')
        for name in MUTANT_HOUSEHOLDS:
            (folder / name).mkdir()
            for file in ('inputs.txt', 'identity.txt', 'expected_facts.txt'):
                copyfile(Fixture.folder / name / file, folder / name / file)
        total = sum(len(Fixture.rows[name]) for name in MUTANT_HOUSEHOLDS)
        moved: dict[str, dict[str, list[str]]] = {}
        # The next test needs the modules as written, whatever this one ends with.
        self.addCleanup(parity.install_profile, self.profile, parity.loader_sources())
        for label, (module, text, replacement, _) in {**MUTANTS, 'short': (*SHORT_INDEX, {})}.items():
            sources = parity.loader_sources()
            self.assertEqual(sources[module].count(text), 1, label)
            parity.install_profile(self.profile, {**sources, module: sources[module].replace(text, replacement)})
            if label == 'short':   # the last one: the payroll households would stop, so they are left out
                (folder / 'households.txt').write_text(''.join(f'{name}\n' for name in SHORT_HOUSEHOLDS), encoding='ascii')
                total = sum(len(Fixture.rows[name]) for name in SHORT_HOUSEHOLDS)
            outcome, report = parity.run_facts(self.profile, folder, total=total)
            if outcome.status in ('timeout', 'missing'):
                self.settled(outcome)
            self.assertEqual((outcome.status, outcome.detail), ('done', ''), label)
            assert report is not None
            self.assertFalse(report.passes, label)
            self.assertEqual((report.count('compared'), report.count('missing'), report.count('extra')), (total, 0, 0))
            moved[label] = {name: sorted(one.by_field) for name, one in report.households.items() if one.by_field}
        parity.install_profile(self.profile, parity.loader_sources())
        short = moved.pop('short')
        self.assertEqual({label: sorted(found) for label, found in moved.items()},
                         {label: sorted(expected) for label, (_, _, _, expected) in MUTANTS.items()})
        for label, (_, _, _, expected) in MUTANTS.items():
            for name, fields_moved in expected.items():
                self.assertLessEqual(set(fields_moved), set(moved[label][name]), (label, name))
        self.assertEqual(sorted(short), sorted(SHORT_HOUSEHOLDS))
        self.assertEqual(len(SHORT_HOUSEHOLDS), len(MUTANT_HOUSEHOLDS) - len(fixture.PAYROLL))
        self.assertTrue(all('Year!cpi' in fields for fields in short.values()))
        print(f'\nfacts parity in LibreOffice: {len(MUTANTS) + 1} seeded VBA mutants each fail by field on '
              f'{len(MUTANT_HOUSEHOLDS)} households ({len(MUTANTS)} on the fields and households named; the short '
              f'price index on the {len(SHORT_HOUSEHOLDS)} without confirmed payroll)')


    def test_vba_refuses_what_python_refuses_with_the_same_reason(self) -> None:
        """A rate that is infinity, NaN or -100%, and a coverage choice that is not 0 to 4, are refused alike."""
        scratch = TemporaryDirectory(prefix='engine-facts-refusals-')
        self.addCleanup(scratch.cleanup)
        folder = Path(scratch.name).resolve()
        name = REFUSAL_HOUSEHOLD
        copyfile(Fixture.folder / name / 'inputs.txt', folder / 'inputs.txt')
        self.addCleanup(parity.install_profile, self.profile, parity.loader_sources())
        parity.install_profile(self.profile, {**parity.loader_sources(), 'FactsRefusals': REFUSAL_MODULE})
        outcome = parity.run_macro(self.profile, 'Standard.FactsRefusals.Refusals_Run',
                                   {parity.FOLDER_VARIABLE: str(folder)}, done=folder / 'done.txt', limit=120.0,
                                   started=folder / 'started.txt')
        if outcome.status in ('timeout', 'missing'):
            self.settled(outcome)
        self.assertEqual((outcome.status, outcome.detail), ('done', ''))
        found = (folder / 'results.txt').read_text(encoding='ascii').splitlines()
        inputs = Fixture.households[name]
        years = len(fixture.price_path(name, inputs))
        python: list[str] = []
        for label, rate in REFUSAL_RATES:
            path = (*fixture.price_path(name, inputs)[:-1], rate)
            python.append(f'{label}: {refusal(lambda: facts.plan_facts(inputs, path))}')
        for label, choice in REFUSAL_CHOICES:
            changed = fixture.changed_plan(inputs, name, {102: choice})
            python.append(f'{label}: {refusal(lambda: facts.plan_facts(changed))}')
        self.assertEqual(found, python)
        self.assertEqual(sum(line.endswith(': none') for line in found), 2)
        self.assertGreater(years, 1)


# The household the refusals change: a couple on the detailed budget with Marketplace years before Medicare.
REFUSAL_HOUSEHOLD = 'x-mo-joint-o2-conv-aca'
# The last rate of the Samples path, by label: the top 32 bits of a double (low half zero), or a whole rate.
REFUSAL_RATES: tuple[tuple[str, float], ...] = (
    ('rate +inf', math.inf), ('rate -inf', -math.inf), ('rate nan', math.nan), ('rate -1', -1.0), ('rate 0', 0.0))
REFUSAL_CHOICES: tuple[tuple[str, float], ...] = (
    ('choice -1', -1.0), ('choice 2.5', 2.5), ('choice 5', 5.0), ('choice 2', 2.0))
REFUSAL_MODULE = '''Option Explicit

' A test module: it changes one input of a loaded household and records whether the facts refuse it.

' The double with these top 32 bits and a zero low half, through a scratch file (no arithmetic).
Private Function FromBits(ByVal folderName As String, ByVal topBits As Long) As Double
    Dim f As Integer
    Dim lowBits As Long
    Dim x As Double
    f = FreeFile
    Open folderName & "/bits.bin" For Binary As #f
    Put #f, 1, lowBits
    Put #f, 5, topBits
    Get #f, 1, x
    Close #f
    FromBits = x
End Function

' Load the household, put x in one cell, build the facts; the error, or "none".
Private Function Tried(ByVal folderName As String, ByVal blockIndex As Long, ByVal r As Long, ByVal x As Double, _
                       ByVal onSamples As Boolean) As String
    On Error GoTo Refused
    ParityLoader_ReadBlocks folderName & "/inputs.txt"
    If r = 0 Then r = EngineInputs_RowTotal(blockIndex)
    EngineInputs_PutNumber blockIndex, r, 1, x
    EnginePlan_Load
    EngineFacts_Build onSamples
    Tried = "none"
    Exit Function
Refused:
    Tried = "Error " & CStr(Err.Number) & ": " & Err.Description
    Resume Finished
Finished:
End Function

' Entry point: always leaves done.txt; error.txt names a failure.
Public Sub Refusals_Run()
    Dim folderName As String
    Dim found As String
    Dim one As String
    On Error GoTo Failed
    folderName = Environ("ENGINE_PARITY_DIR")
    Parity_WriteText folderName & "/started.txt", "started"
    ParityCodec_Begin folderName
    one = Tried(folderName, 8, 0, FromBits(folderName, 2146435072), True)
    found = "rate +inf: " & one
    one = Tried(folderName, 8, 0, FromBits(folderName, -1048576), True)
    found = found & Chr(10) & "rate -inf: " & one
    one = Tried(folderName, 8, 0, FromBits(folderName, 2146959360), True)
    found = found & Chr(10) & "rate nan: " & one
    one = Tried(folderName, 8, 0, -1, True)
    found = found & Chr(10) & "rate -1: " & one
    one = Tried(folderName, 8, 0, 0, True)
    found = found & Chr(10) & "rate 0: " & one
    one = Tried(folderName, 1, 102, -1, False)
    found = found & Chr(10) & "choice -1: " & one
    one = Tried(folderName, 1, 102, 2.5, False)
    found = found & Chr(10) & "choice 2.5: " & one
    one = Tried(folderName, 1, 102, 5, False)
    found = found & Chr(10) & "choice 5: " & one
    one = Tried(folderName, 1, 102, 2, False)
    found = found & Chr(10) & "choice 2: " & one
    ParityCodec_End
    Parity_WriteText folderName & "/results.txt", found
    Parity_WriteText folderName & "/done.txt", "done"
    Exit Sub
Failed:
    Parity_WriteText folderName & "/error.txt", "Error " & CStr(Err.Number) & ": " & Err.Description
    Parity_WriteText folderName & "/done.txt", "failed"
End Sub
'''


def refusal(build: Callable[[], object]) -> str:
    """What the VBA test module writes for one Python computation: the engine's error and reason, or none."""
    try:
        build()
    except ValueError as error:
        return f'Error 20810: {error}'
    return 'none'


class FactsVerdict(TestCase):
    """The facts test against a stand-in for the host: only every value of every household, exact, passes."""

    def result_of(self, answer: Any, *, required: bool) -> tuple[int, int, int, int]:
        """Run the facts test with ``run_facts`` replaced; return failures, errors, skips, successes."""
        class StandIn(FactsInLibreOffice):
            """The facts test with no LibreOffice behind it."""

            created = parity.Outcome('done', 0.0)

            @classmethod
            def setUpClass(cls) -> None:
                cls.folder = Fixture.folder

            def run_facts(self) -> tuple[parity.Outcome, parity.FactsReport | None]:
                """Answer as the stand-in host does."""
                return answer()

        result = TestResult()
        with patch.dict(os.environ, {parity.REQUIRE_CALC: '1' if required else '0'}), redirect_stdout(StringIO()):
            StandIn('test_the_vba_facts_equal_python_for_every_value_of_every_household').run(result)
        self.assertEqual(result.testsRun, 1)
        failed = (len(result.failures), len(result.errors), len(result.skipped))
        return (*failed, 1 - sum(failed))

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

    def test_a_run_that_does_not_finish_fails_or_is_skipped(self) -> None:
        for status in ('timeout', 'missing'):
            with self.subTest(status):
                unfinished = lambda status=status: (parity.Outcome(status, 300.0, 'no done-file'), None)  # noqa: E731
                self.assertEqual(self.result_of(unfinished, required=True), (1, 0, 0, 0))
                self.assertEqual(self.result_of(unfinished, required=False), (0, 0, 1, 0))

    def test_missing_modules_a_hollow_run_and_a_slow_run_fail(self) -> None:
        not_written = lambda: (parity.Outcome('failed', 0.0, f'{parity.NOT_WRITTEN}: ParityFacts'), None)  # noqa: E731
        self.assertEqual(self.result_of(not_written, required=True), (1, 0, 0, 0))

        def hollow() -> tuple[parity.Outcome, parity.FactsReport | None]:
            """A host that writes done and no file of values."""
            return self.compared(lambda folder: [path.unlink() for path in folder.glob('*/actual_facts.txt')])

        self.assertEqual(self.result_of(hollow, required=True), (1, 0, 0, 0))

        def slow() -> tuple[parity.Outcome, parity.FactsReport | None]:
            """An exact run that took the whole limit."""
            return parity.Outcome('done', parity.FACTS_LIMIT), self.compared()[1]

        self.assertEqual(self.result_of(slow, required=True), (1, 0, 0, 0))

    def test_only_every_value_of_every_household_exact_passes(self) -> None:
        self.assertEqual(self.result_of(self.compared, required=True), (0, 0, 0, 1))

        def one_unit(folder: Path) -> None:
            """One unit in the last place of one fact of the last household."""
            path = folder / fixture.CONSTRUCTED[-1] / 'actual_facts.txt'
            rows, _ = fixture.read_ledger(path, parity_fields.FACT_FIELDS)
            key = next(key for key, value in rows.items() if value > 1.5)
            fixture.write_ledger(path, {**rows, key: math.nextafter(rows[key], math.inf)})

        def negative_zero(folder: Path) -> None:
            """A negative zero written as a zero: the bits differ, the numbers compare equal."""
            path = folder / fixture.SIGNED_ZERO / 'actual_facts.txt'
            rows, _ = fixture.read_ledger(path, parity_fields.FACT_FIELDS)
            key = next(key for key, value in rows.items() if value == 0 and math.copysign(1.0, value) < 0)
            fixture.write_ledger(path, {**rows, key: 0.0})

        def a_household_short(folder: Path) -> None:
            """One household is not run and is taken off the list."""
            listed = (folder / 'households.txt').read_text(encoding='ascii').splitlines()
            (folder / 'households.txt').write_text(''.join(f'{name}\n' for name in listed[:-1]), encoding='ascii')
            (folder / listed[-1] / 'actual_facts.txt').unlink()

        for change in (one_unit, negative_zero, a_household_short):
            with self.subTest(change.__name__):
                self.assertEqual(self.result_of(lambda change=change: self.compared(change), required=True), (1, 0, 0, 0))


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
