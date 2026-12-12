"""Keep the shared Kansas scope guards for common nominal wages."""

from unittest import TestCase

from kansas_annual_preview import _scope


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
