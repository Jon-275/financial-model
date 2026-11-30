"""Verify unrounded Oregon draw amounts against independently priced candidates."""

from dataclasses import replace
from math import fsum
from pathlib import Path
import unittest

from risk_engine.funding import FundingInputs
from risk_engine.oregon_funding import OregonCandidatePricer, quote_oregon_candidate
from risk_engine.oregon_real_funding import solve_oregon_funding_real
from risk_engine.tax import TaxInputs, TaxTables
from state_policy import FLORIDA_POLICY
from xlsx_read import Workbook


class OregonRealFundingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Read the federal table from the tracked fictional workbook."""
        path = Path(__file__).resolve().parents[1] / 'workbook' / 'retirement-model.xlsm'
        with Workbook(path) as book:
            cells = {cell.coordinate: cell.value for row in book['Tax_Tables'].iter_rows()
                     for cell in row if type(cell.value) in (int, float)}
        cls.tables = TaxTables.from_cells(cells, state_policy=FLORIDA_POLICY)

    def cash(self, ordinary: float, capacity: float, spending: float) -> FundingInputs:
        """Build a traditional draw case that can spend fractional dollars."""
        return FundingInputs(
            cash_income=ordinary, required_spending=spending, hsa_paid=0, opening_tax_payable=0,
            taxable_available=0, traditional_available=capacity, roth_available=0, mandatory=0,
            headroom=0, opening_traditional=capacity, basis_ratio=1, requested_conversion=0,
            order=1, conversion_allowed=False,
        )

    def pricer(self, ordinary: float, cash: FundingInputs, filing: str = 'Single') -> OregonCandidatePricer:
        """Bind the same published federal schedule as the matching workbook filing."""
        spouse = 61 if filing == 'MFJ' else None
        year = self.tables.for_year(2027, 0, 1, filing, 62, spouse or 0)
        return OregonCandidatePricer(
            year=2027, filing_status=filing, federal_tax=year, income=TaxInputs(ordinary),
            primary_age=62, spouse_age=spouse, aca_actual=cash.aca_actual,
            aca_benchmark=cash.aca_benchmark, aca_fpl=cash.aca_fpl,
        )

    def test_first_draw_keeps_the_subcent_solution_before_the_state_cliff(self) -> None:
        """Earlier feasible funding survives Oregon's exemption loss."""
        ordinary = 95_000.00037
        cash = self.cash(ordinary, 12_000.0073, 79_957.25)
        result = solve_oregon_funding_real(self.pricer(ordinary, cash), cash)
        self.assertTrue(result.funded)
        self.assertGreater(result.requested_draw, 4_992.778)
        self.assertLess(result.requested_draw, 4_992.78)
        self.assertEqual(result.requested_draw, result.traditional_draw)
        self.assertEqual(result.tax.oregon.exemption_credit, 263)
        self.assertLess(result.margin, .000001)

    def test_aca_first_feasible_and_best_shortfall_match_a_dense_local_reference(self) -> None:
        """Compare each side of the exact 400% cutoff for Single and Joint."""
        for filing, fpl in (('Single', 17_433), ('MFJ', 21_640)):
            ordinary = 4 * fpl - .4937
            cash = replace(self.cash(ordinary, 1.07543, 0), aca_actual=10_000,
                           aca_benchmark=11_000, aca_fpl=fpl)
            pricer = self.pricer(ordinary, cash, filing)
            draws = sorted({index / 4000 for index in range(4302)} | {4 * fpl - ordinary})
            resources = []
            for draw in draws:
                federal = pricer.federal_tax.evaluate(TaxInputs(ordinary), draw, 0, 0)
                credit = pricer.federal_tax.premium_credit(federal.aca_magi, 10_000, 11_000, fpl)
                tax = quote_oregon_candidate(2027, filing, federal, allowable_aca_credit=credit,
                                             primary_age=62, spouse_age=pricer.spouse_age)
                resources.append(fsum((ordinary, draw, credit, -tax.tax_due)))
            best = max(resources)
            for offset in (-.01, .001):
                with self.subTest(filing=filing, offset=offset):
                    spending = best + offset
                    expected = next((index for index, value in enumerate(resources) if value >= spending),
                                    max(range(len(resources)), key=resources.__getitem__))
                    result = solve_oregon_funding_real(
                        pricer, replace(cash, required_spending=spending), aca_eligible=True,
                    )
                    self.assertEqual(result.funded, offset < 0)
                    self.assertLessEqual(abs(result.requested_draw - draws[expected]), 1 / 4000)
                    self.assertGreater(result.tax.premium_credit, 0)
                    if offset > 0:
                        self.assertEqual(result.tax.federal.aca_magi, 4 * fpl)
                        self.assertAlmostEqual(result.margin, -.001, places=8)

    def test_reject_mismatched_coverage_and_unproved_cash_flows(self) -> None:
        """A real-valued amount adds no admission for gains or conversion."""
        cash = self.cash(75_000, 20_000.321, 80_000)
        pricer = self.pricer(75_000, cash)
        for test_income, test_cash, eligible, label in (
            (pricer.income, replace(cash, aca_fpl=17_433), True, 'ACA'),
            (replace(pricer.income, investment_interest=1), cash, False, 'investment'),
            (pricer.income, replace(cash, taxable_available=1, basis_ratio=.9), False, 'at-par'),
            (pricer.income, replace(cash, requested_conversion=1), False, 'conversion'),
        ):
            with self.subTest(label=label), self.assertRaisesRegex(ValueError, label):
                solve_oregon_funding_real(replace(pricer, income=test_income), test_cash, aca_eligible=eligible)
