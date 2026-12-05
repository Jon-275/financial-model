"""Show pricing failures separately from a valid reconciliation difference."""

import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase

from openpyxl import Workbook, load_workbook

from native_balance_checks import closing_status_formula


class TrialFormulaDiagnosticTests(TestCase):
    def test_calc_distinguishes_arithmetic_errors_from_review(self) -> None:
        """Keep successful, incomplete, erroneous, and unused years distinct."""
        office = os.environ.get('SOFFICE_BIN') or shutil.which('soffice')
        if office is None:
            self.skipTest('Install LibreOffice or set SOFFICE_BIN for formula execution.')
        with TemporaryDirectory(prefix='trial-diagnostic-') as temp:
            root = Path(temp)
            archive = root/'input.xlsx'
            output = root/'calc'
            output.mkdir()
            workbook = Workbook()
            checks = workbook.active
            checks.title = 'Trial_Checks'
            workbook.create_sheet('Trial_Inputs')['B70'] = 5
            ledger = workbook.create_sheet('Trial_Cash_Flow')
            for row in range(5, 11):
                ledger[f'AM{row}'] = 'OK'
                checks[f'J{row}'] = closing_status_formula(row, f'N{row}:Y{row}')
                for col in range(14, 26):
                    checks.cell(row, col, 0)
            checks['N6'] = '=1/0'
            checks['N7'] = None
            checks['N8'] = 1
            ledger['AM9'] = '=NA()'
            checks['N10'] = '=1/0'
            workbook.save(archive)
            subprocess.run([office, f'-env:UserInstallation={root.as_uri()}/profile', '--headless',
                            '--convert-to', 'xlsx', '--outdir', str(output), str(archive)],
                           check=True, timeout=40, capture_output=True)
            saved = load_workbook(output/archive.name, data_only=True)
            self.addCleanup(saved.close)
            values = [saved['Trial_Checks'][f'J{row}'].value for row in range(5, 11)]
            self.assertEqual(values, ['OK', 'Calculation error', 'Review', 'Review', 'Calculation error', None])
