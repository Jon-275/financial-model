"""Read proposed Missouri owner inputs from the shared workbook source."""

from contextlib import closing
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from zipfile import ZipFile

from openpyxl import load_workbook

import input_order
from missouri_brokerage_intake import read_missouri_brokerage
from ordered_input_reader import OrderedInputWorkbook
from package_model import paths, read, x
from shared_cash_native_source import RETIREMENT_EDITOR, require_retirement_source_bytes
from test_risk_ordered_state_catalog_preflight import SOFFICE, build
from test_risk_oregon_ordered_marketplace import edit_state_cell
from workbook_recalc import recalculate
from xlsx_read import Workbook
from xlsx_values import write_values


OPTION = '--test-shared-missouri-brokerage-intake'


class MissouriBrokerageIntakeTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Build the protected shared source without assembling a prepared bank."""
        directory = TemporaryDirectory(prefix='shared-missouri-intake-')
        cls.addClassCleanup(directory.cleanup)
        cls.root = Path(directory.name)
        cls.source = build(cls.root / 'build', OPTION)

    def fixture(self, name: str, *, slot: int = 2, filing: str = 'Joint',
                state: str = 'MO', edits: dict[str, object] | None = None) -> Path:
        """Edit the actual unlocked State Details and Plan Inputs controls."""
        column = 'DEF'[slot-1]
        single = filing == 'Single'
        pooled = {25: 80_000 if single else 140_000, 51: 60_000 if single else 100_000}
        owners = {39: 80_000 if single else 90_000, 40: 60_000 if single else 65_000,
                  41: 'retained' if single else 50_000, 42: 'retained' if single else 35_000}
        target = self.root / f'{name}.xlsx'
        write_values(self.source, target, {
            'Inputs': {'B4': slot, f'{column}136': state, f'{column}137': filing,
                       **{f'{column}{row}': amount for row, amount in pooled.items()}},
            'State Details': {**{f'{column}{row}': amount for row, amount in owners.items()}, **(edits or {})},
        })
        return target

    def test_preview_controls_are_authored_and_release_validation_refuses_them(self) -> None:
        """Verify protection, ordinary dropdowns and deliberate source-only qualification."""
        with ZipFile(self.source) as archive:
            parts = paths(archive)
            styles = read(archive, 'xl/styles.xml').find(x('cellXfs'))
            details = read(archive, parts['State Details'])
            editor = read(archive, parts[input_order.SHEET])
            self.assertEqual(details.find(x('sheetProtection')).get('sheet'), '1')
            validate = {rule.get('sqref'): rule.findtext(x('formula1')) for rule in editor.iter(x('dataValidation'))}
            for column in 'DEF':
                self.assertIn('MO', validate[input_order.ENTRIES[f'{column}136']].strip('"').split(','))
                self.assertEqual(set(validate[input_order.ENTRIES[f'{column}137']].strip('"').split(',')),
                                 {'Joint', 'Single'})
                for row in range(39, 43):
                    owned = details.find(f'.//{x("c")}[@r="{column}{row}"]')
                    self.assertIsNone(owned.find(x('f')))
                    self.assertEqual(styles[int(owned.get('s'))].find(x('protection')).get('locked'), '0')
            marker = details.find(f'.//{x("c")}[@r="H38"]')
            self.assertIsNone(marker.find(x('f')))
            marker_style = styles[int(marker.get('s'))].find(x('protection'))
            self.assertTrue(marker_style is None or marker_style.get('locked') == '1')
        self.assertIsNone(require_retirement_source_bytes(self.source.read_bytes(), missouri_intake=True))
        with self.assertRaisesRegex(ValueError, 'Missouri.*intake'):
            require_retirement_source_bytes(self.source.read_bytes())

    def test_reconciles_selected_entries_without_rewriting_the_pool(self) -> None:
        """Accept the approved Single and asymmetric Joint amounts in every editable column."""
        cases = ((1, 'Single', (('80000', '60000'),)),
                 (2, 'Joint', (('90000', '65000'), ('50000', '35000'))),
                 (3, 'Joint', (('90000', '65000'), ('50000', '35000'))))
        for slot, filing, expected in cases:
            with self.subTest(slot=slot, filing=filing):
                case = self.fixture(f'ordinary-{slot}', slot=slot, filing=filing)
                receipt = require_retirement_source_bytes(case.read_bytes(), missouri_intake=True)
                with closing(load_workbook(case, read_only=True)) as workbook:
                    editor = OrderedInputWorkbook(workbook, expected_layout=RETIREMENT_EDITOR)
                    self.assertIsNotNone(receipt)
                    self.assertEqual(receipt.scenario, slot)
                    self.assertEqual(receipt.filing_profile, filing)
                    self.assertEqual(
                        tuple((owner.value, owner.basis) for owner in receipt.owners),
                        tuple((Decimal(value), Decimal(basis)) for value, basis in expected),
                    )
                    for field, amount in ((25, receipt.pool.value), (51, receipt.pool.basis)):
                        self.assertEqual(Decimal(str(editor.inputs[f'{"DEF"[slot-1]}{field}'].value)), amount)

    def test_explicit_joint_zero_accepts_a_positive_account_with_an_embedded_loss(self) -> None:
        """Keep the spouse's zero entries and allow the primary's signed basis."""
        case = self.fixture('embedded-loss', edits={
            'E39': 140_000, 'E40': 100_000, 'E41': 0, 'E42': 0,
        })
        loss = self.root / 'embedded-loss-adjusted.xlsx'
        write_values(case, loss, {'Inputs': {'E51': 150_000}, 'State Details': {'E40': 150_000}})
        with closing(load_workbook(loss, read_only=True)) as workbook:
            receipt = read_missouri_brokerage(OrderedInputWorkbook(workbook, expected_layout=RETIREMENT_EDITOR))
            self.assertIsNotNone(receipt)
            primary, spouse = receipt.owners
            self.assertGreater(primary.basis, primary.value)
            self.assertEqual((spouse.value, spouse.basis), (Decimal(0), Decimal(0)))

    def test_requires_a_correction_for_missing_unsupported_or_unbalanced_entries(self) -> None:
        """Report the affected person or the exact Plan Inputs total that must match."""
        cases = (
            ('blank', {'E42': None}, r'Enter your spouse’s opening brokerage cost basis on State Details'),
            ('text', {'E42': '0'}, r'Your spouse’s opening brokerage cost basis.*number'),
            ('value-mismatch', {'E41': 49_999.99}, r'brokerage values.*\$140,000.*Plan Inputs'),
            ('basis-mismatch', {'E42': 35_000.01}, r'cost bases.*\$100,000.*Plan Inputs'),
            ('no-account', {'E41': 0, 'E42': 35_000}, r'positive brokerage value for your spouse'),
            ('unqualified-layout', {'H38': None}, r'Missouri brokerage section.*State Details'),
        )
        for name, edits, reason in cases:
            with self.subTest(name=name):
                case = self.fixture(name, edits=edits)
                with closing(load_workbook(case, read_only=True)) as workbook:
                    editor = OrderedInputWorkbook(workbook, expected_layout=RETIREMENT_EDITOR)
                    with self.assertRaisesRegex(ValueError, reason):
                        read_missouri_brokerage(editor)

    def test_formula_is_rejected_and_inactive_state_details_are_ignored(self) -> None:
        """Use literal facts and retain inactive Missouri entries without inspecting them."""
        entered = self.fixture('literal')
        formula = self.root / 'formula.xlsx'
        edit_state_cell(entered, formula, 'E42', formula='35000', sheet='State Details')
        with closing(load_workbook(formula, read_only=True)) as workbook:
            editor = OrderedInputWorkbook(workbook, expected_layout=RETIREMENT_EDITOR)
            with self.assertRaisesRegex(ValueError, 'literal'):
                read_missouri_brokerage(editor)
        after_switch = self.fixture('texas', slot=3, filing='Single', state='TX', edits={'H38': None, 'F39': 'retained'})
        with closing(load_workbook(after_switch, read_only=True)) as workbook:
            editor = OrderedInputWorkbook(workbook, expected_layout=RETIREMENT_EDITOR)
            self.assertIsNone(read_missouri_brokerage(editor))
            self.assertEqual(workbook['State Details']['F39'].value, 'retained')

    def test_formula_cannot_make_a_missouri_scenario_look_inactive(self) -> None:
        """Refuse a formula-derived jurisdiction before choosing the owner route."""
        entered = self.fixture('state-literal')
        formula = self.root / 'state-formula.xlsx'
        edit_state_cell(entered, formula, input_order.ENTRIES['E136'], formula='"MO"', sheet=input_order.SHEET)
        with closing(load_workbook(formula, read_only=True)) as workbook:
            editor = OrderedInputWorkbook(workbook, expected_layout=RETIREMENT_EDITOR)
            with self.assertRaisesRegex(ValueError, 'state tax jurisdiction.*Plan Inputs'):
                read_missouri_brokerage(editor)

    def test_candidate_validation_rejects_basis_edits_and_a_formula_marker(self) -> None:
        """Re-read saved physical entries and require a genuine locked version marker."""
        balanced = self.fixture('balanced')
        self.assertIsNotNone(require_retirement_source_bytes(balanced.read_bytes(), missouri_intake=True))
        changed = self.root / 'basis-edit.xlsx'
        write_values(balanced, changed, {'Inputs': {'E51': 100_000.01}})
        with self.assertRaisesRegex(ValueError, r'cost bases.*\$100,000.01.*Plan Inputs'):
            require_retirement_source_bytes(changed.read_bytes(), missouri_intake=True)
        formula = self.root / 'version-formula.xlsx'
        edit_state_cell(balanced, formula, 'H38', formula='"missouri-opening-brokerage-v1"', sheet='State Details')
        with self.assertRaisesRegex(ValueError, 'literal.*marker'):
            require_retirement_source_bytes(formula.read_bytes(), missouri_intake=True)
        alias = self.root / 'wrong-account-link.xlsx'
        edit_state_cell(balanced, alias, 'G43', formula='Inputs!$B$26', sheet='State Details')
        with self.assertRaisesRegex(ValueError, 'State Details!G43'):
            require_retirement_source_bytes(alias.read_bytes(), missouri_intake=True)

    @skipUnless(SOFFICE, 'LibreOffice Calc is required for saved workbook verification')
    def test_saved_preview_keeps_the_inputs_current_and_calculations_closed(self) -> None:
        """Reopen a real Calc save and reconcile the visible aliases and readiness values."""
        balanced = self.fixture('save-preview')
        armed = self.root / 'selected-trial.xlsx'
        write_values(balanced, armed, {'Risk_Trials': {'B3': 1}})
        before = require_retirement_source_bytes(armed.read_bytes(), missouri_intake=True)
        self.assertIsNotNone(before)
        saved = self.root / 'saved'
        saved.mkdir()
        reopened = recalculate(armed, saved, self.root / 'office-profile', str(SOFFICE), 360)
        self.assertEqual(require_retirement_source_bytes(reopened.read_bytes(), missouri_intake=True), before)
        with Workbook(reopened) as workbook:
            self.assertIn('Base projection and market risk are unavailable', workbook['Inputs']['B129'].value)
            self.assertEqual(workbook['Inputs']['B70'].value, 0)
            self.assertEqual(workbook['Trial_Inputs']['B70'].value, 0)
            self.assertEqual(workbook['Risk_Trials']['C7'].value, 0)
            self.assertIsNone(workbook['Projection']['AT6'].value)
            self.assertEqual(workbook['State Details']['D3'].value, 'Scenario 2 · MO · Joint')
            self.assertEqual(workbook['State Details']['G43'].value, before.pool.value)
            self.assertEqual(workbook['State Details']['G44'].value, before.pool.basis)
