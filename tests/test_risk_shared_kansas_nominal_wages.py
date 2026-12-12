"""Keep the shared Kansas scope guards for common nominal wages."""

from unittest import TestCase

from kansas_annual_preview import _scope
from test_risk_shared_kansas_invested_annual import SINGLE
from test_risk_shared_kansas_invested_trial import SETUP, fixture
from xlsx_acceptance import use_editable_scenario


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
