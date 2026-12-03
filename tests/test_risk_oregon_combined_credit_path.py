"""Reconcile both years of the private Oregon path against direct decimal replay."""

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, skipUnless

from openpyxl import Workbook as AuthoringWorkbook
from openpyxl import load_workbook

from model_plan import _arguments
import oregon_combined_credit_path as path
from oregon_combined_credit_quote import SHEET as QUOTE, configure as configure_quote
from oregon_combined_credit_search import SHEET as SEARCH, configure as configure_search
import oregon_combined_credit_settlement as settlement
from oregon_dated_settlement import Year
import test_risk_oregon_combined_credit_quote as quotes
from test_risk_oregon_combined_credit_search import Cash, decimal
import test_risk_oregon_combined_credit_settlement as annual
from test_risk_oregon_dated_settlement import SOFFICE
from test_risk_ordered_state_catalog_preflight import build, calculate
from workbook_recalc import recalculate
from xlsx_read import Workbook


OPTION = '--test-oregon-combined-credit-path'
SETTLEMENT = settlement.SHEET
UNIT = decimal('.0001')
CARDS = {16: 22, 17: 32, 20: 23, 21: 35}


@dataclass(frozen=True, slots=True)
class PathCase:
    """Hold two years of independently replayed and dated financial facts."""

    first: annual.AnnualCase
    second: annual.AnnualCase

    def overrides(self) -> dict[str, dict]:
        """Enter only new facts and leave each opening amount linked."""
        first, second = self.first.overrides(), self.second.overrides()
        del first[QUOTE]['B15']
        for row in (15, 16, 18, 19, 20):
            del second[QUOTE][f'B{row}']
        for row in CARDS:
            del second[SEARCH][f'B{row}']
        return first | {path.QUOTE: second[QUOTE], path.SEARCH: second[SEARCH]}


class OregonCombinedCreditPathTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Bind the independent annual quote and actual settlement replay."""
        cls.checker = annual.OregonCreditSettlementTests()
        cls.checker.setUpClass()

    def around(self, cash: Cash, request: str, above: str) -> Cash:
        """Set a nearby current expense using only four-decimal entered facts."""
        before = self.checker.reference.candidate(cash, decimal(request))[0]
        return replace(cash, spending=(cash.spending+before+decimal(above)).quantize(UNIT))

    def fixtures(self) -> dict[str, PathCase]:
        """Exercise a fine brokerage carry in Single and fine arrears in Joint."""
        result = {}
        for name, facts, income, intent in (
            ('single-brokerage', quotes.SINGLE, 21_000, '-.0378'),
            ('joint-arrears', quotes.JOINT, 32_000, '.0124'),
        ):
            scenario = Cash(replace(facts, ordinary=income), decimal('12.3025'), decimal('12.3125'))
            first = annual.AnnualCase(self.around(scenario, '0' if name == 'single-brokerage' else '12.3125', intent),
                                      decimal(0), decimal('123.4567'))
            _, close = self.checker.reference_settlement(first)
            following = replace(facts, year=2028, primary=facts.primary+1,
                                spouse=facts.spouse+1 if facts.spouse else None, ordinary=income, inflation=250)
            cash = Cash(following, decimal('12.30'), decimal('12.36'), brokerage=close[32], prior_tax=close[22])
            total = self.around(cash, '12.35' if name == 'single-brokerage' else '12.33', '-.001')
            current = (total.spending-close[23]).quantize(UNIT)
            second = annual.AnnualCase(replace(total, spending=current), close[23], close[35])
            unrounded = close[32] if name == 'single-brokerage' else close[23]
            self.assertNotEqual(unrounded, unrounded.quantize(UNIT))
            if name == 'single-brokerage':
                _, expected = self.checker.reference_settlement(second)
                self.assertEqual(expected[30], close[32])
                self.assertGreater(expected[34], decimal('12.30'))
            for item in (first, second):
                _, expected = self.checker.reference_settlement(item)
                self.assertGreater(min(expected[13], expected[14]), 0)
            result[name] = PathCase(first, second)
        return result

    def cutoff(self, case: PathCase) -> PathCase:
        """Place the first uncredited 2028 cent immediately after the best shortfall."""
        opening = case.second
        cash = replace(opening.cash, quote=replace(opening.cash.quote, ordinary=65_423.69))
        cash = self.around(cash, '12.34', '.001')
        requested, state = self.checker.reference_settlement(replace(opening, cash=cash))
        next_quote = self.checker.reference.candidate(cash, decimal('12.35'))[3]
        self.assertEqual(requested, decimal('12.34'))
        self.assertGreater(min(state[13], state[25]), 0)
        self.assertEqual(next_quote['B7'], 0)
        return replace(case, second=replace(opening, cash=cash))

    def exact_cent_carry(self) -> PathCase:
        """Build a four-cent carry and a reachable whole-cent ACA crossing."""
        first_cash = Cash(replace(quotes.SINGLE, ordinary=4_000), decimal(0), decimal(2),
                          spending=decimal(12_000), income=decimal('12000.04'), prior_tax=decimal(0))
        first = annual.AnnualCase(first_cash, decimal(0), decimal(2))
        _, closing = self.checker.reference_settlement(first)
        self.assertEqual((closing[13], closing[15], closing[32]), (0, 0, decimal('.04')))
        following = replace(quotes.SINGLE, year=2028, primary=64, inflation=250, ordinary=16_358.98)
        second_cash = Cash(following, decimal(0), decimal('.08'), brokerage=closing[32],
                           spending=decimal('12500.025'), income=decimal(12_000), prior_tax=decimal(0))
        before = self.checker.reference.candidate(second_cash, decimal('.05'))
        after = self.checker.reference.candidate(second_cash, decimal('.06'))
        self.assertEqual(before[3]['B7'], 0)
        self.assertLess(before[0], 0)
        self.assertGreater(min(after[3]['B7'], after[0]), 0)
        second = annual.AnnualCase(second_cash, decimal(0), closing[35])
        self.assertEqual(self.checker.reference_settlement(second)[0], decimal('.06'))
        return PathCase(first, second)

    def test_authoring_flag_is_separate(self) -> None:
        """Require the two-year identity to be explicit."""
        options = _arguments((OPTION, 'template.xlsx', 'plan.json'))
        self.assertTrue(options.test_oregon_combined_credit_path)
        self.assertFalse(options.test_oregon_combined_credit_settlement)

    def test_prior_year_requires_funding_and_settlement(self) -> None:
        """Reject incomplete carry modes before adding their worksheets."""
        years = {year: Year(year, defaultdict(lambda: 'A')) for year in (2027, 2028)}
        for configure, option, message in (
            (configure_quote, 'prior_quote', 'requires a funding sheet'),
            (configure_search, 'prior', 'requires settlement mode'),
        ):
            with self.subTest(option=option):
                model = SimpleNamespace(MODULES=[], put=lambda *args: None)
                with self.assertRaisesRegex(ValueError, message):
                    configure(model, years, **{option: 'First cash year'})
                self.assertEqual(model.MODULES, [])

    @skipUnless(SOFFICE, 'LibreOffice is needed to check settlement schema gates')
    def test_independent_settlement_schemas_use_their_own_cells(self) -> None:
        """Check both authored guards and fail each one through its own marker."""
        workbook = AuthoringWorkbook()
        workbook.active.title = 'Risk_Data'
        for sheet in ('README', QUOTE, SEARCH, SETTLEMENT, path.SETTLEMENT):
            workbook.create_sheet(sheet)

        def put(sheet: str, address: str, value: object, style: str) -> None:
            workbook[sheet][address] = value

        model = SimpleNamespace(MODULES=[], put=put)
        markers = {'Z31': 'fictional-first-ledger', 'Z32': 'fictional-second-ledger'}
        workbook['Risk_Data']['Z2'] = path.SCHEMA
        for year, sheet, marker in ((2027, SETTLEMENT, 'Z31'), (2028, path.SETTLEMENT, 'Z32')):
            settlement.configure(model, sheet=sheet, schema=markers[marker], schema_cell=marker,
                                 fixed_year=year)
        self.assertEqual({cell: workbook['Risk_Data'][cell].value for cell in (*markers, 'Z2')},
                         markers | {'Z2': path.SCHEMA})
        for sheet, cells in ((QUOTE, {'B5': 'OK', 'B7': 0, 'B8': 0, 'B11': 0, 'B15': 2027}),
                             (SEARCH, {'B5': 'Funded', 'B7': 0, 'B8': 0, 'B9': 0, 'B14': 100, 'B15': 100,
                                       'B16': 0, 'B17': 10, 'B20': 0, 'B21': 100})):
            for address, value in cells.items():
                workbook[sheet][address] = value

        with TemporaryDirectory(prefix='oregon-settlement-schemas-') as directory:
            root = Path(directory)
            output = root/'saved'
            output.mkdir()
            for name, edits, invalid in (
                ('both-valid', {}, None),
                ('first-marker-mismatch', {'Z31': markers['Z32']}, SETTLEMENT),
                ('second-marker-formula', {'Z32': f'="{markers["Z32"]}"'}, path.SETTLEMENT),
            ):
                with self.subTest(name=name):
                    for address, value in (markers | edits).items():
                        workbook['Risk_Data'][address] = value
                    source = root/f'{name}.xlsx'
                    workbook.save(source)
                    saved = recalculate(source, output, root/f'profile-{name}', str(SOFFICE), 60)
                    with Workbook(saved) as book:
                        for sheet in (SETTLEMENT, path.SETTLEMENT):
                            message = 'Check the settlement reconciliation' if sheet == invalid else 'Funded'
                            self.assertEqual(book[sheet]['B5'].value, message)
                            self.assertEqual(book[sheet]['B12'].value, None if sheet == invalid else 100)

    def compare(self, book: Workbook, case: PathCase) -> None:
        """Check the whole ledger and the live closing-to-opening links."""
        first, second = book[SETTLEMENT], book[path.SETTLEMENT]
        self.assertEqual(book['Risk_Data']['Z2'].value, path.SCHEMA)
        for sheet, item, cash, label in ((first,case.first,book[SEARCH],'Published 2027'),
                                         (second,case.second,book[path.SEARCH],'2028 forecast')):
            requested, outputs = self.checker.reference_settlement(item)
            self.assertEqual(sheet['B5'].value, 'Funded' if outputs[25] == 0 else 'Unfunded')
            self.assertEqual(sheet['B6'].value, item.cash.quote.year)
            self.assertIn(label,sheet['B7'].value)
            self.assertIn('2027 coverage' if item.cash.quote.year == 2027 else '2028 forecast', sheet['B8'].value)
            self.assertIn('2027 nominal estimate' if item.cash.quote.year == 2027 else '2028 CPI-U forecast', sheet['B9'].value)
            self.assertAlmostEqual(cash['B6'].value,float(requested),places=8)
            for row, amount in outputs.items():
                self.assertAlmostEqual(sheet[f'B{row}'].value,float(amount),places=7,msg=f'{sheet.title}!B{row}')
        for opening, closing_row in CARDS.items():
            self.assertEqual(book[path.SEARCH][f'B{opening}'].value, first[f'B{closing_row}'].value)
        self.assertEqual((book['Inputs']['B70'].value,book['Trial_Inputs']['B70'].value),(0,0))

    @skipUnless(SOFFICE, 'LibreOffice is needed for the Oregon two-year workbook')
    def test_compiled_path_reprices_both_profiles_and_withholds_bad_prior_year(self) -> None:
        """Verify funding, carried precision and invalidation with the exact Excel graph."""
        cases = self.fixtures()
        cases['single-cutoff'] = self.cutoff(cases['single-brokerage'])
        cases['exact-cent-carry'] = self.exact_cent_carry()
        with TemporaryDirectory(prefix='oregon-credit-path-') as directory:
            root = Path(directory)
            authored = build(root/'draft', OPTION)
            with closing(load_workbook(authored,read_only=True)) as raw:
                self.assertTrue(raw[QUOTE]['B15'].protection.locked)
                self.assertTrue(raw[path.QUOTE]['B18'].protection.locked)
                self.assertTrue(raw[path.SEARCH]['B17'].protection.locked)
                self.assertFalse(raw[path.SEARCH]['B18'].protection.locked)
            invalid = cases['joint-arrears'].overrides()
            invalid[QUOTE]['B21'] = 0
            close_boundary = cases['single-brokerage'].overrides()
            close_boundary[SEARCH]['B15'] = float(cases['single-brokerage'].first.cash.spending-decimal('.0022'))
            wrong_calendar = cases['joint-arrears'].overrides()
            wrong_calendar[path.QUOTE]['B15'] = 2027
            near_cutoff = cases['single-cutoff'].overrides()
            near_cutoff[path.QUOTE]['B22'] = 65_423.6878
            cases_edits = {name:case.overrides() for name,case in cases.items()} | {
                'invalid-prior': invalid, 'ambiguous-cent': close_boundary, 'aliased-calendar': wrong_calendar,
                'ambiguous-cutoff': near_cutoff,
            }
            with ThreadPoolExecutor(max_workers=2) as pool:
                jobs = {name:pool.submit(calculate,authored,root,name,edits) for name,edits in cases_edits.items()}
                results = {name:job.result() for name,job in jobs.items()}
            for name, case in cases.items():
                with self.subTest(name=name), Workbook(results[name]) as book:
                    self.compare(book,case)
                    if name == 'exact-cent-carry':
                        self.assertEqual(book[SETTLEMENT]['E10'].value, 400)
                        bank = book[path.BANK]
                        self.assertEqual((bank['B5'].value, bank['P1'].value), (400, 6))
            with Workbook(results['invalid-prior']) as invalid_book:
                self.assertIsNone(invalid_book[SETTLEMENT]['E10'].value)
                self.assertEqual(invalid_book[path.SETTLEMENT]['B5'].value,'Settle 2027 before using 2028')
                for row in (12, 22, 32, 35):
                    self.assertIsNone(invalid_book[path.SETTLEMENT][f'B{row}'].value)
            with Workbook(results['ambiguous-cent']) as ambiguous:
                self.assertEqual(ambiguous[SETTLEMENT]['B5'].value,'Funded')
                self.assertAlmostEqual(ambiguous[SETTLEMENT]['B32'].value,.0400025,places=8)
                self.assertIsNone(ambiguous[SETTLEMENT]['E10'].value)
                self.assertIn('Opening carry is too close', ambiguous[path.SETTLEMENT]['B5'].value)
                self.assertIsNone(ambiguous[path.SETTLEMENT]['B35'].value)
            with Workbook(results['aliased-calendar']) as alias:
                self.assertEqual(alias[path.SETTLEMENT]['B5'].value,'Use the 2028 calendar')
                self.assertIsNone(alias[path.SETTLEMENT]['B35'].value)
            with Workbook(results['ambiguous-cutoff']) as ambiguous:
                self.assertEqual(ambiguous[SETTLEMENT]['B5'].value,'Funded')
                self.assertAlmostEqual(ambiguous[SETTLEMENT]['B32'].value,.0378025,places=8)
                self.assertIn('Opening carry is too close', ambiguous[path.SETTLEMENT]['B5'].value)
                self.assertIsNone(ambiguous[path.SETTLEMENT]['B35'].value)
