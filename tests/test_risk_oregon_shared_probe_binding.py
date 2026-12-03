"""Reconcile candidate reads from the shared cash and signed fact columns."""

from collections import defaultdict
from dataclasses import dataclass, field, replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType
from unittest import TestCase, skipUnless

from openpyxl import Workbook as Author
from openpyxl.utils.cell import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from funding_search import account_draws
from oregon_combined_credit_quote import SCALE
from oregon_dated_settlement import DATED_SCHEDULE, Year, configure
from oregon_shared_candidate_quote import VISIBLE
from oregon_shared_probe_binding import Cell, bind_candidate, reachable_probe_ready, reachable_quotes_ready
import test_risk_oregon_combined_credit_quote as quote
from test_risk_oregon_dated_settlement import SOFFICE
from workbook_recalc import recalculate
from xlsx_read import Workbook


_BINDINGS = (
    'ordinary_units', 'bank_units', 'ira_limit', 'mandatory_units', 'request_units',
    'broker_draw_units', 'ira_draw_units', 'roth_draw_units', 'fractional_draw', 'binding_ready',
)
_LIVE = (
    'year', 'filing', 'inflation_bps', 'primary_age', 'spouse_age', 'owner', 'ordinary', 'premium', 'benchmark',
    'primary_covered', 'spouse_covered',
    'brokerage', 'basis', 'ira', 'mandatory', 'request_kind', 'capacity', 'carry_verified', 'receipt_ready',
)


@dataclass(frozen=True, slots=True)
class Probe:
    """One common funding row with a separately confirmed Oregon input record."""

    name: str
    case: quote.Case
    request: Decimal
    brokerage: Decimal
    ira: Decimal
    mandatory: Decimal = Decimal(0)
    kind: str = 'cent'
    carry: bool = False
    edits: dict[str, object] = field(default_factory=dict)
    bound: bool = True
    ready: bool = True

    def payout(self) -> Decimal:
        """Compute the expected withdrawal independently of worksheet arithmetic."""
        request = self.request
        if self.kind == 'capacity':
            request = self.brokerage + self.ira
        elif self.kind == 'brokerage':
            request = self.brokerage + self.mandatory
        debit = min(self.brokerage, max(Decimal(0), request - self.mandatory))
        return min(self.ira, max(self.mandatory, request - debit))


def _probes() -> tuple[Probe, ...]:
    """Exercise exact grid sides, certified endpoints and withheld source edits."""
    normal = Probe('before', quote.SINGLE, Decimal('53840.03'), Decimal('.037'), Decimal('53840.10'))
    at = replace(normal, name='equal', kind='capacity', ira=Decimal('53840'))
    after = replace(normal, name='after', request=Decimal('53840.04'))
    carry = Probe('carry-before', quote.FRACTIONAL_JOINT, Decimal('65778.59'),
                  Decimal('.037000223'), Decimal('65778.70'), carry=True)
    return (
        normal, at, after,
        carry, replace(carry, name='carry-after', request=Decimal('65778.60')),
        replace(carry, name='carry-capacity', kind='capacity', ira=Decimal('65778.558')),
        replace(carry, name='carry-at-brokerage', kind='brokerage', mandatory=Decimal('100')),
        replace(carry, name='mandatory', kind='mandatory', mandatory=Decimal('1200.125'), request=Decimal('1200.125')),
        replace(carry, name='fractional-basis-mismatch', edits={'basis': .037}, bound=False, ready=False),
        replace(carry, name='unverified-carry', carry=False, bound=False, ready=False),
        replace(carry, name='near-uncertain-account-end', brokerage=Decimal('.040000223'),
                request=Decimal('.04'), bound=False, ready=False),
        replace(carry, name='near-uncertain-tax-cutoff', brokerage=Decimal('.032000223'),
                request=Decimal('65778.59'), ready=False),
        replace(carry, name='date-aliased', edits={'year': 2027}, bound=False, ready=False),
        replace(carry, name='owner-stale', edits={'owner': 1}, bound=False, ready=False),
        replace(carry, name='premium-stale', edits={'premium': 12_001}, bound=False, ready=False),
        replace(carry, name='covered-adults-stale', edits={'spouse_covered': 1}, bound=False, ready=False),
        replace(carry, name='actual-draw-changed', edits={'ira_draw': 12}, bound=False, ready=False),
        replace(normal, name='fractional-request-mislabeled', request=Decimal('53840.0301'), bound=False, ready=False),
        replace(normal, name='receipt-stale', edits={'receipt_ready': False}, bound=False, ready=False),
    )


def _ref(row: int, key: Cell) -> str:
    """Keep quote internals, independently computed units and worksheet facts separate."""
    column = key+12 if isinstance(key, int) else 61+_BINDINGS.index(key)
    return f'{get_column_letter(column)}{row}'


def _author(sheet: Worksheet, receipt: Worksheet, row: int, sample: Probe, years: dict[int, Year]) -> None:
    """Use the existing shared formula geometry in the test's actual dollar columns."""
    case = sample.case
    signed = {15: case.year, 16: case.filing, 17: case.inflation, 18: case.primary, 19: case.spouse,
              20: case.owner, 22: case.ordinary, 26: 1, 27: 0 if case.filing == 'Joint' else None,
              28: 12_000, 29: 12_000}
    for key, value in signed.items():
        receipt.cell(row, key, value)
    values = {
        'year': case.year, 'filing': 'MFJ' if case.filing == 'Joint' else 'Single',
        'inflation_bps': case.inflation, 'primary_age': case.primary, 'spouse_age': case.spouse or 0, 'owner': case.owner,
        'ordinary': case.ordinary, 'premium': 12_000, 'benchmark': 12_000, 'brokerage': float(sample.brokerage),
        'primary_covered': 1, 'spouse_covered': 0,
        'basis': float(sample.brokerage), 'ira': float(sample.ira), 'mandatory': float(sample.mandatory),
        'request_kind': sample.kind, 'carry_verified': sample.carry, 'receipt_ready': True,
        **sample.edits,
    }
    addresses = {key: f'{get_column_letter(80+index)}{row}' for index, key in enumerate(_LIVE)}
    addresses.update({key: f'{col}{row}' for key, col in (
        ('request','D'), ('broker_draw','H'), ('ira_draw','I'), ('roth_draw','J'),
    )})
    for key, value in values.items():
        sheet[addresses[key]] = value
    live = addresses.__getitem__
    broker, ira, mandatory = (live(key) for key in ('brokerage','ira','mandatory'))
    broker_end, capacity = (f'({mandatory}+{broker})', f'({ira}+{broker})')
    sheet[live('capacity')] = f'={capacity}'
    endpoint = {'brokerage': f'={broker_end}', 'capacity': f'={capacity}'}
    sheet[live('request')] = endpoint.get(sample.kind, float(sample.request))
    outputs = account_draws(
        live('request'), mandatory=mandatory, brokerage=broker, traditional=ira, roth='0',
        brokerage_start=mandatory, brokerage_end=broker_end, traditional_end=capacity, capacity=live('capacity'),
    )
    for name, formula in zip(('broker_draw','ira_draw','roth_draw'), outputs, strict=True):
        if name not in sample.edits:
            sheet[live(name)] = f'={formula}'
    formulas = bind_candidate(
        years[case.year], years, lambda key: _ref(row, key), live=live, receipt_ready=live('receipt_ready'),
        signed=lambda key: f"'Signed Facts'!{get_column_letter(key)}{row}",
    )
    for key, formula in formulas.items():
        sheet[_ref(row,key)] = f'={formula}'
    for index, key in enumerate(VISIBLE, 101):
        sheet.cell(row, index, f'=IF({_ref(row,5)},{_ref(row,key)},"")')


def _regions(book: Author) -> None:
    """Require all reachable quotes and an independent interval proof."""
    sheet = book.create_sheet('Reachability')
    for row, (left, right, ready, unknown) in enumerate((
        (True, True, 'TRUE()', False), (True, True, 'FALSE()', False),
        (True, False, 'FALSE()', False), (True, True, 'TRUE()', True),
        (True, None, 'FALSE()', False), (True, 1, 'TRUE()', False),
        (True, True, '1', False), (False, False, 'TRUE()', False),
    ), 2):
        sheet.cell(row, 1, left)
        sheet.cell(row, 2, right)
        sheet.cell(row, 3, f"='Funding_Calc'!{_ref(2,5)}")
        sheet.cell(row, 4, f'={ready}')
        sheet.cell(row, 5, unknown)
        sheet.cell(row, 7, '='+reachable_probe_ready(f'A{row}', f'C{row}'))
        sheet.cell(row, 8, '='+reachable_probe_ready(f'B{row}', f'D{row}'))
        sheet.cell(row, 6, '='+reachable_quotes_ready(f'A{row}:B{row}', f'G{row}:H{row}', f'E{row}'))


@skipUnless(SOFFICE, 'LibreOffice verifies the shared worksheet binding')
class SharedProbeBindingTests(TestCase):
    def test_exact_dollar_rows_and_unresolved_regions(self) -> None:
        """Reconcile literal cutoff sides, carry, stale facts and region readiness."""
        book = Author()
        sheet = book.active
        sheet.title = 'Funding_Calc'
        receipt = book.create_sheet('Signed Facts')
        model = ModuleType('schedule')
        model.MODULES = []
        model.cells = defaultdict(dict)
        model.put = lambda name, address, value, *_: model.cells[name].__setitem__(address, value)
        years = configure(model, full_horizon=True)
        schedule = book.create_sheet(DATED_SCHEDULE)
        for address, value in model.cells[DATED_SCHEDULE].items():
            schedule[address] = value
        probes = _probes()
        for row, sample in enumerate(probes, 2):
            _author(sheet, receipt, row, sample, years)
        _regions(book)

        reference = quote.OregonCombinedCreditQuoteTests()
        reference.setUpClass()
        with TemporaryDirectory(prefix='oregon-shared-probe-binding-') as folder:
            root = Path(folder)
            source, output = root/'candidate.xlsx', root/'saved'
            output.mkdir()
            book.save(source)
            calculated = recalculate(source, output, root/'profile', str(SOFFICE), 120)
            with Workbook(calculated) as saved:
                sheet = saved['Funding_Calc']
                credits = {}
                for row, probe in enumerate(probes, 2):
                    with self.subTest(name=probe.name):
                        self.assertIs(sheet[_ref(row,'binding_ready')].value, probe.bound)
                        self.assertIs(sheet[_ref(row,5)].value, probe.ready)
                        outputs = tuple(sheet[f'{get_column_letter(index)}{row}'].value for index in range(101, 107))
                        if not probe.ready:
                            self.assertTrue(all(value in (None, '') for value in outputs))
                            continue
                        self.assertAlmostEqual(sheet[_ref(row,'ira_draw_units')].value/SCALE, float(probe.payout()), places=8)
                        expected = reference.expected(replace(probe.case, draw=float(probe.payout())))
                        for key, value in zip(VISIBLE, outputs, strict=True):
                            self.assertAlmostEqual(value, expected[f'B{key}'], places=7)
                        credits[probe.name] = outputs[1]
                self.assertGreater(credits['before'], 0)
                self.assertGreater(credits['equal'], 0)
                self.assertEqual(credits['after'], 0)
                self.assertGreater(credits['carry-before'], 0)
                self.assertGreater(credits['carry-capacity'], 0)
                self.assertEqual(credits['carry-after'], 0)
                region = saved['Reachability']
                self.assertEqual(tuple(region[f'F{row}'].value for row in range(2, 10)),
                                 (True, False, True, False, False, False, False, False))
            # Change a raw fiscal fact after the typed household receipt has
            # been prepared. Only the altered 2028 policy must be withheld.
            published = years[2028].schedule('B1').split('!')[1].replace('$','')
            schedule[published] = 2027
            changed = root/'calendar-alias.xlsx'
            book.save(changed)
            checked = recalculate(changed, output, root/'alias-profile', str(SOFFICE), 120)
            with Workbook(checked) as saved:
                sheet = saved['Funding_Calc']
                self.assertIs(sheet[_ref(2,5)].value, True)
                self.assertIs(sheet[_ref(5,'binding_ready')].value, False)
                self.assertIs(sheet[_ref(5,5)].value, False)
                self.assertTrue(all(sheet[f'{get_column_letter(index)}5'].value in ('', None)
                                    for index in range(101,107)))
