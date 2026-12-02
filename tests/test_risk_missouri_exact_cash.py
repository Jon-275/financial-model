"""Check the isolated exact-cash reference and the separate Calc proof."""

from contextlib import closing
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from os import environ
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from openpyxl import load_workbook

from formula_sources import literal_comparisons
from missouri_exact_cash_workbook import build_missouri_exact_cash_workbook
from risk_engine.missouri_exact_cash import CashAmount, ExactCashCase, ExactTaxQuote, settle_quoted_draw
from workbook_recalc import recalculate
from xlsx_read import Workbook


_SAVES = environ.get('PLANNER_MISSOURI_EXACT_CASH_SAVES')
_CALC = environ.get('SOFFICE_BIN') or which('soffice')
_AMOUNT_CASES = ('Lower draw', 'Higher draw', 'Exact equality', 'Limited cash')
_ONE_UNIT = Fraction(1, 100_000_000_000)


def _cash(value: str) -> CashAmount:
    """Read fixture dollars without using floating point."""
    return CashAmount.from_dollars(Decimal(value))


def _quote(case: ExactCashCase, draw: int, state: str, evidence: str) -> ExactTaxQuote:
    """Bind the fixture tax authority to one fiscal case and proposed whole-cent draw."""
    return ExactTaxQuote(
        year=case.year, policy_id=case.policy_id, case_sha256=case.sha256,
        draw_cents=draw, evidence_id=evidence,
        federal=_cash('3500.00'), state=_cash(state), payroll=_cash('500.00'),
    )


def examples() -> dict[str, tuple[ExactCashCase, int, ExactTaxQuote]]:
    """Use fixed fictional quote amounts and distinct adjacent cent proposals."""
    case = ExactCashCase(
        year=2031, policy_id='fixture-tax-basis-2031', filing='Joint', owner_number=2,
        tax_facts_sha256=sha256(b'fictional exact-cash demonstration facts').hexdigest(),
        opening_cash=_cash('0.00000000010'), ordinary_cash=_cash('150000.00'),
        traditional_open_cents=15_000_000, traditional_access_cents=14_000_000,
        prior_tax=_cash('50.00000000009'), prior_bills=_cash('20.00000000002'),
        current_bills=_cash('268939.01'),
    )
    tied = replace(case, opening_cash=_cash('0.00000000011'))
    limited = replace(case, opening_cash=_cash('0'), ordinary_cash=_cash('50.01'))
    return {
        'Lower draw': (case, 12_400_901, _quote(case, 12_400_901, '1000.00', 'lower-quote')),
        'Higher draw': (case, 12_400_902, _quote(case, 12_400_902, '1000.00000000001', 'higher-quote')),
        'Exact equality': (tied, 12_400_901, _quote(tied, 12_400_901, '1000.00', 'equal-quote')),
        'Limited cash': (limited, 0, _quote(limited, 0, '1000.00', 'limited-quote')),
    }


class ExactCashAmountTests(TestCase):
    def test_signed_integer_pairs_carry_and_borrow_beyond_one_double(self) -> None:
        """Preserve the least unit at a balance too large for a single worksheet integer."""
        high = _cash('268939.01000000001')
        whole = _cash('268939.01')
        unit = _cash('0.00000000001')
        self.assertEqual((high.cents, high.remainder), (26_893_901, 1))
        whole_amount_units = 26_893_901 * 1_000_000_000
        self.assertGreater(whole_amount_units, 2**53)
        self.assertEqual(float(whole_amount_units), float(whole_amount_units + 1))
        self.assertEqual(high - whole, unit)
        self.assertEqual(whole - high, CashAmount(-1, 999_999_999))
        self.assertEqual(_cash('0.00999999999') + unit, CashAmount(1, 0))
        self.assertEqual((_cash('-.01') + unit).dollars, Decimal('-.00999999999'))

    def test_rejects_subgrid_nonfinite_and_noncanonical_values(self) -> None:
        """Refuse to turn unauthorised subgrid amounts into priced cash."""
        for value in (Decimal('0.000000000001'), Decimal('NaN'), Decimal('Infinity'), True, 0.1):
            with self.subTest(value=value), self.assertRaises(ValueError):
                CashAmount.from_dollars(value)
        for pair in ((0, -1), (1, 1_000_000_000), (True, 0), (0, 3.0)):
            with self.subTest(pair=pair), self.assertRaises(ValueError):
                CashAmount(*pair)

    def test_adjacent_exact_amounts_and_payment_order(self) -> None:
        """Match separately computable balances, precise shortfall and tax-before-bills priority."""
        amounts = tuple(settle_quoted_draw(*example) for example in examples().values())
        lower, higher, equal, limited = amounts
        self.assertEqual(lower.unpaid[-1].dollars, Decimal('0.00000000001'))
        self.assertEqual(higher.closing_cash.dollars, Decimal('0.00999999998'))
        self.assertEqual(equal.closing_cash, CashAmount(0, 0))
        self.assertFalse(lower.funded)
        self.assertTrue(higher.funded)
        self.assertTrue(equal.funded)
        self.assertFalse(limited.funded)
        self.assertEqual(lower.closing_ira_cents, 2_599_099)
        self.assertEqual(higher.closing_ira_cents, 2_599_098)
        self.assertEqual(tuple(value.dollars for value in limited.paid),
                         (Decimal('50.00000000009'), Decimal('0.00999999991'), Decimal(0), Decimal(0)))
        self.assertEqual(limited.unpaid[-1].dollars, Decimal('268939.01'))
        self.assertEqual(limited.closing_tax_payable.dollars, Decimal('4999.99000000009'))
        self.assertEqual(limited.closing_bills_payable.dollars, Decimal('268959.01000000002'))
        for (case, draw, quote), outcome in zip(examples().values(), amounts, strict=True):
            cash = Fraction(case.opening_cash.dollars) + Fraction(case.ordinary_cash.dollars) + Fraction(draw, 100)
            quoted_tax = sum(Fraction(item.dollars) for item in (quote.federal, quote.state, quote.payroll))
            bill = Fraction(case.current_bills.dollars)
            previous = Fraction(case.prior_tax.dollars) + Fraction(case.prior_bills.dollars)
            self.assertEqual(Fraction(outcome.closing_cash.dollars) - sum(Fraction(due.dollars) for due in outcome.unpaid),
                             cash - quoted_tax - bill - previous)
        self.assertEqual(Fraction(lower.unpaid[-1].dollars), _ONE_UNIT)

    def test_excel_guard_matches_the_exact_stored_decimal(self) -> None:
        """Emit the same binary64 at Excel precision and refuse a different value."""
        address = "'Asset_Allocation'!B6"
        rounded_xml = Decimal('0.074999999999999997')
        expected = (f'ISNUMBER({address})', f'{address}=0.075')
        self.assertEqual(literal_comparisons(address, rounded_xml), expected)
        self.assertEqual(literal_comparisons(address, Decimal('0.075')), expected)
        self.assertEqual(literal_comparisons('B11', 100_000_000_000),
                         ('ISNUMBER(B11)', 'B11=100000000000'))
        self.assertEqual(literal_comparisons('B5', 'Plan "A"'),
                         ('ISTEXT(B5)', 'EXACT(B5,"Plan ""A""")'))
        self.assertEqual(literal_comparisons(address, Decimal('0.0749999999999999'))[1],
                         f'{address}=0.0749999999999999')
        for altered in (Decimal('0.07500000000000001'), Decimal('1e-5000'), Decimal('NaN'), True, 10**15):
            with self.subTest(altered=altered), self.assertRaisesRegex(ValueError, 'exactly representable'):
                literal_comparisons(address, altered)

    def test_requires_exact_tax_authority_and_draw_access(self) -> None:
        """Reject a stale fingerprint, another candidate's quote, and unavailable owner funds."""
        case, draw, quote = examples()['Lower draw']
        cases = (
            (case, draw + 1, quote),
            (replace(case, ordinary_cash=_cash('150000.01')), draw, quote),
            (replace(case, tax_facts_sha256='a' * 64), draw, quote),
            (case, draw, replace(quote, year=2030)),
            (case, draw, replace(quote, policy_id='another-basis')),
            (case, case.traditional_access_cents + 1,
             _quote(case, case.traditional_access_cents + 1, '1000', 'out-of-access')),
        )
        for wrong in cases:
            with self.subTest(wrong=wrong[1:]), self.assertRaises(ValueError):
                settle_quoted_draw(*wrong)

    def test_authored_proof_contains_pairs_and_no_large_money_reassembly(self) -> None:
        """The standalone candidate keeps the authority and limb-based formula arithmetic visible."""
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'proof.xlsx'
            build_missouri_exact_cash_workbook(path, examples())
            with Workbook(path) as book:
                sheet = book['Lower draw']
                self.assertEqual(sheet['B18'].value, 26_893_901)
                self.assertIn('NOT(', sheet['B2'].formula)
                self.assertIn('MOD(', sheet['C30'].formula)
                self.assertNotIn('*1000000000', sheet['B30'].formula)

    def test_refuses_sheet_names_that_only_differ_in_case(self) -> None:
        """Prevent Excel from receiving ambiguous names for separate approved proposals."""
        proposals = examples()
        proposals['lower draw'] = proposals['Higher draw']
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'proof.xlsx'
            with self.assertRaisesRegex(ValueError, 'unique regardless of case'):
                build_missouri_exact_cash_workbook(path, proposals)
            self.assertFalse(path.exists())


@skipUnless(_SAVES or _CALC, 'Supply Calc or an independently recalculated exact cash proof')
class ExactCashCalcTests(TestCase):
    def test_reopened_positive_and_unapproved_facts(self) -> None:
        """Compare saved cash and require edited inputs to withhold the result."""
        if _SAVES:
            self._compare_saves(Path(_SAVES))
            return
        with TemporaryDirectory() as folder:
            root = Path(folder)
            saved = root / 'saved'
            saved.mkdir()
            original = root / 'cash-proof.xlsx'
            cases = examples()
            build_missouri_exact_cash_workbook(original, cases)
            recalculate(original, saved, root / 'desktop-profile', str(_CALC), 60)
            draw = cases['Lower draw'][1]
            edits = (
                ('different-quote', 'B9', 'other-approved-quote'),
                ('wrong-tax-facts', 'B25', '0' * 64),
                ('formula-fact', 'B24', f'={draw}'),
                ('text-value', 'B24', str(draw)),
            )
            for name, address, value in edits:
                updated = root / f'{name}.xlsx'
                with closing(load_workbook(original)) as workbook:
                    workbook['Lower draw'][address] = value
                    workbook.save(updated)
                recalculate(updated, saved, root / 'desktop-profile', str(_CALC), 60)
            self._compare_saves(saved)

    def _compare_saves(self, paths: Path) -> None:
        """Match the exact integer pairs and verify the four refusal cases."""
        with Workbook(paths / 'cash-proof.xlsx') as book:
            for label in _AMOUNT_CASES:
                result = settle_quoted_draw(*examples()[label])
                sheet = book[label]
                self.assertEqual(sheet['B2'].value, 'Ready')
                expected = (result.available, result.current_tax, *result.paid, *result.unpaid, result.closing_cash)
                for row, amount in enumerate(expected, 30):
                    self.assertEqual((sheet[f'B{row}'].value, sheet[f'C{row}'].value), (amount.cents, amount.remainder))
                self.assertEqual(sheet['B41'].value, result.closing_ira_cents)
                self.assertIs(sheet['B42'].value, result.funded)
                for row, amount in ((43, result.closing_tax_payable), (44, result.closing_bills_payable)):
                    self.assertEqual((sheet[f'B{row}'].value, sheet[f'C{row}'].value), (amount.cents, amount.remainder))
        for name in ('different-quote.xlsx', 'wrong-tax-facts.xlsx', 'formula-fact.xlsx', 'text-value.xlsx'):
            with self.subTest(name=name), Workbook(paths / name) as book:
                sheet = book['Lower draw']
                self.assertEqual(sheet['B2'].value, 'Withheld')
                self.assertIsNone(sheet['B30'].value)
                self.assertIsNone(sheet['B42'].value)
