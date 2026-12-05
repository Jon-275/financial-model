"""Keep the first shortfall report chronological and reveal calculation errors."""

import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from openpyxl import Workbook, load_workbook

import model_plan


def report_formulas() -> dict[str, str]:
    """Collect the actual source formulas for the two report metrics."""
    with patch.object(model_plan, 'put') as put:
        model_plan.reporting()
    return {call.args[1]: call.args[2] for call in put.call_args_list if call.args[1] in ('B25', 'B26')}


class FirstShortfallYearTests(TestCase):
    def test_source_avoids_minifs(self) -> None:
        """Limit the source to array lookup supported by the tested engines."""
        formula = report_formulas()['B26']
        self.assertNotIn('_xlfn.', formula)
        self.assertIn('MATCH(TRUE()', formula)

    def test_calc_uses_first_threshold_and_preserves_invalid_result(self) -> None:
        """Exercise status, threshold, unused rows, and a broken projection value."""
        office = os.environ.get('SOFFICE_BIN') or shutil.which('soffice')
        if office is None:
            self.skipTest('Install LibreOffice or set SOFFICE for formula execution.')
        cases = {
            'Funded': ((0, 0, 0, 0), 'YES', 'None'),
            'Threshold': ((0.009, 0, 0.01, 700), 'NO - cash shortfall', 2029),
            'First': ((0, 900, 60, 10), 'NO - cash shortfall', 2028),
            'Unready': ((0, 900, 0, 0), 'Check funding calculation', None),
            'Broken': (('=1/0', 10, 0, 0), '#DIV/0!', '#DIV/0!'),
        }
        with TemporaryDirectory(prefix='first-shortfall-') as temp:
            root = Path(temp)
            archive = root / 'input.xlsx'
            output = root / 'calc'
            output.mkdir()
            workbook = Workbook()
            workbook.active.title = 'Inputs'
            workbook['Inputs']['B70'] = 4
            workbook.create_sheet('Healthcare')
            ledger = workbook.create_sheet('Cash_Flow')
            workbook.create_sheet('Unready_Flow')
            for row in range(5, 9):
                ledger[f'AM{row}'] = 'OK'
            formulas = report_formulas()
            for name, (gaps, _, _) in cases.items():
                projection = workbook.create_sheet(f'Projection_{name}')
                metrics = workbook.create_sheet(name)
                for row, gap in enumerate(gaps, 5):
                    projection[f'B{row}'] = 2022 + row
                    projection[f'BR{row}'] = gap
                projection['BR9'] = '=""'
                for address, formula in formulas.items():
                    if name == 'Unready':
                        formula = formula.replace('Cash_Flow!', 'Unready_Flow!')
                    metrics[address] = formula.replace('Projection!', f'{projection.title}!')
            workbook.save(archive)
            subprocess.run([office, f'-env:UserInstallation={root.as_uri()}/profile', '--headless',
                            '--convert-to', 'xlsx', '--outdir', str(output), str(archive)],
                           check=True, timeout=40, capture_output=True)
            saved = load_workbook(output / archive.name, data_only=True)
            self.addCleanup(saved.close)
            for name, (_, status, result) in cases.items():
                with self.subTest(name=name):
                    self.assertEqual(saved[name]['B25'].value, status)
                    self.assertEqual(saved[name]['B26'].value, result)
