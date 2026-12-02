"""Check a shared Oregon worksheet that withholds potentially qualifying plans."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from openpyxl import Workbook as AuthorWorkbook, load_workbook

import input_order
from model_plan import _arguments
from native_capture_acceptance import same
from oregon_ordered_reader import read_catalog_retirement_guard_facts
from oregon_retirement_credit_admission import MESSAGE, STATUS_CELL, RetirementCreditAdmission, credit_excluded, worksheet_check
from package_macro import package_macro
from state_catalog import ORDERED_RETIREMENT_GUARD_SCHEMA
from state_filing_preview_acceptance import BASE_INPUTS
from test_risk_ordered_state_catalog_preflight import build, calculate
from test_risk_oregon_dated_settlement import SOFFICE
from test_risk_oregon_ordered_marketplace import edit_state_cell
from test_risk_shared_oregon_marketplace import fixture
from xlsx_read import Workbook, col_letter


OPTION = '--test-ordered-state-catalog-retirement-credit-guard'


class OregonRetirementCreditWorksheetTests(TestCase):
    def setUp(self) -> None:
        """Select an aged owner of an available pension through the early cash years."""
        self.base = RetirementCreditAdmission(opening_age=62, opening_owner_age=62, retirement_age=64,
                                             joint=False, opening_balance=50_000, wages=0,
                                             wage_growth=0, employee_deferral=0, employer_deposit=0)

    def test_new_mode_is_explicit(self) -> None:
        """Keep prior preview and native authoring options distinct."""
        options = _arguments((OPTION, 'source.xlsx', 'plan.json'))
        self.assertTrue(options.test_ordered_state_catalog_retirement_credit_guard)
        self.assertFalse(options.test_ordered_state_catalog_marketplace_native)

    def test_early_base_cannot_hide_a_later_stress_year(self) -> None:
        """The account owner could reach eligibility after a shorter base plan."""
        late = replace(self.base, opening_age=57, opening_owner_age=57, retirement_age=58)
        self.assertFalse(credit_excluded(late))
        self.assertTrue(credit_excluded(replace(late, opening_age=55, opening_owner_age=55)))
        self.assertFalse(credit_excluded(replace(late, joint=True, opening_owner_age=64)))

    def test_empty_accounts_require_no_future_contributions(self) -> None:
        """An opening balance of zero is insufficient when eligible contributions can build a pension."""
        empty = replace(self.base, opening_balance=0, wages=18_000)
        self.assertTrue(credit_excluded(empty))
        self.assertFalse(credit_excluded(replace(empty, employee_deferral=500)))
        self.assertFalse(credit_excluded(replace(empty, employer_deposit=500)))
        self.assertFalse(credit_excluded(replace(empty, employer_deposit=500, wages=0)))
        self.assertFalse(credit_excluded(replace(empty, employer_deposit=500, wage_growth=-1)))
        self.assertTrue(credit_excluded(replace(empty, employee_deferral=500, wages=0)))
        self.assertTrue(credit_excluded(replace(empty, employee_deferral=500, wage_growth=-1)))
        self.assertTrue(credit_excluded(replace(empty, employer_deposit=500, retirement_age=63)))

    def test_wage_floor_requires_exact_amount_and_available_cash_year(self) -> None:
        """Only undiminished ordinary wages through the final stress year can certify the floor."""
        one_year = replace(self.base, opening_age=104, opening_owner_age=104, retirement_age=106)
        for joint, ceiling in ((False, 22_500), (True, 45_000)):
            with self.subTest(joint=joint):
                self.assertTrue(credit_excluded(replace(one_year, joint=joint, wages=ceiling)))
                self.assertFalse(credit_excluded(replace(one_year, joint=joint, wages=ceiling-.01)))
                self.assertFalse(credit_excluded(replace(one_year, joint=joint, wages=ceiling, employee_deferral=1)))
        self.assertFalse(credit_excluded(replace(one_year, wages=99_000, retirement_age=105)))

    @skipUnless(SOFFICE, 'LibreOffice is needed for Oregon credit owner checks')
    def test_worksheet_requires_a_valid_owner_for_the_selected_profile(self) -> None:
        """Check the real formula without letting other workbook input gates hide a bad owner."""
        baseline = {'B8': 62, 'B9': 0, 'B10': 63, 'B12': 0, 'B13': 0, 'B26': 50_000,
                    'B32': 0, 'B33': 0, 'B97': 1, 'B136': 'OR', 'B137': 'Single'}
        cases = {
            'single-young': ({'B8': 55}, True), 'single-eligible': ({}, False),
            'single-spouse': ({'B97': 2}, False), 'single-zero': ({'B97': 0}, False),
            'single-blank': ({'B97': None}, False), 'empty-bad-owner': ({'B26': 0, 'B97': 2}, False),
            'joint-young-owner': ({'B137': 'Joint', 'B97': 2, 'B9': 55}, True),
            'joint-bad-age': ({'B137': 'Joint', 'B97': 2, 'B9': None}, False),
            'joint-fractional-age': ({'B137': 'Joint', 'B97': 2, 'B9': 55.1}, False),
            'joint-text-owner': ({'B137': 'Joint', 'B97': '2', 'B9': 55}, False),
            'employer-no-wages': ({'B26': 0, 'B33': 500, 'B10': 64}, False),
            'employer-no-growth': ({'B26': 0, 'B33': 500, 'B10': 64, 'B12': 18_000, 'B13': -1}, False),
            'employer-no-work-year': ({'B26': 0, 'B33': 500}, True),
            'employee-no-wages': ({'B26': 0, 'B32': 500, 'B10': 64}, True),
            'california-unaffected': ({'B136': 'CA', 'B97': 2}, True),
        }
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'owner.xlsx'
            authored = AuthorWorkbook()
            authored.active.title = 'Inputs'
            authored.create_sheet('State Details')[STATUS_CELL] = worksheet_check()
            authored.save(source)
            with ThreadPoolExecutor(max_workers=2) as workers:
                paths = {name: workers.submit(calculate, source, root, name, {'Inputs': baseline | edits}, compact=False)
                         for name, (edits, _value) in cases.items()}
                for name, (_, expected) in cases.items():
                    with self.subTest(case=name), Workbook(paths[name].result()) as saved:
                        self.assertIs(saved['State Details'][STATUS_CELL].value, expected)

    def assert_matched_annual_values(self, expected: Path, actual: Path) -> None:
        """Compare the calculated base and selected trial without report summaries."""
        with Workbook(expected) as old, Workbook(actual) as new:
            self.assertEqual(new['Risk_Data']['Z2'].value, ORDERED_RETIREMENT_GUARD_SCHEMA)
            self.assertEqual(new['Risk_Trials']['C7'].value, 1)
            for prefix in ('', 'Trial_'):
                last = 4 + new[prefix+'Inputs']['B70'].value
                self.assertGreater(last, 5)
                self.assertEqual(last, 4 + old[prefix+'Inputs']['B70'].value)
                for name, width in (('Projection', 85), ('Cash_Flow', 49), ('Healthcare', 32), ('Roth_Access', 47)):
                    for row in range(5, last+1):
                        for col in range(1, width+1):
                            coordinate = f'{col_letter(col)}{row}'
                            a, b = (book[prefix+name][coordinate].value for book in (old, new))
                            self.assertTrue(same(a, b), f'{prefix}{name}!{coordinate}: {a!r} differs from {b!r}')

    @skipUnless(SOFFICE, 'LibreOffice is needed for Oregon retirement-income worksheet parity')
    def test_shared_guard_withholds_late_eligibility_and_preserves_other_values(self) -> None:
        """Exercise the guarded admission through base, stress and unaffected states."""
        with TemporaryDirectory(prefix='oregon-retirement-credit-') as directory:
            root = Path(directory)
            candidate = build(root/'candidate', OPTION)
            prior = build(root/'prior', '--test-ordered-state-catalog-marketplace-preflight')
            refused = root/'incompatible.xlsm'
            for flags in ({'ordered_catalog_marketplace': True}, {'ordered_catalog_preflight': True}):
                with self.subTest(flags=flags), self.assertRaises(ValueError):
                    package_macro(candidate, refused, **flags)
                self.assertFalse(refused.exists())

            eligible = fixture('Single', age=58, selector=2204)
            eligible['Inputs'].update({'D8': 57, 'D10': 58, 'D104': 60})
            eligible['State Details']['D8'] = 0
            safe = fixture('Single')
            safe['Inputs'].update({'D25': 68_500, 'D26': 0, 'D51': 68_500, 'D32': 0, 'D33': 0})
            deposits = {**safe,
                        'Inputs': safe['Inputs'] | {'D12': 30_000, 'D33': 500},
                        'State Details': safe['State Details'] | {'D12': 1_800}}
            california = {'Inputs': BASE_INPUTS | {'D136': 'CA', 'D137': 'Joint', 'D11': 2, 'D139': 'MFJ'},
                          'Risk_Trials': {'B3': 1}}
            cases = {
                'eligible': (candidate, eligible), 'safe': (candidate, safe), 'deposits': (candidate, deposits),
                'previous': (prior, safe), 'california': (candidate, california),
                'california-previous': (prior, california),
            }
            with ThreadPoolExecutor(max_workers=2) as workers:
                pending = {name: workers.submit(calculate, source, root, name, edits)
                           for name, (source, edits) in cases.items()}
                actual = {name: job.result() for name, job in pending.items()}

            for name in ('eligible', 'deposits'):
                with self.subTest(name=name), Workbook(actual[name]) as book:
                    self.assertEqual(book['Inputs']['B147'].value, MESSAGE)
                    self.assertEqual(book['Inputs']['B70'].value, 0)
                    self.assertEqual(book['Trial_Inputs']['B70'].value, 0)
                    self.assertFalse(book['State Details'][STATUS_CELL].value)
                    self.assertEqual(book['Risk_Trials']['C7'].value, 0)
                    self.assertIn(book['Projection']['W6'].value, ('', None))
                with closing(load_workbook(actual[name], read_only=True)) as raw:
                    with self.assertRaisesRegex(ValueError, 'Potential Oregon retirement-income credit'):
                        read_catalog_retirement_guard_facts(raw, None)

            self.assert_matched_annual_values(actual['previous'], actual['safe'])
            self.assert_matched_annual_values(actual['california-previous'], actual['california'])
            with Workbook(actual['california']) as california_book:
                self.assertEqual(california_book['Oregon_Market_Receipt']['B3'].value, 'inactive')
                self.assertIs(california_book['State Details'][STATUS_CELL].value, True)
            with (closing(load_workbook(actual['safe'], read_only=True)) as raw,
                  closing(load_workbook(actual['safe'], read_only=True, data_only=True)) as cached):
                admitted = read_catalog_retirement_guard_facts(raw, cached)
                self.assertEqual((admitted.filing, admitted.base_through_year), ('Single', 2028))

            stale_basis = root/'stale-basis.xlsx'
            edit_state_cell(actual['safe'], stale_basis, input_order.ENTRIES['D51'],
                            value='68000', sheet=input_order.SHEET)
            with (closing(load_workbook(stale_basis, read_only=True)) as raw,
                  closing(load_workbook(stale_basis, read_only=True, data_only=True)) as cached):
                self.assertEqual(cached['Inputs']['B147'].value, 'OK')
                with self.assertRaisesRegex(ValueError, 'row 51'):
                    read_catalog_retirement_guard_facts(raw, cached)

            forged = root/'forged.xlsx'
            edit_state_cell(actual['eligible'], forged, STATUS_CELL, formula='TRUE()')
            with closing(load_workbook(forged, read_only=True)) as raw:
                with self.assertRaisesRegex(ValueError, 'Restore the Oregon retirement-income credit calculation'):
                    read_catalog_retirement_guard_facts(raw, None)
