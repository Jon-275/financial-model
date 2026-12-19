"""Verify Kansas schedule provenance and its independent annual funding inputs."""

from dataclasses import replace
import unittest

from risk_engine.funding import FundingInputs, solve_funding
from risk_engine.kansas_tax import KansasAgiInputs, quote_kansas_resident, resolve_kansas_year
from risk_engine.tax import TaxInputs, TaxTables
from state_policy import (
    FLORIDA_POLICY, KANSAS_CANDIDATE_POLICY, KANSAS_PLANNING_POLICY,
    resolve_engine_state_policy, resolve_multi_state_policy,
)
from test_risk_kansas_candidate import WAGES
from xlsx_read import Workbook
from fresh_risk_fixture import fresh_risk_workbook


class KansasPlanningYearsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Read the same federal tables as the combined workbook."""
        source = fresh_risk_workbook()
        with Workbook(source) as workbook:
            cls.cells = {cell.coordinate: cell.value for row in workbook['Tax_Tables'].iter_rows()
                         for cell in row if type(cell.value) in (int, float)}
        cls.kansas = TaxTables.from_cells(cls.cells, state_policy=KANSAS_PLANNING_POLICY)
        cls.florida = TaxTables.from_cells(cls.cells, state_policy=FLORIDA_POLICY)

    def test_year_resolution_keeps_confirmed_years_and_projected_provenance(self) -> None:
        for year in (2026, 2027):
            with self.subTest(year=year):
                sourced = resolve_kansas_year(year)
                self.assertEqual((sourced.tax_year, sourced.source_year, sourced.projected), (year, year, False))
                self.assertEqual(resolve_kansas_year(year, project_nominal=True), sourced)
        for year in (2028, 2057, 2100):
            with self.subTest(year=year):
                projected = resolve_kansas_year(year, project_nominal=True)
                self.assertEqual((projected.tax_year, projected.source_year, projected.projected), (year, 2027, True))
                with self.assertRaisesRegex(ValueError, 'Kansas tax year'):
                    resolve_kansas_year(year)
        for invalid in (2025, 10000, 2028.0, True):
            with self.subTest(year=invalid), self.assertRaisesRegex(ValueError, 'Kansas tax year'):
                resolve_kansas_year(invalid, project_nominal=True)
        with self.assertRaisesRegex(ValueError, 'true or false'):
            resolve_kansas_year(2028, project_nominal=1)

    def test_forecast_quote_requires_nominal_opt_in(self) -> None:
        income = KansasAgiInputs(
            federal_agi=50000, federal_taxable_social_security=0,
            federal_taxable_kansas_exempt_retirement=0, federal_taxable_us_obligation_interest=0,
            federal_exempt_non_kansas_municipal_interest=0, federal_excluded_kpers_contributions=0,
        )
        with self.assertRaisesRegex(ValueError, 'Kansas tax year'):
            quote_kansas_resident(2028, 'Single', 45, None, income)
        quoted = quote_kansas_resident(2028, 'Single', 45, None, income, project_nominal=True)
        self.assertEqual((quoted.tax_year, quoted.source_year, quoted.projected), (2028, 2027, True))
        self.assertAlmostEqual(quoted.income_tax, 1990.313)

    def test_nominal_kansas_schedule_does_not_change_federal_indexing_or_payroll(self) -> None:
        for year, index, deduction, federal in (
            (2026, 1.0, 16100, 3820), (2027, 1.02, 16600, 3752), (2028, 1.02**2, 16932, 3707.04),
        ):
            with self.subTest(year=year):
                basis = self.kansas.for_year(year, .02, index, 'Single', 45, 0)
                federal_basis = self.florida.for_year(year, .02, index, 'Single', 45, 0)
                payroll = basis.payroll_taxes(50000, 0)
                self.assertEqual(payroll, (3825, 0))
                self.assertAlmostEqual(basis.federal_deduction, deduction)
                prices = basis.evaluate(replace(WAGES, payroll_tax=payroll[0]), 0, 0, 0)
                comparison = federal_basis.evaluate(TaxInputs(50000, payroll_tax=payroll[0]), 0, 0, 0)
                self.assertAlmostEqual(prices.federal_ordinary, federal)
                self.assertAlmostEqual(prices.state_income_tax, 1990.313)
                self.assertAlmostEqual(prices.total_tax, comparison.total_tax + 1990.313)
                assert prices.kansas is not None
                self.assertEqual(prices.kansas.tax_year, year)
                self.assertEqual(prices.kansas.source_year, min(year, 2027))
                self.assertEqual(prices.kansas.projected, year >= 2028)
        higher_wages = self.kansas.for_year(2028, .02, 1.02**2, 'Single', 45, 0)
        self.assertAlmostEqual(higher_wages.evaluate(replace(WAGES, ordinary_income=51000), 0, 0, 0).state_income_tax,
                               2046.113)

    def test_projected_joint_continues_to_recognize_each_age_65_filer(self) -> None:
        wages = replace(WAGES, ordinary_income=100000)
        for ages, deduction, tax in (((67, 64), 8940, 3884.092), ((68, 65), 9640, 3845.032)):
            with self.subTest(ages=ages):
                year = self.kansas.for_year(2028, .02, 1.02**2, 'MFJ', *ages)
                result = year.evaluate(wages, 0, 0, 0)
                assert result.kansas is not None
                self.assertEqual(result.kansas.standard_deduction, deduction)
                self.assertEqual(result.kansas.personal_exemption, 18320)
                self.assertAlmostEqual(result.kansas.income_tax, tax)

    def test_positive_net_gain_and_later_loss_carry_use_the_federal_capital_line_once(self) -> None:
        confirmed = self.kansas.for_year(2027, .02, 1.02, 'Single', 45, 0)
        projected = self.kansas.for_year(2028, .02, 1.02**2, 'Single', 46, 0)
        gain = projected.evaluate(replace(WAGES, ordinary_income=42500, opening_federal_loss=2500), 0, 0, 10000)
        self.assertEqual(gain.federal_capital_income, 7500)
        self.assertEqual(gain.agi, 50000)
        self.assertAlmostEqual(gain.state_income_tax, 1990.313)

        wages = replace(WAGES, ordinary_income=17000)
        loss = confirmed.evaluate(wages, 0, 0, -6000)
        self.assertEqual((loss.federal_capital_income, loss.federal_loss), (-3000, 5600))
        self.assertAlmostEqual(loss.state_income_tax, 64.22)
        after_loss = replace(wages, opening_federal_loss=loss.federal_loss)
        offset = projected.evaluate(after_loss, 0, 0, 5600)
        self.assertEqual((offset.federal_capital_income, offset.federal_loss, offset.ca_loss), (0, 0, 0))
        self.assertEqual(offset.agi, 17000)
        self.assertAlmostEqual(offset.state_income_tax, 220.22)
        self.assertEqual(projected.cash_tax(after_loss, 0, 0, 5600), (offset.total_tax, offset.aca_magi))
        federal = self.florida.for_year(2028, .02, 1.02**2, 'Single', 46, 0)
        equivalent = federal.evaluate(TaxInputs(17000, opening_federal_loss=5600), 0, 0, 5600)
        self.assertEqual(equivalent.federal_loss, offset.federal_loss)
        self.assertAlmostEqual(offset.total_tax, equivalent.total_tax + 220.22)

    def test_projected_funding_adds_the_state_liability_once(self) -> None:
        annual = self.kansas.for_year(2028, .02, 1.02**2, 'Single', 45, 0)
        federal = self.florida.for_year(2028, .02, 1.02**2, 'Single', 45, 0)
        cash = FundingInputs(
            cash_income=50000, required_spending=42000, hsa_paid=0, opening_tax_payable=500,
            taxable_available=8000, traditional_available=0, roth_available=0, mandatory=0,
            headroom=0, opening_traditional=0, basis_ratio=1, requested_conversion=0,
            order=1, conversion_allowed=False,
        )
        funded = solve_funding(annual, replace(WAGES, payroll_tax=3825), cash)
        baseline = solve_funding(federal, TaxInputs(50000, payroll_tax=3825), cash)
        self.assertEqual(funded.status, 'Funded')
        # Needs of 32.04 and 2,022.353; the first legal requests are the next whole dollars (P-5).
        self.assertEqual((baseline.requested_draw, funded.requested_draw), (33, 2023))
        self.assertAlmostEqual(baseline.margin, .96)
        self.assertAlmostEqual(funded.margin, .647)
        self.assertAlmostEqual(funded.requested_draw - funded.margin - baseline.requested_draw + baseline.margin,
                               funded.tax.state_income_tax)

    def test_forecast_is_unavailable_to_archived_candidate_and_workbook_resolver(self) -> None:
        candidate = TaxTables.from_cells(self.cells, state_policy=KANSAS_CANDIDATE_POLICY)
        with self.assertRaisesRegex(ValueError, 'only tax year 2027'):
            candidate.for_year(2028, .02, 1.02**2, 'Single', 45, 0)
        # The workbook resolver has no Kansas; the engine prices only the shared table's Kansas version.
        for resolver, reason in ((resolve_multi_state_policy, 'jurisdiction'), (resolve_engine_state_policy, 'policy version')):
            with self.subTest(resolver=resolver), self.assertRaisesRegex(ValueError, f'Unsupported state tax {reason}'):
                resolver('KS', KANSAS_PLANNING_POLICY.version)
        with self.assertRaisesRegex(ValueError, 'metadata'):
            TaxTables.from_cells(self.cells, state_policy=replace(KANSAS_PLANNING_POLICY, published_income_year=2028))
        with self.assertRaisesRegex(ValueError, 'published federal tables'):
            tables = TaxTables.from_cells({**self.cells, 'B219': 0}, state_policy=KANSAS_PLANNING_POLICY)
            tables.for_year(2028, .02, 1.02**2, 'Single', 45, 0)
