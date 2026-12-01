"""Check the common Oregon probe geometry and an independently priced quote seam."""

from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType
from unittest import TestCase, skipUnless

from openpyxl import Workbook as Author
from openpyxl.utils.cell import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from funding_search import GRID, ROWS
from oregon_combined_credit_quote import SCALE, _FEDERAL_SLOPES
from oregon_dated_settlement import CHART_COLUMNS, DATED_SCHEDULE, FORECAST, Year, search_fields
from oregon_marketplace_worksheet import CASH_BREAKS
from oregon_shared_candidate_quote import VISIBLE, candidate_formulas
from oregon_year_context import _dated_schedule
from published_tax import FEDERAL, SCALARS
from risk_engine.oregon_marketplace import _PUBLISHED_GUIDELINE
import test_risk_oregon_combined_credit_quote as quote
from test_risk_oregon_dated_settlement import SOFFICE
from workbook_recalc import recalculate
from xlsx_read import Workbook


@dataclass(frozen=True, slots=True)
class Probe:
    """Describe one actual traditional withdrawal, optionally derived after carry."""

    name: str
    case: quote.Case
    request: Decimal
    brokerage: Decimal = Decimal(0)
    fractional: bool = False
    accepted: bool = True
    verified: bool = True

    @property
    def payout(self) -> Decimal:
        """Independently subtract at-cost brokerage before pricing an IRA draw."""
        return max(Decimal(0), self.request-self.brokerage)


def _column(key: int) -> str:
    """Keep the test quote bank apart from the fixed shared probe columns."""
    return get_column_letter(key + 12)


def _author_probe(sheet: Worksheet, row: int, probe: Probe, years: dict[int, Year]) -> None:
    """Author the candidate using exact units and the shared at-cost account order."""
    case = probe.case

    def put(address: str, value: object) -> None:
        """Write the literal or formula in the named probe field."""
        sheet[address] = value

    def ref(key: int) -> str:
        """Address the test bank for this exact candidate."""
        return f'{_column(key)}{row}'

    put(f'A{row}', probe.name)
    for key, value in (
        (15, case.year), (16, case.filing), (17, case.inflation),
        (18, case.primary), (19, case.spouse), (20, case.owner), (28, 12_000), (29, 12_000),
    ):
        put(ref(key), value)
    for column, value in (
        ('D', float(probe.request*SCALE)), ('H', float(probe.brokerage*SCALE)),
        ('I', f'=MAX(0,D{row}-H{row})'), ('J', float(Decimal(str(case.ordinary))*SCALE)),
        ('K', probe.fractional), ('L', probe.verified),
    ):
        put(f'{column}{row}', value)
    fields = candidate_formulas(years, ref, ordinary_units=f'J{row}', ira_units=f'I{row}',
                                fractional_carry=f'K{row}', verified=f'L{row}')
    for key, expression in fields.items():
        put(ref(key), f'={expression}')
    for col, key in enumerate(VISIBLE, 70):
        put(f'{get_column_letter(col)}{row}', f'=IF({ref(5)},{ref(key)},"")')


def _geometry(book: Author, year: Year, offset: int) -> tuple[list[int], Decimal, Decimal, str, float, int]:
    """Exercise real ACA and low state-chart probe formulas after the scope guard."""
    first = 2
    sheet = book.create_sheet(f'Geometry {offset}')
    joint = offset % 2 == 1
    ordinary = Decimal(12_000 if joint else 10_000)
    guideline = (Decimal(_PUBLISHED_GUIDELINE['MFJ' if joint else 'Single'])
                 * (Decimal('1.0123') if year.year == 2028 else Decimal(1)))
    brokerage = Decimal('.037000223')
    factor = Decimal('1.0123') if year.year == 2028 else Decimal(1)
    federal_deduction = Decimal(SCALARS[231 if joint else 232][1])*factor
    projected = {'B': str(year.year), 'F': '"MFJ"' if joint else '"Single"', 'I': str(ordinary),
                 'J': '0', 'T': '0', 'AL': str(federal_deduction), 'H': str(factor*Decimal('1.0123'))}
    cash = {'H': str(brokerage), 'I': '100000', 'K': str(brokerage + 100_000)}
    output, scores = search_fields(
        replace(year, full_horizon=True, marketplace=True), first, GRID, first + 2*GRID, first+ROWS-1,
        p=lambda key: projected.get(key, '0'), cash=lambda key: cash.get(key, '0'),
        health=lambda key: str(guideline) if key == 'O' else '0',
        prior_tax_index='1', active='TRUE()', lower='AA', best='AB', short='AC',
    )
    sheet['AX2'] = True
    sheet['W2'] = -1
    end, start = first+4+5*(6+3+len(CASH_BREAKS)), first+4+5*(6+3)
    probe_rows = list(range(start, end))
    chart_row = first+1
    chart_start = first+4+5*(6+1)
    for row in (*range(first, first+4), *range(chart_start, chart_start+5), *probe_rows):
        sheet[f'A{row}'] = f'={output[f"A{row}"]}'
    for column in CHART_COLUMNS.values():
        address = f'{column}{chart_row}'
        sheet[address] = f'={scores[address]}'
    source = book[DATED_SCHEDULE]
    chart = 'A28' if joint else 'A22'
    deduction = 'B9' if joint else 'B8'
    cutoff = sum(source[year.schedule(key).split('!')[1].replace('$','')].value for key in (chart, deduction))
    return (probe_rows, guideline, brokerage-ordinary, f'{CHART_COLUMNS["agi_cutoff"]}{chart_row}',
            cutoff, chart_start)


def _author_federal_table(book: Author) -> None:
    """Populate the actual shared chart-inversion reference cells."""
    inputs = book.create_sheet('Inputs')
    inputs['B14'] = .0123
    table = book.create_sheet('Tax_Tables')
    for row, value in ((219, 1), (82, .5), (83, .26), (84, .28)):
        table[f'B{row}'] = value
    for row in range(235, 240):
        table[f'B{row}'] = SCALARS[row][1]
    for start in (6, 144):
        for row, (floor, slope) in enumerate(zip(FEDERAL[start], _FEDERAL_SLOPES, strict=True), start):
            table[f'D{row}'], table[f'E{row}'] = float(slope), floor


def _probes() -> tuple[Probe, ...]:
    """Cover both sides of the exact dated cutoffs and near-edge carry."""
    result = []
    for name, case in (('27-single', quote.SINGLE), ('27-joint', quote.JOINT),
                       ('28-single', quote.PROJECTED_SINGLE), ('28-joint', quote.FRACTIONAL_JOINT)):
        draw = Decimal(str(case.draw))
        for label, delta in (('below', '-.01'), ('at', '0'), ('above', '.01')):
            result.append(Probe(f'{name}-{label}', case, draw+Decimal(delta)))
    for name, ratio in (('aca-minimum', '1'), ('aca-first-band', '1.33')):
        crossing = Decimal(_PUBLISHED_GUIDELINE['Single'])*Decimal(ratio)-Decimal(str(quote.SINGLE.ordinary))
        result.extend((Probe(f'{name}-below', quote.SINGLE, crossing-Decimal('.01')),
                       Probe(f'{name}-at', quote.SINGLE, crossing)))
    for name, case in (
        ('chart-rise', replace(quote.JOINT, ordinary=26_620)),
        ('chart-drop', replace(quote.JOINT, year=2028, ordinary=27_615)),
    ):
        result.extend((Probe(f'{name}-at', case, Decimal(2000)), Probe(f'{name}-above', case, Decimal('2000.01'))))
    return (*result, Probe('both-single', quote.BOTH_SINGLE, Decimal(str(quote.BOTH_SINGLE.draw))),
            Probe('both-joint', quote.BOTH_JOINT, Decimal(str(quote.BOTH_JOINT.draw))),
            Probe('carry-below', quote.FRACTIONAL_JOINT, Decimal('65778.59'), Decimal('.037000223'), True),
            Probe('carry-above', quote.FRACTIONAL_JOINT, Decimal('65778.60'), Decimal('.037000223'), True),
            Probe('carry-misaligned-cutoff', quote.FRACTIONAL_JOINT, Decimal('65778.595'), Decimal('.037000223'),
                  True, False),
            Probe('carry-at-chart', replace(quote.JOINT, ordinary=26_620), Decimal(2000), Decimal('.000000223'),
                  True, False),
            Probe('carry-mistagged', quote.FRACTIONAL_JOINT, Decimal('65778.59'), Decimal('.037000223'),
                  accepted=False),
            Probe('unverified-owner', quote.BOTH_SINGLE, Decimal(11_000), verified=False, accepted=False))


@skipUnless(SOFFICE, 'LibreOffice checks common Oregon worksheet formulas')
class SharedCandidateQuoteTests(TestCase):
    def test_exact_candidate_outputs_and_shared_probe_pairs(self) -> None:
        """Compare the common quote and present grid with the certified annual model."""
        reference = quote.OregonCombinedCreditQuoteTests()
        reference.setUpClass()
        book = Author()
        quotes = book.active
        quotes.title = 'Funding_Calc'
        schedule = book.create_sheet(DATED_SCHEDULE)
        model = ModuleType('schedule')
        model.put = lambda sheet, address, value, *_: schedule.__setitem__(address, value)
        columns, _ = _dated_schedule(model, (FORECAST,))
        years = {year: Year(year, {**columns, 'verified': 'ZZ'}) for year in (2027, 2028)}
        _author_federal_table(book)
        probes = _probes()
        for row, probe in enumerate(probes, 2):
            _author_probe(quotes, row, probe, years)
        grids = [_geometry(book, years[2027+index//2], index) for index in range(4)]

        with TemporaryDirectory(prefix='oregon-shared-candidate-') as folder:
            root = Path(folder)
            source = root/'candidate.xlsx'
            output = root/'calculated'
            output.mkdir()
            book.save(source)
            saved = recalculate(source, output, root/'profile', str(SOFFICE), 120)
            with Workbook(saved) as calculated:
                quotes = calculated['Funding_Calc']
                by_name = {}
                for row, probe in enumerate(probes, 2):
                    with self.subTest(probe=probe.name):
                        self.assertIs(quotes[f'{_column(5)}{row}'].value, probe.accepted)
                        actual = tuple(quotes[f'{get_column_letter(col)}{row}'].value for col in range(70, 76))
                        if not probe.accepted:
                            self.assertTrue(all(value in ('', None) for value in actual))
                            continue
                        expected = reference.expected(replace(probe.case, draw=float(probe.payout)))
                        self.assertAlmostEqual(quotes[f'I{row}'].value/SCALE, float(probe.payout), places=8)
                        for key, value in zip(VISIBLE, actual, strict=True):
                            self.assertAlmostEqual(value, expected[f'B{key}'], places=7, msg=f'Field {key}')
                        by_name[probe.name] = actual
                for name in ('27-single', '27-joint', '28-single', '28-joint', 'carry'):
                    self.assertGreater(by_name[f'{name}-below'][1], 0)
                    self.assertEqual(by_name[f'{name}-above'][1], 0)
                self.assertEqual(by_name['aca-minimum-below'][1], 0)
                self.assertGreater(by_name['aca-minimum-at'][1], 0)
                self.assertGreater(by_name['aca-first-band-below'][1], by_name['aca-first-band-at'][1])
                self.assertGreater(by_name['chart-rise-above'][3], by_name['chart-rise-at'][3] + .20)
                self.assertLess(by_name['chart-drop-above'][3], by_name['chart-drop-at'][3] - .40)
                for name in ('both-single', 'both-joint'):
                    self.assertGreater(min(by_name[name][1:3]), 0)
                for offset, (rows, fpl, adjustment, chart_address, chart_cutoff, chart_start) in enumerate(grids):
                    grid = calculated[f'Geometry {offset}']
                    self.assertEqual(grid[chart_address].value, chart_cutoff)
                    self.assertEqual((grid['A2'].value, grid['A3'].value), (0, 0))
                    self.assertAlmostEqual(grid['A4'].value, .037000223, places=12)
                    self.assertAlmostEqual(grid['A5'].value, 100_000.037000223, places=9)
                    boundaries = [(start, fpl*Decimal(multiplier))
                                  for start, multiplier in zip(rows[::5], CASH_BREAKS, strict=True)]
                    for start, cutoff in (*boundaries, (chart_start, Decimal(str(chart_cutoff)))):
                        crossing = (cutoff+adjustment)*100
                        center = int(crossing)
                        pair = [grid[f'A{row}'].value for row in range(start,start+5)]
                        self.assertEqual(pair, [(center+delta)/100 for delta in range(-2, 3)])
