"""Exercise the four-state refresh contract against the compiled model."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from native_order_acceptance import audit
from native_shared_refresh import audit_capture_inputs, audit_refresh_contract, legacy_gaps
from package_macro import _runner_source
from test_risk_ordered_state_catalog_preflight import OPTION, build
from test_risk_oregon_ordered_marketplace import edit_state_cell


class NativeSharedRefreshTests(TestCase):
    def test_only_the_withheld_signature_is_exempt_from_the_market_capture(self) -> None:
        """Allow the preview signature without exempting adjacent market sources."""
        market = {(2, 7): '=0'}
        terminal = {'Market_Paths': market, 'Risk_Trials': {(2, 7): '=Market_Paths!$BB$3'}}
        self.assertEqual(audit_capture_inputs(terminal, {}, [], 2, {}), 2)
        terminal['Risk_Trials'][2, 7] = '=Market_Paths!$BB$4'
        with self.assertRaisesRegex(ValueError, 'outside the current capture'):
            audit_capture_inputs(terminal, {}, [], 2, {})

    def test_old_windows_miss_shifts_and_new_dependencies(self) -> None:
        """Require the first and all later cash years to expose their real ranges."""
        with TemporaryDirectory(prefix='shared-refresh-contract-') as temporary:
            directory = Path(temporary)
            workbook = build(directory / 'authored', OPTION)
            contract = audit_refresh_contract(workbook)
            source = _runner_source(False, None, state_catalog_preflight=True)
            v6 = directory / 'v6.bas'
            v6.write_text(source)
            with self.assertRaisesRegex(ValueError, 'Solver reads outside its year at D2'):
                audit(workbook, v6)
            for sheet, address, formula, error in (
                ('Trial_Funding_Calc', 'BE375', 'Trial_Cash_Flow!$AB$130', 'Forward financial dependency from row 7'),
                ('Risk_Trials', 'C7', 'IF(Oregon_Market_Receipt!B5,Risk_Trials!A8,0)', 'outside the current capture'),
            ):
                with self.subTest(sheet=sheet):
                    changed = directory / f'{sheet}.xlsx'
                    edit_state_cell(workbook, changed, address, formula=formula, sheet=sheet)
                    with self.assertRaisesRegex(ValueError, error):
                        audit_refresh_contract(changed)
        first, next_slot, wide_tail, narrow_head, final = (contract.slots[y] for y in (6, 7, 92, 93, 130))
        self.assertEqual(set(contract.slots), set(range(6, 131)))
        self.assertEqual((first.first_row, first.last_row), (2, 124))
        self.assertEqual((next_slot.first_row, next_slot.last_row), (125, 247))
        # The table-read years (93 on) end at the year's state amounts in CD.
        self.assertEqual((first.solver_width, final.solver_width), (79, 82))
        self.assertEqual([(slot.bank_first, slot.bank_last) for slot in (first, next_slot, wide_tail, narrow_head, final)],
                         [(2, 372), (373, 464), (8193, 8284), (8285, 8460), (14797, 14972)])
        self.assertTrue(set(range(243, 247)) <= first.source_rows)
        self.assertTrue(set(range(373, 465)) <= next_slot.source_rows)
        self.assertTrue({(2, row) for row in range(143, 147)} <= contract.trial_inputs)
        self.assertEqual(len(contract.trial_inputs), 115)  # Inputs row 72, the spouse Marketplace credit start age, is a trial input.
        # The three state step columns add 3 x 123 solver rows x 125 years = 46,125 formulas. Each of the
        # 38 table-read years adds 36 state amounts, 123 owner shares and 9 links: 38 x 168 = 6,384.
        self.assertEqual(contract.formula_count, 739_957)
        self.assertEqual(contract.annual_order_gaps, ())
        gaps = legacy_gaps(contract, source)
        self.assertTrue(any(gap.startswith('Trial_Inputs!B143') for gap in gaps))
        self.assertTrue(any(gap.startswith('Model row 6:') and 'BE243' in gap for gap in gaps))
        self.assertTrue(any(gap.startswith('Model row 7:') and 'BE375' in gap for gap in gaps))
        self.assertTrue(any(gap.startswith('Model row 6:') and 'CA' in gap for gap in gaps))
