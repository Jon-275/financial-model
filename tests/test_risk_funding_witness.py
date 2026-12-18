"""Reprice the fictional age-121 draw that survived a closing-balance check.

The two requests are those a trace observed before brokerage income followed the sale (H2).
Since H2 the interest and dividends are those of what each sale leaves invested, so every
figure priced with a sale moved: the solved draws, their brokerage draws, the margins at the
observed requests and the witness margin. Each moved figure is derived again here from the
brokerage reference (``tests/reference/brokerage.py``): the reference prices the year's sale,
and the year is then taxed with the reference's interest and dividends held fixed, as before
H2. A draw that sells nothing keeps the year's own income, unchanged by H2.
"""

from dataclasses import replace
from fractions import Fraction
import unittest

from brokerage_reference_check import reference
from funding_selection_witness import earlier_feasible_draw
from risk_engine.allocation import plain_draws
from funding_s3 import _FundingSearch, solve_funding
from risk_engine.funding import FundingInputs
from risk_engine.quote import quote_cash, quote_facts
from risk_engine.tax import TaxInputs, TaxTables, YearTax


PRIOR_REQUEST = 3_991_289.26141221     # observed before H2; H2 solves this year to 3,942,746.09
CURRENT_REQUEST = 3_761_432.87464338   # observed before H2; H2 solves this year to 3,716,804.78
CURRENT_RETURN = .228424543484169
PRIOR_INCOME = TaxInputs(0, qualified_dividends=3_544_583.8795466814,
                         investment_interest=6_288_777.850808628, social_security=793_684.1431848888)
CURRENT_INCOME = TaxInputs(0, qualified_dividends=3_425_146.5728798574,
                           investment_interest=6_076_872.951883618, social_security=793_684.1431848888)
CURRENT_CASH = FundingInputs(
    cash_income=793_684.1431848888, required_spending=1_244_353.8733681329,
    hsa_paid=0, opening_tax_payable=0, taxable_available=315_681_711.78616196,
    traditional_available=14_935.104862580854, roth_available=94_323_005.41748668,
    mandatory=7_467.552431290427, headroom=0, opening_traditional=14_935.104862580854,
    basis_ratio=.5602285604961862, requested_conversion=0, order=1, conversion_allowed=False,
)
PRIOR_CASH = replace(
    CURRENT_CASH, taxable_available=326_689_758.4835651, traditional_available=13_618.680722342619,
    roth_available=87_815_041.54822695, mandatory=6_809.340361171309,
    opening_traditional=13_618.680722342619, basis_ratio=.48684212438049773,
)


def fixture_tax() -> YearTax:
    """Use the frozen tables and age/year index from the independent reference."""
    cells = {
        'B44': .01, 'B45': 1_000_000, 'B50': .062, 'B52': .0145, 'B53': .009, 'B54': 250_000,
        'B74': .038, 'B75': 250_000, 'B82': .5, 'B83': .26, 'B84': .28, 'B135': 32_000,
        'B136': 44_000, 'B137': .5, 'B138': .85, 'B190': 3_000, 'B192': 504_411,
        'B194': 2_500, 'B195': 6, 'B219': 1, 'B231': 33_200, 'B233': 1_700,
        'B235': 144_700, 'B237': 1_031_900, 'B239': 252_500, 'B240': 192_300,
        'B241': 11_800, 'B243': 316, 'B244': 158, 'B251': .014,
    }
    brackets = (
        (6, (0, 25_600, 104_050, 218_250, 416_650, 529_100, 793_650),
         (.10, .02, .10, .02, .08, .03, .02)),
        (17, (0, 102_100, 633_600), (0, .15, .05)),
        (30, (0, 22_912, 54_314, 85_722, 118_996, 150_394, 768_218, 921_854, 1_536_426),
         (.01, .01, .02, .02, .02, .013, .01, .01, .01)),
    )
    for start, floors, slopes in brackets:
        for row, (floor, slope) in enumerate(zip(floors, slopes, strict=True), start):
            cells[f'E{row}'], cells[f'D{row}'] = floor, slope
    bands = (
        (1, 1.33, .0215, .0215), (1.33, 1.5, .0323, .043), (1.5, 2, .043, .0678),
        (2, 2.5, .0678, .0866), (2.5, 3, .0866, .1022), (3, 4, .1022, .1022),
    )
    for row, band in enumerate(bands, 221):
        cells.update({f'{col}{row}': amount for col, amount in zip('ABCD', band, strict=True)})
    return TaxTables.from_cells(cells).for_year(
        2147, .025, 19.8421035796222, filing_status='MFJ', primary_age=121, spouse_age=121,
    )


def from_reference(tax: YearTax, income: TaxInputs, cash: FundingInputs, draw: float) -> tuple[float, float]:
    """Price a draw the way the year was priced before H2, with the reference's income of what is kept.

    Returns the cash margin so derived and the engine's own. The reference prices the
    brokerage sale exactly; its interest and dividends are then held fixed in the tax, as
    every amount was before H2.
    """
    facts = quote_facts(tax, income, cash)
    brokerage, traditional, roth, conversion = plain_draws(facts.allocation, draw, False)
    value = Fraction(cash.taxable_available)
    sold = reference().year(value=value, basis=value * Fraction(cash.basis_ratio), sale=Fraction(brokerage),
                            interest_yield=Fraction(income.investment_interest) / value,
                            dividend_yield=Fraction(income.qualified_dividends) / value, total_return=0)
    kept = replace(income, investment_interest=float(sold.interest), qualified_dividends=float(sold.dividends))
    owed = tax.cash_tax_and_income(kept, traditional, conversion, brokerage * (1.0 - cash.basis_ratio))[0]
    before_tax = cash.cash_income + (brokerage + traditional + roth) - cash.required_spending + cash.hsa_paid
    return before_tax - cash.opening_tax_payable - owed, float(quote_cash(facts, draw, False).margin)


class FundingWitnessTests(unittest.TestCase):
    def test_stale_draw_can_balance_and_still_have_a_smaller_funded_quote(self) -> None:
        """Price both observed requests using each path's own independent inputs."""
        tax = fixture_tax()
        prior = _FundingSearch(tax, PRIOR_INCOME, PRIOR_CASH)
        current = _FundingSearch(tax, CURRENT_INCOME, CURRENT_CASH)
        self.assertFalse(prior.aca or prior.conversion or current.aca or current.conversion)
        # H2 movement: the solved draws and their brokerage draws (before H2: 3,991,289.26141221
        # with 3,984,479.921051042, and 3,761,432.87464338 with 3,753,965.32221208).
        solved = []
        for search, observed, brokerage in ((prior, 3_942_746.086505757, 3_935_936.746144586),
                                            (current, 3_716_804.779107591, 3_709_337.2266763006)):
            result = search.solve(exact=False)
            self.assertEqual(result.status, 'Funded')
            self.assertAlmostEqual(result.requested_draw, observed, places=6)
            self.assertAlmostEqual(result.taxable_draw, brokerage, places=6)
            solved.append(result.requested_draw)

        brokerage, traditional, roth, conversion = current._draws(PRIOR_REQUEST, False)
        self.assertAlmostEqual(brokerage, 3_983_821.70898092, places=6)
        self.assertAlmostEqual(traditional, 7_467.55243129, places=6)
        self.assertEqual((roth, conversion), (0, 0))
        # The Mac trace's projection check passes with its cached deposit.
        native_close = (315_681_711.786163 - brokerage + 3.47848981618881e-7) * (1 + CURRENT_RETURN)
        self.assertAlmostEqual(native_close, 382_897_338.323041, delta=.01)

        # H2 movement: the margins at the observed requests (before H2: 0, -195,532.17576512,
        # 200,440.86300932, 0 and -0.00872003). Each observed request now pays more than it needs.
        self.assertAlmostEqual(prior._quote(PRIOR_REQUEST, False)[0], 41_803.56954004, places=6)
        self.assertAlmostEqual(prior._quote(CURRENT_REQUEST, False)[0], -156_140.16749284, places=6)
        self.assertAlmostEqual(current._quote(PRIOR_REQUEST, False)[0], 242_237.52685127, places=6)
        self.assertAlmostEqual(current._quote(CURRENT_REQUEST, False)[0], 39_385.10257476, places=6)
        self.assertAlmostEqual(current._quote(CURRENT_REQUEST - .01, False)[0], 39_385.09374958, places=6)
        # The solved draws balance, and a cent less is short.
        self.assertAlmostEqual(prior._quote(solved[0], False)[0], 0, places=6)
        self.assertAlmostEqual(current._quote(solved[1], False)[0], 0, places=6)
        self.assertAlmostEqual(current._quote(solved[1] - .01, False)[0], -.00882485, places=6)

        # Each figure follows from the reference's income for that draw's sale; a draw that
        # sells nothing keeps the year's own income, bit for bit.
        for income, cash, draws in ((PRIOR_INCOME, PRIOR_CASH, (PRIOR_REQUEST, CURRENT_REQUEST, solved[0])),
                                    (CURRENT_INCOME, CURRENT_CASH, (PRIOR_REQUEST, CURRENT_REQUEST,
                                                                    CURRENT_REQUEST - .01, *solved[1:],
                                                                    solved[1] - .01))):
            for draw in draws:
                derived, engine = from_reference(tax, income, cash, draw)
                self.assertAlmostEqual(engine, derived, places=6, msg=draw)
            for draw in (0.0, cash.mandatory):
                derived, engine = from_reference(tax, income, cash, draw)
                self.assertEqual(engine.hex(), derived.hex(), draw)

        def margin(draw: float) -> float:
            """Reprice from trial 7 and keep its no-conversion branch fixed."""
            return current._quote(draw, False)[0]

        witness = earlier_feasible_draw(PRIOR_REQUEST, margin)
        self.assertIsNotNone(witness)
        assert witness is not None
        self.assertAlmostEqual(witness[0], PRIOR_REQUEST - .01, places=8)
        # H2 movement: before H2 the witness margin was 200,440.85428906.
        self.assertAlmostEqual(witness[1], 242_237.51802609, places=6)
        # H2 movement: before H2 the observed current request was the solved draw and had no
        # earlier feasible draw; now the solved draw is the one with none.
        self.assertIsNotNone(earlier_feasible_draw(CURRENT_REQUEST, margin))
        self.assertIsNone(earlier_feasible_draw(solved[1], margin))

    def test_witness_keeps_the_constrained_conversion_policy(self) -> None:
        """An easier quote in a different mode is not a valid selection witness."""
        cash = replace(CURRENT_CASH, requested_conversion=5_000, conversion_allowed=True)
        tax = fixture_tax()
        expected = solve_funding(tax, CURRENT_INCOME, cash)
        search = _FundingSearch(tax, CURRENT_INCOME, cash)
        self.assertEqual(expected.status, 'Funded')
        self.assertEqual(expected.conversion, 5_000)
        self.assertIsNone(earlier_feasible_draw(expected.requested_draw, lambda draw: search._quote(draw, True)[0]))
        self.assertIsNotNone(earlier_feasible_draw(expected.requested_draw, lambda draw: search._quote(draw, False)[0]))

    def test_witness_preserves_zero_near_cent_cliff_and_unfunded_cases(self) -> None:
        """Absence of a witness does not resolve a financially different case."""
        tax = fixture_tax()
        zero = _FundingSearch(tax, CURRENT_INCOME, replace(CURRENT_CASH, cash_income=10_000_000))
        funded = zero.solve(exact=False)
        self.assertEqual((funded.status, funded.requested_draw), ('Funded', 0))
        self.assertEqual(funded.traditional_draw, CURRENT_CASH.mandatory)
        self.assertGreater(funded.margin, 0)
        self.assertIsNone(earlier_feasible_draw(funded.requested_draw, lambda draw: zero._quote(draw, False)[0]))
        self.assertIsNone(earlier_feasible_draw(.004, lambda _: 250))
        self.assertIsNone(earlier_feasible_draw(10, lambda _: .004))
        self.assertIsNone(earlier_feasible_draw(10, lambda _: float('nan')))
        self.assertIsNone(earlier_feasible_draw(100, lambda draw: 20 if draw >= 100 else -3))
        search = _FundingSearch(tax, CURRENT_INCOME, replace(CURRENT_CASH, required_spending=1e9))
        result = search.solve(exact=False)
        self.assertEqual(result.status, 'Unfunded')
        self.assertIsNone(earlier_feasible_draw(result.requested_draw, lambda draw: search._quote(draw, False)[0]))
