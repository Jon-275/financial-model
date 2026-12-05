"""Verify that common funding facts reach the correct Missouri owner."""

import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from openpyxl import Workbook as AuthorWorkbook
from openpyxl.utils.cell import get_column_letter

from missouri_editable_candidates import funding_fields
from missouri_editable_inputs import DETAILS
from missouri_editable_worksheet import SHEET, policy_cells
from risk_engine.missouri_editable_tax import MISSOURI_PLAN_CHART
from risk_engine.missouri_tax import MissouriOwner
from risk_engine.missouri_tax_forecast import estimate_missouri_2027_tax
from xlsx_read import Workbook, scan_errors


SOFFICE = os.environ.get('SOFFICE_BIN') or shutil.which('soffice')


class MissouriEditableCandidateScopeTests(TestCase):
    def test_joint_household_cannot_use_single_owner_facts_for_a_survivor_quote(self) -> None:
        fields = funding_fields(str)
        for key in ('MissouriTaxable', 'MissouriTax'):
            self.assertTrue(fields[key].startswith(
                'IF(IF(EXACT(Inputs!$B$137,"Joint"),MissouriJoint,EXACT(F,"Single")),'
            ))
            self.assertTrue(fields[key].endswith(',NA())'))


@skipUnless(SOFFICE, 'LibreOffice Calc is required for worksheet reconciliation')
class MissouriEditableCandidateTests(TestCase):
    def test_joint_candidate_carries_earned_and_account_income_by_owner(self) -> None:
        """Use actual wage, traditional, HSA, Social Security and brokerage ownership."""
        book = AuthorWorkbook()
        inputs = book.active
        inputs.title = 'Inputs'
        details = book.create_sheet(DETAILS)
        policy = book.create_sheet(SHEET)
        sheet = book.create_sheet('Funding candidates')
        for address, value in policy_cells().items():
            policy[address] = value
        for address, value in {'B4': 3, 'B137': 'Joint', 'B97': 2, 'B121': 1, 'B52': 1000,
                               'B44': 5000, 'B26': 120000}.items():
            inputs[address] = value
        for address, value in {'F32': .4, 'F33': .3, 'F34': .6, 'F35': 1, 'F36': .5, 'F37': .25}.items():
            details[address] = value
        candidate = {
            'B': 2027, 'C': 62, 'D': 60, 'F': 'MFJ', 'I': 80000, 'BT': 20000, 'J': 10000, 'K': 1250,
            'W': 3000, 'AA': 2000, 'O': 1000, 'AC': 1500, 'AI': 1200, 'AF': 200, 'FedCapitalIncome': -300,
            'AK': 77350, 'AL': 33200, 'AN': 4800, 'AO': 200, 'AQ': 0, 'PremiumCredit': 300,
        }
        field_names = (*candidate, *funding_fields(str))
        coords = {key: f'{get_column_letter(col)}2' for col, key in enumerate(field_names, 1)}
        for key, value in candidate.items():
            sheet[coords[key]] = value
        for key, expr in funding_fields(coords.__getitem__).items():
            sheet[coords[key]] = '=' + expr
        reference = estimate_missouri_2027_tax(MISSOURI_PLAN_CHART, 'MFJ', MissouriOwner(
            62, 20270, -120, 360, qualified_private_pension=300,
        ), 4700, MissouriOwner(60, 57080, -180, 840, qualified_private_pension=5100)).tax
        with TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / 'joint-candidate.xlsx'
            calculated = root / 'calc'
            calculated.mkdir()
            book.save(path)
            result = subprocess.run(
                [SOFFICE, f'-env:UserInstallation={(root / "profile").as_uri()}', '--headless',
                 '--convert-to', 'xlsx', '--outdir', str(calculated), str(path)],
                check=True, capture_output=True, text=True, timeout=40,
            )
            self.assertTrue((calculated / path.name).exists(), result.stdout + result.stderr)
            with Workbook(calculated / path.name) as saved:
                scan_errors(saved)
                for key, expected in {
                    'MissouriPrimaryOrdinary': 19950, 'MissouriPrimaryFederalAgi': 20270,
                    'MissouriSpouseFederalAgi': 57080, 'MissouriPrimaryPrivatePension': 300,
                    'MissouriSpousePrivatePension': 5100,
                    'MissouriPrimaryTaxable': reference.owner_taxable_income[0],
                    'MissouriSpouseTaxable': reference.owner_taxable_income[1], 'MissouriTax': reference.total_tax,
                }.items():
                    self.assertAlmostEqual(saved[sheet.title][coords[key]].value, expected, delta=2e-8)
