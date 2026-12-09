"""The shared state quote switch admits its states without the Kansas preview entries."""

from __future__ import annotations

from unittest import TestCase

import input_record
import state_catalog
import state_quote_slots
import tax_policy
from state_policy import MISSOURI_POLICY


def policy_cells(**switches: bool) -> dict[tuple[str, str], str]:
    """Author the state selector and policy gate with the Oregon catalog and the given switches."""
    cells: dict[tuple[str, str], str] = {}

    def put(sheet: str, address: str, value: str, style: str) -> None:
        """Capture the authored cell without formatting."""
        cells[sheet, address] = value

    tax_policy.configure_workbook_state_policy(
        put, with_single_filing_profile=True, with_multi_state_policy=True, with_state_filing=True,
        with_state_catalog=True, with_oregon_preview=True, **switches)
    return cells


def record_cells(**switches: bool) -> dict[tuple[str, str], str]:
    """Author the input decision pages with the given switches."""
    cells: dict[tuple[str, str], str] = {}

    def put(sheet: str, address: str, value: str, style: str = '') -> None:
        """Capture the authored cell without formatting."""
        cells[sheet, address] = value

    input_record.configure(put, with_single_filing_profile=True, with_state_filing=True, with_state_catalog=True,
                           with_oregon_preview=True, **switches)
    return cells


class SharedQuoteSwitchTests(TestCase):
    def test_the_shared_quote_admits_missouri_and_checks_its_literals(self) -> None:
        """Missouri, the quote contract and the Missouri version come with the shared quote alone."""
        cells = policy_cells(with_shared_quote=True)
        gate = cells['Inputs', 'B129']
        self.assertIn('EXACT($B$136,"MO")', gate)
        self.assertEqual(cells['Tax_Tables', state_quote_slots.IDENTITY_CELL], state_quote_slots.CONTRACT)
        self.assertEqual(cells['Tax_Tables', state_quote_slots.MISSOURI_VERSION_CELL], MISSOURI_POLICY.version)
        self.assertIn(f'EXACT(Tax_Tables!$B$277,"{MISSOURI_POLICY.version}")', gate)

    def test_the_shared_quote_alone_has_no_kansas_preview_schema(self) -> None:
        """The Kansas preview schema and markers belong to the preview, not the shared quote."""
        self.assertNotEqual(policy_cells(with_shared_quote=True)['Tax_Tables', 'B266'],
                            state_catalog.KANSAS_WORKBOOK_SCHEMA)
        self.assertEqual(policy_cells(with_shared_kansas=True)['Tax_Tables', 'B266'],
                         state_catalog.KANSAS_WORKBOOK_SCHEMA)

    def test_the_kansas_preview_implies_the_shared_quote(self) -> None:
        """A Kansas preview build authors exactly what it did before the switch existed."""
        self.assertEqual(policy_cells(with_shared_kansas=True),
                         policy_cells(with_shared_kansas=True, with_shared_quote=True))
        self.assertEqual(record_cells(with_shared_kansas=True),
                         record_cells(with_shared_kansas=True, with_shared_quote=True))

    def test_the_input_record_names_kansas_and_missouri(self) -> None:
        """The printed input record names both states with the shared quote alone."""
        text = ' '.join(str(value) for value in record_cells(with_shared_quote=True).values())
        self.assertIn('"Kansas"', text)
        self.assertIn('"Missouri"', text)
        text = ' '.join(str(value) for value in record_cells().values())
        self.assertNotIn('"Missouri"', text)

    def test_without_the_oregon_catalog_the_switch_is_refused(self) -> None:
        """The shared quote needs the Oregon catalog it extends."""
        with self.assertRaisesRegex(ValueError, 'requires the Oregon catalog'):
            tax_policy.configure_workbook_state_policy(
                lambda *args: None, with_single_filing_profile=True, with_multi_state_policy=True,
                with_state_filing=True, with_state_catalog=True, with_shared_quote=True)
