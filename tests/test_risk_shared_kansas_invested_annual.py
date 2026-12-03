"""Verify the private shared Kansas annual brokerage boundaries."""

from __future__ import annotations

from argparse import ArgumentParser
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple
from unittest import TestCase, skipUnless
from zipfile import ZipFile

from lxml import etree

from kansas_native_acceptance import references
from model_plan import _arguments
from package_macro import package_macro
from risk_engine.funding import FundingInputs, solve_funding
from risk_engine.native_paths import MarketPath
from risk_engine.paths import Guardrail
from risk_engine.scenario import ScenarioError, load_scenario
from risk_engine.tax import KansasTaxInputs, TaxTables
from state_catalog import KANSAS_INVESTED_SCOPE_CELL, ORDERED_PREVIEW_MARKET_DISABLED
from state_filing_preview_acceptance import BASE_INPUTS
from test_risk_kansas_standard_stresses import ALLOCATION, INPUTS
from test_risk_kansas_variable_cpi import tamper_formula
from test_risk_ordered_state_catalog_preflight import SOFFICE, build, calculate
import test_risk_shared_kansas_catalog as neighbors_oracle
from test_risk_shared_kansas_receipt import OPTION as CASH_MODE
import test_risk_shared_oregon_marketplace as oregon
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook
from xlsx_values import X, sheet_parts


FLAG = '--test-ordered-five-state-invested-annual'
SCHEMA = 'retirement-risk-ordered-kansas-invested-annual-preview-v1'
INTEREST, DIVIDENDS, RETURN, FEE = .012, .018, .18, .005
ASSETS = {**ALLOCATION, 'B6': RETURN, 'D6': INTEREST, 'E6': DIVIDENDS}
SINGLE = {
    **neighbors_oracle.kansas_inputs(INPUTS), 'D8': 64, 'D9': 0, 'D10': 65, 'D25': 250_000, 'D26': 350_000,
    'D37': 78_000, 'D44': 14_000, 'D45': 67, 'D51': 275_000, 'D52': 10_000,
    'D53': 68, 'D87': 65, 'D88': 125, 'D127': 1250, 'B131': FEE,
}
JOINT = {**SINGLE, 'D9': 62, 'D37': 63_000, 'D44': 18_000, 'D52': 26_000,
         'D97': 2, 'D127': 0, 'D137': 'Joint'}
ACCEPTED = {'single': SINGLE, 'joint': JOINT}


def fixture(inputs: dict, confirmation: str | None = 'Yes') -> dict[str, dict]:
    """Use the actual ordered fields and keep Kansas-specific facts on State Details."""
    return {'Inputs': inputs, 'State Details': {'D17': 'Yes', 'D18': 0, 'D19': confirmation},
            'Asset_Allocation': ASSETS, 'Risk_Trials': {'B3': 1}}


DENIED = {
    'missing-basis': (fixture(SINGLE, None), 'brokerage tax facts'),
    'unconfirmed-basis': (fixture(JOINT, 'No'), 'brokerage tax facts'),
    'bad-claim': (fixture({**JOINT, 'D45': 67.5}), 'retirement benefits'),
    'bad-policy': (fixture(SINGLE) | {'Kansas_Market_Receipt': {'Q9': -1}}, 'published tax figures'),
}


def check_refusal(unit: TestCase, book: Workbook, reason: str) -> None:
    """Keep an unsupported case out of the annual and market calculations."""
    unit.assertIn(reason, book['Inputs']['B129'].value)
    unit.assertEqual(book['Inputs']['B70'].value, 0)
    unit.assertEqual(book['Trial_Inputs']['B70'].value, 0)
    unit.assertEqual(book['Risk_Trials']['C7'].value, 0)
    unit.assertIsNone(book['Projection']['AT6'].value)


def check_annual(unit: TestCase, book: Workbook, tables: TaxTables, inputs: dict, *, schema: str = SCHEMA) -> None:
    """Independently settle each year and verify the signed federal/Kansas handoff."""
    unit.assertEqual(book['Risk_Data']['Z2'].value, schema)
    unit.assertEqual(book['Market_Paths']['AL3'].value, ORDERED_PREVIEW_MARKET_DISABLED)
    unit.assertEqual(book['Risk_Data']['Z1'].value, 'invalid')
    unit.assertEqual(book['Inputs']['B129'].value, 'OK')
    unit.assertEqual(book['Inputs']['B70'].value, 5)
    unit.assertEqual(book['Inputs']['B158'].value, 'Yes')
    unit.assertEqual(book['Inputs'][KANSAS_INVESTED_SCOPE_CELL].value, 'OK')
    unit.assertEqual(book['Trial_Inputs']['B70'].value, 0)
    unit.assertEqual(book['Risk_Trials']['C7'].value, 0)
    unit.assertEqual(book['Oregon_Market_Receipt']['B3'].value, 'inactive')
    unit.assertTrue(book['Kansas_Market_Receipt']['B3'].value)
    unit.assertFalse(book['Kansas_Market_Receipt']['B5'].value)
    check_settlement(unit, book, tables, inputs)


class SettlementYear(NamedTuple):
    """Independent cash, tax and basis for one projected year."""

    opening: dict[str, float]
    projection: dict[str, float]
    cash: dict[str, float]
    market: dict[str, float]
    health: dict[str, float]
    before_draw: float


def settlement_years(tables: TaxTables, inputs: dict, *, path: MarketPath | None = None,
                     policy: Guardrail | None = None, baseline: tuple[float, ...] = (),
                     stress: StressCosts | None = None) -> tuple[SettlementYear, ...]:
    """Reprice the fictional lifecycle without reading an Excel workbook."""
    balance, basis, traditional, carry = (inputs[key] for key in ('D25', 'D51', 'D26', 'D127'))
    single = inputs['D137'] == 'Single'
    filing = 'Single' if single else 'MFJ'
    unpaid, price, benefit_index = 0., 1., 0.
    earlier_agi: list[float] = []
    output: list[SettlementYear] = []
    horizon = len(path.inflation) if path else inputs['D53'] - inputs['D8']
    for step in range(1, horizon + 1):
        year, age = 2026 + step, inputs['D8'] + step
        opening = {'BC': balance, 'BD': basis, 'BW': carry}
        spouse = 0 if single else inputs['D9'] + step
        cpi = path.inflation[step - 1] if path else inputs['D14']
        first_cpi = path.inflation[0] if path else cpi
        taxable_return, traditional_return = path.returns[step - 1][:2] if path else (RETURN, .7 * RETURN + .3 * .03)
        price *= 1 + cpi
        if age >= inputs['D45']:
            benefit_index = max(benefit_index, price)
        benefit = inputs['D44'] * benefit_index
        pension = inputs['D52'] * price if inputs['D87'] <= age <= inputs['D88'] else 0.
        spending = inputs['D37'] * price
        cut = policy.reduction(True, balance + traditional, baseline[step - 1], spending) if policy else 0.
        spending -= cut
        interest, dividends = balance * INTEREST, balance * DIVIDENDS
        facts = KansasTaxInputs(
            ordinary_income=pension, social_security=benefit, investment_interest=interest, qualified_dividends=dividends,
            opening_federal_loss=carry, full_year_kansas_resident=True, standard_deduction=True,
            matches_federal_capital_basis=True, unsupported_items=(), federal_taxable_kansas_exempt_retirement=0,
            federal_taxable_us_obligation_interest=0, federal_exempt_non_kansas_municipal_interest=0,
            federal_excluded_kpers_contributions=0,
        )
        fiscal = tables.for_year(year, first_cpi, price, filing, age, spouse)
        ratio = basis / balance if balance else 0.
        history = earlier_agi[step-3] if step >= 3 else 0.
        rmd, surcharge, reserve = stress.amounts(inputs, step, age, spouse, price, traditional, history) if stress else (0., 0., 0.)
        cash = FundingInputs(pension + benefit, spending + unpaid + surcharge + reserve, 0, 0, balance, traditional, 0, rmd, 0,
                             traditional, ratio, 0, 1, False)
        settled = solve_funding(fiscal, facts, cash)
        sale, ira = settled.taxable_draw, settled.traditional_draw
        removed, gain = sale * ratio, sale * (1 - ratio)
        capital = max(-3000, gain-carry)
        before_draw = pension + interest + dividends + max(-3000, -carry) + benefit/2
        provisional = pension + interest + dividends + ira + capital + benefit/2
        low, high = (25_000, 34_000) if single else (32_000, 44_000)
        inclusion = min(.85 * benefit, .85 * max(0., provisional-high)
                        + min(.5 * benefit, .5 * max(0., min(high, provisional)-low)))
        agi = provisional - benefit/2 + inclusion
        earlier_agi.append(agi)
        used = min(max(0., -capital), max(0., agi-fiscal.federal_deduction+max(0., -capital)))
        carry = max(0., carry-gain-used)
        deduction = 12_765 + 850 * (age >= 65) if single else 26_560 + 700 * ((age >= 65) + (spouse >= 65))
        taxable = max(0., agi - inclusion - deduction)
        band = 23_000 if single else 46_000
        kansas = .052 * min(taxable, band) + .0558 * max(0., taxable-band)
        deposit, unpaid = max(0., settled.margin), max(0., -settled.margin)
        remaining = balance - sale
        balance = (remaining + deposit) * (1 + taxable_return) * (1 - FEE)
        basis = basis - removed + deposit + remaining * (INTEREST + DIVIDENDS) if balance else 0.
        traditional = (traditional - ira) * (1 + traditional_return) * (1 - FEE)
        projection = {
            'B': year, 'C': age, 'D': spouse, 'H': price, 'S': rmd, 'V': sale, 'W': ira,
            'AE': gain, 'N': benefit, 'AH': provisional, 'AI': inclusion, 'AK': agi, 'AS': taxable,
            'AT': kansas, 'AV': settled.tax.total_tax, 'BC': balance, 'BD': basis, 'BE': traditional,
            'BH': balance + traditional, 'BV': capital, 'BW': carry, 'CE': removed,
            'CF': deposit + remaining * (INTEREST + DIVIDENDS) if balance else 0,
        }
        cash_numbers = {'C': pension + benefit, 'M': settled.tax.total_tax, 'Q': unpaid, 'Y': pension + benefit + sale + ira}
        if not stress:
            cash_numbers['P'] = spending
        market_numbers = {'A': year, 'F': cpi, 'G': price, 'J': price, 'AE': cut,
                          'AA': (1 + taxable_return) * (1 - FEE) - 1,
                          'AB': (1 + traditional_return) * (1 - FEE) - 1}
        output.append(SettlementYear(opening, projection, cash_numbers, market_numbers,
                                     {'L': surcharge, 'AH': reserve}, before_draw))
    return tuple(output)


def check_settlement(unit: TestCase, book: Workbook, tables: TaxTables, inputs: dict, *,
                     path: MarketPath | None = None, policy: Guardrail | None = None,
                     baseline: tuple[float, ...] = (), threshold_witness: bool = True,
                     stress: StressCosts | None = None) -> tuple[float, ...]:
    """Reprice the same fictional lifecycle with independent annual or sampled returns."""
    prefix = 'Trial_' if path else ''
    forecast = settlement_years(tables, inputs, path=path, policy=policy, baseline=baseline, stress=stress)
    field_sheets = {'projection': f'{prefix}Projection', 'cash': f'{prefix}Cash_Flow'}
    threshold = 25_000 if inputs['D137'] == 'Single' else 44_000
    for row, year in enumerate(forecast, 6):
        for fields, sheet in field_sheets.items():
            for col, number in getattr(year, fields).items():
                unit.assertAlmostEqual(book[sheet][f'{col}{row}'].value, number, delta=.011, msg=f'{sheet}!{col}{row}')
        if stress:
            costs = book[f'{prefix}Healthcare']
            unit.assertAlmostEqual(costs[f'L{row}'].value, year.health['L'], delta=.011, msg=f'{prefix}Healthcare!L{row}')
            if path:
                unit.assertAlmostEqual(costs[f'AH{row}'].value, year.health['AH'], delta=.011, msg=f'{prefix}Healthcare!AH{row}')
        if path:
            for col, number in year.market.items():
                ref = f'{col}{row+1}'
                unit.assertAlmostEqual(book['Market_Paths'][ref].value, number, delta=.011 if col == 'AE' else 1e-10,
                                       msg=f'Market_Paths!{ref}')
        price = year.projection
        if row == 6:
            unit.assertLess(price['AE'], 0)
            unit.assertGreater(price['BW'], 0)
        if threshold_witness and price['C'] == inputs['D45']:
            unit.assertLess(year.before_draw, threshold)
            unit.assertGreater(price['AH'], threshold)
            unit.assertLess(price['BV'], price['AE'])
            unit.assertGreater(price['AT'], 0)
            unit.assertEqual(price['W'], 0)
    return (inputs['D25'] + inputs['D26'], *(year.projection['BH'] for year in forecast))


class StressCosts(NamedTuple):
    """Independent #226 assumptions for RMD, legacy Medicare and stressed medical bills."""

    code: int
    divisors: dict[int, float]
    single_floors: tuple[float, ...]
    joint_floors: tuple[float, ...]
    charges: tuple[float, ...]

    def amounts(self, inputs: dict, step: int, age: int, spouse: int, price: float,
                traditional: float, prior_magi: float) -> tuple[float, float, float]:
        """Price the RMD owner, lookback brackets and any additional medical reserve."""
        owner = spouse if inputs['D97'] == 2 else age
        rmd = traditional / self.divisors[owner] if owner >= max(72, inputs['D67']) else 0.
        floors = self.single_floors if inputs['D137'] == 'Single' else self.joint_floors
        tier = max(0, bisect_right(floors, prior_magi / price) - 1)
        surcharge = self.charges[tier] * price * (int(age >= 65) + int(spouse >= 65))
        medical_limit = {2206: 18_000, 2207: 25_000}.get(self.code, 0)
        reserve = max(0., medical_limit * (1 + inputs['B132']) ** step - surcharge)
        return rmd, surcharge, reserve


class SharedKansasInvestedAnnualTests(TestCase):
    def test_separate_private_mode(self) -> None:
        """Keep the annual invested selector separate from the existing writers."""
        paths = ['template.xlsx', 'plan.json']
        self.assertTrue(_arguments([FLAG, *paths]).test_ordered_five_state_invested_annual)
        for other in ('--test-ordered-state-catalog-marketplace-native', '--test-ordered-five-state-receipt-preflight',
                      '--test-ordered-inputs-runtime', '--test-single-native-profile'):
            with self.subTest(other=other), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                _arguments([FLAG, other, *paths])

    def check_brokerage_confirmation(self, path: Path, *, invested: bool) -> None:
        """Unlock and validate the scope confirmation only in the invested workbook."""
        with ZipFile(path) as archive:
            details = etree.fromstring(archive.read(sheet_parts(archive)['State Details']))
            styles = etree.fromstring(archive.read('xl/styles.xml')).find(X + 'cellXfs')
        rules = [rule.findtext(X + 'formula1') for rule in details.iter(X + 'dataValidation')
                 if rule.get('type') == 'list' and rule.get('sqref') == 'D19:F19']
        self.assertEqual(rules, ['"Yes,No"'] if invested else [])
        for address in ('D19', 'E19', 'F19'):
            cell = details.find(f'.//{X}c[@r="{address}"]')
            style = styles[int(cell.get('s', '0'))].find(X + 'protection') if cell is not None else None
            self.assertEqual(style is not None and style.get('locked') == '0', invested, address)

    @skipUnless(SOFFICE, 'LibreOffice Calc is required for shared invested annual verification')
    def test_annual_basis_and_state_isolation(self) -> None:
        """Reconcile both Kansas profiles and compare every active neighboring calculation."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            candidate = build(root/'invested-author', FLAG)
            legacy = build(root/'at-cost-author', CASH_MODE)
            self.check_brokerage_confirmation(candidate, invested=True)
            self.check_brokerage_confirmation(legacy, invested=False)
            with Workbook(candidate) as authored:
                for address in ('B129', KANSAS_INVESTED_SCOPE_CELL):
                    formula = authored['Inputs'][address].formula
                    self.assertIsInstance(formula, str)
                    self.assertLess(len(formula), 8192, address)
            with self.assertRaisesRegex(ScenarioError, 'ordered|catalog'):
                load_scenario(candidate)
            for options, expected in (({}, 'ordered input layout'),
                                      ({'state_catalog_preflight': True}, 'macro-free'),
                                      ({'ordered_catalog_marketplace': True}, 'matching private shared native')):
                with self.assertRaisesRegex(ValueError, expected):
                    package_macro(candidate, root/'refused.xlsm', **options)
            self.assertFalse((root/'refused.xlsm').exists())
            inactive = {state: {'Inputs': {**BASE_INPUTS, 'D136': state, 'D137': 'Single', 'D11': 1},
                                'Risk_Trials': {'B3': 1}} for state in ('CA', 'FL', 'TX')}
            inactive['OR'] = oregon.fixture('Single')
            tables, _ = references()
            # Each case opens a full workbook in Calc, so bound concurrent copies.
            with ThreadPoolExecutor(max_workers=2) as pool:
                valid = {name: pool.submit(calculate, candidate, root, name, fixture(inputs), compact=False)
                         for name, inputs in ACCEPTED.items()}
                denied = {name: pool.submit(calculate, candidate, root, name, edits, compact=False)
                          for name, (edits, _) in DENIED.items()}
                neighbors = {
                    state: (
                        pool.submit(calculate, legacy, root, state+'-before', overrides, compact=False),
                        pool.submit(calculate, candidate, root, state+'-after',
                                    overrides | {'State Details': overrides.get('State Details', {}) | {'D19': 'No'}},
                                    compact=False),
                    )
                    for state, overrides in inactive.items()
                }
                for name, pending in valid.items():
                    with self.subTest(case=name), Workbook(pending.result()) as book:
                        check_annual(self, book, tables, ACCEPTED[name])
                for name, pending in denied.items():
                    with self.subTest(case=name), Workbook(pending.result()) as book:
                        check_refusal(self, book, DENIED[name][1])
                for state, (prior, updated) in neighbors.items():
                    with self.subTest(state=state):
                        neighbors_oracle.SharedKansasCatalogTests.check_neighbor(self, prior.result(), updated.result())
                        with Workbook(updated.result()) as book:
                            self.assertIsNone(book['Inputs'][KANSAS_INVESTED_SCOPE_CELL].value)

            raw = root/'intact.xlsx'
            prepare_xlsx(candidate, raw, fixture(SINGLE), compact=False)
            out = root/'modified'
            out.mkdir()
            for field, value in (('BW7', '0'), ('BD7', '100000')):
                changed = root/f'wrong-{field}.xlsx'
                tamper_formula(raw, changed, 'Projection', field, value)
                with self.subTest(field=field), Workbook(
                    recalculate(changed, out, root/f'modify-{field}-profile', str(SOFFICE), 360)
                ) as book:
                    self.assertIsInstance(book['Projection']['AT7'].value, (int, float))
                    self.assertIsNone(book['Projection']['AT8'].value)
                    self.assertIsNone(book['Projection']['AT9'].value)
                    self.assertEqual(book['Cash_Flow']['AM8'].value, 'Review')


def main() -> None:
    """Stage one approved fictional annual case or verify its saved copy."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('case', choices=(*ACCEPTED, *DENIED))
    parser.add_argument('workbook', type=Path)
    parser.add_argument('--stage', type=Path, metavar='AUTHORED_XLSX')
    args = parser.parse_args()
    if args.stage is not None:
        edits = fixture(ACCEPTED[args.case]) if args.case in ACCEPTED else DENIED[args.case][0]
        prepare_xlsx(args.stage, args.workbook, edits, compact=False)
    else:
        with Workbook(args.workbook) as book:
            if args.case in ACCEPTED:
                tables, _ = references()
                check_annual(TestCase(), book, tables, ACCEPTED[args.case])
            else:
                check_refusal(TestCase(), book, DENIED[args.case][1])
        print(f'Shared invested Kansas annual checks passed for {args.case}.')


if __name__ == '__main__':
    main()
