"""Verify one-cash-year Missouri owner withdrawals and their tax handoff."""

from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from unittest import TestCase

from risk_engine.missouri_bracket_forecast import MissouriBracketBasis, MissouriBracketForecast
from risk_engine.missouri_funding import MissouriFundingInputs, MissouriOwnerDraw, quote_missouri_2027_owner_draws
from risk_engine.missouri_owner_handoff import MissouriIncomeByOwner, price_missouri_owner_income
from risk_engine.tax import TaxTables
from state_policy import CALIFORNIA_POLICY, FLORIDA_POLICY
from xlsx_read import Workbook


class Missouri2027FundingTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Read the released federal assumptions for the nominal 2027 cash year."""
        path = Path(__file__).resolve().parents[1] / 'workbook' / 'retirement-model.xlsm'
        with Workbook(path) as workbook:
            cls.cells = {cell.coordinate: cell.value for row in workbook['Tax_Tables'].iter_rows()
                         for cell in row if type(cell.value) in (int, float)}
        cls.tables = TaxTables.from_cells(cls.cells, state_policy=FLORIDA_POLICY)
        cls.brackets = MissouriBracketForecast(
            year=2027, basis=MissouriBracketBasis.INDEXED_AT_2026_RATES,
            assumed_october_2025_cpi=Decimal('324.800'),
        )

    @staticmethod
    def income(ordinary: float, payroll: float = 0) -> MissouriFundingInputs:
        """Declare the restricted full-year resident case and its federal facts."""
        return MissouriFundingInputs(
            ordinary_income=ordinary, payroll_tax=payroll, full_year_missouri_resident=True,
            standard_deduction=True, unsupported_items=(),
        )

    @staticmethod
    def owner(ordinary: float, *, opening: float = 10_000, accessible: float = 8_000,
              withdrawal: float = 0, owner_number: int = 1) -> MissouriOwnerDraw:
        """Build classified income and actual balance facts for one filer."""
        return MissouriOwnerDraw(
            owner_number=owner_number,
            income=MissouriIncomeByOwner(
                age=62, federal_ordinary_before_social_security=ordinary, federal_qualified_dividends=0,
                federal_net_capital_gain=0, gross_social_security=0,
            ),
            opening_balance=opening, accessible_balance=accessible, withdrawal=withdrawal,
        )

    def test_single_withdrawal_prices_state_tax_and_keeps_inaccessible_balance(self) -> None:
        """A fully taxable draw uses its actual owner and preserves restricted funds."""
        owner = self.owner(22_000, accessible=4_000.007, withdrawal=4_000)
        quote = quote_missouri_2027_owner_draws(self.brackets, 'Single', self.tables, self.income(22_000, 500), (owner,))
        self.assertEqual(quote.federal.agi, 26_000)
        self.assertEqual(quote.federal.ordinary_taxable, 9_400)
        self.assertAlmostEqual(quote.federal.total_tax, 1_440)
        self.assertAlmostEqual(quote.eligible_federal_income_tax, 940)
        self.assertEqual(quote.owner_income[0].qualified_private_pension, 4_000)
        self.assertEqual(owner.income.qualified_private_pension, 0)
        self.assertEqual(quote.missouri.tax.private_pension_subtraction, 3_000)
        self.assertAlmostEqual(quote.missouri.tax.federal_tax_deduction, 235)
        self.assertAlmostEqual(quote.missouri.tax.total_tax, 125.035)
        self.assertAlmostEqual(quote.current_tax_due, 1_565.035)
        self.assertEqual(quote.closing_balances, (6_000,))
        self.assertAlmostEqual(quote.accessible_remaining[0], .007)

    def test_joint_allocation_and_both_balances_follow_each_actual_draw(self) -> None:
        """The same household draw can change state tax and shift which account closes."""
        primary = self.owner(30_000, withdrawal=4_000)
        spouse = self.owner(6_000, opening=12_000, withdrawal=4_000, owner_number=2)
        case = self.brackets, 'MFJ', self.tables, self.income(36_000)
        split = quote_missouri_2027_owner_draws(*case, (primary, spouse))
        from_spouse = quote_missouri_2027_owner_draws(
            *case, (replace(primary, withdrawal=0), replace(spouse, withdrawal=8_000)),
        )
        self.assertEqual(split.federal, from_spouse.federal)
        self.assertEqual(split.federal.agi, 44_000)
        self.assertEqual(tuple(o.federal_agi for o in split.owner_income), (34_000, 10_000))
        self.assertEqual(tuple(o.federal_agi for o in from_spouse.owner_income), (30_000, 14_000))
        self.assertEqual(split.total_withdrawal, from_spouse.total_withdrawal)
        self.assertEqual(split.closing_balances, (6_000, 8_000))
        self.assertEqual(from_spouse.closing_balances, (10_000, 4_000))
        self.assertAlmostEqual(split.missouri.tax.total_tax, 219.742)
        self.assertAlmostEqual(from_spouse.missouri.tax.total_tax, 203.906)

    def test_joint_penny_moves_whole_percent_at_owner_allocation_boundary(self) -> None:
        """Holding household income fixed still changes tax at an owner-share boundary."""
        first = self.owner(33_780, withdrawal=99.99)
        second = self.owner(22_120, withdrawal=.01, owner_number=2)
        case = self.brackets, 'MFJ', self.tables, self.income(55_900)
        below = quote_missouri_2027_owner_draws(*case, (first, second))
        at = quote_missouri_2027_owner_draws(*case, (replace(first, withdrawal=100), replace(second, withdrawal=0)))
        self.assertAlmostEqual(below.federal.agi, at.federal.agi)
        self.assertAlmostEqual(at.missouri.tax.total_tax - below.missouri.tax.total_tax, .44916)

    def test_one_cent_of_draw_can_reduce_cash_through_state_tax_cliff(self) -> None:
        """The proposal demonstrates why a monotonic funding search is unsafe."""
        low = self.owner(49_000, withdrawal=1_000)
        case = self.brackets, 'Single', self.tables, self.income(49_000)
        at = quote_missouri_2027_owner_draws(*case, (low,))
        beyond = quote_missouri_2027_owner_draws(*case, (replace(low, withdrawal=1_000.01),))
        self.assertAlmostEqual(at.missouri.tax.federal_tax_deduction, 938)
        self.assertAlmostEqual(beyond.missouri.tax.federal_tax_deduction, 562.80018)
        self.assertLess(beyond.total_withdrawal - beyond.current_tax_due, at.total_withdrawal - at.current_tax_due)

    def test_owner_social_security_shares_reconcile_after_a_draw(self) -> None:
        """Allocate taxable benefits by each recipient's gross share and age."""
        primary = self.owner(15_000, withdrawal=8_000)
        spouse = self.owner(9_000, owner_number=2)
        primary = replace(primary, income=replace(primary.income, gross_social_security=20_000))
        spouse = replace(spouse, income=replace(spouse.income, age=60, gross_social_security=10_000))
        income = replace(self.income(24_000), social_security=30_000)
        quote = quote_missouri_2027_owner_draws(self.brackets, 'MFJ', self.tables, income, (primary, spouse))
        self.assertAlmostEqual(quote.federal.taxable_ss, 8_550)
        self.assertAlmostEqual(quote.owner_income[0].federal_taxable_social_security, 5_700)
        self.assertAlmostEqual(quote.owner_income[1].federal_taxable_social_security, 2_850)
        self.assertAlmostEqual(quote.missouri.tax.social_security_subtraction, 5_700)
        self.assertEqual(quote.closing_balances, (2_000, 10_000))

    def test_net_investment_income_tax_is_due_and_is_not_deductible(self) -> None:
        """Keep investment and payroll taxes outside the Missouri federal deduction amount."""
        actual = self.owner(210_000)
        actual = replace(actual, income=replace(actual.income, federal_qualified_dividends=10_000))
        income = replace(self.income(210_000, 500), qualified_dividends=10_000)
        quote = quote_missouri_2027_owner_draws(self.brackets, 'Single', self.tables, income, (actual,))
        self.assertAlmostEqual(quote.federal.niit, 380)
        self.assertAlmostEqual(quote.federal.total_tax - quote.eligible_federal_income_tax, 880)
        self.assertAlmostEqual(quote.current_tax_due, quote.federal.total_tax + quote.missouri.tax.total_tax)

    def test_invalid_account_and_classification_fail_closed(self) -> None:
        """Reject unsupported facts and individual overdrafts even with other funds available."""
        actual = self.owner(25_000)
        spouse = replace(actual, owner_number=2)
        case = self.brackets, 'MFJ', self.tables, self.income(50_000)
        for changes in (
            {'opening_balance': 7_999}, {'accessible_balance': float('nan')},
            {'withdrawal': 8_000.01}, {'withdrawal': True}, {'withdrawal': -1},
        ):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, 'balance|withdrawal'):
                quote_missouri_2027_owner_draws(*case, (replace(actual, **changes), spouse))
        for changes in (
            {'full_year_missouri_resident': False}, {'standard_deduction': False},
            {'unsupported_items': ('premium tax credit',)}, {'unsupported_items': ('enhanced senior deduction',)},
            {'tax_exempt_interest': 100},
            {'opening_federal_loss': 100}, {'payroll_tax': -1},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                quote_missouri_2027_owner_draws(*case[:3], replace(case[3], **changes), (actual, spouse))
        with self.assertRaisesRegex(ValueError, 'ordinary income'):
            quote_missouri_2027_owner_draws(*case, (self.owner(24_999), spouse))
        with self.assertRaisesRegex(ValueError, 'owner'):
            quote_missouri_2027_owner_draws(*case, (actual,))
        with self.assertRaisesRegex(ValueError, 'owner'):
            quote_missouri_2027_owner_draws(*case, (actual, actual))
        for changes in (
            {'qualified_public_pension': 1}, {'other_state_additions': 1}, {'qualified_private_pension': -1},
            {'federal_net_capital_gain': 1},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                quote_missouri_2027_owner_draws(*case, (replace(actual, income=replace(actual.income, **changes)), spouse))

    def test_requires_the_named_missouri_forecast_and_published_federal_table(self) -> None:
        """An altered table cannot silently impersonate the nominal 2027 schedule."""
        actual = self.owner(25_000)
        income = self.income(25_000)
        for cell in ('B219', 'B232', 'B239', 'E145', 'D145'):
            with self.subTest(cell=cell), self.assertRaisesRegex(ValueError, 'published 2027'):
                table = TaxTables.from_cells({**self.cells, cell: 0}, state_policy=FLORIDA_POLICY)
                quote_missouri_2027_owner_draws(self.brackets, 'Single', table, income, (actual,))
        with self.assertRaisesRegex(ValueError, 'federal-only'):
            table = TaxTables.from_cells(self.cells, state_policy=CALIFORNIA_POLICY)
            quote_missouri_2027_owner_draws(self.brackets, 'Single', table, income, (actual,))
        with self.assertRaisesRegex(ValueError, 'forecast'):
            quote_missouri_2027_owner_draws(None, 'Single', self.tables, income, (actual,))
        with self.assertRaisesRegex(ValueError, '2026'):
            price_missouri_owner_income(2027, 'Single', self.tables, income, (actual.income,))
