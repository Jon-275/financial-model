"""Compare the complete bounded shared worksheet domain with independent replay."""

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType
from unittest import TestCase, skipUnless

from openpyxl import Workbook as Author
from openpyxl.utils.cell import get_column_letter

from oregon_combined_credit_quote import SCALE
from oregon_dated_settlement import DATED_SCHEDULE, Year, configure as configure_schedule
from oregon_shared_exhaustive_search import FIRST, LAST, MAX_CENTS, _column, configure
import test_risk_oregon_combined_credit_quote as quote
import test_risk_oregon_combined_credit_search as search
from test_risk_oregon_dated_settlement import SOFFICE
from workbook_recalc import recalculate
from xlsx_read import Workbook


@dataclass(frozen=True, slots=True)
class Witness:
    """Supply the same annual facts to the bound workbook and independent replay."""

    label: str
    cash: search.Cash
    expected: str
    old_spending: Decimal = Decimal(10)


def _cases() -> tuple[Witness, ...]:
    """Cover both sides of a jump and the two distinct fractional refusals."""
    replay = search.OregonCombinedCreditSearchTests()
    replay.setUpClass()
    money = Decimal
    rise = search.Cash(replace(quote.JOINT, ordinary=26_620), money('1999.97'), money('2000.03'),
                      income=money(26_620))
    drop = search.Cash(replace(quote.JOINT, year=2028, ordinary=27_615), money('1999.97'), money('2000.03'),
                      income=money(27_615))
    fraction = search.Cash(quote.FRACTIONAL_JOINT, money('65778.50'), money('65778.558'), money('.037000223'),
                           income=money(str(quote.FRACTIONAL_JOINT.ordinary)))
    broker = search.Cash(replace(quote.SINGLE, ordinary=20_000), money(0), money(0), money('.25'),
                        income=money(20_000))
    boundary = replace(fraction, mandatory=money('65778.50'), ira=money('65778.558'), brokerage=money('.032000223'))
    exhausted = replace(rise, mandatory=money('1999.9723'), ira=money('1999.9723'), spending=money(40_000))
    equivalent = replay.around(rise, '1999.97', '-.20')
    return (
        Witness('Brokerage only', replay.around(broker, '.12', '-.002'), 'Funded'),
        Witness('Earlier duplicate', equivalent, 'Funded'),
        Witness('Chart funds', replay.around(rise,'2000','-.001'), 'Funded'),
        Witness('Chart shortfall', replay.around(rise,'2000','.001'), 'Unfunded'),
        Witness('Chart drops', replay.around(drop,'2000.01','-.10'), 'Funded'),
        Witness('Exact fractional endpoint', replay.around(fraction,'65778.595000223','-.001'), 'Funded'),
        Witness('Equivalent negative endpoints', exhausted, 'Unfunded'),
        Witness('Unresolved negative tie', replace(exhausted, brokerage=money('.0000101')), 'Selection'),
        Witness('Exact slot limit', replay.around(replace(broker, brokerage=money('.69')),'.12','-.002'), 'Funded'),
        Witness('Ambiguous fractional extent', replace(boundary, spending=money(30_000)), 'Extent'),
        Witness('Unready reachable cent', replace(boundary, ira=money('65778.6'), spending=money(30_000)), 'Selection'),
        Witness('Too many ranks', replace(broker, brokerage=money('.70'), spending=money(30_000)), 'Extent'),
        Witness('Unsigned margin', replay.around(rise, '2000', '0'), 'Selection'),
    )


def _author(
    model: ModuleType, book: Author, years: dict[int, Year], case: Witness, ordinal: int,
    *, compiler: Callable[..., None] = configure,
) -> dict[str, str]:
    """Write one exact physical group through the shared authoring capability."""
    cash = case.cash
    facts = cash.quote
    source = book['Common facts']
    receipt = book['Confirmed facts']
    row = 2+ordinal
    fields = {
        'year': facts.year, 'filing': 'MFJ' if facts.filing == 'Joint' else 'Single',
        'inflation_bps': facts.inflation, 'primary_age': facts.primary, 'spouse_age': facts.spouse or 0,
        'owner': facts.owner, 'ordinary': facts.ordinary, 'premium': 12_000, 'benchmark': 12_000,
        'primary_covered': 1, 'spouse_covered': 0,
        'brokerage': float(cash.brokerage), 'basis': float(cash.brokerage), 'ira': float(cash.ira),
        'mandatory': float(cash.mandatory), 'carry_verified': cash.brokerage != cash.brokerage.quantize(Decimal('.0001')),
        'receipt_ready': True, 'expenses': float(cash.spending-case.old_spending),
        'unpaid_expenses': float(case.old_spending), 'unpaid_tax': float(cash.prior_tax),
    }
    columns = {name: get_column_letter(column) for column, name in enumerate(fields,1)}
    for key, value in fields.items():
        source[f'{columns[key]}{row}'] = value
    for column, value in {
        15: facts.year, 16: facts.filing, 17: facts.inflation, 18: facts.primary, 19: facts.spouse,
        20: facts.owner, 22: facts.ordinary, 26: 1, 27: 0 if facts.spouse is not None else None,
        28: 12_000, 29: 12_000,
    }.items():
        receipt.cell(row, column, value)
    compiler(
        model, f'Case {ordinal}', years[facts.year], years,
        live=lambda key: f"'Common facts'!${columns[key]}${row}",
        signed=lambda key: f"'Confirmed facts'!${get_column_letter(key)}${row}",
        receipt_ready=f"'Common facts'!${columns['receipt_ready']}${row}",
    )
    return {field:f'{column}{row}' for field, column in columns.items()}


@skipUnless(SOFFICE, 'LibreOffice verifies the shared withdrawal formulas')
class SharedExhaustiveTests(TestCase):
    def test_every_request_or_no_settlement(self) -> None:
        """Require exact selected draws or blank results for an unresolved domain."""
        book = Author()
        book.active.title = 'Common facts'
        book.create_sheet('Confirmed facts')
        model = ModuleType('worksheet')
        model.MODULES = []
        model.cells = defaultdict(dict)
        model.put = lambda name, address, value, *_: model.cells[name].__setitem__(address, value)
        years = configure_schedule(model, full_horizon=True)
        cases = _cases()
        for idx, case in enumerate(cases):
            _author(model, book, years, case, idx)
        for name in (DATED_SCHEDULE, *(f'Case {idx}' for idx in range(len(cases)))):
            sheet = book.create_sheet(name)
            for cell, value in model.cells[name].items():
                self.assertLessEqual(len(value) if isinstance(value,str) else 0, 8192)
                sheet[cell] = value

        with TemporaryDirectory(prefix='shared-oregon-exhaustive-') as folder:
            root = Path(folder)
            source, output = root/'shared.xlsx', root/'calc'
            output.mkdir()
            book.save(source)
            saved = recalculate(source, output, root/'profile', str(SOFFICE), 180)
            replay = search.OregonCombinedCreditSearchTests()
            replay.setUpClass()
            with Workbook(saved) as checked:
                for idx, case in enumerate(cases):
                    with self.subTest(case=case.label):
                        sheet = checked[f'Case {idx}']
                        status = sheet['B6'].value
                        for cell in (f'{column}{row}' for row in range(FIRST,LAST+1) for column in 'FGKLMNO'):
                            self.assertNotIn(sheet[cell].value, ('#VALUE!', '#NUM!', '#REF!', '#DIV/0!'), cell)
                        self.assertEqual(sheet['B4'].value <= MAX_CENTS, case.label != 'Too many ranks')
                        if case.expected in ('Extent', 'Selection'):
                            self.assertTrue(status.startswith(case.expected), status)
                            if case.label == 'Too many ranks':
                                self.assertIn(f'{MAX_CENTS} interior cent slots',status)
                            elif case.label == 'Ambiguous fractional extent':
                                self.assertIn('unverified cash or account boundaries',status)
                            self.assertTrue(all(sheet[f'B{row}'].value in ('',None) for row in range(7,13)))
                            continue
                        chosen, (margin, broker, ira, taxes) = replay.direct(case.cash)
                        self.assertEqual(status, case.expected)
                        actual = (chosen, broker, ira, taxes['B11'], taxes['B7'], margin)
                        for row, expected in enumerate(actual,7):
                            self.assertAlmostEqual(sheet[f'B{row}'].value,float(expected),places=7)
                        reachable = [sheet[f'C{row}'].value for row in range(FIRST,LAST+1)]
                        self.assertEqual(sum(flag is True for flag in reachable),sheet['B4'].value+4)
                        self.assertEqual(sheet[f'I{FIRST}'].value, sheet[f'I{FIRST+1}'].value)
                        self.assertEqual(sheet[f'G{FIRST}'].value, sheet[f'G{FIRST+1}'].value)
                        for field in (7, 11):
                            column = _column(field)
                            self.assertEqual(sheet[f'{column}{FIRST}'].value, sheet[f'{column}{FIRST+1}'].value)
                        if case.label in ('Earlier duplicate', 'Equivalent negative endpoints'):
                            self.assertEqual(sheet['B7'].value,0)
                        if case.label == 'Chart drops':
                            self.assertLess(sheet[f'G{FIRST}'].value,0)
                            self.assertEqual(sheet['B7'].value,2000.01)
                        if case.label == 'Exact fractional endpoint':
                            self.assertEqual(round(sheet['B7'].value*SCALE,5),657785950.00223)
                        if case.label == 'Exact slot limit':
                            self.assertTrue(all(reachable))
