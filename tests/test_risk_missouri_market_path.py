"""Validate the independent Missouri path's calendar, cash timing and scope."""

from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
from os import environ
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

import input_order
from missouri_age65_binding import read_shared_age65_layout
from missouri_age65_followup import Missouri2029Age65Facts
from missouri_age65_intervals import MissouriAge65DrawCertificate, prepare_missouri_age65_draw_certificate
from missouri_aged_horizon import MissouriAgedYearInputs, settle_missouri_aged_horizon
from missouri_market_path import (
    MissouriMarketPath, MissouriMarketYear, prepare_missouri_market_case, price_missouri_market_path,
)
from risk_engine.missouri_tax_forecast import Missouri2029PolicyForecast
import test_risk_missouri_aged_horizon as dated_cases
from test_risk_missouri_ordered_age65 import JOINT, SINGLE
from xlsx_values import write_values


_SHARED = environ.get('PLANNER_MISSOURI_AGED_HORIZON_DONORS')


class MissouriMarketPathTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Reuse the published and forecast years from the earlier settlement proof."""
        cls.dated = dated_cases.MissouriAgedHorizonTests
        cls.dated.setUpClass()
        cls.fixtures = cls.dated.ex

    def prepare(
        self, folder: Path, name: str, *, budget: float = 46_699.76, **edits: float,
    ) -> tuple[Path, MissouriAge65DrawCertificate, Missouri2029PolicyForecast, Missouri2029Age65Facts,
               tuple[MissouriAgedYearInputs, ...], Decimal]:
        """Build the exact dated source and independent base settlements."""
        source = folder / f'{name}.xlsm'
        F, T = self.fixtures, self.dated.cases
        if name == 'single':
            inputs = {**SINGLE, 'D10': 69, 'D53': 68, **edits}
            early, transition = F.single_2027, F.single_2028
            later = replace(T.joint_2029, year_end_ages=(66,), healthcare_by_owner=(Decimal('1499.99'),))
            years = tuple(replace(row, year_end_ages=(67+i,), healthcare_by_owner=(Decimal(1600+i*200),), access=Decimal(0))
                          for i, row in enumerate(self.dated.joint_years))
            first_access, second_access = Decimal(0), Decimal(0)
        else:
            inputs = {**JOINT, 'E26': 185_000, 'E53': 67, 'E37': budget,
                      'A75': '2029 repair', 'B75': 2029, 'C75': 125.55,
                      'A76': '2030 repair', 'B76': 2030, 'C76': 432.10,
                      'A77': '2031 repair', 'B77': 2031, 'C77': 789.01, **edits}
            early, transition, later = F.joint_2027, F.joint_2028, T.joint_2029
            years = self.dated.joint_years
            first_access, second_access = Decimal(60_000), Decimal(55_000)
        F.seeds().write(source, inputs)
        previous = prepare_missouri_age65_draw_certificate(source, T.policy.prior, early, transition, access_2028=first_access)
        return source, previous, T.policy, later, years, second_access

    def test_zero_shock_reproduces_each_base_year_exactly(self) -> None:
        """Compare each date, owner, tax, payment and balance against the independent base."""
        with TemporaryDirectory() as directory:
            for profile in ('joint', 'single'):
                with self.subTest(profile=profile):
                    *facts, access = self.prepare(Path(directory), profile)
                    approved = prepare_missouri_market_case(*facts, access_2029=access)
                    path = MissouriMarketPath(approved.identity, tuple(
                        MissouriMarketYear(year, Decimal(0), Decimal(0)) for year in range(2027, 2032)
                    ))
                    actual = price_missouri_market_path(approved, path)
                    base = settle_missouri_aged_horizon(*facts, access_2029=access)
                    expected = (
                        facts[1].review.first.settlement, base.review_2029.previous_2028,
                        base.review_2029.annual_2029, *(year.annual for year in base.later_years),
                    )
                    self.assertEqual(len(actual.years), 5)
                    for item, year in zip(actual.years, expected, strict=True):
                        with self.subTest(year=year.opening.year):
                            modeled = item.settlement
                            self.assertEqual(modeled.opening, year.opening)
                            self.assertEqual(modeled.funding.quote, year.funding.quote)
                            self.assertEqual(modeled.funding.owner_draw_cents, year.funding.owner_draw_cents)
                            self.assertEqual(modeled.funding.cash_margin, year.funding.cash_margin)
                            self.assertEqual(modeled.next_opening, year.next_opening)
                            self.assertEqual(item.closing, year.next_opening)
                            for field in ('ordinary_income_cents', 'bills_due_cents', 'prior_tax_paid',
                                          'current_tax_paid', 'prior_bills_paid', 'current_bills_paid'):
                                self.assertEqual(getattr(modeled, field), getattr(year, field))

    def test_full_loss_occurs_after_current_funding_and_cpi_reprices_the_next_year(self) -> None:
        """Use exact cash arithmetic to distinguish funding-first from loss-first behavior."""
        with TemporaryDirectory() as directory:
            *facts, access = self.prepare(Path(directory), 'joint', budget=15_000)
            approved = prepare_missouri_market_case(*facts, access_2029=access)
        path = MissouriMarketPath(approved.identity, tuple(MissouriMarketYear(year, Decimal(rate), Decimal(cpi))
            for year, rate, cpi in ((2027, '0', '0'), (2028, '-1', '0'), (2029, '0', '.10'),
                                    (2030, '0', '0'), (2031, '0', '0'))))
        outcome = price_missouri_market_path(approved, path)
        first, loss, next_year, later, end = outcome.years
        self.assertEqual(first.closing.cash, Decimal('.005'))
        self.assertEqual(loss.settlement.funding.owner_draw_cents, (0, 1_700_000))
        self.assertEqual(loss.settlement.next_opening.owners[1].balance, Decimal(168_000))
        self.assertEqual(loss.closing.owners[1].balance, 0)
        self.assertEqual(loss.closing.bills_payable, 0)
        self.assertEqual(loss.closing.cash, Decimal('.005'))
        self.assertEqual(next_year.settlement.opening, loss.closing)
        self.assertEqual(next_year.settlement.funding.owner_draw_cents, (0, 0))
        self.assertEqual(next_year.price_index, Decimal('1.10'))
        self.assertEqual(next_year.settlement.bills_due_cents, 1_923_811)
        self.assertEqual(next_year.closing.bills_payable, Decimal('19238.105'))
        self.assertEqual(later.closing.bills_payable, Decimal('39313.415'))
        self.assertEqual(end.closing.bills_payable, Decimal('59931.325'))
        self.assertEqual(outcome.first_shortfall_year, 2029)

    def test_path_refuses_extra_years_wrong_identity_and_uncovered_cash(self) -> None:
        """An unsupported row or high-inflation scope failure yields no partial path."""
        with TemporaryDirectory() as directory:
            *facts, access = self.prepare(Path(directory), 'joint')
            approved = prepare_missouri_market_case(*facts, access_2029=access)
            *long, limit = self.prepare(Path(directory), 'long', E53=75)
            with self.assertRaisesRegex(ValueError, 'ends in 2031'):
                prepare_missouri_market_case(*long, access_2029=limit)
        rows = tuple(MissouriMarketYear(year, Decimal(0), Decimal(0)) for year in range(2027, 2032))
        with self.assertRaisesRegex(ValueError, '2027 through 2031'):
            MissouriMarketPath(approved.identity, (*rows, MissouriMarketYear(2032, Decimal(0), Decimal(0))))
        with self.assertRaisesRegex(ValueError, 'exact approved'):
            price_missouri_market_path(approved, MissouriMarketPath(replace(approved.identity, scenario_number=1), rows))
        with self.assertRaisesRegex(ValueError, r'2029.*\$75,000'):
            price_missouri_market_path(approved, MissouriMarketPath(
                approved.identity, (*rows[:2], replace(rows[2], inflation=Decimal('.52')), *rows[3:]),
            ))
        for rate, inflation in ((Decimal('NaN'), Decimal(0)), (Decimal('-1.01'), Decimal(0)),
                                (Decimal(0), Decimal(-1)), (0.05, Decimal(0))):
            with self.subTest(rate=rate, inflation=inflation), self.assertRaisesRegex(ValueError, 'annual market rates'):
                MissouriMarketYear(2028, rate, inflation)

    def test_ira_growth_does_not_expand_the_approved_next_year_access(self) -> None:
        """Use the after-draw account as the growth base and keep the nominal cap."""
        with TemporaryDirectory() as directory:
            *facts, access = self.prepare(Path(directory), 'joint', budget=15_000)
            approved = prepare_missouri_market_case(*facts, access_2029=access)
            *large, large_access = self.prepare(Path(directory), 'large', E26=600_000)
            oversized = prepare_missouri_market_case(*large, access_2029=large_access)
            with self.assertRaisesRegex(ValueError, 'Taxable brokerage'):
                self.prepare(Path(directory), 'brokerage', E25=100)
        quiet = tuple(MissouriMarketYear(year, Decimal(0), Decimal(0)) for year in range(2027, 2032))
        growth = (*quiet[:1], replace(quiet[1], traditional_return=Decimal('.10')), *quiet[2:])
        path = price_missouri_market_path(approved, MissouriMarketPath(approved.identity, growth))
        self.assertEqual(path.years[1].settlement.next_opening.owners[1].balance, Decimal('168000.00'))
        self.assertEqual(path.years[1].closing.owners[1].balance, Decimal('184800.00'))
        self.assertEqual(path.years[2].settlement.opening.owners[1].balance, Decimal('184800.00'))
        self.assertEqual(path.years[2].settlement.funding.quote.draws[1].accessible_balance, 55_000)
        with self.assertRaisesRegex(ValueError, r'2027.*\$1 million'):
            price_missouri_market_path(oversized, MissouriMarketPath(
                oversized.identity, (replace(quiet[0], traditional_return=Decimal(1)), *quiet[1:]),
            ))

    @skipUnless(_SHARED, 'Set PLANNER_MISSOURI_AGED_HORIZON_DONORS for the exact shared Plan Inputs source')
    def test_actual_shared_plan_inputs_can_supply_the_selected_market_case(self) -> None:
        """Use the staged shared format and reproduce the certified five-year witness."""
        with TemporaryDirectory() as folder:
            source = Path(folder) / 'approved-joint.xlsx'
            write_values(Path(_SHARED) / 'joint-source.xlsx', source,
                         {input_order.SHEET: {input_order.ENTRIES['E37']: 46_599.76}})
            F, T = self.fixtures, self.dated.cases
            layout = read_shared_age65_layout(source)
            prior = prepare_missouri_age65_draw_certificate(
                source, T.policy.prior, F.joint_2027, F.joint_2028, access_2028=Decimal(60_000), expected_layout=layout,
            )
            approved = prepare_missouri_market_case(
                source, prior, T.policy, T.joint_2029, self.dated.joint_years, access_2029=Decimal(55_000),
            )
            receipt = sha256(source.read_bytes()).hexdigest()
            self.assertEqual(approved.identity.source_sha256, receipt)
            self.assertEqual(approved.identity.scenario_number, 2)
        quiet = tuple(MissouriMarketYear(year, Decimal(0), Decimal(0)) for year in range(2027, 2032))
        actual = price_missouri_market_path(approved, MissouriMarketPath(approved.identity, quiet))
        self.assertEqual(tuple(year.settlement.funding.owner_draw_cents[1] for year in actual.years),
                         (0, 4_999_999, 5_097_376, 5_176_800, 3_225_825))
        self.assertAlmostEqual(actual.years[-1].closing.bills_payable, Decimal('18380.51757295'), delta=Decimal('1e-8'))
