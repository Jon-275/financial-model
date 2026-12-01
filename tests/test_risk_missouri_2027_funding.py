"""Verify one-cash-year Missouri owner withdrawals and their tax handoff."""

from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from unittest import TestCase

from risk_engine.missouri_bracket_forecast import MissouriBracketBasis, MissouriBracketForecast
from risk_engine.missouri_cash_intervals import select_cash_cent
from risk_engine.missouri_cash_oracle import settle_missouri_2027_cash
from risk_engine.missouri_funding import MissouriFundingInputs, MissouriOwnerDraw, quote_missouri_2027_owner_draws
from risk_engine.missouri_joint_cash import settle_missouri_2027_joint_cash
from risk_engine.missouri_owner_handoff import MissouriIncomeByOwner, price_missouri_owner_income
from risk_engine.missouri_single_cash import settle_missouri_2027_single_cash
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

    def test_cash_search_finds_the_funded_cent_before_federal_deduction_drops(self) -> None:
        """An unfunded endpoint can hide a funded cent earlier in the same account."""
        owner = self.owner(49_999.98, accessible=.06)
        case = self.brackets, 'Single', self.tables, self.income(49_999.98), (owner,)
        paid = settle_missouri_2027_cash(*case, first_owner=1, cash_before_draw_cents=1_000_000,
                                         bills_due_cents=490_894)
        self.assertTrue(paid.funded)
        self.assertEqual(paid.owner_draw_cents, (2,))
        self.assertEqual(paid.candidates_checked, 3)
        self.assertEqual(paid.cash_margin, Decimal('.005'))
        self.assertEqual(paid.unpaid, Decimal(0))
        self.assertEqual(paid.quote.missouri.tax.federal_tax_deduction, 938)
        self.assertAlmostEqual(paid.quote.closing_balances[0], 9_999.98)
        endpoint = quote_missouri_2027_owner_draws(*case[:4], (replace(owner, withdrawal=.06),))
        self.assertLess(10_000.06 - endpoint.current_tax_due, 4_908.94)

        unpaid = settle_missouri_2027_cash(*case, first_owner=1, cash_before_draw_cents=1_000_000,
                                           bills_due_cents=490_895)
        self.assertFalse(unpaid.funded)
        self.assertEqual(unpaid.owner_draw_cents, (2,))
        self.assertEqual(unpaid.candidates_checked, 7)
        self.assertEqual(unpaid.unpaid, Decimal('.005'))

    def test_cash_search_finds_recovery_after_the_federal_deduction_drops(self) -> None:
        """Start paying again only at the first cent after the unfunded interval."""
        owner = self.owner(49_999.98, accessible=22)
        case = self.brackets, 'Single', self.tables, self.income(49_999.98), (owner,)
        paid = settle_missouri_2027_cash(*case, first_owner=1, cash_before_draw_cents=1_000_000,
                                         bills_due_cents=490_895)
        self.assertTrue(paid.funded)
        self.assertEqual(paid.owner_draw_cents, (2_118,))
        self.assertEqual(paid.candidates_checked, 2_119)
        self.assertAlmostEqual(paid.quote.missouri.tax.federal_tax_deduction, 563.18088)
        self.assertAlmostEqual(paid.quote.closing_balances[0], 9_978.82)
        prior = quote_missouri_2027_owner_draws(*case[:4], (replace(owner, withdrawal=21.17),))
        self.assertLess(10_021.17 - prior.current_tax_due, 4_908.95)

    def test_cash_search_handles_every_modeled_federal_deduction_tier(self) -> None:
        """Check the other three tax jumps and their selected whole cents."""
        for threshold, bills, selected, deduction_at, deduction_after in (
            (25_000, 4_896_098, 2, 294, 210.00025),
            (100_000, 3_346_822, 1, 1_933.425, 644.47511),
            (125_000, 2_674_557, 2, 919.475, 0),
        ):
            with self.subTest(threshold=threshold):
                ordinary = threshold - .02
                owner = self.owner(ordinary, accessible=.06)
                case = self.brackets, 'Single', self.tables, self.income(ordinary)
                paid = settle_missouri_2027_cash(*case, (owner,), first_owner=1, cash_before_draw_cents=5_000_000,
                                                 bills_due_cents=bills)
                self.assertTrue(paid.funded)
                self.assertEqual(paid.owner_draw_cents, (selected,))
                at = quote_missouri_2027_owner_draws(*case, (replace(owner, withdrawal=.02),))
                after = quote_missouri_2027_owner_draws(*case, (replace(owner, withdrawal=.03),))
                self.assertAlmostEqual(at.missouri.tax.federal_tax_deduction, deduction_at)
                self.assertAlmostEqual(after.missouri.tax.federal_tax_deduction, deduction_after)
                self.assertLess(50_000.03 - after.current_tax_due, bills / 100)

    def test_cash_search_respects_rounded_joint_owner_share_cliff(self) -> None:
        """Keep a feasible cent before the cliff and detect the first recovery cent."""
        first = self.owner(33_879.98, accessible=.70)
        spouse = self.owner(22_120, accessible=.20, owner_number=2)
        case = self.brackets, 'MFJ', self.tables, self.income(55_999.98), (first, spouse)
        early = settle_missouri_2027_cash(*case, first_owner=1, cash_before_draw_cents=1_000_000,
                                          bills_due_cents=703_566)
        late = settle_missouri_2027_cash(*case, first_owner=1, cash_before_draw_cents=1_000_000,
                                         bills_due_cents=703_567)
        spouse_first = settle_missouri_2027_cash(*case, first_owner=2, cash_before_draw_cents=1_000_000,
                                                 bills_due_cents=703_567)
        self.assertTrue(early.funded)
        self.assertTrue(late.funded)
        self.assertEqual(early.owner_draw_cents, (1, 0))
        self.assertEqual(late.owner_draw_cents, (55, 0))
        self.assertEqual(spouse_first.owner_draw_cents, (0, 3))
        self.assertTrue(spouse_first.funded)
        self.assertEqual((early.candidates_checked, late.candidates_checked), (2, 56))
        below = early.quote.missouri.tax.owner_taxable_income
        self.assertAlmostEqual(below[0] / sum(below), .60)
        cliff = quote_missouri_2027_owner_draws(*case[:4], (replace(first, withdrawal=.02), spouse))
        above = cliff.missouri.tax.owner_taxable_income
        self.assertAlmostEqual(above[0] / sum(above), .61)
        self.assertLess(10_000.02 - cliff.current_tax_due, 7_035.66)
        prior = quote_missouri_2027_owner_draws(*case[:4], (replace(first, withdrawal=.54), spouse))
        self.assertLess(10_000.54 - prior.current_tax_due, 7_035.67)

    def test_cash_search_spills_from_first_owner_only_after_accessible_whole_cents(self) -> None:
        """A fractional accessible cent stays with its owner and cannot fund a bill."""
        first = self.owner(0, opening=100, accessible=.03)
        spouse = self.owner(0, opening=200, accessible=.019, owner_number=2)
        case = self.brackets, 'MFJ', self.tables, self.income(0), (first, spouse)
        primary_first = settle_missouri_2027_cash(*case, first_owner=1, cash_before_draw_cents=5,
                                                  bills_due_cents=8)
        spouse_first = settle_missouri_2027_cash(*case, first_owner=2, cash_before_draw_cents=5,
                                                 bills_due_cents=8)
        self.assertEqual(primary_first.owner_draw_cents, (3, 0))
        self.assertEqual(spouse_first.owner_draw_cents, (2, 1))
        self.assertEqual(spouse_first.quote.closing_balances, (99.98, 199.99))
        self.assertAlmostEqual(spouse_first.quote.accessible_remaining[1], .009)
        self.assertEqual(spouse_first.cash_margin, Decimal(0))
        self.assertTrue(spouse_first.funded)

    def test_cash_search_prices_zero_draw_and_rejects_unsupported_search_domains(self) -> None:
        """Never turn a partial or invalid search into an apparent settlement."""
        owner = self.owner(0, accessible=.01)
        case = self.brackets, 'Single', self.tables, self.income(0)
        facts = {'first_owner': 1, 'cash_before_draw_cents': 5, 'bills_due_cents': 5}
        paid = settle_missouri_2027_cash(*case, (owner,), **facts)
        self.assertEqual(paid.owner_draw_cents, (0,))
        self.assertEqual(paid.candidates_checked, 1)
        self.assertTrue(paid.funded)
        for invalid, message in (
            ({'first_owner': 2}, 'first owner'),
            ({'first_owner': True}, 'first owner'),
            ({'cash_before_draw_cents': False}, 'nonnegative cents'),
            ({'bills_due_cents': -1}, 'nonnegative cents'),
        ):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, message):
                settle_missouri_2027_cash(*case, (owner,), **{**facts, **invalid})
        with self.assertRaisesRegex(ValueError, 'maximum'):
            settle_missouri_2027_cash(*case, (replace(owner, accessible_balance=100.01),), **facts)
        with self.assertRaisesRegex(ValueError, 'zero proposed'):
            settle_missouri_2027_cash(*case, (replace(owner, withdrawal=.01),), **facts)

    def test_cash_search_checks_every_cent_at_the_domain_limit(self) -> None:
        """A bill just beyond total access produces a proven one-cent shortage."""
        owner = self.owner(0, accessible=100.009)
        unpaid = settle_missouri_2027_cash(
            self.brackets, 'Single', self.tables, self.income(0), (owner,),
            first_owner=1, cash_before_draw_cents=0, bills_due_cents=10_001,
        )
        self.assertEqual(unpaid.owner_draw_cents, (10_000,))
        self.assertEqual(unpaid.candidates_checked, 10_001)
        self.assertEqual(unpaid.unpaid, Decimal('.01'))

    def test_single_interval_search_uses_the_oracles_unrounded_boundary(self) -> None:
        """Match the exhaustive search at exact payment and either side of it."""
        owner = self.owner(16_602, accessible=0)
        cash = {'cash_before_draw_cents': 30, 'bills_due_cents': 0}
        for payroll, expected in ((.10, Decimal(0)), (.099, Decimal('.001')), (.101, Decimal('-.001'))):
            with self.subTest(payroll=payroll):
                income = self.income(16_602, payroll)
                result = settle_missouri_2027_single_cash(self.brackets, self.tables, income, owner, **cash)
                baseline = settle_missouri_2027_cash(
                    self.brackets, 'Single', self.tables, income, (owner,), first_owner=1, **cash,
                )
                self.assertEqual(result.cash_margin, expected)
                self.assertEqual(result, baseline)

    def test_single_interval_search_crosses_both_directions_of_missouri_brackets(self) -> None:
        """Find a funded cent hidden by a later tax jump in either band direction."""
        for ordinary, access, bills, cents, taxable_before, taxable_after in (
            (22_366, 5.46, 932_427, 542, 5_564.0003, 5_563.99995),
            (25_159.98, .07, 893_538, 2, 8_346, 8_346.00975),
        ):
            with self.subTest(ordinary=ordinary):
                owner = self.owner(ordinary, accessible=access)
                cash = {'cash_before_draw_cents': 1_000_000, 'bills_due_cents': bills}
                single = settle_missouri_2027_single_cash(self.brackets, self.tables, self.income(ordinary),
                                                         owner, **cash)
                check = settle_missouri_2027_cash(self.brackets, 'Single', self.tables, self.income(ordinary),
                                                  (owner,), first_owner=1, **cash)
                self.assertEqual(single.owner_draw_cents, (cents,))
                self.assertTrue(single.funded)
                self.assertEqual(single.cash_margin, check.cash_margin)
                self.assertEqual(single.quote, check.quote)
                self.assertAlmostEqual(single.quote.missouri.tax.owner_taxable_income[0], taxable_before)
                after = quote_missouri_2027_owner_draws(
                    self.brackets, 'Single', self.tables, self.income(ordinary),
                    (replace(owner, withdrawal=(cents + 1) / 100),),
                )
                self.assertAlmostEqual(after.missouri.tax.owner_taxable_income[0], taxable_after)
                self.assertGreater(after.current_tax_due, single.quote.current_tax_due + .01)
                self.assertLess(10_000 + (cents + 1) / 100 - after.current_tax_due, bills / 100)
                cash['bills_due_cents'] += 1
                unpaid = settle_missouri_2027_single_cash(self.brackets, self.tables, self.income(ordinary),
                                                         owner, **cash)
                exhaustive = settle_missouri_2027_cash(
                    self.brackets, 'Single', self.tables, self.income(ordinary), (owner,), first_owner=1, **cash,
                )
                self.assertFalse(unpaid.funded)
                self.assertEqual(unpaid.owner_draw_cents, (cents,))
                self.assertEqual(unpaid.cash_margin, exhaustive.cash_margin)

    def test_single_interval_search_matches_the_exhaustive_oracle(self) -> None:
        """Exercise small intervals with two charts, every federal cliff and zero margins."""
        for october in ('324.800', '324.000'):
            brackets = replace(self.brackets, assumed_october_2025_cpi=Decimal(october))
            for ordinary in (0, 16_599.98, 22_366, 24_999.98, 25_159.98, 49_999.98, 99_999.98, 124_999.98):
                owner = self.owner(ordinary, accessible=1.009)
                income = self.income(ordinary, payroll=min(ordinary, .57))
                opening = quote_missouri_2027_owner_draws(brackets, 'Single', self.tables, income, (owner,))
                for adjustment in (-1, 0, 1, 62, 108):
                    cash = {
                        'cash_before_draw_cents': 5_000_000,
                        'bills_due_cents': 5_000_000 - round(opening.current_tax_due * 100) + adjustment,
                    }
                    with self.subTest(october=october, ordinary=ordinary, bills=cash['bills_due_cents']):
                        result = settle_missouri_2027_single_cash(brackets, self.tables, income, owner, **cash)
                        exhaustive = settle_missouri_2027_cash(
                            brackets, 'Single', self.tables, income, (owner,), first_owner=1, **cash,
                        )
                        self.assertEqual(result.owner_draw_cents, exhaustive.owner_draw_cents)
                        self.assertEqual(result.cash_margin, exhaustive.cash_margin)
                        self.assertEqual(result.quote, exhaustive.quote)

    def test_single_interval_search_prices_large_balances_without_a_cent_scan(self) -> None:
        """Resolve the exact predecessor and bounded least shortfall over 20 million cents."""
        owner = self.owner(0, opening=270_000, accessible=200_000)
        paid = settle_missouri_2027_single_cash(
            self.brackets, self.tables, self.income(0), owner, cash_before_draw_cents=0, bills_due_cents=12_000_000,
        )
        self.assertEqual(paid.owner_draw_cents, (15_064_259,))
        self.assertEqual(paid.cash_margin, Decimal('.00567'))
        self.assertAlmostEqual(paid.quote.closing_balances[0], 119_357.41)
        self.assertTrue(paid.funded)
        self.assertLess(paid.candidates_checked, 250)
        prior = quote_missouri_2027_owner_draws(
            self.brackets, 'Single', self.tables, self.income(0), (replace(owner, withdrawal=150_642.58),),
        )
        self.assertLess(150_642.58 - prior.current_tax_due, 120_000)
        unpaid = settle_missouri_2027_single_cash(
            self.brackets, self.tables, self.income(0), owner, cash_before_draw_cents=0, bills_due_cents=25_000_000,
        )
        self.assertEqual(unpaid.owner_draw_cents, (20_000_000,))
        self.assertEqual(unpaid.unpaid, Decimal('94808.161'))
        self.assertLess(unpaid.candidates_checked, 250)

    def test_single_interval_search_crosses_private_pension_cap_and_phaseout(self) -> None:
        """Verify the two private-pension boundaries against direct checked proposals."""
        owner = self.owner(20_000, opening=15_000, accessible=12_000)
        income = self.income(20_000)
        for bills, chosen, pension, adjacent in (
            (1_499_742, 600_000, 5_000, (5_000, 4_999.99)),
            (1_905_513, 1_100_000, 0, (.01, 0)),
        ):
            with self.subTest(chosen=chosen):
                paid = settle_missouri_2027_single_cash(
                    self.brackets, self.tables, income, owner, cash_before_draw_cents=1_000_000, bills_due_cents=bills,
                )
                self.assertEqual(paid.owner_draw_cents, (chosen,))
                self.assertTrue(paid.funded)
                self.assertAlmostEqual(paid.quote.missouri.tax.private_pension_subtraction, pension)
                before, after = (quote_missouri_2027_owner_draws(
                    self.brackets, 'Single', self.tables, income, (replace(owner, withdrawal=point / 100),),
                ) for point in (chosen - 1, chosen + 1))
                self.assertLess(10_000 + (chosen - 1) / 100 - before.current_tax_due, bills / 100)
                for quote, expected in zip((before, after), adjacent, strict=True):
                    self.assertAlmostEqual(quote.missouri.tax.private_pension_subtraction, expected)

    def test_single_interval_search_rejects_facts_outside_its_proved_domain(self) -> None:
        """Prevent a wider tax case or precision domain from entering the interval proof."""
        owner = self.owner(45_000)
        income = self.income(45_000)
        cash = {'cash_before_draw_cents': 0, 'bills_due_cents': 1_000}
        for person in (
            replace(owner.income, age=65), replace(owner.income, age=59), replace(owner.income, blind=True),
            replace(owner.income, social_security_disability=True), replace(owner.income, qualified_private_pension=1),
            replace(owner.income, federal_ordinary_before_social_security=45_000.00000001),
        ):
            with self.subTest(person=person), self.assertRaises(ValueError):
                settle_missouri_2027_single_cash(self.brackets, self.tables, income, replace(owner, income=person), **cash)
        for edited in (
            replace(income, qualified_dividends=1), replace(income, hsa_contribution=1),
            replace(income, payroll_tax=45_001), replace(income, social_security=1),
        ):
            with self.subTest(edited=edited), self.assertRaises(ValueError):
                settle_missouri_2027_single_cash(self.brackets, self.tables, edited, owner, **cash)
        with self.assertRaisesRegex(ValueError, 'whole cents'):
            settle_missouri_2027_single_cash(self.brackets, self.tables, self.income(10.002), self.owner(10.002), **cash)
        with self.assertRaisesRegex(ValueError, 'maximum'):
            settle_missouri_2027_single_cash(self.brackets, self.tables, self.income(199_999.98),
                                             self.owner(199_999.98, accessible=.03), **cash)
        with self.assertRaisesRegex(ValueError, 'million'):
            settle_missouri_2027_single_cash(self.brackets, self.tables, income, owner, cash_before_draw_cents=0,
                                             bills_due_cents=100_000_001)

    def test_joint_interval_search_uses_the_oracles_unrounded_boundary(self) -> None:
        """Match the exhaustive search on both sides of exact Joint tax payment."""
        owners = (self.owner(16_602, accessible=0), self.owner(16_600, accessible=0, owner_number=2))
        cash = {'first_owner': 2, 'cash_before_draw_cents': 30, 'bills_due_cents': 0}
        for payroll, expected in ((.10, Decimal(0)), (.099, Decimal('.001')), (.101, Decimal('-.001'))):
            with self.subTest(payroll=payroll):
                income = self.income(33_202, payroll)
                result = settle_missouri_2027_joint_cash(self.brackets, self.tables, income, owners, **cash)
                baseline = settle_missouri_2027_cash(self.brackets, 'MFJ', self.tables, income, owners, **cash)
                self.assertEqual(result.cash_margin, expected)
                self.assertEqual(result, baseline)

    def test_joint_interval_search_matches_half_percent_ties_in_both_directions(self) -> None:
        """Half ties round primary up, including when new spouse income reduces the share."""
        for primary, spouse, first, shares in (
            (33_879.98, 22_120, 1, (60, 61, 61)),
            (22_120, 33_879.98, 2, (40, 40, 39)),
        ):
            with self.subTest(first=first):
                owners = (self.owner(primary, accessible=.70), self.owner(spouse, accessible=.70, owner_number=2))
                income = self.income(55_999.98)
                selected = ((1, 0), (55, 0)) if first == 1 else ((0, 1), (0, 55))
                for bill, expected in zip((703_566, 703_567), selected, strict=True):
                    cash = {'first_owner': first, 'cash_before_draw_cents': 1_000_000, 'bills_due_cents': bill}
                    fast = settle_missouri_2027_joint_cash(self.brackets, self.tables, income, owners, **cash)
                    exhaustive = settle_missouri_2027_cash(self.brackets, 'MFJ', self.tables, income, owners, **cash)
                    self.assertTrue(fast.funded)
                    self.assertEqual(fast.owner_draw_cents, expected)
                    self.assertEqual(fast.cash_margin, exhaustive.cash_margin)
                    self.assertEqual(fast.quote, exhaustive.quote)
                margins = []
                for cents, share in enumerate(shares, start=1):
                    proposal = tuple(replace(owner, withdrawal=cents / 100 if owner.owner_number == first else 0)
                                     for owner in owners)
                    direct = quote_missouri_2027_owner_draws(self.brackets, 'MFJ', self.tables, income, proposal)
                    primary_taxable, spouse_taxable = direct.missouri.tax.owner_taxable_income
                    self.assertAlmostEqual(100 * primary_taxable / (primary_taxable + spouse_taxable), share)
                    margins.append(10_000 + cents / 100 - direct.current_tax_due)
                earlier, later = (0, 1) if first == 1 else (1, 2)
                self.assertGreater(margins[earlier], margins[later] + .40)

    def test_joint_interval_search_preserves_exact_rounded_zero_and_hundred(self) -> None:
        """Handle exact extreme shares even when both owners have taxable ordinary income."""
        for primary, spouse, bill, draw_cents in (
            (299.99, 59_700, 625_000, 1), (59_699.99, 300, 625_000, 0),
            (59_699.99, 300, 625_453, 0),
        ):
            with self.subTest(primary=primary, bill=bill):
                owners = (self.owner(primary, accessible=.22), self.owner(spouse, accessible=0, owner_number=2))
                income = self.income(59_999.99)
                cash = {'first_owner': 1, 'cash_before_draw_cents': 1_000_000, 'bills_due_cents': bill}
                fast = settle_missouri_2027_joint_cash(self.brackets, self.tables, income, owners, **cash)
                exhaustive = settle_missouri_2027_cash(self.brackets, 'MFJ', self.tables, income, owners, **cash)
                self.assertEqual(fast.owner_draw_cents, (draw_cents, 0))
                self.assertEqual(fast.funded, bill == 625_000)
                self.assertEqual(fast.cash_margin, exhaustive.cash_margin)
                self.assertEqual(fast.quote, exhaustive.quote)
                opening = quote_missouri_2027_owner_draws(self.brackets, 'MFJ', self.tables, income, owners)
                at = quote_missouri_2027_owner_draws(
                    self.brackets, 'MFJ', self.tables, income, (replace(owners[0], withdrawal=.01), owners[1]),
                )
                if primary == 299.99:
                    self.assertEqual(opening.missouri.tax.owner_taxable_income[0], 0)
                    self.assertGreater(at.missouri.tax.owner_taxable_income[0], 0)
                else:
                    self.assertGreater(opening.missouri.tax.owner_taxable_income[1], 0)
                    self.assertEqual(at.missouri.tax.owner_taxable_income[1], 0)

        # Re-scaling this 100% balance by 100/100 used to make the spouse's taxable amount negative.
        case = (self.owner(59_699.99, withdrawal=.13), self.owner(300, owner_number=2))
        direct = quote_missouri_2027_owner_draws(self.brackets, 'MFJ', self.tables, self.income(59_999.99), case)
        self.assertEqual(direct.missouri.tax.owner_taxable_income[1], 0)
        self.assertEqual(direct.missouri.tax.owner_tax[1], 0)

    def test_joint_interval_search_matches_oracle_when_the_draw_owner_changes(self) -> None:
        """Compare both order paths, access cutoffs and exact after-tax margins."""
        for a, b, distance in ((0, 0, .01), (22_120, 33_879.98, .11), (300, 59_699.98, .04),
                               (59_700, 299.98, .09), (29_000, 70_999.98, .32), (24_000, 7_999.98, .08)):
            for first in (1, 2):
                owners = (self.owner(a, accessible=distance + .009), self.owner(b, accessible=.703, owner_number=2))
                income = self.income(round(a + b, 2))
                opening = quote_missouri_2027_owner_draws(self.brackets, 'MFJ', self.tables, income, owners)
                for offset in (0, 2, 8, 43, 81, 108):
                    cash = {'first_owner': first, 'cash_before_draw_cents': 5_000_000,
                            'bills_due_cents': 5_000_000 - round(opening.current_tax_due * 100) + offset}
                    with self.subTest(a=a, b=b, first=first, offset=offset):
                        fast = settle_missouri_2027_joint_cash(self.brackets, self.tables, income, owners, **cash)
                        exhaustive = settle_missouri_2027_cash(self.brackets, 'MFJ', self.tables, income, owners, **cash)
                        self.assertEqual(fast.owner_draw_cents, exhaustive.owner_draw_cents)
                        self.assertEqual(fast.cash_margin, exhaustive.cash_margin)
                        self.assertEqual(fast.quote, exhaustive.quote)

    def test_joint_interval_search_splits_a_simultaneous_two_owner_chart_jump(self) -> None:
        """Find a funded cent even when both owners' next bracket bases jump at once."""
        owners = (self.owner(23_733.33, accessible=.07), self.owner(23_733.31, accessible=0, owner_number=2))
        income = self.income(47_466.64)
        for bills, funded in ((826_798, True), (826_799, False)):
            with self.subTest(bills=bills):
                cash = {'first_owner': 1, 'cash_before_draw_cents': 1_000_000, 'bills_due_cents': bills}
                fast = settle_missouri_2027_joint_cash(self.brackets, self.tables, income, owners, **cash)
                exhaustive = settle_missouri_2027_cash(self.brackets, 'MFJ', self.tables, income, owners, **cash)
                self.assertEqual(fast.owner_draw_cents, (2, 0))
                self.assertEqual(fast.funded, funded)
                self.assertEqual(fast.cash_margin, exhaustive.cash_margin)
                after = quote_missouri_2027_owner_draws(
                    self.brackets, 'MFJ', self.tables, income, (replace(owners[0], withdrawal=.03), owners[1]),
                )
                self.assertTrue(all(taxed < 6_955 for taxed in fast.quote.missouri.tax.owner_taxable_income))
                self.assertTrue(all(taxed > 6_955 for taxed in after.missouri.tax.owner_taxable_income))
                self.assertLess(10_000.03 - after.current_tax_due, bills / 100)

    def test_joint_interval_search_prices_large_draws_from_both_owners(self) -> None:
        """Use the chosen order across a fifteen-million-cent domain with an exact predecessor."""
        income = self.income(50_000)
        owners = (self.owner(30_000, opening=125_000, accessible=70_000),
                  self.owner(20_000, opening=135_000, accessible=80_000, owner_number=2))
        for first, amounts in ((1, (7_000_000, 7_078_489)), (2, (6_078_489, 8_000_000))):
            with self.subTest(first=first):
                paid = settle_missouri_2027_joint_cash(self.brackets, self.tables, income, owners, first_owner=first,
                                                       cash_before_draw_cents=0, bills_due_cents=11_000_000)
                self.assertEqual(paid.owner_draw_cents, amounts)
                self.assertTrue(paid.funded)
                self.assertLess(paid.candidates_checked, 1_600)
                prior_draws = tuple(replace(owner, withdrawal=(amount - (owner.owner_number != first)) / 100)
                                    for owner, amount in zip(owners, amounts, strict=True))
                prior = quote_missouri_2027_owner_draws(self.brackets, 'MFJ', self.tables, income, prior_draws)
                self.assertLess(prior.total_withdrawal - prior.current_tax_due, 110_000)
                self.assertEqual(paid.quote.closing_balances,
                                 tuple(o.opening_balance - a / 100 for o, a in zip(owners, amounts, strict=True)))
        unpaid = settle_missouri_2027_joint_cash(self.brackets, self.tables, income, owners, first_owner=1,
                                                 cash_before_draw_cents=0, bills_due_cents=20_000_000)
        self.assertEqual(unpaid.owner_draw_cents, (7_000_000, 8_000_000))
        self.assertEqual(unpaid.unpaid, Decimal('83245.322'))
        self.assertLess(unpaid.candidates_checked, 1_600)

    def test_missouri_cash_intervals_keep_the_earliest_equal_shortfall(self) -> None:
        """On a margin tie, match the first minimum found by an exhaustive enumeration."""
        margins = tuple(map(Decimal, ('-2', '-1', '-4', '-1', '-4', '-2')))
        chosen = max(range(len(margins)), key=margins.__getitem__)
        self.assertEqual(select_cash_cent(((0, 2), (2, 4), (4, 6)), margins.__getitem__), (chosen, margins[chosen]))
        self.assertEqual(chosen, 1)

    def test_joint_interval_search_refuses_additional_income_and_ambiguous_owners(self) -> None:
        """Fail before searching an owner, year, balance or income assumption outside scope."""
        owners = (self.owner(30_000), self.owner(20_000, owner_number=2))
        income = self.income(50_000)
        cash = {'first_owner': 1, 'cash_before_draw_cents': 0, 'bills_due_cents': 1_000}
        fractional = replace(owners[0].income, federal_ordinary_before_social_security=30_000.001)
        for records in (
            (owners[1], owners[0]), (owners[0], owners[0]),
            (replace(owners[0], income=replace(owners[0].income, age=65)), owners[1]),
            (replace(owners[0], income=replace(owners[0].income, qualified_private_pension=1)), owners[1]),
            (replace(owners[0], income=fractional), owners[1]),
        ):
            with self.subTest(records=records), self.assertRaises(ValueError):
                settle_missouri_2027_joint_cash(self.brackets, self.tables, income, records, **cash)
        for edited in (replace(income, qualified_dividends=1), replace(income, investment_interest=1),
                       replace(income, social_security=1), replace(income, ordinary_income=50_000.01)):
            with self.subTest(edited=edited), self.assertRaises(ValueError):
                settle_missouri_2027_joint_cash(self.brackets, self.tables, edited, owners, **cash)
        with self.assertRaisesRegex(ValueError, 'first owner'):
            settle_missouri_2027_joint_cash(self.brackets, self.tables, income, owners, **{**cash, 'first_owner': False})
        with self.assertRaisesRegex(ValueError, 'maximum'):
            more = replace(owners[0], opening_balance=180_000, accessible_balance=180_000)
            settle_missouri_2027_joint_cash(self.brackets, self.tables, income, (more, owners[1]), **cash)

    def test_cash_search_adds_tax_components_without_binary_sum_noise(self) -> None:
        """At the exact payment boundary, preserve real sub-cent surpluses and shortages."""
        owner = self.owner(16_602, accessible=0)
        for payroll, expected, funded in (
            (.10, Decimal(0), True),
            (.099, Decimal('.001'), True),
            (.101, Decimal('-.001'), False),
        ):
            with self.subTest(payroll=payroll):
                settlement = settle_missouri_2027_cash(
                    self.brackets, 'Single', self.tables, self.income(16_602, payroll), (owner,),
                    first_owner=1, cash_before_draw_cents=30, bills_due_cents=0,
                )
                # Two dollars above the federal deduction at 10%, with no Missouri taxable income.
                self.assertEqual(settlement.quote.federal.federal_ordinary, .20)
                self.assertEqual(settlement.quote.missouri.tax.owner_tax, (0,))
                self.assertEqual(settlement.owner_draw_cents, (0,))
                self.assertEqual(settlement.cash_margin, expected)
                self.assertEqual(settlement.funded, funded)
                self.assertEqual(settlement.unpaid, Decimal(0) if funded else Decimal('.001'))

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
