"""Exercise the ordered sources used to produce the private age-65 donor."""

from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from openpyxl import Workbook

import input_order
from missouri_age65_binding import read_shared_age65_layout, _binding_cells


class MissouriSharedAge65DonorTests(TestCase):
    def test_ordered_source_requires_the_macro_free_preflight_markers(self) -> None:
        """Refuse a source used by the earlier standalone or native state modes."""
        with TemporaryDirectory() as directory:
            source = Path(directory) / 'incorrect.xlsx'
            workbook = Workbook()
            workbook.active.title = 'Inputs'
            workbook['Inputs'][input_order.MARKER] = input_order.NATIVE_VERSION
            workbook.save(source)
            with self.assertRaisesRegex(ValueError, 'five-state receipt preflight'):
                read_shared_age65_layout(source)

    def test_binding_requires_literal_typed_source_and_isolates_2028_budget(self) -> None:
        """The captured plan entries and the dated spending exception use separate guards."""
        canonical = input_order.ENTRIES['E37']
        physical = f"'Plan Inputs'!${canonical[0]}${canonical[1:]}"
        binding = _binding_cells('a' * 64, 2, 'Joint', {'B4': 2, 'B8': 2026, 'E9': 'MO', 'E25': None},
                                 budget=canonical, expenses=Decimal('100.01'), other_bills=Decimal('500.01'))
        self.assertEqual((binding['B8'], binding['B9']), (2027, 2028))
        self.assertIn('_xlfn.ISFORMULA', binding['C13'])
        self.assertIn('ISNUMBER', binding['C14'])
        self.assertIn('=2026', binding['C14'])
        self.assertIn('B14=2026', binding['C14'])
        self.assertIn('EXACT', binding['C15'])
        self.assertIn('ISBLANK', binding['C16'])
        self.assertNotIn(physical, str(binding['B3']))
        self.assertIn(f'NOT(_xlfn.ISFORMULA({physical}))', binding['D3'])
        self.assertIn('+B7', binding['D4'])
        with self.assertRaisesRegex(ValueError, 'must not begin'):
            _binding_cells('a' * 64, 2, 'Joint', {'A120': '=unreviewed'},
                           budget=canonical, expenses=Decimal(0), other_bills=Decimal(0))
