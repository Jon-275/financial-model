"""Recalculate the shared Oregon quote with the actual federal benefit fields."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from author_model import author
from healthcare import magi
from oregon_candidate_worksheet import SCHEDULE, schedule_cells
from oregon_state_quote import OregonWorksheetInputs
from risk_engine.oregon_tax import (
    OregonFederalTaxInputs, OregonIncomeBasis, OregonIncomeInputs, estimate_oregon_income_tax,
)
from state_quote_slots import jurisdiction_index
from tax_policy import candidate_formulas
from test_risk_oregon_candidate_worksheet import SOFFICE
from workbook_recalc import recalculate
from xlsx_read import Workbook


NOMINAL = OregonIncomeBasis.LEGISLATIVE_REVENUE_2026
TAX_TABLE = Path(__file__).resolve().parents[1] / 'workbook' / 'build-template.xlsx'
AGI_FIELDS = {'AH': 'L', 'AI': 'M', 'AJ': 'N', 'AK': 'O'}
STATE_FIELDS = {
    'AS': ('P', 'taxable_income'),
    'AT': ('Q', 'income_tax'),
    'OregonDeduction': ('R', 'standard_deduction'),
    'OregonFederal': ('S', 'eligible_federal_income_tax'),
    'OregonSubtraction': ('T', 'federal_tax_subtraction'),
    'OregonGross': ('U', 'tax_before_exemption_credit'),
    'OregonExemption': ('V', 'exemption_credit'),
}
MODELED = (
    # State, filing, ordinary income, gross benefits, taxable benefits,
    # regular federal tax, AMT, supplied ACA credit, primary age, spouse age.
    ('OR', 'Single', 96_000, 40_000, 34_000, 9_500, 1_000, 0, 66, 0),
    ('OR', 'MFJ', 222_000, 48_000, 40_800, 17_000, 3_000, 0, 68, 66),
    ('OR', 'Single', 24_000, 30_000, 8_750, 3_000, 0, 1_600, 63, 0),
    ('OR', 'Single', 96_000, 0, 0, 9_500, 1_000, 0, 66, 0),
    ('FL', 'Single', 96_000, 40_000, 34_000, 9_500, 1_000, 0, 66, 0),
)


def _formulas() -> dict[str, str | int]:
    """Use the normal shared candidate author with distinct fiscal field references."""
    cells: dict[str, str | int] = {}
    for row, (state, filing, ordinary, gross, _, regular, amt, credit, primary, spouse) in enumerate(MODELED, 2):
        inputs = {
            'F': ('B', filing), 'AD': ('C', ordinary), 'N': ('D', gross), 'AN': ('E', regular),
            'AQ': ('F', amt), 'PremiumCredit': ('G', credit), 'C': ('H', primary), 'D': ('I', spouse),
        }
        columns = {key: value[0] for key, value in inputs.items()} | AGI_FIELDS | {
            key: value[0] for key, value in STATE_FIELDS.items()
        }
        refs = {key: f'{column}{row}' for key, column in columns.items()}

        def ref(field: str) -> str:
            """Resolve present candidate quantities and leave dormant auxiliary inputs zero."""
            return refs.get(field, '0')

        policy = OregonWorksheetInputs(
            2027, f'EXACT(A{row},"OR")', lambda cell: f'{SCHEDULE}!{cell}', marketplace=True,
        )
        authored = candidate_formulas(ref, with_multi_state_policy=True, oregon=policy,
                                      state_index=jurisdiction_index(f'A{row}'))
        cells[f'A{row}'] = state
        for column, value in inputs.values():
            cells[f'{column}{row}'] = value
        for field in (*AGI_FIELDS, *STATE_FIELDS):
            cells[ref(field)] = '=' + authored[field]
        cells[f'W{row}'] = '=' + magi(ref('AK'), ref('N'), ref('AI'), ref('AG'))
    return cells


class OregonSharedTaxableSocialSecurityTests(TestCase):
    @skipUnless(SOFFICE, 'LibreOffice Calc is required to reconcile the shared candidate quote')
    def test_recalculates_federal_agi_oregon_tax_and_aca_bases(self) -> None:
        """Subtract federal taxable benefits from Oregon taxable income only."""
        with Workbook(TAX_TABLE) as book:
            fiscal = {f'B{row}': book['Tax_Tables'][f'B{row}'].value for row in (135, 136, 137, 138, 176, 177)}
        authored = _formulas()
        cells = {
            'Inputs': {'B136': 'OR'}, 'Tax_Tables': fiscal, SCHEDULE: schedule_cells(basis=NOMINAL),
            'Annual Quote': authored, 'Trial Quote': authored,
        }
        with TemporaryDirectory(prefix='oregon-shared-taxable-benefits-') as folder:
            directory = Path(folder)
            source, output = directory / 'quote.xlsx', directory / 'saved'
            output.mkdir()
            author({'order': list(cells), 'cells': cells}, source)
            saved = recalculate(source, output, directory / 'profile', str(SOFFICE), 120)
            with Workbook(saved) as result:
                for sheet in ('Annual Quote', 'Trial Quote'):
                    for row, witness in enumerate(MODELED, 2):
                        state, filing, ordinary, gross, taxable, regular, amt, aca, age, spouse = witness
                        with self.subTest(sheet=sheet, row=row):
                            observed = result[sheet]
                            self.assertEqual(observed[f'M{row}'].value, taxable)
                            agi = ordinary + taxable
                            self.assertEqual(observed[f'O{row}'].value, agi)
                            self.assertEqual(observed[f'W{row}'].value, ordinary + gross)
                            if state != 'OR':
                                self.assertEqual(observed[f'P{row}'].value, 0)
                                self.assertEqual(observed[f'Q{row}'].value, 0)
                                continue
                            expected = estimate_oregon_income_tax(2027, filing, OregonIncomeInputs(
                                federal_agi=agi, federally_taxable_social_security=taxable,
                                federal_tax=OregonFederalTaxInputs(federal_form_1040_line_22=regular + amt,
                                                                 allowable_aca_premium_credit=aca),
                                primary_age=age, spouse_age=spouse if filing == 'MFJ' else None,
                            ), basis=NOMINAL)
                            for column, field in STATE_FIELDS.values():
                                actual, target = observed[f'{column}{row}'].value, getattr(expected, field)
                                self.assertAlmostEqual(actual, target, places=7, msg=field)
