"""Exercise the release registry's native writer selection."""

from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from package_macro import verify_released_project
from release_workbook import ReleaseWorkbookReceipt


class RegisteredNativeRunnerTests(TestCase):
    def test_release_receipt_selects_its_runner(self) -> None:
        """Verify the release workbook with the runner its receipt names."""
        workbook = Path('retirement-model.xlsm')
        receipt = ReleaseWorkbookReceipt('c' * 64,False,state_catalog_preflight=True)
        with (patch('package_macro.approved_workbook_receipt',return_value=receipt),
              patch('package_macro.verify_project') as verify):
            verify_released_project(workbook)
        verify.assert_called_once_with(workbook,state_policy_preflight=False,multi_state_preflight=False,
                                       state_filing_preflight=False,state_catalog_preflight=True)
