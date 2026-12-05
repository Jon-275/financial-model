"""Reconcile common nominal wages through the normal Kansas scenario editor."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

import input_order
from kansas_annual_preview import _scope
from test_risk_kansas_variable_cpi import tamper_formula
from test_risk_ordered_state_catalog_preflight import SOFFICE, build, calculate
from test_risk_shared_kansas_invested_annual import SINGLE
from test_risk_shared_kansas_invested_trial import SETUP, fixture
from test_risk_six_state_retirement_source import OPTION
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx, use_editable_scenario
from xlsx_read import Workbook


WORKING = {
    **SINGLE, 'D8': 62, 'D10': 66, 'D14': .02, 'D25': 0, 'D26': 0, 'D36': 40_000,
    'D37': 42_000, 'D44': 0, 'D45': 70, 'D51': 0, 'D52': 0, 'D53': 66, 'D127': 0,
}
FIXED_CPI = SETUP | {'B32': 0}


def editable_fixture(state: str, profile: str = 'Single', deferral: int = 0) -> dict[str, dict[str, object]]:
    """Enter the same working plan through the adjustable Plan Inputs slot."""
    single = profile == 'Single'
    overrides = fixture({
        **WORKING, 'D9': 0 if single else 61, 'D11': 1 if single else 2,
        'D12': 96_000 if single else 150_000, 'D13': .03 if single else -.04,
        'D32': deferral, 'D126': .6, 'D136': state, 'D137': profile,
        'D139': 'Single' if single else 'MFJ',
    }, 1, FIXED_CPI)
    use_editable_scenario(overrides)
    overrides['State Details'] = {'F17': 'Yes', 'F18': 0, 'F19': 'Yes'} if state == 'KS' else {}
    return overrides


def changed_trial_growth(source: Path, root: Path) -> Path:
    """Change the hidden trial formula while retaining the entered base growth."""
    folder = root / 'mismatched-trial'
    folder.mkdir()
    prepared, modified = folder / 'prepared.xlsx', folder / 'modified.xlsx'
    prepare_xlsx(source, prepared, editable_fixture('KS'))
    tamper_formula(prepared, modified, 'Trial_Inputs', 'B13', '0.04')
    saved = folder / 'saved'
    saved.mkdir()
    return recalculate(modified, saved, folder / 'profile', str(SOFFICE), 360)


class SharedKansasNominalWageTests(TestCase):
    def test_other_kansas_scope_guards_remain(self) -> None:
        """Admit wage growth only through the full invested branch."""
        older = _scope('"OK"', dated=True, full_horizon=True, shared=True)
        invested = _scope('"OK"', dated=True, full_horizon=True, shared=True, invested=True)
        self.assertIn('B13=0', older)
        self.assertNotIn('B13=0', invested)
        self.assertIn('B13>=-1', invested)
        self.assertIn('_xlfn.ISFORMULA(F13)', invested)
        for row in (27, 31, 32, 33, 34, 35, 46, 47, 101, 116, 117, 128):
            self.assertIn(f'B{row}=0', invested)
        self.assertIn('B68=0', invested)

    def check_working_plan(self, saved: Workbook, state: str, profile: str, deferral: int = 0) -> None:
        """Compare each editable entry's active and selected-trial cash to independent values."""
        single = profile == 'Single'
        self.assertEqual(saved[input_order.SHEET]['B4'].value, 3)
        self.assertEqual(saved['Inputs']['B136'].value, state)
        self.assertEqual(saved['Inputs']['B137'].value, profile)
        self.assertEqual(saved['Inputs']['B129'].value, 'OK')
        self.assertEqual(saved['Inputs']['B70'].value, 5)
        self.assertEqual(saved['Trial_Inputs']['B70'].value, 5)
        self.assertEqual(saved['Risk_Trials']['C7'].value, 1)
        for step in range(1, 5):
            wage = ((96_000 * 1.03**step if single else 150_000 * .96**step) if step < 4 else 0.)
            contribution = deferral * 1.02**step if step < 4 else 0.
            share = 1 if single else .6
            row = 5 + step
            for prefix in ('', 'Trial_'):
                for column, expected in {'I': wage, 'BT': wage * share, 'BU': wage * (1 - share),
                                         'J': contribution, 'AR': wage * .0765}.items():
                    address = f'{column}{row}'
                    self.assertAlmostEqual(saved[prefix + 'Projection'][address].value, expected, delta=.005,
                                           msg=f'{state} {profile} {prefix}Projection!{address}')
                self.assertAlmostEqual(saved[prefix + 'Cash_Flow'][f'AN{row}'].value, wage - contribution,
                                       delta=.005, msg=f'{state} {profile} {prefix}Cash_Flow!AN{row}')

    @skipUnless(SOFFICE, 'LibreOffice Calc is required to evaluate the authored formulas')
    def test_editable_plan_keeps_wages_common_and_refuses_unqualified_savings(self) -> None:
        """Calculate new working wages, retirement, and closed savings via the actual workbook build."""
        cases = [(state, 'Single', 0) for state in ('CA', 'FL', 'TX', 'KS')]
        cases += [('FL', 'Joint', 0), ('KS', 'Joint', 0), ('FL', 'Single', 5_000), ('KS', 'Single', 5_000)]
        with TemporaryDirectory(prefix='kansas-common-nominal-wages-') as directory:
            root = Path(directory)
            source = build(root / 'build', OPTION)
            with ThreadPoolExecutor(max_workers=2) as workers:
                pending = {case: workers.submit(calculate, source, root, f'{case[0]}-{case[1]}-{case[2]}',
                                                editable_fixture(*case), compact=False) for case in cases}
                mismatched = workers.submit(changed_trial_growth, source, root)
                for case, result in pending.items():
                    with self.subTest(case=case), Workbook(result.result()) as saved:
                        if case == ('KS', 'Single', 5_000):
                            self.assertIn('contributions', saved['Inputs']['B129'].value)
                            self.assertEqual(saved['Inputs']['B70'].value, 0)
                            self.assertEqual(saved['Risk_Trials']['C7'].value, 0)
                            self.assertIsNone(saved['Projection']['I6'].value)
                            self.assertIsNone(saved['Trial_Projection']['I6'].value)
                        else:
                            self.check_working_plan(saved, *case)
                with Workbook(mismatched.result()) as saved:
                    self.assertEqual(saved['Inputs']['B129'].value, 'OK')
                    self.assertEqual(saved['Projection']['I6'].value, 98_880)
                    self.assertIn('trial wage growth', saved['Market_Paths']['AL4'].value)
                    self.assertEqual(saved['Risk_Trials']['C7'].value, 0)
                    self.assertIsNone(saved['Trial_Projection']['I6'].value)
