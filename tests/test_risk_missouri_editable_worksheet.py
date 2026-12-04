"""Compare the editable Missouri worksheet tax stages with the Python policy."""

from decimal import Decimal
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from openpyxl import Workbook as AuthorWorkbook
from openpyxl.utils.cell import get_column_letter

from missouri_editable_worksheet import OWNER_QUOTE_FIELDS, SHEET, policy_cells, quote_fields
from published_tax import FEDERAL_STANDARD_DEDUCTIONS_2027
from risk_engine.missouri_editable_tax import MISSOURI_PLAN_CHART
from risk_engine.missouri_tax import MissouriOwner, _estimate_owner_tax, estimate_missouri_tax
from xlsx_read import Workbook, scan_errors


SOFFICE = os.environ.get('SOFFICE_BIN') or shutil.which('soffice')


def forecast_owner_tax(amount: float) -> float:
    """Price the owner's taxable income on the independent planning chart."""
    return float(MISSOURI_PLAN_CHART.tax_for_owner(Decimal(str(amount))))


class MissouriEditableWorksheetTests(TestCase):
    def test_policy_has_separate_published_and_forecast_charts(self) -> None:
        """Keep both chart boundaries and their distinct bases in the policy sheet."""
        cells = policy_cells()
        self.assertEqual((cells['B6'], cells['C6']), (2026, 2027))
        self.assertEqual((cells['A10'], cells['E10']), (1348, MISSOURI_PLAN_CHART.upper_bounds[0]))
        self.assertEqual(cells['E16'], MISSOURI_PLAN_CHART.upper_bounds[-1])
        self.assertEqual(cells['J12'], 100_000)

    def test_owner_disability_and_state_adjustments_are_required_inputs(self) -> None:
        """Force active and native callers to take responsibility for the owner facts."""
        for owner in ('Primary', 'Spouse'):
            for field in ('SocialDisability', 'StateAdditions', 'StateSubtractions'):
                missing = f'{owner}{field}'

                def ref(key: str) -> str:
                    """Act as a mapper with exactly one unsupported owner input."""
                    if key == missing:
                        raise KeyError(key)
                    return key

                with self.subTest(missing=missing), self.assertRaisesRegex(KeyError, missing):
                    quote_fields(ref)

    @skipUnless(SOFFICE, 'LibreOffice Calc is required for worksheet reconciliation')
    def test_calc_reconciles_single_joint_and_boundary_edits(self) -> None:
        """Exercise signed capital income, income shares, bracket limits and adjustments."""
        cases = [
            (2026, 0, 0, MissouriOwner(62, 16_100 + 1_348 + change), None)
            for change in (-.01, 0, .01)
        ] + [
            (2027, 0, 0, MissouriOwner(62, 16_600 + limit + change), None)
            for limit in MISSOURI_PLAN_CHART.upper_bounds for change in (-.01, 0, .01)
        ] + [
            (2027, 4200, 600, MissouriOwner(66, limit + change), None)
            for limit in (25_000, 50_000, 100_000, 125_000) for change in (-.01, 0, .01)
        ] + [
            (2027, 9650, 1700, MissouriOwner(67, 48_500 + change), MissouriOwner(61, 100_000 - 48_500 - change))
            for change in (-.01, 0, .01)
        ] + [
            (2027, 5500, 0, MissouriOwner(62, 80_000, -980, 12_000), MissouriOwner(61, 20_000, 1980, 8_000)),
            (2027, 3600, 0, MissouriOwner(65, 16_400, 0, 6400, qualified_private_pension=7000),
             MissouriOwner(58, 17_000, 0, 0, qualified_private_pension=1200)),
            (2026, 20_000, 0, MissouriOwner(68, -10_000), MissouriOwner(67, 106_000, 0, 8_000, 8500)),
            (2027, 200, 350, MissouriOwner(60, 19_999, -1500), MissouriOwner(61, -9500, -200)),
            (2049, 8400, 2000, MissouriOwner(80, 88_822, 3100, 18_000), MissouriOwner(78, 25_000, 0, 5000)),
            (2027, 3300, 0, MissouriOwner(58, 99000, 102000), MissouriOwner(60, 1000, -2000)),
            (2027, 4200, 0, MissouriOwner(57, 65_000, federal_taxable_social_security=9000,
                                        social_security_disability=True), None),
            (2027, 5100, 0, MissouriOwner(60, 50_000, federal_taxable_social_security=8000),
             MissouriOwner(56, 28_000, federal_taxable_social_security=4000, social_security_disability=True)),
            (2026, 4400, 0, MissouriOwner(52, 60_000, other_state_additions=5000), None),
            (2027, 4800, 0, MissouriOwner(52, 50_250, other_state_subtractions=500), None),
            (2027, 9100, 600, MissouriOwner(60, 49_000, other_state_additions=2500),
             MissouriOwner(58, 51_000, other_state_subtractions=2500)),
            (2049, 8400, 2000, MissouriOwner(80, -8000, other_state_additions=9000),
             MissouriOwner(78, 81_000, other_state_subtractions=3000)),
        ]
        book = AuthorWorkbook()
        sheet = book.active
        sheet.title = 'Candidates'
        policy = book.create_sheet(SHEET)
        for address, value in policy_cells().items():
            policy[address] = value
        required = ('Year', 'Joint', 'Standard', 'FederalTax', 'PremiumCredit',
                    *(f'{owner}{field}' for owner in ('Primary', 'Spouse') for field in OWNER_QUOTE_FIELDS))
        expected = []
        for row, (year, federal, credit, primary, spouse) in enumerate(cases, 2):
            filing = 'MFJ' if spouse is not None else 'Single'
            owner_records = (primary,) if spouse is None else (primary, spouse)
            deduction, senior = ((32_200, 1650) if spouse else (16_100, 2050)) if year == 2026 else (
                FEDERAL_STANDARD_DEDUCTIONS_2027[filing]
            )
            if year == 2049:
                deduction *= 2
                senior *= 2
            inputs = (year, spouse is not None, deduction + senior * sum(o.age >= 65 for o in owner_records), federal,
                      credit, *self._owner_values(primary), *self._owner_values(spouse))
            keys = (*required, *quote_fields(str))
            coords = {key: f'{get_column_letter(col)}{row}' for col, key in enumerate(keys, 1)}
            for key, value in zip(required, inputs, strict=True):
                sheet[coords[key]] = value
            for key, expr in quote_fields(coords.__getitem__).items():
                sheet[coords[key]] = '=' + expr
            if year == 2026:
                quote = estimate_missouri_tax(year, filing, primary, max(0, federal - credit), spouse)
            else:
                quote = _estimate_owner_tax(owner_records, max(0, federal - credit), (deduction, senior), forecast_owner_tax)
            expected.append((coords, quote))
        with TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / 'source.xlsx'
            calculated = root / 'calc'
            calculated.mkdir()
            book.save(source)
            result = subprocess.run(
                [SOFFICE, f'-env:UserInstallation={(root / "profile").as_uri()}', '--headless',
                 '--convert-to', 'xlsx', '--outdir', str(calculated), str(source)],
                check=True, capture_output=True, text=True, timeout=45,
            )
            self.assertTrue((calculated / source.name).exists(), result.stdout + result.stderr)
            with Workbook(calculated / source.name) as saved:
                scan_errors(saved)
                for coords, quote in expected:
                    values = {
                        'MissouriTax': quote.total_tax, 'MissouriFederalDeduction': quote.federal_tax_deduction,
                        'MissouriPrivateSubtraction': quote.private_pension_subtraction,
                        'MissouriPrimaryAgi': quote.owner_adjusted_gross_income[0],
                        'MissouriSpouseAgi': (quote.owner_adjusted_gross_income[1] if len(quote.owner_adjusted_gross_income) == 2 else 0),
                        'MissouriPrimaryTaxable': quote.owner_taxable_income[0],
                        'MissouriSpouseTaxable': (quote.owner_taxable_income[1] if len(quote.owner_taxable_income) == 2 else 0),
                    }
                    for key, expected_value in values.items():
                        with self.subTest(cell=coords[key], key=key):
                            self.assertAlmostEqual(saved['Candidates'][coords[key]].value, expected_value, delta=2e-8)

    @staticmethod
    def _owner_values(owner: MissouriOwner | None) -> tuple[bool | int | float, ...]:
        """Use zero in the spouse lane for a Single filing profile."""
        if owner is None:
            return (0, 0, 0, 0, False, 0, 0, 0, 0)
        return (owner.age, owner.federal_agi, owner.federal_net_capital_gain, owner.federal_taxable_social_security,
                owner.social_security_disability, owner.other_state_additions, owner.other_state_subtractions,
                owner.qualified_public_pension, owner.qualified_private_pension)
