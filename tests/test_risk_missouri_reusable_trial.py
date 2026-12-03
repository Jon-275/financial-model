"""Reconcile fresh fixed-selector worksheet paths with the independent Missouri engine."""

from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
from os import environ
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from openpyxl import Workbook as WorkbookAuthor

from missouri_market_path import (
    MissouriMarketCase, MissouriMarketPath, MissouriMarketYear, price_missouri_market_path,
)
from missouri_reusable_trial import NAMED, NAMED_LEDGER, REUSABLE, _price_receipt, author_missouri_reusable_trial1
from missouri_trial1_proof import CONTEXT, LEDGER, RECEIPT, _formula_identity, _rate
from missouri_worksheet import _FINE
from test_risk_missouri_fixed_batch import prepare_case
from workbook_recalc import recalculate
from xlsx_read import Workbook, scan_errors


_SOURCES = environ.get('PLANNER_MISSOURI_REUSABLE_TRIAL_DONORS')
_SAVES = environ.get('PLANNER_MISSOURI_REUSABLE_TRIAL_SAVES')
_CALC = environ.get('SOFFICE_BIN') or which('soffice')


def actual_path(book: Workbook, case: MissouriMarketCase) -> MissouriMarketPath:
    """Read live rates from the original shared generator columns."""
    market = book['Market_Paths']
    return MissouriMarketPath(case.identity, tuple(
        MissouriMarketYear(market[f'A{row}'].value, _rate(market[f'AB{row}'].value), _rate(market[f'F{row}'].value))
        for row in range(7, 12)
    ))


@skipUnless(_CALC, 'LibreOffice recalculates the receipt formulas')
class MissouriReusablePriceTests(TestCase):
    def test_price_requires_current_cpi_and_authored_formula(self) -> None:
        """Recalculate the dated price from base one and refuse stale or equivalent replacements."""
        with TemporaryDirectory() as scratch:
            root = Path(scratch)
            author = WorkbookAuthor()
            market = author.active
            market.title = 'Market_Paths'
            market['F7'], market['F8'] = .02, .03
            for label, override in (
                ('intact', {}),
                ('frozen', {'D12': 1, 'D13': 1}),
                ('same value', {'D13': '=D12*(1+ROUND(Market_Paths!F8,12))'}),
                ('altered anchor', {'D12': '=IF(B5,2*(1+ROUND(Market_Paths!F7,12)),0)'}),
            ):
                receipt = author.create_sheet(label)
                receipt['B5'] = True
                for row in (12, 13):
                    price, check = _price_receipt(row)
                    receipt[f'D{row}'] = override.get(f'D{row}', price)
                    receipt[f'J{row}'] = f'=IFERROR({check},FALSE())'
                receipt['B9'] = '=AND(J12:J13)'
                receipt['A1'] = '=IF(B9,D13,"")'
            coverage = author.create_sheet('scalar')
            coverage['D1'] = 'IF(1=1,1,0)'
            for row, body in enumerate(('IF(1=1,1,0)', '@IF(1=1,1,0)', '@IF(1=1,1,2)'), 1):
                coverage[f'A{row}'] = '=' + body
                coverage[f'B{row}'] = f'=_xlfn.FORMULATEXT(A{row})'
                check = _formula_identity(f'A{row}', '$D$1', leading_scalar_if=True)
                coverage[f'C{row}'] = f'=IFERROR({check},FALSE())'
            source = root / 'price.xlsx'
            author.save(source)
            author.close()
            output = root / 'saved'
            output.mkdir()
            with Workbook(recalculate(source, output, root / 'profile', str(_CALC), 120)) as book:
                for label, checks in (('intact', (True, True)), ('frozen', (False, False)),
                                      ('same value', (True, False)), ('altered anchor', (False, True))):
                    with self.subTest(label=label):
                        receipt = book[label]
                        self.assertEqual(tuple(receipt[f'J{row}'].value for row in (12, 13)), checks)
                        self.assertIs(receipt['B9'].value, all(checks))
                        if all(checks):
                            self.assertEqual(Decimal(str(receipt['A1'].value)), Decimal('1.0506'))
                        else:
                            self.assertIsNone(receipt['A1'].value)
                self.assertEqual(book['scalar']['B2'].value, '=@IF(1=1,1,0)')
                self.assertEqual(tuple(book['scalar'][f'C{row}'].value for row in range(1, 4)),
                                 (True, True, False))


@skipUnless(_SOURCES, 'Supply the staged source and aged donor workbook pairs')
class MissouriReusableTrialSourceTests(TestCase):
    def test_named_donor_keeps_all_1000_selectors_and_the_actual_filing(self) -> None:
        """Author a macro-free Joint and Single donor with a live selected trial."""
        sources = Path(str(_SOURCES))
        with TemporaryDirectory() as scratch:
            for profile in ('zero', 'single'):
                with self.subTest(profile=profile):
                    source, aged = (sources / f'{profile}-{kind}.xlsx' for kind in ('source', 'aged'))
                    case = prepare_case(source, single=profile == 'single')
                    output = Path(scratch) / f'named-{profile}.xlsx'
                    author_missouri_reusable_trial1(case, source, aged, output, named=True)
                    with Workbook(output) as donor:
                        receipt, ledger = donor[RECEIPT], donor[NAMED_LEDGER]
                        self.assertEqual(receipt['B4'].value, NAMED)
                        self.assertEqual(receipt['B8'].value, 1000)
                        self.assertIn('Risk_Trials!$B$3', receipt['B10'].formula or '')
                        self.assertIn('B8=1000', receipt['B5'].formula or '')
                        self.assertIn('Risk_Trials!$B$3', ledger['L9'].formula or '')
                        self.assertEqual(receipt['B2'].value, case.identity.source_sha256)
                        self.assertEqual(receipt['B3'].value, sha256(aged.read_bytes()).hexdigest())
                    wrong = sources / ('single-aged.xlsx' if profile == 'zero' else 'zero-aged.xlsx')
                    with self.assertRaisesRegex(ValueError, 'aged donor'):
                        author_missouri_reusable_trial1(case, source, wrong, output.with_suffix('.new.xlsx'), named=True)

    def test_compiler_binds_source_but_has_no_preselected_rates_or_draws(self) -> None:
        """Each fiscal year must reselect its draw from the actual prior owner close."""
        source, aged = (Path(str(_SOURCES)) / f'zero-{kind}.xlsx' for kind in ('source', 'aged'))
        approved = prepare_case(source)
        with TemporaryDirectory() as scratch:
            output = Path(scratch) / 'trial.xlsx'
            author_missouri_reusable_trial1(approved, source, aged, output)
            with Workbook(output) as book:
                receipt = book[RECEIPT]
                self.assertEqual(receipt['B2'].value, sha256(source.read_bytes()).hexdigest())
                self.assertEqual(receipt['B4'].value, REUSABLE)
                for row, year in enumerate(range(2027, 2032), 12):
                    entry, calculation, search = (book[f'MO Trial {year} {tab}'] for tab in ('Inputs', 'Calc', 'Search'))
                    self.assertIsNone(receipt[f'B{row}'].value)
                    self.assertIsNone(receipt[f'C{row}'].value)
                    sampled = receipt[f'K{row}'].formula
                    self.assertIn(f'FORMULATEXT(Market_Paths!E{row-5})', sampled)
                    self.assertIn(f'LEFT(N{row},3)="IF("', sampled)
                    self.assertIn(f'LEFT(O{row},3)="IF("', sampled)
                    self.assertEqual(sampled.count('"@"&'), 2)
                    self.assertIn(f"'MO Trial {year} Search'!E4/100", entry['C14'].formula)
                    self.assertIn('B4=(', search['AB3'].formula)
                    self.assertIn('B3="Ready"', search['AB3'].formula)
                    self.assertIn(f"'MO Trial {year} Calc'!C6=ROUND({entry.title!r}!C12*100,0)",
                                  receipt[f'I{row}'].formula)
                    self.assertIn(f"'MO Trial {year} Calc'!C7='MO Trial {year} Search'!E4",
                                  receipt[f'I{row}'].formula)
                    self.assertIn(f"'MO Trial {year} Calc'!B9=IF(", receipt[f'J{row}'].formula)
                    price, price_check = _price_receipt(row)
                    self.assertEqual(receipt[f'D{row}'].formula, price[1:])
                    self.assertIn(price_check, receipt[f'J{row}'].formula)
                    if year > 2027:
                        self.assertEqual(entry['C12'].formula, f"'MO Trial {year - 1} Calc'!C80/100")
                        self.assertIn(f"'{RECEIPT}'!I{row - 1}", calculation['B2'].formula)
                with self.assertRaisesRegex(ValueError, 'exact approved shared source'):
                    author_missouri_reusable_trial1(
                        approved, source.with_name('adverse-source.xlsx'), aged, output.with_name('new.xlsx'),
                    )


@skipUnless(_SOURCES and _SAVES, 'Supply the exact staged sources and recalculated reusable trial saves')
class MissouriReusableTrialSavedTests(TestCase):
    def test_all_displayed_economics_match_new_independent_settlements(self) -> None:
        """Run complete zero, adverse, refreshed and Single sheets without sealed shocks."""
        sources, saves = Path(str(_SOURCES)), Path(str(_SAVES))
        for saved, original in (('zero', 'zero'), ('adverse', 'adverse'), ('variable', 'zero'), ('single', 'single')):
            with self.subTest(saved=saved), Workbook(saves / f'{saved}.xlsx') as book:
                scan_errors(book)
                case = prepare_case(sources / f'{original}-source.xlsx', single=original == 'single')
                path = actual_path(book, case)
                result = price_missouri_market_path(case, path)
                self.assertIs(book[CONTEXT]['B5'].value, True)
                self.assertIs(book[RECEIPT]['B9'].value, True)
                self.assertEqual(book['Trial_Inputs']['B70'].value, 0)
                self.assertEqual(book['Risk_Trials']['C7'].value, 0)
                owner = case.traditional_owner - 1
                for row, year in enumerate(result.years, 9):
                    cash = year.settlement
                    wanted = (year.rates.year, year.rates.inflation, year.rates.traditional_return,
                              cash.opening.owners[owner].balance, Decimal(cash.funding.owner_draw_cents[owner]).scaleb(-2),
                              cash.funding.quote.cash_tax_due, cash.prior_bills_paid + cash.current_bills_paid,
                              year.closing.owners[owner].balance, year.closing.cash, year.closing.tax_payable,
                              year.closing.bills_payable)
                    for col, value in zip('ABCDEFGHIJK', wanted, strict=True):
                        observed = book[LEDGER][f'{col}{row}'].value
                        self.assertLessEqual(abs(Decimal(str(observed)) - Decimal(str(value))), Decimal('1e-8'),
                                             (saved, year.rates.year, col))
                    inner = book[f'MO Trial {year.rates.year} Calc']
                    for column, opening, ending in zip('BC'[:len(year.closing.owners)], cash.opening.owners,
                                                       year.closing.owners, strict=True):
                        self.assertEqual(inner[f'{column}6'].value, int(opening.balance.scaleb(2)))
                        self.assertEqual(inner[f'{column}80'].value, int(ending.balance.scaleb(2)))
                    for cell, amount in (('B30', cash.prior_tax_paid), ('B31', cash.current_tax_paid),
                                         ('B32', cash.prior_bills_paid), ('B33', cash.current_bills_paid),
                                         ('B34', year.closing.cash), ('B35', year.closing.tax_payable),
                                         ('C35', year.closing.bills_payable)):
                        actual = Decimal(str(inner[cell].value)) / _FINE
                        self.assertLessEqual(abs(actual - amount), Decimal('1e-8'), (saved, year.rates.year, cell))
                if saved == 'variable':
                    self.assertTrue(any(row.traditional_return for row in path.years))
                    self.assertTrue(any(row.inflation for row in path.years))

    def test_scope_overflow_after_depletion_never_displays_a_partial_result(self) -> None:
        """A late stack of unpaid bills can invalidate an otherwise valid rate path."""
        case = prepare_case(Path(str(_SOURCES)) / 'width-source.xlsx')
        with Workbook(Path(str(_SAVES)) / 'width.xlsx') as book:
            self.assertIs(book[RECEIPT]['B5'].value, True)
            with self.assertRaisesRegex(ValueError, 'exceeds the reviewed'):
                price_missouri_market_path(case, actual_path(book, case))
            self.assertIs(book[RECEIPT]['B9'].value, False)
            self.assertTrue(any(book[RECEIPT][f'I{row}'].value for row in range(12, 17)))
            self.assertTrue(all(book[LEDGER][f'{column}{row}'].value is None
                                for row in range(9, 14) for column in 'ABCDEFGHIJK'))
