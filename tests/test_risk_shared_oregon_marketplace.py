"""Verify the shared Oregon Marketplace scope before enabling native saves."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from zipfile import ZipFile

from openpyxl import load_workbook

from fixtures import COMMON
from model_plan import _arguments
from oregon_dated_settlement import _marketplace_chart_guard
from oregon_native_acceptance import Source, compare_receipt, model, read_source
from oregon_ordered_reader import read_catalog_marketplace_facts
from package_macro import package_macro
from risk_engine.annual import PathResult, reconcile
from risk_engine.native_annual import price_path
from risk_engine.native_paths import NativeReturnModel
from risk_engine.oregon_projection import OregonProjectionModel
from risk_engine.paths import RiskInputs
from state_catalog import ORDERED_MARKETPLACE_PREVIEW_SCHEMA, ORDERED_PREVIEW_MARKET_DISABLED
from test_risk_ordered_state_catalog_preflight import build, calculate
from test_risk_oregon_dated_settlement import SOFFICE
from test_risk_oregon_ordered_marketplace import edit_state_cell
from xlsx_read import Workbook


OPTION = '--test-ordered-state-catalog-marketplace-preflight'
RECEIPT = 'Oregon_Market_Receipt'


def fixture(filing: str, *, age: int = 64, selector: int = 2201) -> dict[str, dict]:
    """Make a fictional cutoff case with one covered adult and late stress years."""
    inputs = {
        **COMMON['Inputs'], 'B130': 2026, 'B131': 0, 'D8': 62, 'D9': 64, 'D10': 64,
        'D26': 68_500, 'D31': 0, 'D37': 49_181.185, 'D53': age, 'D98': 0, 'D101': 1,
        'D102': 1, 'D103': 0, 'D104': 65, 'D105': 65, 'D106': 10_000, 'D108': 2_000, 'D109': 2_000,
        'D116': 0, 'D117': 0, 'D119': 12_000, 'D127': 0, 'D128': 0, 'D132': 0,
        'D136': 'OR', 'D137': 'Single', 'D139': 'Single', 'D141': 2026,
    }
    fields = {'D6': 0, 'D8': 1}
    if filing == 'Joint':
        inputs.update({'D137': 'Joint', 'D139': 'MFJ', 'D26': 100_000, 'D37': 66_491.87, 'D123': 30_000})
        fields.update({'D7': 0, 'D9': 0})
    return {'Inputs': inputs, 'State Details': fields, 'Asset_Allocation': COMMON['Asset_Allocation'],
            'Tax_Tables': {'B219': 1}, 'Risk_Settings': {'B31': 0, 'B32': 0}, 'Risk_Trials': {'B3': selector}}


class SharedOregonMarketplaceTests(TestCase):
    def test_mode_is_explicit_and_keeps_native_disabled(self) -> None:
        """Use a distinct macro-free Marketplace preflight."""
        options = _arguments((OPTION, 'template.xlsx', 'plan.json'))
        self.assertTrue(options.test_ordered_state_catalog_marketplace_preflight)
        self.assertFalse(options.test_ordered_state_catalog_native)

    def test_chart_guard_uses_the_path_guideline_and_both_federal_deductions(self) -> None:
        """Use the zero-tax proof low down and the no-credit proof at the upper edge."""
        references = lambda column: f'[{column}]'
        result = _marketplace_chart_guard(references, '[state deduction]', '[lower edge]',
                                         '[upper edge]', '[guideline]')
        for expected in ('[lower edge]', '[upper edge]', '[state deduction]', '[guideline]',
                         '4*[guideline]', '[AL]', '$B$235', '$B$236', '$B$237', '$B$238'):
            self.assertIn(expected, result)

    def verify_trial(self, book: Workbook, reference: OregonProjectionModel, *, age: int, inflation: float) -> None:
        """Compare a selected fixed-inflation stress without any asset shock."""
        priced = price_path(reference, (inflation,) * (age - reference.opening_age), end_age=age)
        self.compare_trial(book, priced.run(priced.baseline_returns, audit=True))

    def compare_trial(self, book: Workbook, trial: PathResult) -> None:
        """Compare every annual audit field against the separately priced selected path."""
        self.assertEqual(book['Market_Paths']['AL4'].value, 'OK')
        self.assertEqual(book['Risk_Trials']['C7'].value, 1)
        for row, year in enumerate(trial.years, 6):
            for sheet, values in year.audit.items():
                for column, expected in values.items():
                    location = f'{column}{row}'
                    self.assertAlmostEqual(
                        book['Trial_' + sheet][location].value, expected, delta=.01,
                        msg=f'Trial_{sheet}!{location}',
                    )

    @skipUnless(SOFFICE, 'LibreOffice is needed for shared Marketplace trials')
    def test_shared_cutoff_held_and_repriced_with_full_policy_receipt(self) -> None:
        """Check base and stress search, late coverage refusal and native package isolation."""
        with TemporaryDirectory(prefix='shared-marketplace-preview-') as directory:
            root = Path(directory)
            source = build(root/'shared', OPTION)
            formulas = json.loads((source.parent/'plan.json').read_text())['cells']
            for sheet in ('Oregon_Dated_Schedule', 'Inputs', 'Funding_Calc', 'Trial_Funding_Calc'):
                self.assertLessEqual(max(len(cell) for cell in formulas[sheet].values()
                                         if isinstance(cell, str) and cell.startswith('=')), 8_192, sheet)
            del formulas
            with ZipFile(source) as archive:
                self.assertNotIn('xl/vbaProject.bin', archive.namelist())
            candidate = root/'unsafe.xlsm'
            with self.assertRaises(ValueError):
                package_macro(source, candidate, ordered_catalog_preflight=True)
            self.assertFalse(candidate.exists())
            single = fixture('Single')
            short_joint = fixture('Joint', age=63, selector=2204)
            long_joint = fixture('Joint', age=105, selector=2204)
            late = {**short_joint, 'Inputs': short_joint['Inputs'] | {'D9': 61}}
            missing = {**short_joint, 'State Details': short_joint['State Details'] | {'D9': None}}
            missing_medicare = {**short_joint, 'Inputs': short_joint['Inputs'] | {'D108': 0}}
            random = {**single, 'Risk_Settings': {'B31': 1, 'B32': 1}, 'Risk_Trials': {'B3': 1}}
            cases = {'cutoff': single, 'short-joint': short_joint, 'long-joint': long_joint,
                     'late': late, 'missing': missing, 'missing-medicare': missing_medicare, 'random': random}
            with ThreadPoolExecutor(max_workers=2) as workers:
                pending = {name: workers.submit(calculate, source, root, name, overrides, compact=False)
                           for name, overrides in cases.items()}
                actual = {name: job.result() for name, job in pending.items()}

            def checked_source(path: Path) -> Source:
                """Verify exact live receipt and full independent annual calculation."""
                values = read_source(path.read_bytes(), marketplace=True)
                annual = model(values, None)
                self.assertGreaterEqual(reconcile(annual, annual.run(annual.baseline_returns, audit=True))
                                        ['values_compared'], 98)
                with Workbook(path) as book:
                    self.assertEqual(compare_receipt(book, values.binary, values, complete=False), 8_190)
                    self.assertEqual(book['Risk_Data']['Z2'].value, ORDERED_MARKETPLACE_PREVIEW_SCHEMA)
                    self.assertEqual(book['Market_Paths']['AL3'].value, ORDERED_PREVIEW_MARKET_DISABLED)
                return values

            observed = checked_source(actual['cutoff'])
            with Workbook(actual['cutoff']) as book:
                self.verify_trial(book, model(observed, None), age=64, inflation=.04)
                self.assertAlmostEqual(book['Projection']['W7'].value, 63_840, places=6)
                self.assertAlmostEqual(book['Healthcare']['R7'].value, 5_475.552, places=6)
                self.assertAlmostEqual(book['Trial_Projection']['W7'].value, 66_393.60, places=6)
                self.assertAlmostEqual(book['Trial_Cash_Flow']['Q7'].value, 1_997.310116, places=6)
            short, extended = (checked_source(actual[name]) for name in ('short-joint', 'long-joint'))
            with Workbook(actual['short-joint']) as book:
                self.assertEqual(book['Inputs']['B70'].value, 2)
                self.assertEqual(book['Trial_Inputs']['B70'].value, 44)
                self.assertEqual(book['Trial_Healthcare']['U7'].value, 1)
                self.assertEqual(book['Trial_Healthcare']['U8'].value, 0)
                self.verify_trial(book, model(short, extended), age=105, inflation=short.scenario.inputs[14])

            variable = checked_source(actual['random'])
            unshocked, settings = model(variable, None), variable.settings
            alloc = variable.scenario.allocation
            returns = NativeReturnModel(RiskInputs(alloc.means, alloc.volatilities, alloc.correlation,
                                                  alloc.working, alloc.retirement))
            random = returns.market_path(
                unshocked.ages, unshocked.retirement_age, settings.seed, 0, settings.volatility,
                variable.scenario.return_basis, unshocked.baseline_returns, inflation=unshocked.inputs[14],
                vary_inflation=True, inflation_sd=settings.inflation_sd, persistence=settings.persistence,
                lower=settings.lower, upper=settings.upper,
            )
            self.assertNotEqual(random.inflation[0], unshocked.inputs[14])
            with Workbook(actual['random']) as book:
                repriced = price_path(unshocked, random.inflation)
                self.compare_trial(book, repriced.run(random.returns, audit=True))

            for name, message in (('late', 'ending by 2028'), ('missing', 'spouse Marketplace eligibility'),
                                  ('missing-medicare', 'Medicare costs')):
                with self.subTest(refusal=name), Workbook(actual[name]) as book:
                    self.assertIn(message, book['Inputs']['B147'].value)
                    self.assertEqual(book['Inputs']['B70'].value, 0)
                    self.assertEqual(book['Trial_Inputs']['B70'].value, 0)
                    self.assertIs(book[RECEIPT]['B2'].value, False)
            for name, sheet, address, formula, message in (
                ('formula', 'State Details', 'D8', '1', 'primary Marketplace eligibility'),
                ('alias', 'Inputs', 'B163', "'State Details'!D7", 'calculation link'),
                ('policy', 'Tax_Tables', 'C226', '.12', 'Marketplace policy'),
            ):
                with self.subTest(raw=name):
                    changed = root/f'{name}.xlsx'
                    edit_state_cell(actual['short-joint'], changed, address, sheet=sheet, formula=formula)
                    with closing(load_workbook(changed, read_only=True)) as raw, self.assertRaisesRegex(ValueError, message):
                        read_catalog_marketplace_facts(raw, None)
