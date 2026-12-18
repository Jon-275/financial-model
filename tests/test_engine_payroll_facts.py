"""Check confirmed payroll in the VBA facts (plan unit K-3p). All data is fictional.

States. A plan has no ``Payroll`` block, and then no year has confirmed payroll; or it has
one, and then every working year has exactly one row and no other year has any. A row is a
receipt: what ``AnnualPay.from_quote`` reads of a ``PayrollReturnQuote``. A receipt is bound
to its year or the whole plan is refused; no year is ever bound to part of a receipt.

What must hold, and the test that shows it:

1. The block holds everything a payroll value depends on: values computed from the block
   and the facts alone equal the ones ``AnnualModel`` binds from the receipts, bit for bit
   (``test_the_block_alone_gives_every_payroll_value``).
2. Payroll values exist under a confirmed year only, 14 a year and path, and the confirmed
   years are the working years (``test_payroll_values_exist_under_confirmed_years_only``).
   ``test_engine_facts_export`` pins that the 67 households without payroll kept their counts.
3. A money cell is whole cents below 10^15, so each sum of cents is exact in a double; the
   exporter refuses any other amount (``test_a_money_cell_is_whole_cents_below_the_limit``).
4. The wage rule the VBA engine uses gives the cents of ``annual_payroll._cents`` for every
   wage below a trillion dollars, and both engines refuse a wage at or past it
   (``test_the_wage_rule_gives_the_cents_python_gives``).
5. Each receipt Python refuses has one reason, and the block route gives the reason the
   engine gives (``test_python_refuses_each_case_with_its_reason``). Every condition of
   every check has a case that only it refuses (``REFUSED``, ``CHECK_MUTANTS``).
6. The VBA facts refuse what Python refuses with the same reason, a block the Python
   reader refuses is refused with the reader's reason (``BLOCK_REFUSED``), a port with
   one condition of a check dropped answers exactly the cases named another way, and a
   port wrong by a seeded change that breaks a check stops the household by name
   (``PayrollInLibreOffice``). The seeded changes that move a value are in
   ``engine_facts_mutants.PAYROLL_PINNED``; ``test_engine_facts_export`` runs them, and
   compares the values of the payroll households with every other household's.

Named differences between the engines, each counted here: a block cannot say "confirmed, for
no year", so Python's empty mapping has no VBA form (1); the VBA engine refuses an amount
that is not whole cents or has 16 digits, which Python's receipts cannot hold or the
exporter refuses (2). The state is the block's in both engines, one state for every row;
the plan's own state is not among the VBA facts, so the route that fills the block (K-5d)
must write the plan's state into it.
"""

from __future__ import annotations

import math
import random
import sys
import warnings
from collections.abc import Callable
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest import TestCase, main

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import engine_facts_mutants as mutants
import engine_fixture as fixture
import engine_parity as parity
import parity_fields
from risk_engine import fact_fields, facts
from risk_engine.annual import AnnualModel
from risk_engine.annual_payroll import WAGE_LIMIT, _cents

CA, KS, FIXED, CA_JOINT = fixture.PAYROLL
PAY_BASE, PAY_TOTAL = fact_fields.BASES['payroll'], fact_fields.PAY_TOTAL
CONFIRMED = {CA: 24, KS: 5, FIXED: 1, CA_JOINT: 3}
STATE = 'The annual payroll adapter requires a reviewed state.'
RETURN = 'Payroll must match the annual return year, filing status and state.'
AGES = 'Payroll must match the confirmed year-end ages for each active owner.'
WAGES = 'Payroll must match the projected wages for each earner.'
COMMITTED = 'Payroll must classify existing committed contributions before posting them.'
POSTING = 'Confirmed fixed employer deposits require a verified annual posting.'
EVERY_YEAR = 'Confirm dated payroll for every working year.'
TRILLION = 'Payroll cannot be matched with projected wages of a trillion dollars or more.'
WHOLE_CENTS = 'A payroll amount must be whole cents below 10^15.'
ONE_STATE = 'The Payroll block must name one state.'
IN_ORDER = 'The Payroll block must list its years in order, no year twice.'
AT_LOAD = 'at load: '       # before a VBA answer the plan loader gives, ahead of any path
Blocks = dict[str, list[list[Any]]]


def cell(row: int, name: str, value: object = None, *, add: float = 0.0) -> Callable[[Blocks], None]:
    """A change to one cell of the Payroll block: a new value, or its number moved by ``add``."""
    def change(blocks: Blocks) -> None:
        """Put the value in the cell."""
        column = fact_fields.LAYOUT_PAYROLL.index(name)
        blocks['Payroll'][row][column] = blocks['Payroll'][row][column] + add if add else value
    return change


def last_row_dropped(blocks: Blocks) -> None:
    """Leave the last working year without its receipt."""
    del blocks['Payroll'][-1]


def another_state_of(state: str) -> Callable[[Blocks], None]:
    """A change that names another state in every row."""
    def change(blocks: Blocks) -> None:
        """Write the state into each row."""
        for row in blocks['Payroll']:
            row[0] = state
    return change


# Oregon is a state the payroll adapter has not reviewed.
another_state = another_state_of('OR')


def both(*changes: Callable[[Blocks], None]) -> Callable[[Blocks], None]:
    """Several changes made one after another."""
    def change(blocks: Blocks) -> None:
        """Make each change in order."""
        for one in changes:
            one(blocks)
    return change


def pay_of_a_trillion(share: float) -> Callable[[Blocks], None]:
    """Household pay of a trillion dollars, the most an entry may be (Inputs row 12), and the primary's share of it (row 126)."""
    def change(blocks: Blocks) -> None:
        """Enter the pay and the share."""
        blocks['Plan'][11][0], blocks['Plan'][125][0] = 1e12, share
    return change


def one_more_row(blocks: Blocks) -> None:
    """Add a receipt for the year after the last working year."""
    row = list(blocks['Payroll'][-1])
    for name in ('year', 'quote_year'):
        row[fact_fields.LAYOUT_PAYROLL.index(name)] += 1
    blocks['Payroll'].append(row)


def in_california(blocks: Blocks) -> None:
    """Move the household to California: the state of every row, and California wages for the primary."""
    another_state_of('CA')(blocks)
    cell(0, 'primary_california_wages', 5.0)(blocks)


# A fixed deposit in 2028 with nothing else that needs a verified posting: no health savings account, no Roth deferral.
FIXED_IN_2028 = both(cell(1, 'primary_fixed_employer', 5.0), cell(1, 'primary_roth', 0.0), cell(1, 'spouse_roth', 0.0),
                     cell(1, 'primary_hsa', False), cell(1, 'primary_hsa_deposit'), cell(1, 'spouse_hsa', False),
                     cell(1, 'spouse_hsa_deposit'))


# Each receipt both engines must refuse: its label, the household it changes, the change and the reason.
REFUSED: tuple[tuple[str, str, Callable[[Blocks], None], str], ...] = (
    ('a state that is not reviewed', CA, another_state, STATE),
    ("another year's receipt", CA, cell(0, 'quote_year', 2028.0), RETURN),
    ('a joint receipt for a single filer', CA, cell(0, 'filing_status', 'MFJ'), RETURN),
    ('no California wages in California', CA, cell(0, 'primary_california_wages'), RETURN),
    ('California wages in Kansas', KS, cell(0, 'primary_california_wages', 1.0), RETURN),
    ('a spouse a year older', KS, cell(1, 'spouse_age', add=1.0), AGES),
    ('no spouse on a joint return', KS, cell(0, 'spouse', False), AGES),
    ('no confirmed age', CA, cell(2, 'primary_age'), AGES),
    ('pay one cent over', FIXED, cell(0, 'spouse_gross', add=1.0), WAGES),
    ('committed additions', KS, cell(0, 'primary_committed', 1.0), COMMITTED),
    ('a fixed deposit beside a Roth deferral', FIXED, cell(0, 'spouse_roth', 100.0), POSTING),
    ('a fixed deposit after 2027', KS, cell(1, 'primary_fixed_employer', 5.0), POSTING),
    ('a working year with no receipt', CA, last_row_dropped, EVERY_YEAR),
    ('a receipt for a retired year', KS, cell(4, 'year', add=100.0), EVERY_YEAR),
    ("the primary's pay of a trillion", FIXED, pay_of_a_trillion(1.0), TRILLION),
    # Cases that isolate one condition each: only the condition named refuses the receipt.
    ("the spouse's pay of a trillion", FIXED, pay_of_a_trillion(0.0), TRILLION),
    ('a receipt after the last working year', KS, one_more_row, EVERY_YEAR),
    ('a primary a year older', FIXED, cell(0, 'primary_age', add=1.0), AGES),
    ("the spouse's committed additions", FIXED, cell(0, 'spouse_committed', 1.0), COMMITTED),
    ('a fixed deposit beside a health savings account', FIXED,
     both(cell(0, 'spouse_hsa', True), cell(0, 'spouse_hsa_deposit', 0.0)), POSTING),
    ('a fixed deposit in California', FIXED, in_california, POSTING),
    ('a fixed deposit in 2028 and nothing else', KS, FIXED_IN_2028, POSTING),
)
# Blocks the Python reader refuses before the engine sees a receipt (a ``TransportError``); the VBA
# plan loader refuses each with the same reason.
BLOCK_REFUSED: tuple[tuple[str, str, Callable[[Blocks], None], str], ...] = (
    ('rows that name two states', KS, cell(0, 'state', 'TX'), ONE_STATE),
    ('one year in two rows', KS, cell(1, 'year', add=-1.0), IN_ORDER),
)
# Amounts only the VBA engine can meet: Python's receipts hold whole cents, and the exporter refuses 16 digits.
VBA_ONLY: tuple[tuple[str, str, Callable[[Blocks], None], str], ...] = (
    ('half a cent', KS, cell(0, 'net_cash', add=0.5), WHOLE_CENTS),
    ('sixteen digits', KS, cell(0, 'medicare', 1e15), WHOLE_CENTS),
)
# Wrong ports of a check: one condition dropped or read from the other owner. Each changes the answer
# to exactly the cases named: to no refusal (''), or to another reason.
E, L = 'EngineFacts', 'EnginePlan'
CHECK_MUTANTS: tuple[tuple[mutants.Mutant, dict[str, str]], ...] = (
    (mutants.Mutant('posting_year_dropped', 'refusal', E, 'unverified = (quoteYear <> FIXED_POSTING_YEAR Or california)',
                    'unverified = (california)'), {'a fixed deposit in 2028 and nothing else': ''}),
    (mutants.Mutant('posting_california_dropped', 'refusal', E,
                    'unverified = (quoteYear <> FIXED_POSTING_YEAR Or california)',
                    'unverified = (quoteYear <> FIXED_POSTING_YEAR)'), {'a fixed deposit in California': ''}),
    (mutants.Mutant('posting_hsa_dropped', 'refusal', E,
                    '        If OwnerHas(r, owner, PAYROLL_COLUMN_PRIMARY_HSA) Then unverified = True\n', ''),
     {'a fixed deposit beside a health savings account': ''}),
    (mutants.Mutant('posting_roth_dropped', 'refusal', E,
                    '            If OwnerCents(r, owner, PAYROLL_COLUMN_PRIMARY_ROTH) <> 0 Then unverified = True\n', ''),
     {'a fixed deposit beside a Roth deferral': ''}),
    (mutants.Mutant('committed_primary_only', 'refusal', E,
                    'If OwnerCents(r, owner, PAYROLL_COLUMN_PRIMARY_COMMITTED) <> 0 Then',
                    'If OwnerCents(r, 1, PAYROLL_COLUMN_PRIMARY_COMMITTED) <> 0 Then'), {"the spouse's committed additions": ''}),
    (mutants.Mutant('primary_age_not_compared', 'refusal', E,
                    'If OwnerCents(r, 1, PAYROLL_COLUMN_PRIMARY_AGE) <> mFact(k, FACT_AGE) Then', 'If False Then'),
     {'a primary a year older': ''}),
    (mutants.Mutant('more_rows_than_working_years', 'refusal', E,
                    '    If bound <> total Then Refuse "Confirm dated payroll for every working year."\n', ''),
     {'a receipt after the last working year': ''}),
    (mutants.Mutant('spouse_wage_limit_not_checked', 'refusal', E,
                    '        If Not (Abs(wage(owner)) < limit) Then', '        If Not (Abs(wage(1)) < limit) Then'),
     {"the spouse's pay of a trillion": WAGES}),
    (mutants.Mutant('two_states_allowed', 'refusal', L,
                    'If StrComp(mPayrollText(r, PAYROLL_COLUMN_STATE), mPayrollText(1, PAYROLL_COLUMN_STATE), _\n'
                    '                BINARY_COMPARE) <> 0 Then', 'If False Then'), {'rows that name two states': ''}),
)


def wage_cents(x: float) -> float:
    """The VBA engine's wage rule, line for line (``WageCents`` in ``EngineFacts.bas``)."""
    size = abs(x)
    c = max(0.0, float(math.floor(size * 100)) - 1)
    while size >= (2 * c + 1) / 200:
        c = c + 1
    return -c if x < 0 and c > 0 else c


def python_reason(blocks: Blocks) -> str:
    """Why Python refuses a household's blocks, on the entered path and then on the samples path; or no reason.

    A block the reader cannot hold (an amount that is not whole) is a ``TransportError``, not a refusal of the engine.
    """
    inputs, path = fixture.load_blocks(blocks)
    try:
        for rates in (None, path):
            fixture.block_payroll(blocks['Payroll'], facts.plan_facts(inputs, rates))
    except fixture.TransportError:
        raise
    except ValueError as error:
        return str(error)
    return ''


class Payroll:
    """The payroll households, exported once for this module."""

    households: dict[str, Any]
    folder: Path
    scratch: TemporaryDirectory[str]
    rows: dict[str, dict[fixture.Key, float]]
    blocks: dict[str, Blocks]


def setUpModule() -> None:
    """Export the payroll households and read their files back."""
    Payroll.scratch = TemporaryDirectory(prefix='engine-payroll-')
    Payroll.folder = Path(Payroll.scratch.name).resolve() / 'fixture'
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', UserWarning)   # openpyxl names a print area it does not read
        found = fixture.fixture_households()
    Payroll.households = {name: found[name] for name in fixture.PAYROLL}
    fixture.export_facts(Payroll.folder, Payroll.households)
    Payroll.rows = {name: fixture.read_ledger(Payroll.folder / name / 'expected_facts.txt', parity_fields.FACT_FIELDS)[0]
                    for name in Payroll.households}
    Payroll.blocks = {name: fixture.read_blocks(Payroll.folder / name / 'inputs.txt') for name in Payroll.households}


def tearDownModule() -> None:
    """Remove the exported households."""
    Payroll.scratch.cleanup()


def changed(name: str, change: Callable[[Blocks], None]) -> Blocks:
    """A payroll household's blocks with one change."""
    blocks = deepcopy(Payroll.blocks[name])
    change(blocks)
    return blocks


class PayrollFixture(TestCase):
    """The payroll households, the block and the rules, without LibreOffice."""

    def test_the_block_alone_gives_every_payroll_value(self) -> None:
        compared = 0
        for name, inputs in Payroll.households.items():
            block = Payroll.blocks[name]['Payroll']
            receipts = fixture.confirmed_payroll(name, inputs)
            assert receipts is not None
            self.assertEqual(block, fixture.payroll_block(inputs.state_policy.jurisdiction, receipts))
            alone, path = fixture.load_blocks(Payroll.blocks[name])
            for index, rates in ((fixture.ENTERED_PATH, None), (fixture.VARYING_PATH, path)):
                found = fixture.block_payroll(block, facts.plan_facts(alone, rates))
                bound = fixture.expected_payroll(inputs, facts.plan_facts(inputs, rates), receipts)
                self.assertEqual(list(found), list(receipts))
                for year, values in found.items():
                    held = [Payroll.rows[name][(index, 0, year, PAY_BASE + place)] for place in range(1, PAY_TOTAL + 1)]
                    self.assertEqual([fixture.bits(value) for value in values], [fixture.bits(value) for value in held])
                    self.assertEqual(values, bound[year])
                    compared += len(values)
        self.assertEqual(compared, 2 * sum(CONFIRMED.values()) * PAY_TOTAL)
        # Shown failing: one cent in one cell of the block moves a value.
        moved = changed(KS, cell(0, 'primary_match', add=1.0))
        self.assertNotEqual(fixture.block_payroll(moved['Payroll'], facts.plan_facts(Payroll.households[KS])),
                            fixture.block_payroll(Payroll.blocks[KS]['Payroll'], facts.plan_facts(Payroll.households[KS])))

    def test_payroll_values_exist_under_confirmed_years_only(self) -> None:
        self.assertEqual((PAY_BASE, PAY_TOTAL, len(parity_fields.FACT_FIELDS)), (184, 14, 198))
        for name, inputs in Payroll.households.items():
            working = [year.year for year in facts.plan_facts(inputs).years if year.working]
            for path in (fixture.ENTERED_PATH, fixture.VARYING_PATH):
                held = sorted((key[2], key[3]) for key in Payroll.rows[name] if key[0] == path and key[3] > PAY_BASE)
                self.assertEqual(held, [(year, PAY_BASE + place) for year in working for place in range(1, PAY_TOTAL + 1)])
            self.assertEqual((len(working), len(Payroll.blocks[name]['Payroll'])), (CONFIRMED[name], CONFIRMED[name]))
            self.assertEqual(list(Payroll.blocks[name]), [*fact_fields.BLOCKS, *fact_fields.OPTIONAL_BLOCKS])
        with self.assertRaisesRegex(fixture.TransportError, 'at least one confirmed year'):
            fixture.payroll_block('TX', {})

    def test_a_money_cell_is_whole_cents_below_the_limit(self) -> None:
        largest = 0.0
        for name in Payroll.households:
            for row in Payroll.blocks[name]['Payroll']:
                numbers = [value for value in row if type(value) is float]
                self.assertTrue(all(value.is_integer() and abs(value) < fixture.CENTS_LIMIT for value in numbers))
                largest = max(largest, sum(abs(value) for value in numbers))
        # Every sum of a row's cents is below 2^53, where a double holds each whole number.
        self.assertLess(largest, 2.0 ** 53)
        self.assertLess(35 * fixture.CENTS_LIMIT, 2 ** 53 * 4)
        receipts = fixture.confirmed_payroll(FIXED, Payroll.households[FIXED])
        assert receipts is not None
        (year, receipt), = receipts.items()
        for amount in (fixture.CENTS_LIMIT, -fixture.CENTS_LIMIT, 0.5, 100.0):
            with self.subTest(amount), self.assertRaisesRegex(fixture.TransportError, 'whole number below 10\\^15'):
                fixture.payroll_block('FL', {year: replace(receipt, medicare_cents=amount)})
        fixture.payroll_block('FL', {year: replace(receipt, medicare_cents=fixture.CENTS_LIMIT - 1)})

    def test_the_wage_rule_gives_the_cents_python_gives(self) -> None:
        source = (ROOT / 'tools' / 'vba' / 'engine' / 'EngineFacts.bas').read_text(encoding='ascii')
        for line in ('    size = Abs(x)\n    c = MaxOf(0, Int(size * 100) - 1)\n    Do While size >= (2 * c + 1) / 200\n'
                     '        c = c + 1\n    Loop\n    If x < 0 Then\n        If c > 0 Then c = -c\n    End If\n    WageCents = c\n',):
            self.assertEqual(source.count(line), 1)
        chosen = random.Random(20261217)
        wages = [0.0, -0.0, 5e-324, 0.005, 0.004999999999999999, 0.015, 1.005, fixture.HALF_CENT_WAGE, 98324.99999999999,
                 math.nextafter(WAGE_LIMIT, 0.0), 1e11 + 0.005]
        wages += [year.primary_wages for inputs in Payroll.households.values() for year in facts.plan_facts(inputs).years]
        for _ in range(4000):
            cents = chosen.randrange(0, 10 ** chosen.randrange(1, 15))
            bound = (2 * cents + 1) / 200       # the double nearest a half-cent bound, and its neighbours
            wages += [bound, math.nextafter(bound, 0.0), math.nextafter(bound, math.inf), cents / 100,
                      chosen.uniform(0.0, 10.0 ** chosen.randrange(-3, 12))]
        naive = 0
        for wage in wages:
            for signed in (wage, -wage):
                self.assertEqual(wage_cents(signed), float(_cents(signed)), signed)
                self.assertEqual(fixture.bits(wage_cents(signed)), fixture.bits(float(_cents(signed))), signed)
            naive += float(math.floor(wage * 100 + 0.5)) != float(_cents(wage))
        # Shown failing: rounding the double's product by 100 is another rule, on the fixture's own wage too.
        self.assertGreater(naive, 500)
        self.assertEqual((_cents(fixture.HALF_CENT_WAGE), math.floor(fixture.HALF_CENT_WAGE * 100 + 0.5)), (4180001, 4180000))
        self.assertEqual(WAGE_LIMIT, 1e12)
        print(f'\npayroll wage rule: {2 * len(wages)} wages give the cents of annual_payroll._cents; rounding the '
              f"double's product differs on {naive} of {len(wages)}")

    def test_python_refuses_each_case_with_its_reason(self) -> None:
        for name in Payroll.households:
            self.assertEqual(python_reason(Payroll.blocks[name]), '')
        for label, name, change, reason in REFUSED:
            with self.subTest(label):
                self.assertEqual(python_reason(changed(name, change)), reason)
        self.assertEqual((len(REFUSED), len({reason for *_, reason in REFUSED})), (22, 8))
        self.assertEqual(len({label for label, *_ in (*REFUSED, *BLOCK_REFUSED, *VBA_ONLY)}),
                         len(REFUSED) + len(BLOCK_REFUSED) + len(VBA_ONLY))
        # A block the reader refuses never reaches the engine.
        for label, name, change, reason in BLOCK_REFUSED:
            with self.subTest(label), self.assertRaises(fixture.TransportError) as refused:
                python_reason(changed(name, change))
            self.assertEqual(str(refused.exception), reason)
        # The engine itself gives the two reasons the block route words: the binding, and the wage limit.
        inputs = Payroll.households[FIXED]
        receipts = fixture.confirmed_payroll(FIXED, inputs)
        assert receipts is not None
        with self.assertRaisesRegex(ValueError, EVERY_YEAR):
            AnnualModel.from_facts(inputs, facts.plan_facts(inputs), confirmed_payroll={})
        for share in (1.0, 0.0):
            rich = fixture.changed_plan(inputs, FIXED, {12: 1e12, 126: share})
            with self.subTest(share), self.assertRaisesRegex(ValueError, TRILLION):
                AnnualModel.from_facts(rich, facts.plan_facts(rich), confirmed_payroll=receipts)
        # What only the VBA engine can meet is refused before a block is written, or is not whole cents.
        for label, name, change, _ in VBA_ONLY:
            with self.subTest(label):
                self.assertNotEqual(changed(name, change)['Payroll'], Payroll.blocks[name]['Payroll'])
        with self.assertRaises(fixture.TransportError):
            python_reason(changed(KS, VBA_ONLY[0][2]))

    def test_each_isolating_case_is_refused_by_one_condition_alone(self) -> None:
        # The case's own condition undone, the receipt is accepted: nothing else in it is refused.
        year = fact_fields.LAYOUT_PAYROLL.index('quote_year')
        cases = {label: changed(name, change) for label, name, change, _ in REFUSED}

        def wages(label: str) -> tuple[float, float]:
            """The projected pay of the two owners in the first working year of a case."""
            first = next(one for one in facts.plan_facts(fixture.load_blocks(cases[label])[0]).years if one.working)
            return first.primary_wages, first.spouse_wages

        self.assertEqual((wages("the primary's pay of a trillion"), wages("the spouse's pay of a trillion")),
                         ((1e12, 0.0), (0.0, 1e12)))
        undone: dict[str, Callable[[Blocks], None]] = {
            'a receipt after the last working year': last_row_dropped,
            'a primary a year older': cell(0, 'primary_age', add=-1.0),
            "the spouse's committed additions": cell(0, 'spouse_committed', 0.0),
            'a fixed deposit beside a health savings account': both(cell(0, 'spouse_hsa', False),
                                                                    cell(0, 'spouse_hsa_deposit')),
            'a fixed deposit in 2028 and nothing else': cell(1, 'primary_fixed_employer'),
        }
        for label, undo in undone.items():
            with self.subTest(label):
                blocks = deepcopy(cases[label])
                undo(blocks)
                self.assertEqual(python_reason(blocks), '')
        # The fixed deposit in California is refused for the state alone: the same receipt in Florida,
        # without the California wages, is the household's own. The 2028 receipt holds its own year.
        self.assertEqual(changed(FIXED, both(in_california, another_state_of('FL'), cell(0, 'primary_california_wages'))),
                         Payroll.blocks[FIXED])
        self.assertEqual(cases['a fixed deposit in 2028 and nothing else']['Payroll'][1][year], 2028.0)
        named = {label for _, answers in CHECK_MUTANTS for label in answers}
        self.assertLessEqual(set(undone) | {'a fixed deposit in California', "the spouse's pay of a trillion"}, named)
        self.assertLessEqual(named, {label for label, *_ in (*REFUSED, *BLOCK_REFUSED)})

    def test_every_seeded_change_is_in_the_source_once(self) -> None:
        sources = parity.loader_sources()
        self.assertEqual(len({mutant.label for mutant, _ in CHECK_MUTANTS}), len(CHECK_MUTANTS))
        for mutant, answers in CHECK_MUTANTS:
            with self.subTest(mutant.label):
                self.assertNotEqual(mutant.apply(sources), sources)
                self.assertTrue(answers)
        for label, stopped in mutants.PAYROLL_STOPPING.items():
            with self.subTest(label):
                self.assertNotEqual(mutants.BY_LABEL[label].apply(sources), sources)
                self.assertTrue(stopped)
                self.assertLessEqual(set(stopped), set(fixture.PAYROLL))


class PayrollInLibreOffice(TestCase):
    """The VBA facts in headless LibreOffice on payroll receipts that must be refused."""

    created: parity.Outcome
    profile: Path

    @classmethod
    def setUpClass(cls) -> None:
        scratch = TemporaryDirectory(prefix='engine-payroll-calc-')
        cls.addClassCleanup(scratch.cleanup)
        cls.profile = Path(scratch.name).resolve() / 'profile'
        cls.created = parity.create_profile(cls.profile)
        if cls.created.status == 'done':
            parity.install_profile(cls.profile, parity.loader_sources())

    def setUp(self) -> None:
        self.settled(self.created)

    def settled(self, outcome: parity.Outcome) -> None:
        """Apply the fail-not-skip rule to an outcome that should have finished."""
        verdict, reason = parity.settle(outcome, required=parity.calc_required())
        if outcome.status in ('timeout', 'missing') and verdict == 'fail':
            self.fail(reason)
        if verdict == 'skip':
            self.skipTest(reason)

    def stopped(self, households: dict[str, Blocks]) -> list[str]:
        """Run the facts on these households; return the lines of errors.txt, one a household that stopped."""
        scratch = TemporaryDirectory(prefix='engine-payroll-run-')
        self.addCleanup(scratch.cleanup)
        folder = fixture.fixture_folder(Path(scratch.name).resolve() / 'fixture')
        fixture.write_manifest(folder, fixture.Manifest('facts', parity_fields.fields_digest(parity_fields.FACT_FIELDS)))
        (folder / 'households.txt').write_text(''.join(f'{name}\n' for name in households), encoding='ascii')
        for name, blocks in households.items():
            (folder / name).mkdir()
            fixture.write_blocks(folder / name / 'inputs.txt', blocks)
        outcome, _ = parity.run_facts(self.profile, folder, total=0)
        self.settled(outcome)
        found = (folder / 'errors.txt').read_text(encoding='ascii').splitlines()
        self.assertEqual(outcome.status, 'failed' if found else 'done', outcome.detail)
        if found:
            self.assertIn(f'{len(found)} households stopped with an error', outcome.detail)
        written = sorted(path.parent.name for path in folder.glob('*/actual_facts.txt'))
        self.assertEqual(written, sorted(set(households) - {line.split(' ')[0] for line in found}))
        return found

    def answers(self, cases: dict[str, Blocks]) -> dict[str, str]:
        """Each case's answer from the VBA facts: the reason it is refused with, or '' when it is not refused.

        A block the plan loader refuses stops before any path (the harness says path -1): its
        answer is the reason after ``AT_LOAD``. A household that stops any other way keeps its line.
        """
        names = {f'case-{at:02d}': label for at, label in enumerate(cases, start=1)}
        found = self.stopped({'unchanged': Payroll.blocks[KS], **{name: cases[label] for name, label in names.items()}})
        answered = {label: '' for label in cases}
        for line in found:
            name, _, rest = line.partition(' ')
            for start, said in (('path 0: Error 20810: ', ''), ('path -1: Error 20810: ', AT_LOAD)):
                if rest.startswith(start):
                    rest = said + rest[len(start):]
            answered[names[name]] = rest
        self.assertEqual(len(found), sum(reason != '' for reason in answered.values()))
        return answered

    def test_vba_refuses_each_receipt_python_refuses_with_the_same_reason(self) -> None:
        every = (*REFUSED, *BLOCK_REFUSED, *VBA_ONLY)
        cases = {label: changed(name, change) for label, name, change, _ in every}
        expected = {**{label: reason for label, *_, reason in (*REFUSED, *VBA_ONLY)},
                    **{label: AT_LOAD + reason for label, *_, reason in BLOCK_REFUSED}}
        self.assertEqual(self.answers(cases), expected)
        self.assertEqual({label: python_reason(cases[label]) for label, *_ in REFUSED},
                         {label: reason for label, *_, reason in REFUSED})
        print(f'\npayroll refusals in LibreOffice: {len(REFUSED)} receipts refused with the reason Python gives, '
              f'{len(BLOCK_REFUSED)} blocks with the reason of the Python reader, {len(VBA_ONLY)} amounts only VBA can '
              f'meet refused, 1 unchanged household not refused')
        # A port with one condition of a check dropped answers exactly the cases named another way.
        self.addCleanup(parity.install_profile, self.profile, parity.loader_sources())
        for mutant, moved in CHECK_MUTANTS:
            with self.subTest(mutant.label):
                parity.install_profile(self.profile, mutant.apply(parity.loader_sources()))
                self.assertEqual(self.answers(cases), {**expected, **moved})
        print(f'payroll refusals in LibreOffice: {len(CHECK_MUTANTS)} wrong ports of a check each change the answers named')

    def test_a_port_that_breaks_a_check_stops_the_household_by_name(self) -> None:
        self.addCleanup(parity.install_profile, self.profile, parity.loader_sources())
        for label, stopped in mutants.PAYROLL_STOPPING.items():
            with self.subTest(label):
                parity.install_profile(self.profile, mutants.BY_LABEL[label].apply(parity.loader_sources()))
                found = self.stopped(dict(Payroll.blocks))
                self.assertEqual(found, [f'{name} path 0: Error 20810: {stopped[name]}'
                                         for name in Payroll.blocks if name in stopped])
        print(f'\npayroll in LibreOffice: {len(mutants.PAYROLL_STOPPING)} seeded VBA mutants each stop the households '
              f'they break')


if __name__ == '__main__':
    main()
