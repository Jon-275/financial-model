"""Exercise the release registry's native writer selection."""

from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from package_macro import verify_released_project
from release_workbook import ReleaseWorkbookReceipt


class RegisteredNativeRunnerTests(TestCase):
    def test_six_state_receipt_selects_its_source_from_the_registry(self) -> None:
        """Use the registered assembled source when auditing the saved workbook."""
        workbook = Path('retirement-model.xlsm')
        source = 'a' * 64
        receipt = ReleaseWorkbookReceipt('b' * 64,False,retirement_source_sha256=source,retirement_example='tx-single')
        with (patch('package_macro.approved_workbook_receipt',return_value=receipt),
              patch('package_macro.verify_retirement_release_project') as retirement,
              patch('package_macro.verify_project') as legacy):
            verify_released_project(workbook)
        retirement.assert_called_once_with(workbook,source)
        legacy.assert_not_called()

    def test_published_legacy_receipt_keeps_its_existing_runner(self) -> None:
        """Preserve the existing approval path for the earlier release."""
        workbook = Path('retirement-model.xlsm')
        receipt = ReleaseWorkbookReceipt('c' * 64,False,state_catalog_preflight=True)
        with (patch('package_macro.approved_workbook_receipt',return_value=receipt),
              patch('package_macro.verify_retirement_release_project') as retirement,
              patch('package_macro.verify_project') as legacy):
            verify_released_project(workbook)
        retirement.assert_not_called()
        legacy.assert_called_once_with(workbook,state_policy_preflight=False,multi_state_preflight=False,
                                       state_filing_preflight=False,state_catalog_preflight=True)
