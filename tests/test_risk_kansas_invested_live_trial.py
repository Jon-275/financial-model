"""Reconcile signed Kansas investment trials and verify that broken paths stop."""

from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
from typing import NamedTuple
import unittest

from kansas_native_acceptance import references
from model_plan import _arguments
from package_macro import package_macro
from risk_engine.funding import FundingInputs, solve_funding
from risk_engine.native_paths import MarketPath, NativeReturnModel
from risk_engine.paths import Guardrail, RiskInputs
from risk_engine.scenario import ScenarioError, load_scenario
from risk_engine.tax import KansasTaxInputs, TaxTables
from test_risk_kansas_dated_settlement import ROOT, SOFFICE
from test_risk_kansas_positive_brokerage import ALLOCATION, DIVIDENDS, FEE, INTEREST
from test_risk_kansas_signed_brokerage import RETIRED_JOINT, RETIRED_SINGLE
from test_risk_kansas_social_security import published_inclusion
from test_risk_kansas_standard_stresses import IDENTITY, MEANS, MIX, SETTINGS, VOLATILITIES
from test_risk_kansas_variable_cpi import tamper_formula
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook


FLAG = '--test-kansas-invested-live-trial'
SCHEMA = 'workbook-kansas-invested-live-trial-v1'
INVESTMENTS = {**ALLOCATION, 'B6': .18, 'C6': .25}
RISK = {**SETTINGS, 'B29': 5, 'B32': 1, 'B33': .015, 'B34': .5, 'B35': -.02, 'B36': .10}
SINGLE = {**RETIRED_SINGLE, 'D25': 250_000, 'D51': 270_000}
JOINT = {**RETIRED_JOINT, 'D25': 250_000, 'D51': 270_000}
ACTIVE = {
    'single-variable': (SINGLE, 4, RISK),
    'joint-flexible': (JOINT, 1004, RISK),
    'single-fixed-cpi': (SINGLE, 4, {**RISK, 'B32': 0}),
}
CORRUPTED = {
    'bad-year': ('Market_Paths', 'A8', '2037'),
    'bad-return': ('Market_Paths', 'AA8', '-1'),
    'bad-index': ('Market_Paths', 'J8', '1.5'),
    'bad-carry': ('Trial_Projection', 'BW6', '100000'),
}


class Settlement(NamedTuple):
    """Independent results for one fiscal year."""

    projection: dict[str, float]
    market: dict[str, float]
    closing_portfolio: float
    medical: float
    surcharge: float
    unpaid: float


class LegacyMedicare(NamedTuple):
    """The workbook's published input tables for its legacy Medicare estimate."""

    single: tuple[float, ...]
    joint: tuple[float, ...]
    charges: tuple[float, ...]

    def surcharge(self, *, magi: float, index: float, single: bool, age: int, spouse: int) -> float:
        """Apply the active profile's indexed lookback tier to eligible beneficiaries."""
        floor = self.single if single else self.joint
        tier = max(0, bisect_right(floor, magi / index) - 1)
        return self.charges[tier] * index * (int(age >= 65) + int(spouse >= 65))


def _fee_adjusted(rate: float) -> float:
    """Apply one annual investment fee to the gross return."""
    return (1 + rate) * (1 - FEE) - 1


def _seeded_market(inputs: dict, code: int, settings: dict) -> MarketPath:
    """Construct seeded annual returns and inflation using the independent market stream."""
    ages = tuple(range(inputs['D8'] + 1, inputs['D53'] + 1))
    retirement = inputs['D10']
    model = NativeReturnModel(RiskInputs((.18, *MEANS[1:]), (.25, *VOLATILITIES[1:]), IDENTITY, MIX, MIX))
    cpi = inputs['D14']
    if code == 0:
        return MarketPath(model.baseline_path(ages, retirement), (cpi,) * len(ages))
    return model.market_path(ages, retirement, settings['B30'], (code - 1) % 1000, settings['B31'], settings['B9'],
                             inflation=cpi, vary_inflation=settings['B32'] == 1, inflation_sd=settings['B33'],
                             persistence=settings['B34'], lower=settings['B35'], upper=settings['B36'])


def kansas_standard_deduction(age: float, spouse: float, *, single: bool) -> int:
    """Calculate the Kansas standard deduction from the ages in this tax year."""
    if single:
        return 12_765 + 850 * (age >= 65)
    return 26_560 + 700 * ((age >= 65) + (spouse >= 65))


def reference(tables: TaxTables, inputs: dict, code: int, settings: dict, baseline: list[Settlement] | None = None,
              *, path: MarketPath | None = None, divisors: dict[int, float] | None = None,
              medicare: LegacyMedicare | None = None) -> list[Settlement]:
    """Reprice market returns, invested basis and Schedule D carry without reading Excel."""
    path = path or _seeded_market(inputs, code, settings)
    price, unpaid, benefit_index = 1., 0., 0.
    medical_floor = {2206: 18_000, 2207: 25_000}.get(code, 0)
    flexible = 1001 <= code <= 2000 or 2101 <= code <= 2113
    balance, basis, tradition, carry = (inputs[key] for key in ('D25', 'D51', 'D26', 'D127'))
    single = inputs['D137'] == 'Single'
    filing = 'Single' if single else 'MFJ'
    output = []
    for step, (rates, cpi) in enumerate(zip(path.returns, path.inflation, strict=True), 1):
        year, age = 2026 + step, inputs['D8'] + step
        spouse = 0 if single else inputs['D9'] + step
        price *= 1 + cpi
        pension, exempt = ((inputs['D52'] * price, inputs['D149'] * price)
                           if inputs['D87'] <= age <= inputs['D88'] else (0., 0.))
        budget = inputs['D37'] * price
        benefit = 0.
        if inputs['D44'] and age >= inputs['D45']:
            benefit_index = max(benefit_index, price)
            benefit = inputs['D44'] * benefit_index
        lookback = output[step - 3].projection['AK'] if step >= 3 else 0.
        surcharge = medicare.surcharge(magi=lookback, index=price, single=single, age=age, spouse=spouse) if medicare else 0.
        medical = max(0., medical_floor * (1 + inputs['B132']) ** step - surcharge)
        interest, dividends = balance * INTEREST, balance * DIVIDENDS
        assumptions = KansasTaxInputs(
            ordinary_income=pension, social_security=benefit, investment_interest=interest, qualified_dividends=dividends,
            opening_federal_loss=carry, full_year_kansas_resident=True, standard_deduction=True,
            matches_federal_capital_basis=True, unsupported_items=(),
            federal_taxable_kansas_exempt_retirement=exempt, federal_taxable_us_obligation_interest=0,
            federal_exempt_non_kansas_municipal_interest=0, federal_excluded_kpers_contributions=0,
        )
        market_net, ira_net = map(_fee_adjusted, rates[:2])
        cut = 0.
        if flexible and baseline is not None:
            base_balance = baseline[step - 2].closing_portfolio if step > 1 else inputs['D25'] + inputs['D26']
            cut = Guardrail(settings['B6'], settings['B7'], settings['B8']).reduction(
                True, balance + tradition, base_balance, budget)
        fiscal = tables.for_year(year, path.inflation[0], price, filing, age, spouse)
        ratio = basis / balance if balance else 0.
        owner_age = spouse if inputs['D97'] == 2 else age
        rmd = 0.
        if owner_age >= max(72, inputs['D67']):
            if divisors is None:
                raise ValueError('The fictional retired owner needs an approved RMD divisor.')
            rmd = tradition / divisors[owner_age]
        cash = FundingInputs(pension + benefit, budget - cut + medical + surcharge + unpaid, 0, 0, balance, tradition, 0,
                             rmd, 0, tradition, ratio, 0, 1, False)
        settled = solve_funding(fiscal, assumptions, cash)
        unpaid = max(0., -settled.margin)
        draw = settled.taxable_draw
        removed = draw * ratio
        gain = draw - removed
        schedule_d = gain - carry
        capital = max(-3000., schedule_d)
        prior_income = pension + interest + dividends
        provisional = prior_income + settled.traditional_draw + capital
        inclusion = published_inclusion(benefit, provisional, single=single) if benefit else 0.
        agi = provisional + inclusion
        claimed = max(0., -capital)
        used_loss = min(claimed, max(0., agi - fiscal.federal_deduction + claimed))
        carry = max(0., -schedule_d - used_loss)
        deduction = kansas_standard_deduction(age, spouse, single=single)
        taxable = max(0., agi - inclusion - exempt - deduction)
        band = 23_000 if single else 46_000
        state_tax = .052 * min(taxable, band) + .0558 * max(0., taxable - band)
        deposit = max(0., settled.margin)
        reinvested = deposit + (balance - draw) * (INTEREST + DIVIDENDS)
        balance = (balance - draw + deposit) * (1 + market_net)
        basis = basis - removed + reinvested if balance > 0 else 0.
        tradition = (tradition - settled.traditional_draw) * (1 + ira_net)
        output.append(Settlement(
            {'B': year, 'C': age, 'D': spouse, 'H': price, 'N': benefit, 'O': pension, 'S': rmd,
             'V': draw, 'W': settled.traditional_draw, 'AC': interest, 'AE': gain, 'AF': dividends,
             'AH': provisional + benefit/2, 'AI': inclusion, 'AK': agi, 'AS': taxable, 'AT': state_tax, 'AV': settled.tax.total_tax,
             'BC': balance, 'BD': basis, 'BE': tradition, 'BH': balance + tradition,
             'BV': capital, 'BW': carry, 'BY': 0., 'CE': removed, 'CF': reinvested},
            {'A': year, 'F': cpi, 'G': price, 'J': price, 'AA': market_net, 'AB': ira_net, 'AE': cut},
            balance + tradition, medical, surcharge, unpaid,
        ))
    return output


def stage(workbook: Path, target: Path, inputs: dict, code: int, settings: dict) -> None:
    """Create an isolated fictional trial without saving over the authoring package."""
    prepare_xlsx(workbook, target, {'Inputs': inputs, 'Risk_Settings': settings,
                                   'Risk_Trials': {'B3': code}, 'Asset_Allocation': INVESTMENTS}, compact=True)


def check_active(unit: unittest.TestCase, book: Workbook, tables: TaxTables,
                 inputs: dict, code: int, settings: dict) -> None:
    """Check all active rows and the published preview's suppression of saved results."""
    unit.assertEqual(book['Tax_Tables']['B266'].value, SCHEMA)
    unit.assertEqual(book['Risk_Data']['Z2'].value, SCHEMA)
    unit.assertEqual(book['Trial_Inputs']['B70'].value, 4)
    unit.assertEqual(book['Trial_Inputs']['B150'].value, 'Yes')
    unit.assertEqual(book['Risk_Trials']['B7'].value, 'OK')
    unit.assertEqual(book['Risk_Trials']['C7'].value, 0)
    unit.assertEqual(book['Risk_Data']['Z1'].value, 'invalid')
    base = reference(tables, inputs, 0, settings)
    outcome = reference(tables, inputs, code, settings, base)
    for row, (statement, annual) in enumerate(zip(outcome, base, strict=True), 6):
        for sheet, cells, index in (
            ('Trial_Projection', statement.projection, row),
            ('Projection', annual.projection, row),
            ('Market_Paths', statement.market, row + 1),
        ):
            for col, expected in cells.items():
                tolerance = 1e-10 if col in ('F', 'G', 'H', 'J', 'AA', 'AB') else .011
                unit.assertAlmostEqual(book[sheet][f'{col}{index}'].value, expected, delta=tolerance,
                                       msg=f'{sheet}!{col}{index}')
    unit.assertLess(outcome[0].market['AA'], 0)
    unit.assertGreater(outcome[1].market['AA'], 0)
    unit.assertLess(outcome[0].projection['AE'], 0)
    unit.assertGreater(outcome[0].projection['BW'], 0)
    unit.assertGreater(outcome[2].projection['AE'], 0)
    unit.assertLess(outcome[2].projection['BV'], outcome[2].projection['AE'])
    unit.assertAlmostEqual(book['Risk_Trials']['H7'].value, outcome[-1].closing_portfolio, delta=.011)
    if code > 1000:
        unit.assertGreater(outcome[1].market['AE'], 0)


class KansasInvestedLiveTests(unittest.TestCase):
    def test_separate_inspection_mode(self) -> None:
        """Keep the standalone annual preview and both native modes exclusive."""
        args = ['template.xlsx', 'plan.json']
        self.assertTrue(_arguments([FLAG, *args]).test_kansas_invested_live_trial)
        for mode in ('--test-kansas-signed-brokerage', '--test-kansas-native-market',
                     '--test-kansas-native-variable-cpi', '--test-single-filing-profile'):
            with self.subTest(mode=mode), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                _arguments([FLAG, mode, *args])

    @unittest.skipUnless(SOFFICE, 'Calc is required for invested Kansas trial parity')
    def test_settled_pairs_and_broken_paths(self) -> None:
        """Compare two policies and refuse invalid years, returns, indices and carry."""
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            plan, author, candidate = (folder / name for name in ('plan.json', 'author.xlsx', 'invested.xlsx'))
            template = ROOT / 'workbook/build-template.xlsx'
            for tool, args in (('model_plan', (FLAG, template, plan)), ('author_model', (plan, author)),
                               ('package_model', (template, plan, author, candidate))):
                result = run((executable, str(ROOT / 'tools' / f'{tool}.py'), *map(str, args)),
                             check=False, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
            with self.assertRaisesRegex(ScenarioError, 'Kansas annual preview'):
                load_scenario(candidate)
            with self.assertRaisesRegex(ValueError, 'macro-free'):
                package_macro(candidate, folder / 'with-macros.xlsm')
            out = folder / 'saved'
            out.mkdir()
            cases = ACTIVE | dict.fromkeys(CORRUPTED, (SINGLE, 4, RISK))
            cases.update({'unsupported-choice': (SINGLE, 2201, RISK), 'bad-basis-relay': (SINGLE, 4, RISK),
                          'different-basis': ({**SINGLE, 'D150': 'No'}, 4, RISK)})

            def save(case: tuple[str, tuple[dict, int, dict]]) -> Path:
                """Calculate a new copy and a new profile for each active or invalid case."""
                name, (inputs, code, settings) = case
                draft = folder / f'{name}.xlsx'
                stage(candidate, draft, inputs, code, settings)
                if name in CORRUPTED:
                    patched = folder / f'{name}-changed.xlsx'
                    tamper_formula(draft, patched, *CORRUPTED[name])
                    draft = patched
                if name == 'bad-basis-relay':
                    patched = folder / 'wrong-trial-basis.xlsx'
                    tamper_formula(draft, patched, 'Trial_Inputs', 'B51', '360000')
                    draft = patched
                return recalculate(draft, out, folder / f'{name}-profile', str(SOFFICE), 360)

            tables, _ = references()
            with ThreadPoolExecutor(max_workers=2) as pool:
                for (name, (inputs, code, settings)), result in zip(cases.items(), pool.map(save, cases.items()), strict=True):
                    with self.subTest(name=name), Workbook(result) as book:
                        if name in ACTIVE:
                            check_active(self, book, tables, inputs, code, settings)
                            continue
                        self.assertNotEqual(book['Risk_Trials']['B7'].value, 'OK')
                        self.assertIn(book['Risk_Trials']['H7'].value, ('', None))
                        self.assertEqual(book['Risk_Trials']['C7'].value, 0)
                        if name in CORRUPTED:
                            self.assertIsInstance(book['Trial_Projection']['AT6'].value, (int, float))
                            for r in (7, 8):
                                for col in ('AT', 'BE', 'BW', 'BC'):
                                    self.assertIn(book['Trial_Projection'][f'{col}{r}'].value, ('', None))
                        else:
                            self.assertEqual(book['Trial_Inputs']['B70'].value, 0)
                            self.assertIn(book['Trial_Projection']['AT6'].value, ('', None))


if __name__ == '__main__':
    unittest.main()
