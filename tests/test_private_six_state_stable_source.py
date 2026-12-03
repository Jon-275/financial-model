"""Keep the private calculation source on reviewed return parameters."""

from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from model_plan import _arguments
from native_return_precision import MARKER
from shared_cash_native_source import require_source
from test_risk_ordered_state_catalog_preflight import build
from test_risk_oregon_ordered_marketplace import edit_state_cell
from test_risk_shared_cash_native_source import OPTION as ORIGINAL_OPTION


OPTION = '--test-ordered-six-state-stable-return-source'


class PrivateStableSourceTests(TestCase):
    def test_source_refuses_another_mode_and_replaced_calibration(self) -> None:
        """Require the exact authored numerical formulas and its effective market gate."""
        self.assertTrue(_arguments((OPTION,'template.xlsx','plan.json')).test_ordered_six_state_stable_return_source)
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            _arguments((OPTION,ORIGINAL_OPTION,'template.xlsx','plan.json'))
        with TemporaryDirectory(prefix='private-stable-return-source-') as directory:
            root = Path(directory)
            workbook = build(root/'compiled', OPTION)
            require_source(workbook, stable_parameters=True)
            with self.assertRaisesRegex(ValueError, 'matching stable return source'):
                require_source(workbook)
            for cell, changed_formula in (('AV18', 'LN(1+AT18)'), ('AT16', f'"{MARKER}"')):
                with self.subTest(cell=cell):
                    edited = root/f'changed-{cell}.xlsx'
                    edit_state_cell(workbook, edited, cell, formula=changed_formula, sheet='Market_Paths')
                    with self.assertRaisesRegex(ValueError, f'Market_Paths!{cell}'):
                        require_source(edited, stable_parameters=True)
