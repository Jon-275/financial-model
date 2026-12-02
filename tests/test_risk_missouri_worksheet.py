"""Recalculate the macro-free diagnostic and compare every displayed cash result."""

from dataclasses import dataclass, replace
from decimal import Decimal
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from openpyxl import Workbook as AuthorWorkbook

from missouri_worksheet import CASE, SEARCH, _state_bracket, build_missouri_worksheet
from risk_engine.missouri_annual import MissouriAnnualOpening, MissouriOpeningOwner, settle_missouri_2027_annual
from risk_engine.missouri_cash_oracle import settle_missouri_2027_cash
from risk_engine.missouri_funding import quote_missouri_2027_owner_draws
import test_risk_missouri_2027_funding as funding_cases
from xlsx_read import Workbook, q, scan_errors, sheet_parts


SOFFICE = os.environ.get('SOFFICE_BIN') or shutil.which('soffice')


@dataclass(frozen=True, slots=True)
class WorksheetCase:
    """Represent the same fictional case in the workbook and Python readers."""

    edits: dict[str, object]
    selected: bool = False


@skipUnless(SOFFICE, 'LibreOffice Calc is required for worksheet reconciliation')
class MissouriWorksheetTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Load the reviewed workbook's federal tax cells for the comparison."""
        cls.funding = funding_cases.Missouri2027FundingTests
        cls.funding.setUpClass()

    def case_values(self, changes: dict[str, object]) -> dict[str, object]:
        """Use valid literals with empty accounts unless the test supplies a balance."""
        return {
            'B4': 2027, 'B5': 'Single', 'B6': 1, 'B7': 1,
            'B10': 61, 'C10': 0, 'B11': 0, 'C11': 0, 'B12': 0, 'C12': 0,
            'B13': 0, 'C13': 0, 'B14': 0, 'C14': 0,
            'B16': 0, 'B17': 0, 'B18': 0, 'B19': 0, 'B20': 0, **changes,
        }

    def recalculate(self, root: Path, sources: tuple[Path, ...]) -> Path:
        """Save the authorized fixture files from a fresh headless Calc profile."""
        calculated = root / 'calculated'
        calculated.mkdir()
        result = subprocess.run(
            [SOFFICE, f'-env:UserInstallation={(root / "calc-profile").as_uri()}', '--headless',
             '--convert-to', 'xlsx', '--outdir', str(calculated), *(str(path) for path in sources)],
            check=True, capture_output=True, text=True, timeout=90,
        )
        for path in sources:
            self.assertTrue((calculated / path.name).exists(), result.stdout + result.stderr)
        return calculated

    def test_calc_selects_missouri_brackets_at_fine_unit_boundaries(self) -> None:
        """Compare the numeric ceiling and its adjacent units in both quote locations."""
        authored = AuthorWorkbook()
        chart = authored.active
        chart.title = 'State brackets'
        candidates = authored.create_sheet('Proposed draws')
        expected = []
        for band, upper in enumerate(self.funding.brackets.upper_bounds, 1):
            ceiling = upper * 100_000_000
            chart[f'D{46 + band}'] = ceiling
            for adjustment in (-1, 0, 1):
                row = len(expected) + 1
                expected.append(band + int(adjustment > 0))
                for sheet, basis in ((chart, ''), (candidates, "'State brackets'!")):
                    sheet[f'A{row}'] = ceiling + adjustment
                    formula = _state_bracket(f'A{row}', basis)
                    self.assertNotIn('&', formula, 'Avoid converting fine-unit taxable amounts to text.')
                    sheet[f'B{row}'] = '=' + formula
        with TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / 'brackets.xlsx'
            authored.save(path)
            with Workbook(self.recalculate(root, (path,)) / path.name) as calculated:
                scan_errors(calculated)
                for name in (chart.title, candidates.title):
                    self.assertEqual([calculated[name][f'B{row}'].value for row in range(1, len(expected) + 1)], expected)

    def compare_case(self, path: Path, case: WorksheetCase) -> None:
        """Compare tax, ledger, order choice and both dated owner balances."""
        values = self.case_values(case.edits)
        first, bills = int(values['B7']), Decimal(str(values['B20']))
        filing = 'MFJ' if values['B5'] == 'Joint' else 'Single'
        owners = tuple(self.funding.owner(
            float(values[f'{col}11']), opening=float(values[f'{col}12']), accessible=float(values[f'{col}13']),
            withdrawal=float(values[f'{col}14']), owner_number=number,
        ) for number, col in enumerate('BC' if filing == 'MFJ' else 'B', 1))
        owners = tuple(replace(owner, income=replace(owner.income, age=int(values[f'{col}10']) + 1))
                       for owner, col in zip(owners, 'BC'[:len(owners)], strict=True))
        ordinary = sum(Decimal(str(owner.income.federal_ordinary_before_social_security)) for owner in owners)
        carry_cash, prior_tax, prior_bills = (Decimal(str(values[f'B{row}'])) for row in (17, 18, 19))
        income = self.funding.income(float(ordinary), float(values['B16']))
        quote = quote_missouri_2027_owner_draws(self.funding.brackets, filing, self.funding.tables, income, owners)
        current_tax = quote.cash_tax_due
        draws = tuple(Decimal(str(owner.withdrawal)) for owner in owners)
        closures = tuple(Decimal(str(owner.opening_balance)) - draw for owner, draw in zip(owners, draws, strict=True))
        # Reconstruct one proposed ledger independently of the worksheet's row formulas.
        available = carry_cash + ordinary + sum(draws)
        settled = {}
        for label, due in (('prior tax', prior_tax), ('current tax', current_tax),
                           ('prior bills', prior_bills), ('bills', bills)):
            paid = min(available, due)
            available -= paid
            settled[label] = paid
        unpaid_tax = prior_tax + current_tax - settled['prior tax'] - settled['current tax']
        unpaid_bills = prior_bills + bills - settled['prior bills'] - settled['bills']
        direction = 'Shortfall' if unpaid_tax or unpaid_bills else 'Cash left' if available else 'Exactly covered'
        with Workbook(path) as workbook:
            scan_errors(workbook)
            sheet = workbook[CASE]
            self.assertEqual((sheet['B22'].value, sheet['B23'].value), ('Ready', direction))
            for row, expected in {
                24: quote.eligible_federal_income_tax, 25: quote.missouri.tax.total_tax, 26: current_tax,
                27: settled['prior tax'], 28: settled['current tax'], 29: settled['prior bills'], 30: settled['bills'],
                34: available, 35: unpaid_tax, 36: unpaid_bills,
            }.items():
                self.assertAlmostEqual(sheet[f'B{row}'].value, float(expected), delta=2e-8)
            self.assertEqual(sheet['B31'].value, 2028)
            for index, (owner, balance) in enumerate(zip(owners, closures, strict=True)):
                col = 'BC'[index]
                self.assertEqual(sheet[f'{col}32'].value, owner.income.age)
                self.assertEqual(Decimal(str(sheet[f'{col}33'].value)), balance)
                self.assertAlmostEqual(sheet[f'{col}37'].value, quote.missouri.tax.owner_taxable_income[index], delta=2e-8)
                self.assertAlmostEqual(sheet[f'{col}38'].value, quote.missouri.tax.owner_tax[index], delta=2e-8)
            if filing == 'Single':
                self.assertIsNone(sheet['C33'].value)

        if case.selected:
            opening = MissouriAnnualOpening(
                year=2027, filing=filing, cash=carry_cash, tax_payable=prior_tax, bills_payable=prior_bills,
                owners=tuple(MissouriOpeningOwner(owner.owner_number, owner.income.age - 1,
                                                  Decimal(str(owner.opening_balance))) for owner in owners),
            )
            annual = settle_missouri_2027_annual(
                self.funding.brackets, self.funding.tables, opening, income,
                tuple(replace(owner, withdrawal=0) for owner in owners),
                first_owner=first, bills_due_cents=int(bills * 100),
            )
            self.assertEqual(annual.funding.owner_draw_cents, tuple(int(draw * 100) for draw in draws))
            self.assertEqual(tuple(owner.balance for owner in annual.next_opening.owners), closures)
            self.assertEqual((annual.next_opening.cash, annual.next_opening.tax_payable, annual.next_opening.bills_payable),
                             (available, unpaid_tax, unpaid_bills))

    def test_calc_reprices_tax_cliffs_and_matches_the_dated_handoff(self) -> None:
        """Check exact cash directions, both owner bases and refusal in one Calc run."""
        single_exact = {'B11': 16_602, 'B12': 10_000, 'B16': .10, 'B17': .004,
                        'B18': .001, 'B19': .003, 'B20': 16_601.70}
        single_deduction = {'B11': 49_999.98, 'B12': 10_000, 'B13': .06, 'B20': 44_908.92}
        chart = {'B11': 25_159.98, 'B12': 10_000, 'B13': .07, 'B20': 24_095.36}
        joint = {'B5': 'Joint', 'C10': 61, 'B11': 33_879.98, 'C11': 22_120,
                 'B12': 10_000, 'C12': 12_000, 'B13': .70, 'C13': .70, 'B20': 53_035.64}
        reversed_joint = {**joint, 'B7': 2, 'B11': 22_120, 'C11': 33_879.98}
        cases = (
            WorksheetCase(single_exact, True), WorksheetCase({**single_exact, 'B16': .099}, True),
            WorksheetCase({**single_exact, 'B16': .101}, True),
            WorksheetCase({**single_deduction, 'B14': .02}, True), WorksheetCase({**single_deduction, 'B14': .03}),
            WorksheetCase({**chart, 'B14': .02}, True), WorksheetCase({**chart, 'B14': .03}),
            WorksheetCase({**joint, 'B14': .01}, True), WorksheetCase({**joint, 'B14': .02}),
            WorksheetCase({**reversed_joint, 'C14': .02}), WorksheetCase({**reversed_joint, 'C14': .03}),
            WorksheetCase({**joint, 'B11': 59_699.99, 'C11': 300, 'B14': .13}),
            WorksheetCase({**joint, 'B11': 299.99, 'C11': 59_700, 'B14': 0}),
            WorksheetCase({**joint, 'B13': .01, 'B14': .01, 'C14': .05}),
            WorksheetCase({**joint, 'B10': 59, 'C10': 63, 'B14': .01}, True),
        )
        refused = {
            'year': {**single_exact, 'B4': 2028}, 'access': {**chart, 'B14': .08},
            'formula': {**single_exact, 'B4': '=2027'}, 'missing': {**single_exact, 'B18': None},
            'household-error': {**single_exact, 'B5': '=1/0'},
            'order': {**joint, 'C14': .01}, 'scope': {**single_exact, 'B6': 0},
            'single-other': {**single_exact, 'C10': -1, 'C11': 1},
            'unsafe-cash': {**single_exact, 'B17': 75_000},
            'unsafe-tax': {'B11': 50_000, 'B18': 75_000},
        }
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            sources = [root / f'case-{number:02d}.xlsx' for number in range(len(cases))]
            rejects = {root / f'reject-{name}.xlsx': edits for name, edits in refused.items()}
            for path, candidate in zip(sources, cases, strict=True):
                build_missouri_worksheet(path, self.funding.brackets, edits=self.case_values(candidate.edits))
                with ZipFile(path) as archive:
                    self.assertFalse(any('vbaProject' in name for name in archive.namelist()))
            for path, edits in rejects.items():
                build_missouri_worksheet(path, self.funding.brackets, edits=self.case_values(edits))
            calculated = self.recalculate(root, (*sources, *rejects))
            for path, case in zip(sources, cases, strict=True):
                with self.subTest(path=path.name):
                    self.compare_case(calculated / path.name, case)
            for path in rejects:
                with self.subTest(path=path.name), Workbook(calculated / path.name) as workbook:
                    if path.stem == 'reject-household-error':
                        errors = [(tab.title, cell.coordinate) for tab in workbook for row in tab.iter_rows()
                                  for cell in row if cell.data_type == 'e']
                        self.assertEqual(errors, [(CASE, 'B5')])
                    else:
                        scan_errors(workbook)
                    sheet = workbook[CASE]
                    self.assertNotEqual(sheet['B22'].value, 'Ready')
                    for row in range(23, 39):
                        self.assertIsNone(sheet[f'B{row}'].value)

    def test_calc_selects_first_funding_or_earliest_best_after_tax(self) -> None:
        """Verify automatic owner draws, cliff recovery and a fully evaluated cutoff."""
        deduction = {'B11': 49_999.98, 'B12': 10_000, 'B20': 44_908.93}
        joint = {'B5': 'Joint', 'C10': 61, 'B11': 33_879.98, 'C11': 22_120, 'B12': 10_000, 'C12': 12_000,
                 'B13': .70, 'C13': .70, 'B20': 53_035.65}
        casebook = {
            'first-before-joint-cliff': ({**joint, 'B20': 53_035.64}, (1, 0), True),
            'recovery-after-joint-cliff': (joint, (55, 0), True),
            'other-owner-avoids-cliff': ({**joint, 'B7': 2}, (0, 3), True),
            'best-before-federal-cliff': ({**deduction, 'B13': .06}, (2,), False),
            'recovery-after-federal-cliff': ({**deduction, 'B13': 22}, (2_118,), True),
            'last-cent': ({'B12': 40, 'B13': 25, 'B20': 25}, (2_500,), True),
            'unfunded-full-domain': ({'B12': 40, 'B13': 25, 'B20': 25.01}, (2_500,), False),
            'second-owner-spill': ({'B5': 'Joint', 'B7': 2, 'C10': 61, 'B12': 50, 'C12': 60,
                                    'B13': .03, 'C13': .02, 'B20': .04}, (2, 2), True),
            'exact-current-tax': ({'B11': 16_602, 'B16': .10, 'B20': 16_601.70}, (0,), True),
        }
        refuses = {
            'beyond-capacity': ({'B12': 40, 'B13': 25.01}, 'Use no more than $25 of accessible balances'),
            'unsafe-domain': ({'B11': 20_000, 'B20': 74_900}, 'Keep every candidate within $75,000 of obligations'),
            'formula-access': ({'B12': 40, 'B13': '=0'}, 'Enter literal data in every input'),
        }
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            paths = tuple(root / f'{name}.xlsx' for name in (*casebook, *refuses, 'selected-overwritten'))
            for name, (edits, *_) in {**casebook, **refuses}.items():
                actual = {key: value for key, value in self.case_values(edits).items() if key not in ('B14', 'C14')}
                build_missouri_worksheet(root / f'{name}.xlsx', self.funding.brackets, automatic=True, edits=actual)
            with (ZipFile(root / 'first-before-joint-cliff.xlsx') as original,
                  ZipFile(root / 'selected-overwritten.xlsx', 'x') as edited):
                part = sheet_parts(original)[CASE]
                xml = ET.fromstring(original.read(part))
                draw_cell = xml.find(f'.//{q("c")}[@r="B14"]')
                draw_cell.remove(draw_cell.find(q('f')))
                ET.SubElement(draw_cell, q('v')).text = '0.02'
                for member in original.infolist():
                    edited.writestr(member, ET.tostring(xml) if member.filename == part else original.read(member))
            calculated = self.recalculate(root, paths)
            for name, (edits, predicted_draws, funded) in casebook.items():
                with self.subTest(case=name):
                    values = self.case_values(edits)
                    first = int(values['B7'])
                    filing = 'MFJ' if values['B5'] == 'Joint' else 'Single'
                    columns = 'BC' if filing == 'MFJ' else 'B'
                    total = sum(Decimal(str(values[f'{col}11'])) for col in columns)
                    owners = tuple(self.funding.owner(
                        float(values[f'{col}11']), opening=float(values[f'{col}12']),
                        accessible=float(values[f'{col}13']), owner_number=number,
                    ) for number, col in enumerate(columns, 1))
                    carry = Decimal(str(values['B17'])) - Decimal(str(values['B18'])) - Decimal(str(values['B19']))
                    expected = settle_missouri_2027_cash(
                        self.funding.brackets, filing, self.funding.tables, self.funding.income(float(total), float(values['B16'])),
                        owners, first_owner=first, cash_before_draw_cents=int(total * 100), bills_due_cents=int(
                            Decimal(str(values['B20'])) * 100,
                        ), cash_adjustment=carry,
                    )
                    self.assertEqual((expected.owner_draw_cents, expected.funded), (predicted_draws, funded))
                    path = calculated / f'{name}.xlsx'
                    with Workbook(path) as workbook:
                        sheet = workbook[CASE]
                        self.assertEqual(sheet['B22'].value, 'Ready')
                        self.assertEqual(sheet['B39'].value, 'First funded draw' if funded else 'Least unpaid amount')
                        self.assertEqual(tuple(int(Decimal(str(sheet[f'{col}14'].value)) * 100) for col in columns),
                                         predicted_draws)
                        search = workbook[SEARCH]
                        self.assertEqual(search['B4'].value, sum(predicted_draws))
                        self.assertEqual(search['A2509'].value, 2_500)
                    solved = {f'{col}14': cents / 100 for col, cents in zip(columns, predicted_draws, strict=True)}
                    self.compare_case(path, WorksheetCase({**edits, **solved}, True))
            for name, (_, reason) in refuses.items():
                with self.subTest(case=name), Workbook(calculated / f'{name}.xlsx') as workbook:
                    scan_errors(workbook)
                    sheet = workbook[CASE]
                    self.assertEqual(sheet['B22'].value, reason)
                    for address in ('B14', 'C14', 'B23', 'B31', 'B39'):
                        self.assertIsNone(sheet[address].value)
            with Workbook(calculated / 'selected-overwritten.xlsx') as workbook:
                sheet = workbook[CASE]
                self.assertEqual(sheet['B22'].value, 'Restore the selected draw formulas')
                self.assertEqual(workbook[SEARCH]['D4'].value, 1)
                self.assertIsNone(sheet['B23'].value)
                self.assertIsNone(sheet['B31'].value)
