"""Check the guarded Oregon settlement workbook against independent quotes."""

from dataclasses import dataclass, replace
from math import ceil
import json
import os
from pathlib import Path
from shutil import which
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fixtures import COMMON
from funding_search import detail_column, oregon_columns
from model_plan import _arguments
from oregon_dated_settlement import FORECAST
from risk_engine.funding import FundingInputs
from risk_engine.oregon_funding import OregonCandidatePricer
from risk_engine.oregon_real_funding import solve_oregon_funding_real
from risk_engine.tax import TaxInputs, TaxTables
from state_policy import FLORIDA_POLICY
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook
import tax_policy
from fresh_risk_fixture import fresh_risk_workbook


ROOT = Path(__file__).resolve().parents[1]
SOFFICE = os.environ.get('SOFFICE_BIN') or which('soffice')


@dataclass(frozen=True, slots=True)
class BoundaryCase:
    """Retirement inputs and expected draw and unpaid spending for 2028."""

    brokerage: float
    traditional: float
    spending: float
    traditional_draw: float
    unpaid: float


BOUNDARY_CASES = {
    'fractional-endpoint': BoundaryCase(10_000.125, 1_000.0625, 11_000.1875, 1_000.0625, 0),
    'exhausted-accounts': BoundaryCase(2_000.0625, 15_000.125, 17_000.50, 15_000.125, 448.3859375),
    'tax-jump': BoundaryCase(0, 14_805.02, 14_374.75, 14_805, 0),
}


def prepare_example(preview: Path, destination: Path, case: str) -> None:
    """Prepare a fictional Calc or Mac Excel copy of the exact package."""
    inputs = {
        **COMMON['Inputs'], 'B130': 2026, 'B131': 0, 'D8': 62, 'D9': 60, 'D10': 64,
        'D12': 60_000, 'D26': 100_000, 'D36': 46_100, 'D37': 50_000, 'D53': 64, 'D98': 0,
        'D101': 0, 'D116': 0, 'D117': 0, 'D127': 0, 'D128': 0, 'D132': 0, 'D136': 'OR',
        'D137': 'Single', 'D139': 'Single', 'D141': 2026,
        'D143': 2000, 'D144': 0, 'D145': 0, 'D146': 0,
    }
    trial = 1
    if case == 'joint':
        inputs.update({'D10': 65, 'D11': 2, 'D12': 300_000, 'D14': .02, 'D36': 75_000, 'D126': 2 / 3,
                       'D137': 'Joint', 'D139': 'MFJ', 'D144': 1800, 'D145': 1900, 'D146': 1700})
        trial = 2201
    elif case == 'unsupported':
        trial = 2204
    elif case in BOUNDARY_CASES:
        boundary = BOUNDARY_CASES[case]
        inputs.update({'D12': 0, 'D25': boundary.brokerage, 'D26': boundary.traditional,
                       'D36': 0, 'D37': boundary.spending, 'D51': boundary.brokerage, 'D143': 0})
    elif case != 'single':
        raise ValueError(f'Unknown fictional Oregon fixture: {case}.')
    prepare_xlsx(preview, destination, {
        'Inputs': inputs, 'Asset_Allocation': COMMON['Asset_Allocation'],
        'Tax_Tables': {'B219': 1}, 'Risk_Settings': {'B31': 0, 'B32': 0}, 'Risk_Trials': {'B3': trial},
    })


class OregonDatedSettlementTests(unittest.TestCase):
    """Use one opt-in source path without admitting saved market batches."""

    def test_oregon_quote_uses_separate_physical_probe_columns(self) -> None:
        """Guard both the authored mapping and an accidental scratch-column collision."""
        columns = oregon_columns(tax_policy)
        fields = ('AQ', 'AS', 'AT', 'OregonFederal', 'OregonGross', 'OregonExemption')
        self.assertEqual(tuple(detail_column(columns[field]) for field in fields),
                         ('V', 'W', 'X', 'AT', 'AV', 'AW'))
        with patch.dict('oregon_dated_settlement.QUOTE_COLUMNS', {'OregonFederal': columns['AQ']}):
            with self.assertRaisesRegex(ValueError, 'distinct probe columns'):
                oregon_columns(tax_policy)

    def test_dated_settlement_is_a_separate_mode(self) -> None:
        """The frozen 2027 preview and dated comparison keep their own modes."""
        source = ['template.xlsx', 'plan.json']
        self.assertTrue(_arguments(['--test-oregon-dated-settlement', *source]).test_oregon_dated_settlement)
        for name in ('annual-preview', 'dated-context'):
            self.assertFalse(_arguments([f'--test-oregon-{name}', *source]).test_oregon_dated_settlement)

    @unittest.skipUnless(SOFFICE, 'LibreOffice is required for Oregon settlement parity')
    def test_working_shortfall_rolls_into_same_year_oregon_trial_settlement(self) -> None:
        """Recover unpaid working-year costs through a separately priced retirement draw."""
        with Workbook(fresh_risk_workbook()) as reference:
            tax = {cell.coordinate: cell.value for row in reference['Tax_Tables'].iter_rows()
                   for cell in row if type(cell.value) in (int, float)}
        tables = TaxTables.from_cells(tax, state_policy=FLORIDA_POLICY)
        year = tables.for_year(2028, 0, 1, 'Single', 64, 0)
        pricer = OregonCandidatePricer(
            year=2028, filing_status='Single', federal_tax=year, income=TaxInputs(0), primary_age=64,
            aca_actual=0, aca_benchmark=0, aca_fpl=0, income_forecast=FORECAST,
        )
        spending = 50_066.575
        reference_cash = FundingInputs(
            cash_income=0, required_spending=spending, hsa_paid=0, opening_tax_payable=0, taxable_available=0,
            traditional_available=100_000, roth_available=0, mandatory=0, headroom=0, opening_traditional=100_000,
            basis_ratio=1, requested_conversion=0, order=1, conversion_allowed=False,
        )
        reference_draw = solve_oregon_funding_real(pricer, reference_cash)
        draw = ceil(reference_draw.requested_draw * 100) / 100
        quote = pricer.price(traditional_draw=draw, conversion=0, realized_gain=0)
        previous = pricer.price(traditional_draw=draw - .01, conversion=0, realized_gain=0)
        self.assertLess(draw - .01 - spending - previous.tax_due, 0)
        self.assertGreaterEqual(draw - spending - quote.tax_due, 0)

        with TemporaryDirectory() as temporary:
            out = Path(temporary)
            plan, authored, preview, source = (out / name for name in (
                'plan.json', 'authored.xlsx', 'preview.xlsx', 'worker-to-retired.xlsx',
            ))
            template = ROOT / 'workbook' / 'build-template.xlsx'
            for tool, args in (
                ('model_plan', ('--test-oregon-dated-settlement', template, plan)),
                ('author_model', (plan, authored)),
                ('package_model', (template, plan, authored, preview)),
            ):
                run([executable, str(ROOT / 'tools' / f'{tool}.py'), *map(str, args)], check=True, capture_output=True)
            cells = json.loads(plan.read_text())['cells']
            for sheet in ('Funding_Calc', 'Trial_Funding_Calc'):
                for address, formula in cells[sheet].items():
                    if isinstance(formula, str) and formula.startswith('='):
                        self.assertLessEqual(len(formula), 8192, f'{sheet}!{address}')
            prepare_example(preview, source, 'single')
            target = out / 'saved'
            target.mkdir()
            saved = recalculate(source, target, out / 'profile', str(SOFFICE), 360)
            with Workbook(saved) as book:
                self.assertEqual(book['Inputs']['B147'].value, 'OK')
                self.assertEqual(book['Trial_Inputs']['B70'].value, 3)
                self.assertEqual(book['Market_Paths']['AL4'].value, 'OK')
                self.assertIn('unavailable', book['Market_Paths']['AL3'].value)
                for prefix in ('', 'Trial_'):
                    for sheet, expected in (
                        ('Projection', {'B6': 2027, 'B7': 2028, 'AR6': 4590, 'AT6': 3980.575,
                                        'W6': 0, 'W7': draw, 'AT7': quote.oregon.income_tax,
                                        'AV7': quote.tax_due, 'BE7': 100_000 - draw, 'BR7': 0}),
                        ('Cash_Flow', {'AN6': 59_556, 'Q6': 66.575, 'AR7': 66.575, 'Q7': 0}),
                    ):
                        for address, value in expected.items():
                            with self.subTest(sheet=prefix+sheet, address=address):
                                self.assertAlmostEqual(book[prefix+sheet][address].value, value, places=6)

            joint_fixture = out / 'two-workers.xlsx'
            prepare_example(preview, joint_fixture, 'joint')
            joint_saved = recalculate(joint_fixture, target, out / 'joint-profile', str(SOFFICE), 360)
            with Workbook(joint_saved) as book:
                self.assertEqual(book['Trial_Inputs']['B70'].value, 3)
                # State employee payroll is .001 of wages, .006 of each capped
                # wage and .012 per assessed hour. Trial 2201 uses 4% inflation.
                for prefix, cap_2028 in (('', 196_146), ('Trial_', 199_992)):
                    for row, cap, hours in ((6, 192_300, 3800), (7, cap_2028, 3600)):
                        gross = 300_000
                        payroll = gross * .001 + (cap + 100_000) * .006 + hours * .012
                        with self.subTest(ledger=prefix, row=row):
                            self.assertAlmostEqual(book[prefix+'Cash_Flow'][f'AN{row}'].value, gross-payroll, places=6)
                            self.assertEqual(book[prefix+'Cash_Flow'][f'L{row}'].value, 'Funded')
                            self.assertEqual(book[prefix+'Projection'][f'W{row}'].value, 0)

            refused_fixture = out / 'extended-trial.xlsx'
            prepare_example(preview, refused_fixture, 'unsupported')
            refused = recalculate(refused_fixture, target, out / 'refused-profile', str(SOFFICE), 360)
            with Workbook(refused) as book:
                self.assertEqual(book['Trial_Inputs']['B70'].value, 0)
                self.assertIn(book['Trial_Projection']['AT6'].value, (None, ''))
                self.assertEqual(book['Projection']['W7'].value, draw)

            self.check_boundary_cases(preview, out, target, pricer, reference_cash)

    def check_boundary_cases(self, preview: Path, out: Path, target: Path,
                             pricer: OregonCandidatePricer, cash: FundingInputs) -> None:
        """Compare exact account bounds and a state tax jump in both ledgers."""
        for name, case in BOUNDARY_CASES.items():
            with self.subTest(case=name):
                reference = solve_oregon_funding_real(pricer, replace(
                    cash, required_spending=case.spending, taxable_available=case.brokerage,
                    traditional_available=case.traditional, opening_traditional=case.traditional,
                ))
                quote = pricer.price(traditional_draw=case.traditional_draw, conversion=0, realized_gain=0)
                paid = case.brokerage + case.traditional_draw - quote.tax_due
                self.assertAlmostEqual(reference.taxable_draw, case.brokerage, places=7)
                self.assertAlmostEqual(reference.traditional_draw, case.traditional_draw, places=7)
                self.assertAlmostEqual(case.spending - paid, case.unpaid, places=7)

                if name == 'fractional-endpoint':
                    self.assertLess(11_000.18 - quote.tax_due, case.spending)
                elif name == 'tax-jump':
                    self.assertEqual(quote.oregon.taxable_income, 11_800)
                    self.assertEqual(quote.oregon.income_tax, 430.25)
                    for neighbor in (14_804.99, 14_805.01):
                        adjacent = pricer.price(traditional_draw=neighbor, conversion=0, realized_gain=0)
                        self.assertLess(neighbor - adjacent.tax_due, case.spending)

                source = out / f'{name}.xlsx'
                prepare_example(preview, source, name)
                saved = recalculate(source, target, out / f'{name}-profile', str(SOFFICE), 360)
                with Workbook(saved) as book:
                    self.assertEqual(book['Inputs']['B147'].value, 'OK')
                    self.assertEqual(book['Market_Paths']['AL4'].value, 'OK')
                    for prefix in ('', 'Trial_'):
                        flow = book[prefix + 'Cash_Flow']
                        self.assertEqual(flow['L7'].value, 'Unfunded' if case.unpaid else 'Funded')
                        for sheet, expected in (
                            ('Projection', {'B7': 2028, 'V7': case.brokerage, 'W7': case.traditional_draw,
                                            'AS7': quote.oregon.taxable_income, 'AT7': quote.oregon.income_tax,
                                            'Z7': case.unpaid, 'BC7': 0, 'BD7': 0,
                                            'BE7': case.traditional - case.traditional_draw}),
                            ('Cash_Flow', {'N7': quote.tax_due, 'O7': 0, 'P7': paid, 'Q7': case.unpaid}),
                        ):
                            for address, value in expected.items():
                                with self.subTest(sheet=prefix + sheet, address=address):
                                    self.assertAlmostEqual(book[prefix + sheet][address].value, value, places=7)
