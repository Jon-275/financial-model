"""Check the sampled Marketplace-to-Medicare handoff in the common trial."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from inspect import signature
from math import ceil, prod
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from model_plan import _arguments
from oregon_age105_acceptance import reconcile as reconcile_age105
from oregon_dated_settlement import DATED_SCHEDULE, MARKETPLACE_BASIS_ADDRESS
from oregon_market_runner import RECEIPT_SHEET
from oregon_sampled_cpi_common import CAPTURE_CELL
from oregon_sampled_cpi_comparison import BATCH_INPUTS_CELL, _observations
from oregon_shared_live_trial import DETAIL
from oregon_trial_medicare import SHEET as MEDICARE
from oregon_trial_medicare_positive import configure as configure_positive_medicare
from package_macro import package_macro
from risk_engine.funding import FundingInputs
from risk_engine.oregon_actual_paths import MarketYear
from risk_engine.oregon_depleted_medicare import OregonMedicareCash
from risk_engine.oregon_funding import OregonCandidatePricer
from risk_engine.oregon_ira_credit_funding import (
    OregonIraExactCash, OregonIraFundingFacts, solve_oregon_ira_credit_funding,
)
from risk_engine.oregon_positive_ira_medicare import continue_with_positive_ira
from risk_engine.tax import TaxInputs
from test_risk_kansas_variable_cpi import tamper_formula
from test_risk_oregon_sampled_cpi_common import SHEET, fixture, kansas, oregon
from test_risk_oregon_sampled_cpi_comparison import assert_readable_preview
import test_risk_oregon_variable_cpi as variable_cpi
from xlsx_read import Workbook, scan_errors


OPTION = '--test-ordered-oregon-sampled-cpi-medicare'
FUNDED = ('funded', 'deflation', 'clamped', 'single-return')
JOINT_CASES = {
    'joint-funded': (48_000, 37_676.59400608411, 4_895.054560163713, 659.1065394524302, 0, 748.6263238608028),
    'joint-short': (20_000, 14_571.648566247823, 0, 0, 22_356.316540835818, 0),
    'joint-return': (48_000, 37_676.59400608411, 3_853.74682316382, 659.1065394524302, 0, 748.6263238608028),
}


def _add_sampled_ira(entries: dict[str, dict], volatility: float, *, brokerage_risk: bool = False) -> None:
    """Use one volatile holding in the IRA and cash in every other sleeve."""
    entries['Risk_Settings']['B31'] = 1
    assets = entries['Asset_Allocation']
    assets['C6'] = volatility
    for column in 'BCDE':
        equity = column == 'C' or (column == 'B' and brokerage_risk)
        assets.update({f'{column}{row}': int(row == (26 if equity else 29)) for row in range(26, 31)})


def sampled_medicare_fixture(label: str) -> dict[str, dict]:
    """Apply the same three annual price observations to the selected aged plan."""
    if label in JOINT_CASES or label == 'joint-missing':
        entries = fixture('joint')
        ira = JOINT_CASES[label][0] if label in JOINT_CASES else JOINT_CASES['joint-funded'][0]
        entries['Inputs'].update(
            E8=62, E9=62, E10=63, E87=63, E88=64, E53=65, E26=ira, E108=1800, E109=2300, E110=300, E111=150,
        )
        entries['State Details'].update(E23=63, E24=63, E27=1, E28=None if label == 'joint-missing' else 1)
        if label == 'joint-return':
            _add_sampled_ira(entries, .05)
        return entries
    entries = fixture('shortfall' if label in ('depleted', 'missing-coverage') else 'single')
    entries['Inputs'].update(E53=65, E108=1800, E110=300)
    if label in FUNDED or label == 'brokerage-risk':
        entries['Inputs']['E26'] = 35000
    if label in ('deflation', 'clamped'):
        entries['Inputs']['E52'] = 21800
    if label == 'deflation':
        entries['Risk_Trials']['B3'] = 1
    elif label == 'clamped':
        entries['Risk_Settings']['B36'] = .01
    if label in ('single-return', 'brokerage-risk'):
        _add_sampled_ira(entries, .12, brokerage_risk=label == 'brokerage-risk')
    entries['State Details']['E27'] = int(label != 'missing-coverage')
    return entries


def qualification_trial(profile: str, selector: int, *, premium: float = 500) -> dict[str, dict]:
    """Select one outcome from the full seeded Oregon qualification intake."""
    entries = sampled_medicare_fixture(f'{profile}-return')
    entries['Inputs'].update(E53=98, E26=43500, E37=500, E108=premium, E110=0, E112=0)
    if profile == 'joint':
        entries['Inputs'].update(E109=500, E111=0, E113=0)
    entries['Risk_Settings'].update(B29=1000, B30=2026, B36=.05)
    entries['Risk_Trials']['B3'] = selector
    return entries


class OregonSampledMedicareHorizonTests(TestCase):
    @skipUnless(oregon.SOFFICE, 'Calc verifies the second Oregon Medicare year')
    def test_sampled_medicare_continues_through_second_year(self) -> None:
        """Use actual 2029 closing assets and exact dated 2030 tax brackets."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = oregon.build(root / 'build', OPTION)
            cases = (('single-return', 35000, False), ('single-return', 52500, True), ('joint-return', 48000, False))
            with ThreadPoolExecutor(max_workers=2) as executor:
                files = []
                for label, opening, funded in cases:
                    entries = sampled_medicare_fixture(label)
                    entries['Inputs'].update(E53=66, E26=opening)
                    saved = executor.submit(oregon.calculate, source, root, f'{label}-{opening}', entries, compact=False)
                    files.append((label, opening, funded, saved))
                entries = sampled_medicare_fixture('single-return')
                entries['Inputs'].update(E53=66)
                entries['Oregon_Dated_Schedule'] = {'A5': 2040}
                changed = executor.submit(oregon.calculate, source, root, 'changed-schedule', entries, compact=False)
                for label, opening, funded, saved in files:
                    with self.subTest(label=label, opening=opening), Workbook(saved.result()) as book:
                        self.verify_second_medicare(book, funded)
            with Workbook(changed.result()) as book:
                scan_errors(book)
                self.assertEqual(book[MEDICARE]['B21'].value, 'Current')
                self.assertFalse(book['Oregon Medicare 2030']['B3'].value)
                self.assertIsNone(book['Trial_Projection']['BE9'].value)
                self.assertFalse(book[SHEET][CAPTURE_CELL].value)
                self.assertIn(book['Risk_Trials']['G7'].value, ('', None))
                self.assertEqual(book['Risk_Trials']['C7'].value, 0)

    @skipUnless(oregon.SOFFICE, 'Calc verifies the reviewed Oregon Medicare IRA draw')
    def test_seeded_grown_ira_bounds_the_draw_and_not_the_balance(self) -> None:
        """Admit the qualification seed's sixth trial and withhold an unreviewed liquidation."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = oregon.build(root / 'build', OPTION)
            with ThreadPoolExecutor(max_workers=2) as executor:
                jobs = {}
                for name, premium in (('brokerage-funded', 500), ('over-limit-liquidation', 120000)):
                    entries = qualification_trial('single', 6, premium=premium)
                    jobs[name] = executor.submit(oregon.calculate, source, root, name, entries, compact=False)
                for name, job in jobs.items():
                    with self.subTest(name=name), Workbook(job.result()) as book:
                        scan_errors(book)
                        trial = book[MEDICARE]
                        self.assertIs(book[SHEET]['H4'].value, True)
                        self.assertIs(book[SHEET]['P4'].value, True)
                        self.assertIs(trial['B22'].value, True)
                        opening = trial['B23'].value
                        self.assertAlmostEqual(opening, 53100.4460859831, places=6)
                        if name == 'brokerage-funded':
                            self.assertEqual(trial['C27'].value, 0)
                            self.assertEqual(trial['D27'].value, 0)
                            self.assertIs(trial['B40'].value, True)
                            self.assertIs(trial['B20'].value, True)
                            self.assertEqual(book['Trial_Projection']['W8'].value, 0)
                            self.assertEqual(book['Trial_Projection']['B41'].value, 2062)
                        else:
                            self.assertEqual(trial['C27'].value, opening)
                            self.assertIs(trial['B40'].value, False)
                            self.assertIs(trial['B20'].value, False)
                            self.assertIsNone(book['Trial_Projection']['W8'].value)

    @skipUnless(oregon.SOFFICE, 'Calc verifies cent ordering in the Oregon Medicare proof')
    def test_brokerage_only_adjacent_cent_uses_verified_cash_signs(self) -> None:
        """Accept both exact cent cases and withhold one inside calculation roundoff."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = oregon.build(root / 'build', OPTION)
            cases = (
                ('single-134', 'single', 134, True),
                ('joint-805', 'joint', 805, True),
                ('ambiguous-cent', 'single', 134, False),
            )
            with ThreadPoolExecutor(max_workers=2) as executor:
                jobs = {}
                for name, profile, selector, admitted in cases:
                    entries = qualification_trial(profile, selector)
                    if not admitted:
                        # $10,000 indexed at the intake's 1% for three years is
                        # $10,303.01. The formula has no independently separated sign.
                        entries['Inputs']['E108'] = 9500
                        entries['Risk_Settings'].update(B35=.01, B36=.01)
                    jobs[name] = admitted, executor.submit(oregon.calculate, source, root, name, entries, compact=False)
                for name, (admitted, job) in jobs.items():
                    with self.subTest(name=name), Workbook(job.result()) as book:
                        scan_errors(book)
                        trial = book[MEDICARE]
                        self.assertIs(trial['B22'].value, True)
                        self.assertEqual([trial[cell].value for cell in ('C27', 'D27', 'C37', 'D37')], [0, 0, 0, 0])
                        nearest = min(abs(trial[cell].value) for cell in ('C38', 'D38'))
                        self.assertLess(nearest, .00001)
                        self.assertEqual(nearest > .00000002, admitted)
                        self.assertIs(trial['B40'].value, admitted)
                        self.assertIs(trial['B20'].value, admitted)
                        self.assertEqual(book['Trial_Projection']['B41'].value, 2062 if admitted else None)
    @skipUnless(oregon.SOFFICE, 'Calc verifies the batch inputs before any trial is selected')
    def test_batch_inputs_are_checked_without_a_selected_trial(self) -> None:
        """Check the entered batch inputs without exposing trial cash."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = oregon.build(root / 'build', OPTION)
            with Workbook(source) as authored:
                header = '\n'.join(cell.formula or '' for cell in authored[RECEIPT_SHEET].rows[6].values())
                for row in (22, 23, 24, 25, 27, 28):
                    self.assertIn(f"'State Details'!$D${row}:$F${row}", header)
                self.assertIn(f'{DATED_SCHEDULE}!${MARKETPLACE_BASIS_ADDRESS[0]}${MARKETPLACE_BASIS_ADDRESS[1:]}', header)
            cases = {
                'valid-inputs': ({}, True),
                'invalid-seed': ({'Risk_Settings': {'B30': -1}}, False),
                'invalid-basis': ({DATED_SCHEDULE: {MARKETPLACE_BASIS_ADDRESS: 'Unreviewed data'}}, False),
            }
            with ThreadPoolExecutor(max_workers=2) as executor:
                jobs = {}
                for label, (changes, ready) in cases.items():
                    entries = sampled_medicare_fixture('single-return')
                    entries['Inputs'].update(E53=66)
                    entries['Risk_Trials']['B3'] = 0
                    for sheet, values in changes.items():
                        entries.setdefault(sheet, {}).update(values)
                    jobs[label] = ready, executor.submit(oregon.calculate, source, root, label, entries, compact=False)
                for label, (ready, result) in jobs.items():
                    with self.subTest(label=label), Workbook(result.result()) as book:
                        scan_errors(book)
                        self.assertIs(book[SHEET][BATCH_INPUTS_CELL].value, ready)
                        self.assertFalse(book[SHEET][CAPTURE_CELL].value)
                        self.assertEqual(book['Trial_Inputs']['B70'].value, 0)
                        self.assertEqual(book['Risk_Trials']['C7'].value, 0)
                        self.assertIn(book['Risk_Trials']['G7'].value, ('', None))

    @skipUnless(oregon.SOFFICE, 'Calc verifies the complete Oregon Medicare path')
    def test_oregon_age_105_and_first_required_distribution(self) -> None:
        """Carry the same cash and ownership from Medicare enrollment to age 105."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = oregon.build(root / 'build', OPTION)
            entries = sampled_medicare_fixture('single-return')
            entries['Inputs'].update(E53=105, E26=43500, E37=500, E108=500, E110=0, E112=0)
            saved = oregon.calculate(source, root, 'age105', entries, compact=False)
            with Workbook(saved) as book:
                scan_errors(book)
                self.assertEqual(book[MEDICARE]['B21'].value, 'Current')
                self.assertEqual(book['Trial_Inputs']['B70'].value, 44)
                self.assertTrue(book[SHEET][BATCH_INPUTS_CELL].value)
                self.assertTrue(book[SHEET][CAPTURE_CELL].value)
                self.assertEqual(book['Risk_Trials']['C7'].value, 0)
                projection, cash = book['Trial_Projection'], book['Trial_Cash_Flow']
                self.assertEqual(projection['B48'].value, 2069)
                for row in range(9, 49):
                    self.assertEqual(cash[f'AM{row}'].value, 'OK')
                    self.assertAlmostEqual(cash[f'I{row}'].value, projection[f'BE{row - 1}'].value, places=8)
                year_75 = 18
                self.assertGreater(projection[f'BE{year_75 - 1}'].value, 0)
                previous = Fraction(str(projection[f'BE{year_75 - 1}'].value))
                minimum = min(previous, Fraction(ceil(previous * 1000 / 246), 100))
                self.assertEqual(projection[f'T{year_75}'].value, float(minimum))
                self.assertEqual(cash[f'AX{year_75}'].value, 0)
            reconcile_age105(saved)

            entries['Inputs'].update(E8=61, E10=62, E53=104, E87=62, E88=63)
            entries['State Details']['E23'] = 62
            refused = oregon.calculate(source, root, 'younger-owner', entries, compact=False)
            with Workbook(refused) as book:
                scan_errors(book)
                inputs = book['Inputs']
                self.assertEqual(inputs['B53'].value - inputs['B8'].value + 1, 44)
                self.assertEqual(inputs['B70'].value, 0)
                self.assertEqual(book['Trial_Inputs']['B70'].value, 0)
                self.assertFalse(book['Oregon Credit Inputs']['B12'].value)
                self.assertFalse(book[SHEET][BATCH_INPUTS_CELL].value)
                self.assertIsNone(book['Projection']['S18'].value)
                self.assertIsNone(book['Trial_Projection']['S18'].value)

    def verify_second_medicare(self, book: Workbook, funded: bool) -> None:
        """Independently solve and reconcile the actual sampled 2030 closing cash."""
        scan_errors(book)
        self.assertEqual(book['Trial_Inputs']['B70'].value, 5)
        self.assertEqual(book[MEDICARE]['B21'].value, 'Current')
        self.assertEqual(book['Oregon Medicare 2030']['B2'].value, 'Current')
        self.assertEqual(book['Risk_Trials']['C7'].value, 0)
        p, cash, health, market = (book[sheet] for sheet in
                                   ('Trial_Projection', 'Trial_Cash_Flow', 'Trial_Healthcare', 'Market_Paths'))
        self.assertEqual(p['B9'].value, 2030)
        for start, close in (('F9', 'O8'), ('AR9', 'Q8')):
            self.assertAlmostEqual(cash[start].value, cash[close].value, places=8)
        for start, close in (('H9', 'BC8'), ('I9', 'BE8')):
            self.assertAlmostEqual(cash[start].value, p[close].value, places=8)
        self.assertAlmostEqual(health['Y9'].value, p['AK7'].value, places=8)
        reference = variable_cpi.OregonVariableCpiTests()
        reference.setUpClass()
        filing = p['F9'].value
        spouse = 66 if filing == 'MFJ' else 0
        federal = reference.fixture.tables.for_year(2030, market['F7'].value, p['H9'].value, filing, 66, spouse)
        dated = reference.fixture.calendar.for_year(2030, federal_tax=federal)
        pricer = OregonCandidatePricer(
            year=2030, filing_status=filing, federal_tax=federal, income=TaxInputs(0), primary_age=66,
            spouse_age=spouse or None, aca_actual=0, aca_benchmark=0, aca_fpl=0, income_forecast=dated.income_forecast,
        )
        brokerage, traditional, tax, bills = (Fraction(str(cash[ref].value)) for ref in ('H9','I9','F9','D9'))
        inputs = FundingInputs(
            cash_income=0, required_spending=float(bills), hsa_paid=0, opening_tax_payable=float(tax),
            taxable_available=float(brokerage), traditional_available=float(traditional), roth_available=0,
            mandatory=0, headroom=0, opening_traditional=float(traditional), basis_ratio=1,
            requested_conversion=0, order=1, conversion_allowed=False,
        )
        quote = solve_oregon_ira_credit_funding(
            pricer, inputs, OregonIraFundingFacts(
                traditional_owner=book['Trial_Inputs']['B97'].value, primary_year_end_age=66,
                spouse_year_end_age=spouse or None, nonpension_household_income=0,
            ), exact_traditional_capacity=traditional, exact_cash=OregonIraExactCash(brokerage, bills, tax),
        )
        self.assertEqual(quote.funding.funded, funded)
        self.assertEqual(cash['L9'].value, 'Funded' if funded else 'Unfunded')
        for actual, expected in (
            (p['V9'].value, quote.exact_brokerage_draw), (p['W9'].value, quote.exact_traditional_draw),
            (p['AV9'].value, quote.funding.tax.tax_due), (cash['AX9'].value, quote.retirement_credit.credit),
            (p['BE9'].value, (traditional - quote.exact_traditional_draw) * (1 + market['AB10'].value)),
        ):
            self.assertAlmostEqual(actual, float(expected), places=7)


class OregonSampledMedicareStressTests(TestCase):
    @skipUnless(oregon.SOFFICE, 'Calc verifies the named Oregon market paths')
    def test_named_oregon_market_paths_use_actual_retirement_cash(self) -> None:
        """Carry the reviewed draw, longevity and medical rules across the standard selector families."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = oregon.build(root / 'build', OPTION)
            selectors = (2001, 2101, 2201, 2202, 2203, 2204, 2205, 2206, 2207)
            with ThreadPoolExecutor(max_workers=2) as executor:
                jobs = {}
                for code in selectors:
                    entries = sampled_medicare_fixture('single-return')
                    entries['Inputs'].update(E53=66, E26=43500, E37=500, E108=500, E110=0, E112=0)
                    entries['Risk_Settings'].update(B14=-.2, B5=2, B6=.99, B7=.2, B8=.2)
                    entries['Risk_Trials']['B3'] = code
                    jobs[code] = executor.submit(oregon.calculate, source, root, f'stress-{code}', entries, compact=False)
                pair_tape = {}
                for code, job in jobs.items():
                    with self.subTest(code=code), Workbook(job.result()) as book:
                        scan_errors(book)
                        self.assertEqual(book[MEDICARE]['B21'].value, 'Current')
                        self.assertTrue(book[SHEET][CAPTURE_CELL].value)
                        periods = {2203: 39, 2204: 44, 2205: 44}.get(code, 5)
                        self.assertEqual(book['Trial_Inputs']['B70'].value, periods)
                        self.assertEqual(book['Risk_Trials']['C7'].value, 0)
                        projection, cash, paths = (book[name] for name in
                                                   ('Trial_Projection', 'Trial_Cash_Flow', 'Market_Paths'))
                        self.assertEqual(cash[f'AM{periods+4}'].value, 'OK')
                        if code in (2001, 2101):
                            pair_tape[code] = tuple(paths[f'AB{row}'].value for row in range(7, 11))
                            self.assertEqual(paths['AE8'].value > 0, code == 2101)
                        if code in (2201, 2202, 2205):
                            self.assertAlmostEqual(paths['F7'].value, .04 if code == 2201 else .05)
                        if code in (2206, 2207):
                            floor = 18000 if code == 2206 else 25000
                            for row in range(6, 10):
                                self.assertAlmostEqual(book['Trial_Healthcare'][f'P{row}'].value,
                                                       floor * paths[f'I{row+1}'].value, places=7)
                                self.assertAlmostEqual(projection[f'AW{row}'].value,
                                                       500 * paths[f'G{row+1}'].value, places=7)
                self.assertEqual(pair_tape[2001], pair_tape[2101])


class OregonCommonSampledMedicareTests(TestCase):
    def test_the_new_option_keeps_prior_modes_distinct(self) -> None:
        """Keep the prior two-year and fixed-inflation modes independently reproducible."""
        arguments = _arguments((OPTION, 'template.xlsx', 'plan.json'))
        self.assertTrue(arguments.test_ordered_oregon_sampled_cpi_medicare)
        self.assertFalse(arguments.test_ordered_oregon_kansas_live_medicare)
        self.assertFalse(arguments.test_ordered_oregon_sampled_cpi_common)
        with self.assertRaisesRegex(TypeError, 'sampled_prior'):
            signature(configure_positive_medicare).bind(None, None, None, return_check='TRUE()')
        older = _observations(3, sampled_ira=False)
        medicare = _observations(4, sampled_ira=True)
        self.assertIn('ABS(Market_Paths!$F$7-Market_Paths!$F$8)>0.00001', older)
        self.assertIn('Market_Paths!$F$7>=0', older)
        self.assertIn('Market_Paths!$F$7>-1', medicare)

    @skipUnless(oregon.SOFFICE, 'Calc verifies the common sampled spending worksheet')
    def test_paired_sampled_trial_recalculates_living_cut_without_cutting_healthcare(self) -> None:
        """Compare both policies on the same seeded observations and fiscal carry."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            workbook = oregon.build(root / 'build', OPTION)
            for label, budget in (('single-return', 19000), ('joint-return', 31250)):
                with self.subTest(label=label):
                    entries = sampled_medicare_fixture(label)
                    trial = entries['Risk_Trials']['B3']
                    entries['Risk_Settings'].update(B6=.99, B7=.2, B8=.2)
                    fixed = oregon.calculate(workbook, root, f'{label}-fixed', entries, compact=False)
                    entries['Risk_Trials']['B3'] = 1000 + trial
                    flexible = oregon.calculate(workbook, root, f'{label}-flexible', entries, compact=False)
                    with Workbook(fixed) as original, Workbook(flexible) as adverse:
                        self.verify_paired_spending(original, adverse, budget)

    def verify_paired_spending(self, fixed: Workbook, flexible: Workbook, living_budget: int) -> None:
        """Reconcile shared prices, untreated medical costs, and the actual policy choice."""
        for book in (fixed, flexible):
            scan_errors(book)
            self.assertEqual(book[SHEET]['B3'].value, 'Ready')
            self.assertEqual(book[MEDICARE]['B21'].value, 'Current')
            self.assertEqual(book['Risk_Trials']['C7'].value, 0)
            self.assertEqual(book['Inputs']['B37'].value, living_budget)
        before, sampled = fixed['Market_Paths'], flexible['Market_Paths']
        settings = flexible['Risk_Settings']
        trigger, cut, share = (settings[f'B{row}'].value for row in (6, 7, 8))
        projection, plan = flexible['Trial_Projection'], flexible['Projection']
        reductions = []
        for row in (7, 8, 9):
            for column in ('A', 'F', 'G', 'AB'):
                cell = f'{column}{row}'
                self.assertEqual(before[cell].value, sampled[cell].value)
            opening, planned = (sheet[f'BH{row - 2}'].value for sheet in (projection, plan))
            annual = row - 1
            medical = f'P{annual}'
            self.assertEqual(flexible['Trial_Healthcare'][medical].value, fixed['Trial_Healthcare'][medical].value)
            gross = living_budget * sampled[f'G{row}'].value
            expected = gross * cut * share if opening < trigger * planned else 0
            observed = sampled[f'AE{row}'].value
            self.assertAlmostEqual(observed, expected, places=7)
            self.assertAlmostEqual(projection[f'AW{annual}'].value, gross - expected, places=7)
            reductions.append(observed)
        self.assertEqual(reductions[0], 0)
        self.assertTrue(any(value > 0 for value in reductions[1:]))

    def verify_depleted(self, workbook: Workbook) -> None:
        """Match actual prices, prior arrears, Medicare cash and exact zero IRA."""
        reference = variable_cpi.OregonVariableCpiTests()
        reference.setUpClass()
        household, _ = reference.fixture.plan('Single')
        household = replace(household, opening_brokerage=Decimal('100.0125'), opening_ira=Decimal(200))
        observations = tuple(
            MarketYear(year, workbook['Market_Paths'][f'F{row}'].value, (0., 0., 0., 0.))
            for row, year in enumerate((2027, 2028, 2029), 7)
        )
        self.assertEqual(len({item.inflation for item in observations}), 3)
        history = reference.settle(household, observations[:2])
        self.assertEqual(history[-1].closing_ira, 0)
        price = prod(1 + Fraction(row.inflation) for row in observations)
        medical = 2200 * price
        bills = history[-1].unpaid_spending + (19000 + 2200) * price
        self.assertEqual(workbook[SHEET]['B3'].value, 'Ready')
        self.assertTrue(workbook[MEDICARE]['B20'].value)
        self.assertEqual(workbook[MEDICARE]['B21'].value, 'Current')
        self.assertEqual(workbook['Trial_Inputs']['B70'].value, 4)
        self.assertEqual(workbook['Trial_Cash_Flow']['L8'].value, 'Unfunded')
        self.assertEqual(workbook['Trial_Cash_Flow']['AM8'].value, 'OK')
        self.assertEqual(workbook['Trial_Healthcare']['D8'].value, 'Medicare')
        self.assertEqual(workbook['Risk_Trials']['C7'].value, 0)
        self.assertEqual(workbook['Funding_Path_Data']['C7'].value, 0)
        self.assertNotEqual(workbook['Market_Paths']['AL3'].value, 'OK')
        self.assertEqual(workbook[DETAIL]['B3'].value, 'Ready')
        for row, year in ((6, 2027), (7, 2028)):
            self.assertEqual(workbook[DETAIL][f'A{row}'].value, year)
            self.assertEqual(workbook[DETAIL][f'D{row}'].value, workbook['Trial_Cash_Flow'][f'L{row}'].value)
            self.assertEqual(workbook[DETAIL][f'E{row}'].value, workbook['Trial_Projection'][f'V{row}'].value)
        amounts = {
            (MEDICARE, 'B4'): price,
            ('Trial_Projection', 'V8'): 0,
            ('Trial_Projection', 'W8'): 0,
            ('Trial_Projection', 'BE8'): 0,
            ('Trial_Cash_Flow', 'AX8'): 0,
            ('Trial_Cash_Flow', 'AR8'): history[-1].unpaid_spending,
            ('Trial_Cash_Flow', 'Q8'): bills,
            ('Trial_Healthcare', 'P8'): medical,
        }
        for (name, address), expected in amounts.items():
            self.assertAlmostEqual(workbook[name][address].value, float(expected), places=7, msg=f'{name}!{address}')

    def verify_positive(self, workbook: Workbook, label: str) -> None:
        """Independently settle the sampled year using the carried taxable IRA."""
        reference = variable_cpi.OregonVariableCpiTests()
        reference.setUpClass()
        household, _ = reference.fixture.plan('Single')
        household = replace(
            household, opening_brokerage=Decimal('100.0125'),
            opening_ira=Decimal(35000 if label in FUNDED else 15000),
        )
        if label in ('deflation', 'clamped'):
            household = replace(
                household, dated_cash=tuple(replace(row, ordinary=Decimal(21800)) for row in household.dated_cash),
            )
        paths = workbook['Market_Paths']
        observations = tuple(
            MarketYear(year, paths[f'F{row}'].value, tuple(paths[f'{key}{row}'].value for key in ('AA','AB','AC','AD')))
            for row, year in enumerate((2027, 2028, 2029), 7)
        )
        if label == 'clamped':
            self.assertEqual(tuple(item.inflation for item in observations[:2]), (.01, .01))
        if label == 'deflation':
            self.assertTrue(all(item.inflation < 0 for item in observations[:2]))
        if label == 'single-return':
            self.assert_sampled_ira(workbook, .12)
        else:
            # These scenarios use cash holdings, so fixed and observed IRA returns are both zero.
            self.assertEqual(tuple(item.returns[1] for item in observations), (0, 0, 0))
        costs = OregonMedicareCash(12, Decimal(19000), Decimal(1800), Decimal(400))
        result = continue_with_positive_ira(
            household, observations, costs, tables=reference.fixture.tables,
            calendar=reference.fixture.calendar, sampled=True,
        )
        annual = result.annual
        funded = label in FUNDED
        self.assertTrue(workbook[MEDICARE]['B20'].value)
        self.assertEqual(workbook[MEDICARE]['B21'].value, 'Current')
        self.assertEqual(annual.funding.funded, funded)
        self.assertEqual(workbook['Trial_Cash_Flow']['L8'].value, 'Funded' if funded else 'Unfunded')
        self.assertEqual(workbook['Risk_Trials']['C7'].value, 0)
        self.assertNotEqual(paths['AL3'].value, 'OK')
        self.assertGreater(result.traditional_draw, 0)
        if funded:
            self.assertLess(workbook[MEDICARE]['D38'].value, 0)
            self.assertGreater(annual.closing_ira, 0)
        else:
            self.assertGreater(annual.retirement_credit.credit, 0)
            self.assertGreater(annual.unpaid_spending, 0)
            self.assertEqual(workbook['Trial_Projection']['BE8'].value, 0)
        amounts = {
            (MEDICARE, 'B4'): result.price,
            ('Trial_Projection', 'BE7'): result.history[-1].closing_ira,
            ('Trial_Projection', 'V8'): result.brokerage_draw,
            ('Trial_Projection', 'W8'): result.traditional_draw,
            ('Trial_Projection', 'AV8'): annual.funding.tax.tax_due,
            ('Trial_Projection', 'BE8'): annual.closing_ira,
            ('Trial_Cash_Flow', 'AX8'): annual.retirement_credit.credit,
            ('Trial_Cash_Flow', 'P8'): annual.spending_paid,
            ('Trial_Cash_Flow', 'Q8'): annual.unpaid_spending,
            ('Trial_Healthcare', 'P8'): result.medical,
            ('Trial_Healthcare', 'Y8'): result.lookback_magi,
        }
        for (name, address), expected in amounts.items():
            self.assertAlmostEqual(workbook[name][address].value, float(expected), places=7, msg=f'{name}!{address}')

    def verify_joint(self, workbook: Workbook, label: str) -> None:
        """Match saved Joint cells to the independent dated Medicare forecast."""
        _, draw, closing, credit, unpaid, tax = JOINT_CASES[label]
        self.assertEqual(workbook['Trial_Projection']['F8'].value, 'MFJ')
        self.assertEqual(workbook['Trial_Inputs']['B97'].value, 2)
        self.assertTrue(workbook[MEDICARE]['B20'].value)
        self.assertEqual(workbook[MEDICARE]['B21'].value, 'Current')
        self.assertEqual(workbook['Trial_Cash_Flow']['L8'].value, 'Funded' if closing else 'Unfunded')
        self.assertEqual(workbook['Risk_Trials']['C7'].value, 0)
        self.assertNotEqual(workbook['Market_Paths']['AL3'].value, 'OK')
        if label == 'joint-return':
            self.assert_sampled_ira(workbook, .05)
        healthcare = workbook['Trial_Healthcare']
        self.assertEqual(tuple(healthcare[address].value for address in ('D8','E8','W8','X8','Z8')),
                         ('Medicare','Medicare',1,1,'MFJ'))
        amounts = {
            ('Trial_Healthcare', 'P8'): 4693.359455573963,
            ('Trial_Healthcare', 'Y8'): 35141.52167535221,
            ('Trial_Projection', 'AL8'): 37119.4061947869,
            ('Trial_Projection', 'W8'): draw, ('Trial_Projection', 'BE8'): closing,
            ('Trial_Projection', 'AV8'): tax, ('Trial_Cash_Flow', 'AX8'): credit, ('Trial_Cash_Flow', 'Q8'): unpaid,
        }
        for (name, address), expected in amounts.items():
            self.assertAlmostEqual(workbook[name][address].value, expected, places=7, msg=f'{name}!{address}')

    def assert_sampled_ira(self, workbook: Workbook, volatility: float) -> None:
        """Anchor the observed return tape in the same seeded, isolated IRA asset."""
        self.assertEqual(workbook['Asset_Allocation']['C6'].value, volatility)
        self.assertEqual(workbook['Asset_Allocation']['B29'].value, 1)
        self.assertEqual(workbook['Risk_Settings']['B31'].value, 1)
        paths = workbook['Market_Paths']
        self.assertTrue(all(paths[f'AA{row}'].value == 0 for row in (7,8,9)))
        self.assertLess(paths['AB7'].value, 0)
        self.assertGreater(paths['AB8'].value, 0)
        self.assertLess(paths['AB9'].value, 0)

    @skipUnless(oregon.SOFFICE, 'Calc verifies the sampled Medicare worksheet')
    def test_common_selected_cash_handoff_and_refusals(self) -> None:
        """Verify both IRA outcomes, guarded inputs and neighboring Kansas."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            workbook = oregon.build(root / 'build', OPTION)
            assert_readable_preview(self, workbook, SHEET)
            assert_readable_preview(self, workbook, MEDICARE, ('40', '32', '24', '24', '36'))
            with Workbook(workbook) as authored:
                detail = authored[MEDICARE]
                for column, rows in (('A', range(4, 18)), ('E', range(25, 39))):
                    self.assertTrue(all(detail[f'{column}{row}'].value for row in rows))
                self.assertEqual(detail['A11'].value, 'Brokerage withdrawal')
                self.assertEqual(detail['E27'].value, 'IRA withdrawal')
            with self.assertRaisesRegex(ValueError, 'macro-free'):
                package_macro(workbook, root / 'refused.xlsm', state_filing_preflight=True)
            labels = ('depleted', 'positive', *FUNDED, 'missing-coverage',
                      *JOINT_CASES, 'joint-missing', 'brokerage-risk')
            selections = {label: sampled_medicare_fixture(label) for label in labels}
            selections['kansas'] = kansas.fixture(kansas.SINGLE)
            selections['bad-reconciliation'] = sampled_medicare_fixture('depleted')
            corrupted = root / 'corrupted.xlsx'
            tamper_formula(workbook, corrupted, 'Trial_Cash_Flow', 'AX8', '1')
            with ThreadPoolExecutor(max_workers=2) as pool:
                jobs = {label: pool.submit(oregon.calculate, corrupted if label == 'bad-reconciliation' else workbook,
                                           root, label, edits, compact=False)
                        for label, edits in selections.items()}
                for label, job in jobs.items():
                    with self.subTest(label=label), Workbook(job.result()) as saved:
                        scan_errors(saved)
                        editor = 'ordered-catalog-private-oregon-sampled-cpi-medicare-v1'
                        self.assertEqual(saved['Inputs']['J1'].value, editor)
                        self.assertEqual(saved['State Details']['H1'].value, editor)
                        self.assertEqual(saved['Risk_Data']['Z2'].value, f'retirement-risk-{editor}')
                        if label == 'depleted':
                            self.verify_depleted(saved)
                        elif label == 'positive' or label in FUNDED:
                            self.verify_positive(saved, label)
                        elif label in JOINT_CASES:
                            self.verify_joint(saved, label)
                        elif label == 'kansas':
                            tables, _ = kansas.references()
                            kansas.check_settlement(self, saved, tables, kansas.SINGLE)
                            self.assertIsNone(saved['Trial_Cash_Flow']['AX8'].value)
                        else:
                            self.assertFalse(saved[MEDICARE]['B20'].value)
                            if label == 'bad-reconciliation':
                                self.assertEqual(saved[MEDICARE]['B2'].value, 'Current')
                                self.assertEqual(saved[MEDICARE]['B21'].value, 'Review the complete 2029 funding and cash proof')
                            else:
                                self.assertIsNone(saved['Trial_Projection']['V8'].value)
                            self.assertEqual(saved['Risk_Trials']['C7'].value, 0)
                            self.assertNotEqual(saved[DETAIL]['B3'].value, 'Ready')
                            self.assertIsNone(saved[DETAIL]['E6'].value)
                            self.assertIsNone(saved[DETAIL]['E7'].value)
                            if label == 'brokerage-risk':
                                self.assertNotEqual(saved[SHEET]['B3'].value, 'Ready')
