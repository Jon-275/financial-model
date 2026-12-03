"""Check independent late Missouri cash years without a worksheet runner."""

from dataclasses import replace
from decimal import Decimal as D
from fractions import Fraction
from os import environ
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import input_order
from missouri_2032_joint import settle_missouri_2032_joint
from missouri_post_depletion import (
    MissouriDepletedYear, _settle_year, continue_missouri_depleted_joint,
)
from missouri_retirement_medical import MissouriRetirementMedical
from risk_engine.missouri_annual import MissouriAnnualOpening, MissouriOpeningOwner
from test_risk_missouri_2032_joint import expectations, prepare_case
from test_risk_missouri_aged_horizon import JOINT_INPUTS
from test_risk_ordered_state_catalog_preflight import build
from xlsx_values import write_values


_SOURCES = environ.get('PLANNER_MISSOURI_REUSABLE_TRIAL_DONORS')


def annual(year: int, magi: D = D(0), inflation: D = D(0)) -> MissouriDepletedYear:
    """Supply dated owner-specific fictional costs and the explicit cash scope."""
    return MissouriDepletedYear(
        year=year, year_end_ages=(year - 1964, year - 1963), inflation=inflation,
        prior_return_year=year - 2, prior_magi=magi, jointly_retired_without_income_or_assets=True,
        medical=tuple(MissouriRetirementMedical(
            owner_number=owner, year=year, coverage_months=12, evidence_id=f'fictional-{year}-{owner}',
            premium=D('3000'), irmaa=D(0), other_healthcare=D('300'),
        ) for owner in (1, 2)),
    )


class MissouriDepletedYearTest(TestCase):
    def test_medical_evidence_must_be_dated_and_in_actual_owner_order(self) -> None:
        """Reject swapped, missing or differently dated records before any cash calculation."""
        year = annual(2033)
        for rows in (year.medical[::-1], year.medical[:1], (replace(year.medical[0], year=2034), year.medical[1])):
            with self.subTest(rows=rows), self.assertRaisesRegex(ValueError, 'medical'):
                replace(year, medical=rows)
        with self.assertRaisesRegex(ValueError, 'twelve months'):
            replace(year.medical[0], coverage_months=11)

    def test_unsupported_income_and_lookback_fail_closed(self) -> None:
        """Require the narrow cash scope and the exact two-year filed calendar."""
        year = annual(2033)
        with self.assertRaisesRegex(ValueError, 'depleted'):
            replace(year, jointly_retired_without_income_or_assets=False)
        with self.assertRaisesRegex(ValueError, 'lookback'):
            replace(year, prior_return_year=2030)
        with self.assertRaisesRegex(ValueError, 'zero verified MAGI'):
            replace(year, medical=(replace(year.medical[0], irmaa=D('.01')), year.medical[1]))

    def test_exact_cash_pays_old_tax_then_old_bills_then_current_bills(self) -> None:
        """Carry the leftover fine unit without creating cash income or current-year tax."""
        opening = MissouriAnnualOpening(
            year=2033, filing='MFJ', owners=(MissouriOpeningOwner(1, 68, D(0)), MissouriOpeningOwner(2, 69, D(0))),
            cash=D('.00700000001'), tax_payable=D('.001'), bills_payable=D('.002'),
        )
        result = _settle_year(opening, annual(2033), Fraction(1), D(0), D(0))
        self.assertEqual((result.prior_tax_paid.dollars, result.prior_bills_paid.dollars,
                          result.current_bills_paid.dollars), (D('.001'), D('.002'), D('.00400000001')))
        self.assertEqual(result.closing.bills_payable, D('6599.99599999999'))
        self.assertEqual(result.closing.tax_payable, D(0))
        self.assertEqual(result.closing.cash, D(0))


class MissouriPostDepletionTest(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Use the real prepared source rather than assemble an artificial closing balance."""
        if _SOURCES:
            cls.source = Path(_SOURCES) / 'zero-source.xlsx'
        else:
            temporary = TemporaryDirectory()
            cls.addClassCleanup(temporary.cleanup)
            root = Path(temporary.name)
            base = build(root / 'source', '--test-ordered-five-state-receipt-preflight')
            cls.source = root / 'zero-source.xlsx'
            plans = {
                **JOINT_INPUTS,
                'A75': 'Fictional roof repair', 'B75': 2028, 'C75': 100.01,
                'A76': 'Fictional kitchen repair', 'B76': 2029, 'C76': 125.55,
                'A77': 'Fictional 2030 repair', 'B77': 2030, 'C77': 432.10,
                'A78': 'Fictional 2031 repair', 'B78': 2031, 'C78': 789.01,
            }
            write_values(base, cls.source, {input_order.SHEET: input_order.fixture_entries(plans)})
        cls.case = prepare_case(cls.source)
        _, cls.policy, cls.facts = expectations(cls.case)
        cls.prefix = settle_missouri_2032_joint(cls.source, cls.case, cls.policy, cls.facts)

    def build_years(self, end_age: int, inflation: D = D(0)) -> tuple[MissouriDepletedYear, ...]:
        """Use the actual already settled MAGIs for the first two premium years."""
        magi = {2031: D(str(self.prefix.history.years[-1].settlement.funding.quote.federal.agi)),
                2032: D(str(self.prefix.annual.funding.quote.federal.agi))}
        return tuple(annual(year, magi.get(year - 2, D(0)), inflation) for year in range(2033, 1965 + end_age))

    def test_age_100_and_105_carry_the_exact_depleted_close(self) -> None:
        """Reconcile the actual prefix to a wider late balance in a single pass."""
        for age in (100, 105):
            with self.subTest(age=age):
                years = self.build_years(age)
                result = continue_missouri_depleted_joint(self.source, self.case, self.policy, self.facts, years,
                                                          end_age=age)
                self.assertEqual(result.prefix, self.prefix)
                self.assertEqual(len(result.years), age - 68)
                self.assertEqual(result.years[0].opening, self.prefix.annual.next_opening)
                last = result.years[-1]
                self.assertEqual(last.facts.year_end_ages, (age, age + 1))
                self.assertEqual(last.price_index, Fraction(1))
                self.assertEqual(last.closing.tax_payable, self.prefix.annual.next_opening.tax_payable)
                self.assertEqual(last.closing.bills_payable,
                                 self.prefix.annual.next_opening.bills_payable + D('56600') * len(years))
                self.assertEqual(last.closing.cash, D(0))
                self.assertGreater(last.closing.bills_payable, D('75000'))

    def test_inflation_reprices_living_only(self) -> None:
        """Keep nominal health costs unindexed and use the exact dated price product."""
        years = self.build_years(100, D('.05'))
        result = continue_missouri_depleted_joint(self.source, self.case, self.policy, self.facts, years, end_age=100)
        self.assertEqual(result.years[0].living_costs.dollars, D('52500'))
        self.assertEqual(result.years[1].living_costs.dollars, D('55125'))
        self.assertEqual(result.years[-1].price_index, Fraction(21, 20) ** 32)
        self.assertTrue(all(row.medical_costs.dollars == D('6600') for row in result.years))

    def test_facts_and_depletion_do_not_fall_through(self) -> None:
        """Refuse an incomplete horizon, unverified lookback or still-taxable balance."""
        years = self.build_years(100)
        for edited, message in ((years[:-1], 'consecutive'),
                                ((replace(years[0], prior_magi=years[0].prior_magi + D('.01')), *years[1:]), 'MAGI'),
                                ((replace(years[0], year_end_ages=(69, 71)), *years[1:]), 'owner ages')):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                continue_missouri_depleted_joint(self.source, self.case, self.policy, self.facts, edited, end_age=100)
        with self.assertRaisesRegex(ValueError, 'exactly zero'):
            continue_missouri_depleted_joint(self.source, self.case, self.policy,
                                             replace(self.facts, requested_access=D('1')), years, end_age=100)

    def test_dated_expense_comes_from_the_exact_source_once(self) -> None:
        """Price a workbook-scheduled cost only in its cash year and before the close."""
        with TemporaryDirectory() as folder:
            source = Path(folder) / 'future-repair.xlsx'
            expense = {'A82': 'Fictional repair', 'B82': 2033, 'C82': 125.55}
            write_values(self.source, source, {input_order.SHEET: input_order.fixture_entries(expense)})
            case = prepare_case(source)
            _, policy, facts = expectations(case)
            years = self.build_years(100, D('.05'))
            result = continue_missouri_depleted_joint(source, case, policy, facts, years, end_age=100)
        self.assertEqual(result.years[0].dated_expenses.dollars, D('131.83'))
        self.assertTrue(all(row.dated_expenses.dollars == 0 for row in result.years[1:]))
