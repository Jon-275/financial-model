"""Test Missouri settlement from the actual ordered workbook's active literals."""

from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree as E

import input_order
from legacy_risk_fixture import legacy_risk_fixture
from risk_engine.missouri_bracket_forecast import MissouriBracketBasis, MissouriBracketForecast
from risk_engine.missouri_ordered_inputs import MissouriOrdered2027Facts, settle_missouri_ordered_2027
from xlsx_values import X, sheet_parts, write_values


SOURCE = legacy_risk_fixture(use_override=False)
_NO_EXTRA_CASH = (13, 14, 25, 27, 31, 32, 33, 34, 35, 38, 42, 43, 44, 46, 47, 51, 52, 59, 68, 101, 127, 128)
_SINGLE = {
    'B4': 1, 'B130': 2026, **{f'D{row}': 0 for row in _NO_EXTRA_CASH},
    'D8': 61, 'D10': 62, 'D11': 1, 'D12': 0, 'D26': 5_000, 'D36': 1_000, 'D37': 500,
    'D48': 1, 'D53': 62, 'D67': 75, 'D97': 1, 'D136': 'MO', 'D137': 'Single',
}
_JOINT = {
    'B4': 2, 'B130': 2026, **{f'E{row}': 0 for row in _NO_EXTRA_CASH},
    'E8': 61, 'E9': 60, 'E10': 63, 'E11': 2, 'E12': 40_000, 'E26': 2_000,
    'E36': 37_000, 'E37': 20_000, 'E48': 1, 'E53': 65, 'E54': 999, 'E67': 75,
    'E97': 2, 'E126': .75, 'E136': 'MO', 'E137': 'Joint',
}


class MissouriOrderedInputTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Use the existing named state forecast and explicit external facts."""
        cls.policy = MissouriBracketForecast(
            year=2027, basis=MissouriBracketBasis.INDEXED_AT_2026_RATES,
            assumed_october_2025_cpi=Decimal('324.800'),
        )
        cls.single = MissouriOrdered2027Facts(
            full_year_missouri_resident=True, standard_deduction=True, cash_and_tax_scope_confirmed=True,
            year_end_ages=(62,), accessible_traditional=Decimal('1000'),
        )
        cls.joint = replace(cls.single, year_end_ages=(62, 61), accessible_traditional=Decimal(0))

    def write(self, destination: Path, edits: dict[str, object], *, source: Path = SOURCE) -> None:
        """Set active visible literals only. Never edit the source workbook."""
        write_values(source, destination, {input_order.SHEET: input_order.fixture_entries(edits)})

    def mutate(self, source: Path, target: Path, sheet: str, address: str, value: str | int | float) -> None:
        """Replace one test cell without resaving the large workbook."""
        with ZipFile(source) as original, ZipFile(target, 'x', ZIP_DEFLATED) as changed:
            part = sheet_parts(original)[sheet]
            for name in original.namelist():
                data = original.read(name)
                if name == part:
                    root = E.fromstring(data)
                    cell = root.find(f'.//{X}c[@r="{address}"]')
                    for child in list(cell):
                        cell.remove(child)
                    cell.attrib.pop('t', None)
                    if isinstance(value, str):
                        E.SubElement(cell, X + 'f').text = value[1:]
                    else:
                        E.SubElement(cell, X + 'v').text = str(value)
                    data = E.tostring(root)
                changed.writestr(name, data)

    def test_single_uses_retirement_budget_and_shared_expense(self) -> None:
        """Check a designated account withdrawal and 2027 shared expense from physical inputs."""
        with TemporaryDirectory() as directory:
            target = Path(directory) / 'single.xlsm'
            original = sha256(SOURCE.read_bytes()).hexdigest()
            self.write(target, {**_SINGLE, 'A75': 'Gutter repair', 'B75': 2027, 'C75': 25,
                                'A76': 'Later repair', 'B76': 2028, 'C76': 900})
            before = sha256(target.read_bytes()).hexdigest()
            result = settle_missouri_ordered_2027(target, self.policy, self.single)
            self.assertEqual(result.source_sha256, before)
            self.assertEqual(result.scenario_number, 1)
            self.assertEqual(result.layout_version, input_order.NATIVE_VERSION)
            self.assertEqual(result.owner_wages, (Decimal(0),))
            self.assertEqual(result.traditional_owner, 1)
            self.assertEqual(result.federal_payroll, 0)
            annual = result.settlement
            self.assertEqual(annual.opening.year, 2027)
            self.assertEqual(annual.bills_due_cents, 52_500)
            self.assertEqual(annual.funding.owner_draw_cents, (52_500,))
            self.assertEqual(annual.current_tax_paid, 0)
            self.assertEqual(annual.current_bills_paid, 525)
            self.assertEqual(annual.next_opening.owners[0].balance, 4_475)
            self.assertEqual(sha256(target.read_bytes()).hexdigest(), before)
            self.assertEqual(sha256(SOURCE.read_bytes()).hexdigest(), original)

    def test_joint_reads_selected_wage_split_and_owned_retirement_account(self) -> None:
        """Keep wages, tax and retirement ownership distinct for a non-default scenario."""
        with TemporaryDirectory() as directory:
            target = Path(directory) / 'joint.xlsm'
            self.write(target, _JOINT)
            result = settle_missouri_ordered_2027(target, self.policy, self.joint)
            self.assertEqual(result.scenario_number, 2)
            self.assertEqual(result.owner_wages, (Decimal(30_000), Decimal(10_000)))
            self.assertEqual(result.traditional_owner, 2)
            self.assertEqual(result.federal_payroll, Decimal(3_060))
            annual = result.settlement
            self.assertEqual(annual.opening.filing, 'MFJ')
            self.assertEqual(annual.funding.first_owner, 2)
            self.assertEqual(annual.funding.owner_draw_cents, (0, 0))
            self.assertAlmostEqual(float(annual.funding.quote.federal.federal_ordinary), 680)
            self.assertAlmostEqual(float(annual.funding.quote.missouri.tax.total_tax), 92.315)
            self.assertAlmostEqual(float(annual.next_opening.bills_payable), 832.315)
            self.assertEqual(tuple(owner.balance for owner in annual.next_opening.owners), (0, 2_000))

    def test_retired_joint_draw_uses_only_the_selected_spouse_account(self) -> None:
        """Use a confirmed spouse balance and preserve the source owner of the taxable draw."""
        with TemporaryDirectory() as directory:
            target = Path(directory) / 'spouse.xlsm'
            self.write(target, {**_JOINT, 'E10': 62, 'E37': 1_000})
            facts = replace(self.joint, accessible_traditional=Decimal(2_000))
            result = settle_missouri_ordered_2027(target, self.policy, facts)
            self.assertEqual(result.owner_wages, (0, 0))
            self.assertEqual(result.settlement.funding.owner_draw_cents, (0, 100_000))
            self.assertEqual(tuple(owner.federal_agi for owner in result.settlement.funding.quote.owner_income), (0, 1_000))
            self.assertEqual(tuple(owner.balance for owner in result.settlement.next_opening.owners), (0, 1_000))

    def test_payroll_uses_2027_wage_cap_and_preserves_fractional_cent_tax(self) -> None:
        """Check a covered worker one cent over the published Social Security cap."""
        with TemporaryDirectory() as directory:
            target = Path(directory) / 'wage-cap.xlsm'
            self.write(target, {**_SINGLE, 'D10': 63, 'D12': 192_300.01})
            result = settle_missouri_ordered_2027(
                target, self.policy, replace(self.single, accessible_traditional=Decimal(0)),
            )
            self.assertEqual(result.federal_payroll, Decimal('14710.950145'))
            self.assertEqual(result.settlement.funding.quote.federal_payroll_tax, 14_710.950145)

    def test_confirmed_senior_uses_the_actual_tax_age_and_deduction(self) -> None:
        """Apply the senior rule only with an independently confirmed eligible owner."""
        with TemporaryDirectory() as directory:
            target = Path(directory) / 'senior.xlsm'
            self.write(target, {**_SINGLE, 'D8': 64, 'D10': 66, 'D12': 30_000, 'D53': 66})
            facts = replace(self.single, year_end_ages=(65,), accessible_traditional=Decimal(0))
            with self.assertRaisesRegex(ValueError, 'confirm each eligible senior'):
                settle_missouri_ordered_2027(target, self.policy, facts)
            result = settle_missouri_ordered_2027(
                target, self.policy, replace(facts, confirmed_senior_owners=(1,)),
            )
            quote = result.settlement.funding.quote
            self.assertEqual(quote.enhanced_senior_deduction, 6_000)
            self.assertAlmostEqual(quote.federal.federal_ordinary, 530)
            self.assertEqual(quote.missouri.tax.standard_deduction, 18_700)

    def test_refuses_wrong_state_missing_owner_and_unsupported_cash_facts(self) -> None:
        """Refuse ambiguity before producing a partial annual result."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaisesRegex(ValueError, 'literal MO'):
                settle_missouri_ordered_2027(SOURCE, self.policy, self.single)
            with self.assertRaisesRegex(ValueError, 'explicit 2027 Missouri'):
                settle_missouri_ordered_2027(SOURCE, None, self.single)
            with self.assertRaisesRegex(ValueError, 'Confirm Missouri residency'):
                replace(self.single, cash_and_tax_scope_confirmed=False)
            for n, (edits, facts, message) in enumerate((
                ({'E97': None}, self.joint, 'Traditional owner'),
                ({'E126': None}, self.joint, 'wage share'),
                ({'E126': .750000001}, self.joint, 'whole cents'),
                ({'E44': 100}, self.joint, 'Social Security'),
                ({'E25': 100}, self.joint, 'brokerage'),
                ({'E33': 100}, self.joint, 'contributions'),
                ({'B130': 2027}, self.joint, 'Opening year'),
                ({'E67': 61}, self.joint, 'required distributions'),
                ({}, replace(self.joint, year_end_ages=(62, 62)), 'age'),
                ({}, replace(self.joint, accessible_traditional=Decimal(1)), 'while working'),
                ({'E10': 62}, replace(self.joint, accessible_traditional=Decimal(2_001)), 'opening balance'),
            )):
                with self.subTest(message=message):
                    target = root / f'unsupported-{n}.xlsm'
                    self.write(target, {**_JOINT, **edits})
                    with self.assertRaisesRegex(ValueError, message):
                        settle_missouri_ordered_2027(target, self.policy, facts)

    def test_refuses_calculated_input_broken_relay_and_altered_federal_payroll(self) -> None:
        """Screen formulas, shifted schema and rates from the same immutable file."""
        changes = (
            (input_order.SHEET, input_order.ENTRIES['E126'], '=0.75', 'literal'),
            ('Inputs', 'E97', 2, 'calculation link'),
            ('Tax_Tables', 'B50', .0625, 'published federal payroll'),
            ('Tax_Tables', 'D6', '=B6+0', 'reviewed federal bracket rate'),
        )
        with TemporaryDirectory() as directory:
            root = Path(directory)
            self.write(root / 'joint.xlsm', _JOINT)
            for n, (sheet, cell, value, message) in enumerate(changes):
                with self.subTest(sheet=sheet):
                    target = root / f'changed-{n}.xlsx'
                    self.mutate(root / 'joint.xlsm', target, sheet, cell, value)
                    with self.assertRaisesRegex(ValueError, message):
                        settle_missouri_ordered_2027(target, self.policy, self.joint)
