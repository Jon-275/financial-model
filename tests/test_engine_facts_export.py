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
    ``test_the_fixture_holds_signed_zeros_extremes_and_every_code``). Only the constructed edge
    household holds subnormal facts: 84, counted by field as the record states, and the comparison
    allows them there alone (lead ruling of 2026-12-18;
    ``test_only_the_constructed_edge_household_holds_subnormal_facts_and_they_are_the_recorded_ones``).
11. The VBA facts equal Python's: every value of every household, none missing, extra or
    repeated, the pinned count compared, in under the time limit (``FactsInLibreOffice``);
    and a port that is wrong by one seeded change fails by the field it moves (``FactsVerdict``
    shows the verdict against a stand-in host).
12. The households built for one rule each hold what the rule needs: an asset mix that
    rounds differently in reverse order, surcharges that depend on their grouping and a rate
    step that is a tie, an owner at each bound of the early-withdrawal window, and the
    unpublished tax tables for a single and a joint filer (``Constructed``).
13. Both engines refuse the same inputs: Python's answer to every refusal case is pinned,
    no household of the fixture holds a refused input, and the VBA engine answers every
    case as Python does (``Refusals``, ``test_vba_refuses_what_python_refuses_with_the_same_reason``).
14. Every seeded mutant is defined once against today's modules and ends as
    ``engine_facts_mutants`` names it: caught by field, caught by a refusal, equivalent or a
    named gap (``Mutants``; the whole run is ``MutantReviewInLibreOffice``, with
    ``ENGINE_FACTS_ALL_MUTANTS=1``).
"""

from __future__ import annotations

import dis
import json
import math
import os
import re
import sys
import warnings
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import asdict, fields, replace
from hashlib import sha256
from io import StringIO
from pathlib import Path
from shutil import copyfile, copytree
from tempfile import TemporaryDirectory
from types import CodeType, MappingProxyType, ModuleType
from typing import Any
from unittest import TestCase, TestResult, main
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import engine_facts_mutants as mutants
import engine_fields
import engine_fixture as fixture
import engine_parity as parity
import parity_fields
from risk_engine import fact_fields, facts, money_cap, plan_inputs
from risk_engine.tax import TaxTables
from vba_lint import lint_module
import vba_modules

# The counts the exporter computes for the fixture set. A changed household, plan length or registry moves them.
HOUSEHOLDS, RECORDED, OLDER, CONSTRUCTED, PAYROLL = 71, 52, 3, 12, 4
YEARS = 3070
CONFIRMED_YEARS = 33       # 24, 5, 1 and 3 working years of the four payroll households
CELLS = 173_493
FACT_VALUES = 324_358      # 2 paths x (3,070 years x 51 + 71 households x 79)
POLICY_VALUES = 331_560    # 2 paths x 3,070 years x 54
PAYROLL_VALUES = 924       # 2 paths x 33 confirmed years x 14
VALUES = 656_842
# The refusal cases the fixture holds, how many of them Python refuses, and how many of those the VBA
# engine words differently (it names no row or cell).
REFUSALS, REFUSED, WORDED_DIFFERENTLY = 29, 24, 3
# SHA-256 of one ``name years values`` line a household, in order: the count of values of each household.
HOUSEHOLD_COUNTS_DIGEST = 'b610ad831cc6aa11ff77b64a171ad9931940650b1a5d9a34bd2c7f93526887da'
# The same over the 67 households that have no confirmed payroll: the digest they had before the payroll group.
UNCONFIRMED_COUNTS_DIGEST = '84126d43c979044a082c926a95aa36da64cae2e8b3fddc5b2e3efd1db1d80017'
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
        self.assertEqual(len(cited), 12)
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
            'policy_values': POLICY_VALUES, 'payroll_values': PAYROLL_VALUES, 'values': VALUES, 'refusals': REFUSALS})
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
                         {'TX': 34, 'OR': 10, 'CA': 10, 'FL': 5, 'KS': 7, 'MO': 5})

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
                         (HOUSEHOLDS - OLDER, ['older-joint-survivor', 'older-joint-both-living', 'older-single-profile']))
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
                   fixture.SIGNED_ZERO: 'or-joint', fixture.CARE_AND_FIXED: 'x-ks-joint-survivor-health',
                   fixture.SEPP_AT_60: 'texas-example', fixture.SEPP_FROM_57: 'texas-example',
                   fixture.UNPUBLISHED_SINGLE: 'texas-example', fixture.UNPUBLISHED_JOINT: 'tx-joint',
                   fixture.UNEVEN_MIX: 'texas-example'}
        self.assertEqual([fixture.OTHER_LAW, *sources], list(fixture.CONSTRUCTED))
        found = {}
        for name, source in sources.items():
            one, other = Fixture.households[source], built[name]
            # repr tells negative zero from zero, and an absent row from a blank one.
            rows = sorted(row for row in {*one.values, *other.values}
                          if repr(one.values.get(row, 'absent')) != repr(other.values.get(row, 'absent')))
            law = sorted(place for place in {*one.law, *other.law} if one.law.get(place) != other.law.get(place))
            found[name] = (rows, law, one.one_offs != other.one_offs)
            # Only the uneven mix has another allocation, and it has nothing else.
            self.assertEqual(one.allocation != other.allocation, name == fixture.UNEVEN_MIX)
            self.assertEqual(replace(other, values=one.values, law=one.law, one_offs=one.one_offs, digest=one.digest,
                                     allocation=one.allocation), one)
        self.assertEqual(found, {
            fixture.ABSENT_ROWS: ([130, 131, 132], [], False),
            fixture.LATE_MARKETPLACE: ([72, 102, 104, 105, 119], ['A214'], False),
            fixture.OWNER_DIES: ([8, 9, 10, 11, 12, 13, 32, 33, 34, 53, 54, 67, 68, 103, 105, 121, 126], [], False),
            fixture.CONSTANT_PATH: ([], [], False),
            fixture.SIGNED_ZERO: ([10, 12, 25, 26, 27, 29, 30, 31, 32, 33, 34, 35, 36, 44, 46, 51, 52, 88, 92, 103,
                                   106, 112, 122, 123, 127, 128], [], True),
            fixture.CARE_AND_FIXED: ([37, 38, 39, 40, 58, 59, 60, 124], [], False),
            fixture.SEPP_AT_60: ([68], [], False), fixture.SEPP_FROM_57: ([10, 68], [], False),
            fixture.UNPUBLISHED_SINGLE: ([], ['B219'], False), fixture.UNPUBLISHED_JOINT: ([], ['B219'], False),
            fixture.UNEVEN_MIX: ([], [], False)})
        # The constant path: one rate in every year, and not the entered one.
        inputs = built[fixture.CONSTANT_PATH]
        path = fixture.price_path(fixture.CONSTANT_PATH, inputs)
        self.assertEqual((len(set(path)), path[0]), (1, inputs.values[14] + fixture.CONSTANT_PATH_SHIFT))
        self.assertNotEqual(path[0], inputs.values[14])
        self.assertNotEqual(path, fixture.varying_path(inputs))

    def test_the_fixture_holds_signed_zeros_extremes_and_every_code(self) -> None:
        def where(test: Callable[[float], bool]) -> dict[str, int]:
            """The count of expected values that pass the test, by household, where there are any."""
            found = {name: sum(1 for value in rows.values() if test(value)) for name, rows in Fixture.rows.items()}
            return {name: count for name, count in found.items() if count}

        self.assertEqual(where(lambda value: value == 0 and math.copysign(1.0, value) < 0), {fixture.SIGNED_ZERO: 44})
        self.assertEqual(where(lambda value: 0 < abs(value) < sys.float_info.min), {fixture.SIGNED_ZERO: 84})
        # The largest amounts the money-input cap admits: 10^12 an entry, 8 x 10^12 for a year's one-time expenses.
        self.assertEqual(where(lambda value: abs(value) >= fixture.LARGEST), {fixture.SIGNED_ZERO: 142})
        magnitudes = [abs(value) for rows in Fixture.rows.values() for value in rows.values() if value]
        self.assertEqual((fixture.LARGEST_EXPENSES <= max(magnitudes) < 2 * fixture.LARGEST_EXPENSES, min(magnitudes)),
                         (True, fixture.SMALLEST))
        # Every value of each code table a fact holds, and every entered coverage choice for each person.
        codes = {field: {value for rows in Fixture.rows.values() for key, value in rows.items()
                         if parity_fields.FACT_FIELDS[key[3] - 1] == field}
                 for field in ('Year!household', 'Year!filing_status')}
        self.assertEqual(codes, {'Year!household': set(map(float, fact_fields.CODES['household'].values())),
                                 'Year!filing_status': set(map(float, fact_fields.CODES['filing_status'].values()))})
        choices = {row: {inputs.values.get(row) for inputs in Fixture.households.values()} for row in (102, 103)}
        self.assertEqual(choices, {102: {0, 1, 2, 3, 4}, 103: {0, 1, 2, 3, 4}})

    def test_only_the_constructed_edge_household_holds_subnormal_facts_and_they_are_the_recorded_ones(self) -> None:
        # Lead ruling of 2026-12-18 (option (a)): a compared fact may be subnormal only in the constructed edge
        # household, and its subnormal facts are counted and named, by field, in the record and the decision record.
        found = {name: Counter(parity_fields.FACT_FIELDS[key[3] - 1] for key, value in rows.items()
                               if 0 < abs(value) < sys.float_info.min)
                 for name, rows in Fixture.rows.items()}
        self.assertEqual({name: dict(counts) for name, counts in found.items() if counts},
                         {fixture.SIGNED_ZERO: dict(parity.SUBNORMAL_FACTS)})
        self.assertEqual((parity.SUBNORMAL_HOUSEHOLDS, sum(count for _, count in parity.SUBNORMAL_FACTS), VALUES),
                         ((fixture.SIGNED_ZERO,), 84, 656_842))
        by_field = ', '.join(f'`{name}` {count}' for name, count in parity.SUBNORMAL_FACTS)
        for document in ('docs/development/excel-digits.md', 'docs/decisions/engine-architecture.md'):
            text = ' '.join((ROOT / document).read_text(encoding='utf-8').split())
            self.assertIn(f'84 of the 656,842 compared facts ({by_field})', text, document)
            self.assertIn('lead ruling of 2026-12-18', text, document)
            self.assertNotIn('for the lead to rule on', text, document)
        # The comparison: every household compared with itself passes, the edge household's subnormal facts counted
        # on both sides and named; a subnormal fact in any other household fails it by name.
        with TemporaryDirectory(prefix='engine-facts-subnormal-') as scratch:
            folder = Path(scratch) / 'fixture'
            copytree(Fixture.folder, folder)
            for name in Fixture.households:
                copyfile(folder / name / 'expected_facts.txt', folder / name / 'actual_facts.txt')
            report = parity.compare_facts(folder, total=VALUES)
            self.assertTrue(report.values_pass)
            self.assertEqual({name: one.subnormal for name, one in report.households.items() if one.subnormal},
                             {fixture.SIGNED_ZERO: 2 * 84})
            self.assertTrue(any(line.startswith(f'{fixture.SIGNED_ZERO}: 168 subnormal values (allowed, the '
                                                'constructed edge household): ') for line in report.lines()))
            with patch.object(parity, 'SUBNORMAL_HOUSEHOLDS', ()):
                self.assertFalse(parity.compare_facts(folder, total=VALUES).values_pass)
            other = next(name for name in Fixture.households if name != fixture.SIGNED_ZERO)
            rows = dict(Fixture.rows[other])
            rows[next(iter(rows))] = fixture.SMALLEST
            for file in ('expected_facts.txt', 'actual_facts.txt'):
                fixture.write_ledger(folder / other / file, rows)
            planted = parity.compare_facts(folder, total=VALUES)
            self.assertEqual((planted.values_pass, planted.households[other].differing, planted.households[other].subnormal),
                             (False, 0, 2))
            self.assertTrue(any(line.startswith(f'{other}: 2 subnormal values (refused): ') for line in planted.lines()))

    def test_no_fact_of_the_extreme_household_can_overflow(self) -> None:
        """Excel's VBA stops with error 6 where a Double overflows; Python and LibreOffice give infinity.

        So no computation the fixture's extreme values reach may overflow. The money-input cap
        (``risk_engine.money_cap``) bounds them: an entry is at most 10^12 dollars in size and a
        year's one-time expenses 8 x 10^12, and a plan above either is refused before any fact is
        built. The extreme household holds exactly those bounds, and each is bounded here from
        the facts themselves:

        - the cap (Inputs row 127) and its negative (row 122) are copied into the opening facts
          with no arithmetic: the values hold their bits;
        - the cap (working spending, row 36; the benefit, row 44) and the expense bound (the
          one-time expense of 2031) are multiplied by one index, a share of at least one half
          divides nothing, and at most one amount of that size enters a sum. The largest index
          is below 2, so every fact stays below 10^14, far from 1.8 x 10^308;
        - the smallest double (rows 46, 51, 112; the one-time expense of 2032) and negative zero
          only become smaller: an underflow is not an error in VBA.
        """
        rows = Fixture.rows[fixture.SIGNED_ZERO]
        inputs = Fixture.households[fixture.SIGNED_ZERO]
        entered = inputs.values
        self.assertEqual((fixture.LARGEST, fixture.LARGEST_EXPENSES), (money_cap.MONEY_CAP, money_cap.EXPENSE_TOTAL_CAP))
        self.assertEqual((fixture.LARGEST, fixture.LARGEST_EXPENSES), (1e12, 8e12))
        self.assertTrue(all(math.isfinite(value) for name in Fixture.rows for value in Fixture.rows[name].values()))
        large: dict[str, float] = {}
        for key, value in rows.items():
            if abs(value) >= fixture.LARGEST:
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
        self.assertLess(max(large.values()), 1e14)
        cpi = parity_fields.FACT_FIELDS.index('Year!cpi') + 1
        self.assertLess(max(value for key, value in rows.items() if key[3] == cpi), 2)
        self.assertGreaterEqual(entered[56], 0.5)
        self.assertEqual({row: entered[row] for row in (36, 44)}, {36: fixture.LARGEST, 44: fixture.LARGEST})
        self.assertEqual(inputs.one_offs[2031], fixture.LARGEST_EXPENSES)
        # One dollar more in any of them, and the plan is refused before a fact is built.
        for change in ({'values': {**entered, 36: fixture.LARGEST + 1}},
                       {'one_offs': {**inputs.one_offs, 2031: fixture.LARGEST_EXPENSES + 1}}):
            with self.assertRaisesRegex(money_cap.InputAboveCap, 'InputAboveCap'):
                replace(inputs, **change)
        others = [abs(value) for name, held in Fixture.rows.items() if name != fixture.SIGNED_ZERO
                  for value in held.values()]
        self.assertLess(max(others), fixture.LARGEST)

    def test_the_lines_and_branches_the_fixture_does_not_run_are_named(self) -> None:
        tracer = Fixture.tracer
        total = Counter(file for file, _ in tracer.lines())
        missed = tracer.missed()
        self.assertEqual(missed, sorted((file, line) for lines in NOT_RUN.values() for file, line in lines))
        ran = {file: total[file] - sum(1 for one, _ in missed if one == file) for file in total}
        self.assertEqual((dict(total), ran), ({'facts.py': 301, 'plan_inputs.py': 139}, {'facts.py': 297, 'plan_inputs.py': 121}))
        arms = tracer.arms()
        not_taken = tracer.missed_arms()
        self.assertEqual(not_taken, sorted(arm for arms_of in NOT_TAKEN.values() for arm in arms_of))
        by_file = {file: (sum(1 for key in arms if key[0] == file), sum(1 for key, ran in arms.items()
                                                                       if key[0] == file and not ran))
                   for file in ('facts.py', 'plan_inputs.py')}
        self.assertEqual(by_file, {'facts.py': (346, 12), 'plan_inputs.py': (136, 45)})
        print(f'\ncoverage over the fixture set (sys.monitoring; coverage.py is not installed): lines facts.py '
              f'{ran["facts.py"]} of {total["facts.py"]}, plan_inputs.py {ran["plan_inputs.py"]} of '
              f'{total["plan_inputs.py"]}; branch arms facts.py {by_file["facts.py"][0] - by_file["facts.py"][1]} of '
              f'{by_file["facts.py"][0]}, plan_inputs.py {by_file["plan_inputs.py"][0] - by_file["plan_inputs.py"][1]} '
              f'of {by_file["plan_inputs.py"][0]}')


# The lines of code inside functions that neither a household of the fixture nor a refusal case runs, by
# rule: (file, line). The refusal cases run the refusals of the facts: a non-number, a negative count, a
# wrong price path, an entered rate, a coverage choice and an account owner.
NOT_RUN: dict[str, tuple[tuple[str, int], ...]] = {
    'scenario_inputs refuses an older layout with falling prices, or with an HSA return of its own and no row 134; '
    'no older plan has either': (('facts.py', 177), ('facts.py', 180)),
    'saved_rows, the v1.7.0 saved-cell view, is no fact and the fixture never calls it': (
        ('facts.py', 518), ('facts.py', 519)),
    'the reader refuses an override on a sheet the workbook does not have': (('plan_inputs.py', 125),),
    'the reader refuses a dated Medicare return that is not valid': (('plan_inputs.py', 147), ('plan_inputs.py', 148)),
    'the reader refuses a workbook without the opening year and the dated returns': (('plan_inputs.py', 165),),
    'a last age before the retirement age: every fixture retires before its last age': (('plan_inputs.py', 172),),
    'the reader refuses a blank scenario name': (('plan_inputs.py', 186),),
    'an unused blank entry reads as zero: no recorded scenario leaves an entry blank': (
        ('plan_inputs.py', 188), ('plan_inputs.py', 190)),
    'the reader refuses a survivor spending share outside zero to one': (('plan_inputs.py', 195),),
    'the reader refuses a fee or a healthcare inflation rate out of range': (('plan_inputs.py', 203),),
    'the reader refuses a workbook of another layout': (
        ('plan_inputs.py', 246), ('plan_inputs.py', 255), ('plan_inputs.py', 258), ('plan_inputs.py', 262)),
    'the reader turns a failed read into one refusal': (
        ('plan_inputs.py', 294), ('plan_inputs.py', 295), ('plan_inputs.py', 296), ('plan_inputs.py', 297)),
}
# The branch arms no household runs, by rule: (file, line, arms not run). A rule of facts.py
# names a condition a VBA port must still get right without a fixture year to show it.
NOT_TAKEN: dict[str, tuple[tuple[str, int, int], ...]] = {
    'facts: a refusal of an older layout, and of a logical value where a number belongs (no file holds one)': (
        ('facts.py', 176, 3), ('facts.py', 179, 3), ('facts.py', 195, 1)),
    'facts: saved_rows is never called': (('facts.py', 519, 2),),
    'facts: no end_age override; no empty price path, which only a plan with no years would have (the reader '
    'refuses one); every plan year has a step of 1 or more, so step > 0 never fails': (
        ('facts.py', 340, 1), ('facts.py', 357, 1), ('facts.py', 566, 1)),
    'plan_inputs: an override read through the cell lookup': (('plan_inputs.py', 107, 1),),
    'plan_inputs: a refusal of a sheet, a dated return, a workbook layout, a share or a rate, or a failed read': (
        ('plan_inputs.py', 124, 1), ('plan_inputs.py', 146, 1), ('plan_inputs.py', 147, 2), ('plan_inputs.py', 164, 3),
        ('plan_inputs.py', 171, 1), ('plan_inputs.py', 185, 2), ('plan_inputs.py', 194, 2), ('plan_inputs.py', 202, 3),
        ('plan_inputs.py', 245, 2), ('plan_inputs.py', 247, 2), ('plan_inputs.py', 254, 1), ('plan_inputs.py', 257, 1),
        ('plan_inputs.py', 260, 2), ('plan_inputs.py', 261, 2), ('plan_inputs.py', 294, 2), ('plan_inputs.py', 296, 2)),
    'plan_inputs: a blank entry, a last age at the opening age, a survivor share entered as text or blank': (
        ('plan_inputs.py', 170, 1), ('plan_inputs.py', 187, 9), ('plan_inputs.py', 188, 2), ('plan_inputs.py', 193, 2)),
    'plan_inputs: a tax table without the direct Roth contribution table, read from a workbook': (
        ('plan_inputs.py', 214, 1),),
}



class Constructed(TestCase):
    """The households built for one rule each hold what the rule needs, so the rule's mutant can be caught."""

    def test_the_uneven_mix_rounds_differently_in_reverse_order(self) -> None:
        # The left-to-right rule of the asset mix: every account return and brokerage yield of this
        # household changes when its products are added from the last asset. No other household has one.
        differing = {}
        for name, inputs in Fixture.households.items():
            forward, backward = fixture.mix_sums(inputs), fixture.mix_sums(inputs, reverse=True)
            self.assertEqual(len(forward), 12)
            computed = facts.assumptions(inputs)
            self.assertEqual(list(map(fixture.bits, forward)), list(map(fixture.bits, (
                *computed.returns_working, *computed.yields_working, *computed.returns_retired,
                *computed.yields_retired))), name)
            if forward != backward:
                differing[name] = sum(one != other for one, other in zip(forward, backward))
        self.assertEqual(differing, {fixture.UNEVEN_MIX: 12})
        mix = Fixture.households[fixture.UNEVEN_MIX].allocation
        rows = [*mix.working, *mix.retirement]
        self.assertEqual((len(set(rows)), {round(sum(row), 12) for row in rows}), (8, {1.0}))
        self.assertEqual(len({inputs.allocation.working + inputs.allocation.retirement
                              for inputs in Fixture.households.values()}), 4)
        # The search refuses a plan in which it finds no such mix: one with every mean and yield zero.
        flat = replace(mix, means=(0.0,) * 5, qualified_yields=(0.0,) * 5, ordinary_yields=(0.0,) * 5)
        with self.assertRaisesRegex(ValueError, 'No whole-percent mix of this plan rounds differently'):
            fixture.uneven_mix(replace(Fixture.households['texas-example'], allocation=flat))

    def test_the_other_law_surcharges_depend_on_their_grouping_and_one_rate_step_is_a_tie(self) -> None:
        def regrouped(law: Any) -> list[int]:
            """The surcharge rows whose annual amount differs when each part is multiplied by 12 first."""
            return [row for row in facts.SURCHARGE_ROWS
                    if (law[f'C{row}'] + law[f'D{row}']) * 12 != law[f'C{row}'] * 12 + law[f'D{row}'] * 12]

        found = {name: regrouped(inputs.law) for name, inputs in Fixture.households.items() if regrouped(inputs.law)}
        self.assertEqual(found, {fixture.OTHER_LAW: [91, 92, 94]})
        cells = facts.law_cells(Fixture.households[fixture.OTHER_LAW])
        for row in found[fixture.OTHER_LAW]:
            self.assertEqual(cells[f'E{row}'], (cells[f'C{row}'] + cells[f'D{row}']) * 12)
        # A rate step of zero is +0.0 as ``rate - prior`` and -0.0 as ``-(prior - rate)``: only a tie tells them apart.
        ties = {name: [f'D{row}' for start, length in facts.BRACKET_TABLES for row in range(start + 1, start + length)
                       if inputs.law[f'B{row}'] == inputs.law[f'B{row - 1}']]
                for name, inputs in Fixture.households.items()}
        self.assertEqual({name: places for name, places in ties.items() if places}, {fixture.OTHER_LAW: ['D10']})
        self.assertEqual(fixture.OTHER_LAW_TIE, ('B10', 'B9'))
        self.assertEqual((fixture.bits(cells['D10']), fixture.bits(-(cells['B9'] - cells['B10']))),
                         (fixture.bits(0.0), fixture.bits(-0.0)))

    def test_the_early_withdrawal_households_sit_on_both_bounds_of_the_window(self) -> None:
        def window(name: str, *, at_most: bool = False, years: int = 5) -> list[int]:
            """The owner ages with the window open, by Python's rule or with one bound of it changed."""
            inputs = Fixture.households[name]
            entered = inputs.values
            owner = int(entered[97]) - 1
            start = int(entered[8 + owner]) + max(1, int(entered[10]) - int(entered[8]))
            ages = [year.owner_age for year in facts.plan_facts(inputs).years
                    if entered[68] == 1 and not year.working and (start <= 60 if at_most else start < 60)
                    and year.owner_age < max(60, start + years)]
            if not at_most and years == 5:
                self.assertEqual(ages, [year.owner_age for year in facts.plan_facts(inputs).years if year.sepp_window])
            return ages

        elected = {name: window(name) for name, inputs in Fixture.households.items() if inputs.values.get(68) == 1}
        self.assertEqual(elected, {'x-fl-joint-sepp-spouse-owner': list(range(51, 60)),
                                   fixture.OWNER_DIES: [], fixture.SEPP_AT_60: [],
                                   fixture.SEPP_FROM_57: [57, 58, 59, 60, 61]})
        # At exactly 60 the window is closed; a test written ``<= 60`` would open it for five years.
        self.assertEqual(window(fixture.SEPP_AT_60, at_most=True), [60, 61, 62, 63, 64])
        # From 57 the window ends at 62, five years on and past 60; a year short shows only there.
        self.assertEqual(window(fixture.SEPP_FROM_57, years=4), [57, 58, 59, 60])
        self.assertEqual(window('x-fl-joint-sepp-spouse-owner', years=4), list(range(51, 60)))

    def test_the_unpublished_households_price_from_the_older_rows(self) -> None:
        switch = Counter(inputs.law.get('B219') for inputs in Fixture.households.values())
        self.assertEqual(switch, {1: HOUSEHOLDS - 2, 0: 2})
        names = fact_fields.VALUES['policy']
        moved: dict[str, int] = {}
        for name, source in ((fixture.UNPUBLISHED_SINGLE, 'texas-example'), (fixture.UNPUBLISHED_JOINT, 'tx-joint')):
            one, other = Fixture.rows[source], Fixture.rows[name]
            self.assertEqual(list(one), list(other))
            differing = Counter(parity_fields.FACT_FIELDS[key[3] - 1] for key in one
                                if fixture.bits(one[key]) != fixture.bits(other[key]))
            # Only federal policy values move: no fact reads the switch.
            self.assertTrue(all(field.startswith('Policy!') for field in differing), differing)
            moved[name] = len(differing)
            inputs = Fixture.households[name]
            self.assertEqual({year.filing_status for year in facts.plan_facts(inputs).years},
                             {'Single' if name == fixture.UNPUBLISHED_SINGLE else 'MFJ'})
            # The amounts are the table's older rows times the tax index alone, each read as ``for_year`` gives it.
            tables = TaxTables.from_cells(facts.law_cells(inputs), state_policy=inputs.state_policy)
            year = facts.plan_facts(inputs).years[3]
            policy = dict(zip(names, fixture.federal_policy(tables, year), strict=True))
            single = name == fixture.UNPUBLISHED_SINGLE
            self.assertEqual(policy['payroll_wage_cap'], inputs.law['B51'] * year.tax_index)
            self.assertEqual(policy['amt_threshold'], inputs.law['B85'] * year.tax_index)
            self.assertEqual(policy['amt_exemption'], inputs.law['B174' if single else 'B80'] * year.tax_index)
            self.assertEqual(policy['amt_phaseout'], inputs.law['B175' if single else 'B81'] * year.tax_index)
            self.assertEqual(policy['federal_deduction'], inputs.law['B171' if single else 'B23'] * year.tax_index)
            self.assertEqual(policy['ordinary_floor_2'], inputs.law['C145' if single else 'C7'] * year.tax_index)
            self.assertEqual(policy['gains_floor_2'], inputs.law['C155' if single else 'C18'] * year.tax_index)
        self.assertEqual(moved, UNPUBLISHED_FIELDS_MOVED)

    def test_the_vba_arms_no_plan_year_reaches_are_named(self) -> None:
        # Two arms of the VBA port are for a plan year before 2027, and the fixture has none: the premium
        # contribution bands of row 204 (EnginePolicy) and the Roth phase-out rows 256 to 259 with rows 61
        # and 62 times the tax index (EngineFacts). A wrong port there passes; each has a seeded mutant
        # that is named as a gap.
        first = min(year.year for inputs in Fixture.households.values() for year in facts.plan_facts(inputs).years)
        self.assertEqual(first, 2027)
        dead = sorted(mutant.label for mutant in mutants.SEEDED if mutant.kind == 'dead-arm')
        self.assertEqual(dead, ['aca_bands_before_2027_row', 'roth_rows_before_2027'])
        self.assertLessEqual(set(dead), set(mutants.GAPS))
        sources = parity.loader_sources()
        self.assertIn('    first = 204\n    If calendarYear >= FIRST_PUBLISHED_YEAR Then first = 221\n', sources['EnginePolicy'])
        self.assertIn('        If mCell(P_YEAR) >= FIRST_PUBLISHED_YEAR Then\n', sources['EngineFacts'])


# How many policy fields move when the switch Tax_Tables!B219 is 0, by household.
UNPUBLISHED_FIELDS_MOVED = {fixture.UNPUBLISHED_SINGLE: 13, fixture.UNPUBLISHED_JOINT: 13}


class Refusals(TestCase):
    """The inputs both engines refuse: Python's answer to each case, and that no household holds such an input."""

    def test_python_answers_each_refusal_case_as_pinned(self) -> None:
        folder = Fixture.folder / fixture.REFUSALS
        # A host's run leaves its answers (actual.txt) beside them; nothing else.
        self.assertEqual(sorted({path.name for path in folder.iterdir()} - {'actual.txt'}), sorted(fixture.REFUSAL_FILES))
        cases = fixture.REFUSAL_CASES
        self.assertEqual((folder / 'cases.txt').read_text(encoding='ascii').splitlines(), [case.line() for case in cases])
        python = dict(line.split(': ', 1) for line in (folder / 'python.txt').read_text(encoding='ascii').splitlines())
        expected = dict(line.split(': ', 1) for line in (folder / 'expected.txt').read_text(encoding='ascii').splitlines())
        self.assertEqual((list(python), list(expected)), ([case.label for case in cases],) * 2)
        reasons = Counter(answer.removeprefix(f'Error {fixture.ENGINE_ERROR}: ') for answer in python.values())
        self.assertEqual(reasons, {
            'Each inflation rate must be finite and greater than -100%.': 4,
            'The entered inflation rate must be finite and greater than -100%.': 6,
            'An entered coverage choice must be a whole number from 0 to 4.': 3,
            'The account owner must be the primary or the spouse.': 5,
            'A price index cannot be compounded a negative number of times.': 1,
            'The inflation path must give one rate for each plan year.': 2,
            'Inputs row 44 needs a number.': 1, 'Inputs row 53 needs a number.': 1, 'Tax_Tables!B6 needs a number.': 1,
            'none': 5})
        self.assertEqual((len(cases), len(cases) - reasons['none']), (REFUSALS, REFUSED))
        # The VBA engine names no row and no cell (port rule 16), so three reasons are worded differently.
        worded = {label: expected[label] for label in python if python[label] != expected[label]}
        self.assertEqual(worded, {
            'blank-inputs-row': f'Error {fixture.ENGINE_ERROR}: An Inputs row that must be a number is not one.',
            'text-in-inputs-row': f'Error {fixture.ENGINE_ERROR}: An Inputs row that must be a number is not one.',
            'blank-law-cell': f'Error {fixture.ENGINE_ERROR}: A law cell that must be a number is not one.'})
        self.assertEqual(len(worded), WORDED_DIFFERENTLY)
        plan = (ROOT / 'tools' / 'vba' / 'engine' / 'EnginePlan.bas').read_text(encoding='ascii')
        for _, reason in fixture.WORDED_DIFFERENTLY:
            self.assertEqual(plan.count(f'Refuse "{reason}"'), 1)
        types = (ROOT / 'tools' / 'vba' / 'engine' / 'EngineTypes.bas').read_text(encoding='ascii')
        self.assertIn(f'Public Const ENGINE_ERROR As Long = {fixture.ENGINE_ERROR}\n', types)
        # Every other reason is in the VBA facts word for word.
        source = (ROOT / 'tools' / 'vba' / 'engine' / 'EngineFacts.bas').read_text(encoding='ascii')
        for reason in reasons:
            if reason != 'none' and ' needs a number.' not in reason:
                self.assertIn(f'Refuse "{reason}"', source)

    def test_a_case_that_stops_python_some_other_way_is_not_a_refusal(self) -> None:
        inputs = Fixture.households[fixture.REFUSAL_HOUSEHOLD]
        files = fixture.refusal_files(fixture.plan_blocks(inputs, fixture.price_path(fixture.REFUSAL_HOUSEHOLD, inputs)))
        identity = fixture.identity_blocks(inputs)
        case = fixture.RefusalCase('owner-3', False, 'inputs.txt', fixture.PLAN_BLOCK, 97, 3.0)
        self.assertEqual(fixture.refusal_answer(case, files, identity),
                         f'Error {fixture.ENGINE_ERROR}: The account owner must be the primary or the spouse.')
        with patch.object(facts, 'plan_facts', side_effect=IndexError('tuple index out of range')), \
                self.assertRaises(IndexError):
            fixture.refusal_answer(case, files, identity)
        with self.assertRaisesRegex(ValueError, 'low 32 bits are zero'):
            fixture.RefusalCase('a-tenth', False, 'inputs.txt', fixture.PLAN_BLOCK, 14, 0.1).line()
        with self.assertRaisesRegex(ValueError, 'changes the Plan block or the Samples block'):
            fixture.refusal_answer(fixture.RefusalCase('law', False, 'inputs.txt', 2, 6, 1.0), files, identity)

    def test_no_household_holds_an_input_the_new_refusals_refuse(self) -> None:
        # The entered rate and the account owner are refused in Python since this unit. Every household of the
        # fixture has a finite entered rate above -100% and an owner of 1 or 2, so no recorded figure moves.
        owners = Counter(repr(inputs.values.get(97)) for inputs in Fixture.households.values())
        self.assertEqual(owners, {'1': HOUSEHOLDS - 4, '2': 4})
        rates = [inputs.values[14] for inputs in Fixture.households.values()]
        self.assertTrue(all(math.isfinite(rate) and rate > -1 for rate in rates))
        self.assertEqual((min(rates), max(rates)), (0, 0.05))

    def test_an_answer_that_differs_is_counted_and_named(self) -> None:
        with TemporaryDirectory() as scratch:
            folder = Path(scratch).resolve()
            (folder / fixture.REFUSALS).mkdir()
            expected = (Fixture.folder / fixture.REFUSALS / 'expected.txt').read_text(encoding='ascii')
            (folder / fixture.REFUSALS / 'expected.txt').write_text(expected, encoding='ascii')
            self.assertEqual(fixture.compare_refusals(folder, REFUSALS),
                             (REFUSALS, [f'expected {line!r}, got nothing' for line in expected.splitlines()]))
            (folder / fixture.REFUSALS / 'actual.txt').write_text(expected, encoding='ascii')
            self.assertEqual(fixture.compare_refusals(folder, REFUSALS), (REFUSALS, []))
            self.assertEqual(fixture.compare_refusals(folder, REFUSALS - 1), (REFUSALS, [
                f'the manifest counts {REFUSALS - 1} refusal cases and expected.txt holds {REFUSALS}']))
            lines = expected.splitlines()
            (folder / fixture.REFUSALS / 'actual.txt').write_text(
                ''.join(f'{line}\n' for line in ['rate-plus-infinity: none', *lines[1:], 'one-more: none']), encoding='ascii')
            self.assertEqual(fixture.compare_refusals(folder, REFUSALS)[1], [
                f"expected {lines[0]!r}, got 'rate-plus-infinity: none'", "expected nothing, got 'one-more: none'"])
            self.assertEqual(fixture.compare_refusals(folder / 'none', 0), (0, []))


class Mutants(TestCase):
    """The seeded mutants are defined against today's modules, and the review's verdict fails for each wrong ending."""

    def test_every_seeded_mutant_changes_one_text_of_a_module_as_written(self) -> None:
        sources = parity.loader_sources()
        labels = [mutant.label for mutant in mutants.SEEDED]
        self.assertEqual(len(set(labels)), len(labels))
        changes = set()
        for mutant in (*mutants.SEEDED, *(mutant for mutant, _ in mutants.REFUSAL_MUTANTS)):
            with self.subTest(mutant.label):
                changed = mutant.apply(sources)
                self.assertEqual([name for name in sources if changed[name] != sources[name]], [mutant.module])
                changes.add((mutant.module, mutant.text, mutant.replacement))
        self.assertEqual(len(changes), len(mutants.SEEDED) + len(mutants.REFUSAL_MUTANTS))
        with self.assertRaisesRegex(ValueError, 'occurs 0 times in EngineFacts, not once'):
            mutants.Mutant('absent', 'other', 'EngineFacts', 'no such text', '').apply(sources)
        named = (mutants.EQUIVALENT, mutants.GAPS, mutants.REFUSED, mutants.MISKEYED)
        self.assertEqual([len(one) for one in named], [*MUTANT_COUNTS[1:4], MUTANT_COUNTS[5]])
        self.assertEqual((len(labels), len(labels) - sum(map(len, named))), (MUTANT_COUNTS[0], MUTANT_COUNTS[4]))
        self.assertEqual(sum(len(set(one) & set(other)) for one in named for other in named if one is not other), 0)
        self.assertLessEqual({*mutants.EQUIVALENT, *mutants.GAPS, *mutants.REFUSED, *mutants.PINNED,
                              *mutants.PAYROLL_PINNED, *mutants.PAYROLL_STOPPING}, set(labels))
        self.assertTrue(all(len(reason) > 20 for one in named for reason in one.values()))
        print(f'\nfacts mutants: {MUTANT_COUNTS[0]} seeded; named to end as {MUTANT_COUNTS[4]} caught by field, '
              f'{MUTANT_COUNTS[5]} by values under other keys, {MUTANT_COUNTS[3]} by a refusal, {MUTANT_COUNTS[1]} '
              f'equivalent and {MUTANT_COUNTS[2]} gaps; '
              f'{len(mutants.PINNED) + 1} run on every pull request, and {len(mutants.PAYROLL_PINNED)} more on the '
              f'payroll households')

    def test_every_household_a_pinned_mutant_needs_is_in_the_fixture(self) -> None:
        # Without LibreOffice: a household the mutant test requires cannot leave the fixture unnoticed.
        self.assertLessEqual(set(mutants.HOUSEHOLDS), set(Fixture.households))
        self.assertEqual(len(set(mutants.HOUSEHOLDS)), len(mutants.HOUSEHOLDS))
        needed = {name for expected in mutants.PINNED.values() for name in expected}
        self.assertEqual(needed, set(mutants.HOUSEHOLDS) - {'texas-example'})
        self.assertTrue(all(fields_moved for expected in mutants.PINNED.values() for fields_moved in expected.values()))
        # A pinned mutant must be caught by field, so it is none of the ones named to pass or to stop a household.
        self.assertFalse({*mutants.PINNED, mutants.SHORT_INDEX}
                         & {*mutants.EQUIVALENT, *mutants.GAPS, *mutants.REFUSED, *mutants.MISKEYED})
        self.assertNotIn(mutants.SHORT_INDEX, mutants.PINNED)
        # Confirmed payroll: its households are run apart, each is needed by some mutant, every payroll
        # value is moved by some mutant, and every payroll mutant is pinned or named to stop a household.
        self.assertEqual((mutants.PAYROLL_HOUSEHOLDS, set(mutants.PAYROLL_HOUSEHOLDS) & set(mutants.HOUSEHOLDS)),
                         (fixture.PAYROLL, set()))
        self.assertEqual({name for expected in mutants.PAYROLL_PINNED.values() for name in expected}, set(fixture.PAYROLL))
        self.assertTrue(all(moved for expected in mutants.PAYROLL_PINNED.values() for moved in expected.values()))
        payroll = {name for name in parity_fields.FACT_FIELDS if name.startswith('Pay!')}
        self.assertEqual((len(payroll), payroll - {field for expected in mutants.PAYROLL_PINNED.values()
                                                   for moved in expected.values() for field in moved}), (14, set()))
        seeded = {mutant.label for mutant in mutants.SEEDED if mutant.kind == 'payroll'}
        stopping = set(mutants.PAYROLL_STOPPING) - {mutants.SHORT_INDEX}
        self.assertEqual((seeded, set(mutants.PAYROLL_PINNED) & stopping), (set(mutants.PAYROLL_PINNED) | stopping, set()))
        self.assertLessEqual(stopping, set(mutants.REFUSED))
        self.assertFalse(set(mutants.PAYROLL_PINNED)
                         & {*mutants.EQUIVALENT, *mutants.GAPS, *mutants.REFUSED, *mutants.MISKEYED, *mutants.PINNED})
        cases = {case.label for case in fixture.REFUSAL_CASES}
        self.assertTrue(all(named and set(named) <= cases for _, named in mutants.REFUSAL_MUTANTS))

    def test_the_review_fails_for_each_mutant_that_ends_another_way(self) -> None:
        def ended(label: str) -> mutants.Run:
            """The run the lists of the module name for one mutant."""
            if label in mutants.EQUIVALENT or label in mutants.GAPS:
                return mutants.Run(label, 'whole', 'passes')
            status = 'refusal' if label in mutants.REFUSED else 'keys' if label in mutants.MISKEYED else 'field'
            return mutants.Run(label, 'pinned', status, {'texas-example': ['x']})

        good = [mutants.Run('baseline', 'whole', 'passes'), *(ended(mutant.label) for mutant in mutants.SEEDED)]
        self.assertEqual(mutants.problems(good), [])
        self.assertIn(f'{MUTANT_COUNTS[0]} of {MUTANT_COUNTS[0]} seeded mutants run: {MUTANT_COUNTS[4]} fail by field, '
                      f'{MUTANT_COUNTS[5]} by values under other keys and {MUTANT_COUNTS[3]} by a refusal '
                      f'({sum(MUTANT_COUNTS[3:])} caught); '
                      f'{MUTANT_COUNTS[1] + MUTANT_COUNTS[2]} pass on the whole fixture, {MUTANT_COUNTS[1]} named '
                      f'equivalent and {MUTANT_COUNTS[2]} named gaps; 0 ended another way', mutants.counts(good))
        gap, caught, stopped = next(iter(mutants.GAPS)), mutants.SHORT_INDEX, next(iter(mutants.REFUSED))

        def with_run(run: mutants.Run) -> list[str]:
            """The problems of the good review with one label's run replaced."""
            return mutants.problems([one for one in good if one.label != run.label] + [run])

        self.assertEqual(with_run(mutants.Run(gap, 'pinned', 'field')),
                         [f'{gap}: must end as passes and ended as field on the pinned fixture (no detail)'])
        # A mutant that passes its first stage only has not been shown to pass on the whole fixture.
        self.assertEqual(len(with_run(mutants.Run(gap, 'pinned', 'passes'))), 1)
        self.assertEqual(len(with_run(mutants.Run(caught, 'whole', 'passes'))), 1)
        self.assertEqual(len(with_run(mutants.Run(caught, 'whole', 'answers'))), 1)
        self.assertEqual(len(with_run(mutants.Run(caught, 'pinned', 'timeout'))), 1)
        self.assertEqual(len(with_run(mutants.Run(stopped, 'pinned', 'field'))), 1)
        self.assertEqual(len(with_run(mutants.Run(caught, 'pinned', 'keys'))), 1)
        self.assertEqual(len(with_run(mutants.Run(next(iter(mutants.MISKEYED)), 'pinned', 'field'))), 1)
        self.assertEqual(mutants.problems(good[:-1]), [f'{mutants.SEEDED[-1].label}: not run'])
        self.assertEqual(mutants.problems(good[1:]), ['baseline: the modules as written must pass on the whole fixture'])
        self.assertEqual(mutants.problems(good[:3], [good[1].label]), [])
        # The whole-fixture run is a label's last word, whatever the order of the file.
        both = [mutants.Run(gap, 'whole', 'passes'), mutants.Run(gap, 'pinned', 'passes')]
        self.assertEqual(mutants.final(both)[gap].stage, 'whole')
        with TemporaryDirectory() as scratch:
            results = Path(scratch) / 'results.jsonl'
            self.assertEqual(mutants.load(results), [])
            results.write_text(''.join(json.dumps(asdict(run)) + '\n' for run in good), encoding='ascii')
            self.assertEqual(mutants.load(results), good)
            with redirect_stdout(StringIO()) as said:
                self.assertEqual(mutants.main(['--check', scratch]), 0)
            self.assertIn('0 ended another way', said.getvalue())
            results.write_text(''.join(json.dumps(asdict(run)) + '\n' for run in good[:-1]), encoding='ascii')
            with redirect_stdout(StringIO()):
                self.assertEqual(mutants.main(['--check', scratch]), 1)


# The seeded mutants: all, named equivalent, named gaps, named to stop a household, the rest (caught by field),
# and named to write values under other keys.
MUTANT_COUNTS = (119, 12, 9, 4, 93, 1)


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
        self.assertEqual((report.refusal_cases, report.refusals), (REFUSALS, []))
        self.assertLess(outcome.seconds, parity.FACTS_LIMIT)
        print(f'\nfacts parity in LibreOffice: {report.summary()}; {report.refusal_summary()}, in '
              f'{outcome.seconds:.1f} s (limit {parity.FACTS_LIMIT:.0f} s)')

    def test_a_port_wrong_by_one_seeded_change_fails_by_the_field_it_moves(self) -> None:
        scratch = TemporaryDirectory(prefix='engine-facts-mutants-')
        self.addCleanup(scratch.cleanup)
        folder = Path(scratch.name).resolve() / 'fixture'
        total = mutants.sub_fixture(Fixture.folder, folder, mutants.HOUSEHOLDS)
        self.assertEqual(total, sum(len(Fixture.rows[name]) for name in mutants.HOUSEHOLDS))
        moved: dict[str, dict[str, list[str]]] = {}
        # The next test needs the modules as written, whatever this one ends with.
        self.addCleanup(parity.install_profile, self.profile, parity.loader_sources())
        for label in (*mutants.PINNED, mutants.SHORT_INDEX):
            run = mutants.run_mutant(self.profile, folder, total, mutants.BY_LABEL[label], 'pinned')
            if run.status in ('timeout', 'missing'):
                self.settled(parity.Outcome(run.status, run.seconds, run.detail))
            self.assertEqual(run.status, 'field', (label, run.detail))
            moved[label] = run.households
        short = moved.pop(mutants.SHORT_INDEX)
        self.assertEqual({label: sorted(found) for label, found in moved.items()},
                         {label: sorted(expected) for label, expected in mutants.PINNED.items()})
        for label, expected in mutants.PINNED.items():
            for name, fields_moved in expected.items():
                self.assertLessEqual(set(fields_moved), set(moved[label][name]), (label, name))
        self.assertEqual(sorted(short), sorted(mutants.HOUSEHOLDS))
        self.assertTrue(all('Year!cpi' in fields for fields in short.values()))
        # The payroll mutants, on the payroll households alone.
        paid = folder.parent / 'payroll'
        total = mutants.sub_fixture(Fixture.folder, paid, mutants.PAYROLL_HOUSEHOLDS)
        self.assertEqual(total, sum(len(Fixture.rows[name]) for name in mutants.PAYROLL_HOUSEHOLDS))
        for label, expected in mutants.PAYROLL_PINNED.items():
            run = mutants.run_mutant(self.profile, paid, total, mutants.BY_LABEL[label], 'payroll')
            if run.status in ('timeout', 'missing'):
                self.settled(parity.Outcome(run.status, run.seconds, run.detail))
            self.assertEqual(run.status, 'field', (label, run.detail))
            self.assertEqual(sorted(run.households), sorted(expected), label)
            for name, fields_moved in expected.items():
                self.assertLessEqual(set(fields_moved), set(run.households[name]), (label, name))
        print(f'\nfacts parity in LibreOffice: {len(mutants.PINNED) + 1} seeded VBA mutants each fail by field on '
              f'{len(mutants.HOUSEHOLDS)} households, and {len(mutants.PAYROLL_PINNED)} payroll mutants on the '
              f'{len(mutants.PAYROLL_HOUSEHOLDS)} payroll households')

    def test_vba_refuses_what_python_refuses_with_the_same_reason(self) -> None:
        """Every refusal case is answered by the VBA facts as Python answers it, and a wrong port of a refusal is not."""
        scratch = TemporaryDirectory(prefix='engine-facts-refusals-')
        self.addCleanup(scratch.cleanup)
        folder = Path(scratch.name).resolve() / 'fixture'
        total = mutants.sub_fixture(Fixture.folder, folder, (fixture.REFUSAL_HOUSEHOLD,))
        self.addCleanup(parity.install_profile, self.profile, parity.loader_sources())
        run = mutants.run_mutant(self.profile, folder, total, None, 'refusals')
        if run.status in ('timeout', 'missing'):
            self.settled(parity.Outcome(run.status, run.seconds, run.detail))
        self.assertEqual(run.status, 'passes', run.detail)
        expected = (folder / fixture.REFUSALS / 'expected.txt').read_text(encoding='ascii').splitlines()
        self.assertEqual((folder / fixture.REFUSALS / 'actual.txt').read_text(encoding='ascii').splitlines(), expected)
        self.assertEqual(len(expected), REFUSALS)
        # Each check is shown failing: a wrong port of one refusal changes the answers to exactly the cases named.
        for mutant, cases in mutants.REFUSAL_MUTANTS:
            with self.subTest(mutant.label):
                run = mutants.run_mutant(self.profile, folder, total, mutant, 'refusals')
                self.assertEqual(run.status, 'answers', run.detail)
                answers = (folder / fixture.REFUSALS / 'actual.txt').read_text(encoding='ascii').splitlines()
                self.assertEqual(len(answers), REFUSALS)
                self.assertEqual([one.split(': ')[0] for one, other in zip(expected, answers) if one != other], list(cases))
        print(f'\nfacts refusals in LibreOffice: {REFUSALS} cases answered as Python answers them, {REFUSED} of them '
              f'refused; {len(mutants.REFUSAL_MUTANTS)} wrong ports of a refusal each change the cases named')


class MutantReviewInLibreOffice(TestCase):
    """The review run: every seeded mutant on the whole fixture, in two stages. About an hour of LibreOffice.

    Run by hand after a change to the fixture or to a facts module, with
    ``ENGINE_FACTS_ALL_MUTANTS=1``; otherwise skipped by name. No CI job sets it.
    """

    def test_every_seeded_mutant_ends_as_named_on_the_whole_fixture(self) -> None:
        if os.environ.get(mutants.ALL_MUTANTS) != '1':
            self.skipTest(f'The review run of all {len(mutants.SEEDED)} seeded mutants needs {mutants.ALL_MUTANTS}=1.')
        scratch = TemporaryDirectory(prefix='engine-facts-review-')
        self.addCleanup(scratch.cleanup)
        runs = mutants.review(Path(scratch.name).resolve() / 'review', Fixture.households, say=lambda line: None)
        print(f'\nfacts mutant review in LibreOffice: {mutants.counts(runs)}')
        self.assertEqual(mutants.problems(runs), [])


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
        (folder / fixture.REFUSALS).mkdir()
        for name in ('expected.txt', 'actual.txt'):
            copyfile(Fixture.folder / fixture.REFUSALS / 'expected.txt', folder / fixture.REFUSALS / name)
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

        def a_refusal_missed(folder: Path) -> None:
            """One refusal case answered ``none``: the host built facts from an input Python refuses."""
            path = folder / fixture.REFUSALS / 'actual.txt'
            lines = path.read_text(encoding='ascii').splitlines()
            place = next(place for place, line in enumerate(lines) if not line.endswith(': none'))
            lines[place] = lines[place].split(': ')[0] + ': none'
            path.write_text(''.join(f'{line}\n' for line in lines), encoding='ascii')

        def no_refusal_answers(folder: Path) -> None:
            """The host answered no refusal case."""
            (folder / fixture.REFUSALS / 'actual.txt').unlink()

        for change in (one_unit, negative_zero, a_household_short, a_refusal_missed, no_refusal_answers):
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
