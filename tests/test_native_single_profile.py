"""Check the verify-only native household formula and publication contracts."""

import json
from pathlib import Path
from subprocess import run
from sys import executable, path
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
path.insert(0, str(ROOT / 'tools'))

from filing_profile import MARKET_DISABLED_REASON


class SingleNativeProfileTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Compile the disposable annual verification workbook once."""
        with TemporaryDirectory() as directory:
            output = Path(directory) / 'plan.json'
            result = run(
                [executable, str(ROOT / 'tools/model_plan.py'), str(ROOT / 'workbook/build-template.xlsx'),
                 str(output), '--test-single-native-profile'],
                capture_output=True, text=True,
            )
            if result.returncode:
                raise AssertionError(result.stderr)
            cls.plan = json.loads(output.read_text())

    def test_cloned_ledgers_share_the_profile_and_keep_filing_separate(self) -> None:
        """The trial owns an annual household identity and a separate filing status."""
        cells = self.plan['cells']
        self.assertEqual(cells['Trial_Inputs']['B137'], '=IF(ISBLANK(Inputs!B137),"",Inputs!B137)')
        self.assertEqual(cells['Trial_Projection']['CH4'], 'Household profile')
        self.assertIn('EXACT(Trial_Inputs!$B$137,"Single")', cells['Trial_Projection']['CH6'])
        self.assertIn('IF(CH6="Joint","MFJ","Single")', cells['Trial_Projection']['F6'])
        self.assertIn('IF(CH6="Single",0,D5+1)', cells['Trial_Projection']['D6'])
        self.assertIn('Trial_Projection!$CH$6<>"Joint"', cells['Trial_Roth_Access']['Y6'])
        self.assertIn('Trial_Projection!$CH$6<>"Joint"', cells['Trial_Healthcare']['E6'])

    def test_live_paths_use_household_state_for_mortgage_and_medical_costs(self) -> None:
        """Only an actual survivor receives survivor mortgage and medical scales."""
        cells = self.plan['cells']
        annual = cells['Trial_Projection']
        self.assertEqual(annual['CK4'], 'Living costs before temporary cuts')
        self.assertIn('CH6="Survivor",Trial_Inputs!$B$56,1', annual['CK6'])
        self.assertIn('CK6-Market_Paths!AE7', annual['AW6'])
        self.assertIn('Trial_Projection!CK6', cells['Market_Paths']['AH7'])
        self.assertIn('Trial_Projection!CH6="Survivor",Trial_Inputs!$B$56,1',
                      cells['Market_Paths']['AH7'])
        self.assertIn('Trial_Projection!CH6="Survivor",Trial_Inputs!B57,1',
                      cells['Trial_Healthcare']['AH6'])
        self.assertIn('AG6', cells['Trial_Healthcare']['Q6'])

    def test_annual_verification_cannot_publish_the_incomplete_context(self) -> None:
        """Keep publication and capture disabled while live trial rows calculate."""
        cells = self.plan['cells']
        market = cells['Market_Paths']
        self.assertEqual(market['AL3'], MARKET_DISABLED_REASON)
        self.assertIn('Trial_Inputs!$B$137', market['AL4'])
        self.assertIn('AL4,"Enter a listed trial number"', market['J3'])
        self.assertIn('Market_Paths!J3="OK"', cells['Trial_Inputs']['B70'])
        self.assertEqual(cells['Risk_Trials']['C7'], '=0')
        self.assertEqual(self.plan['native_names']['Market_Paths']['SingleNativePublicationGuard'], '$AL$3')


if __name__ == '__main__':
    unittest.main()
