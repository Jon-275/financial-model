"""Exercise the matched six-state matrix through its normal staging entry point."""

from json import dumps
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import BadZipFile, ZipFile

from lxml import etree
from openpyxl import load_workbook
from openpyxl.styles import Protection

import input_order
from six_state_release_matrix import CASES, case_route, checked_matrix, digest, independent_result, stage, write_json
from test_risk_shared_state_editable_layout import stage as stage_editor
from xlsx_read import MAIN, q, sheet_parts


def synthetic_candidate(path: Path) -> None:
    """Supply the physical inputs that ordinary shared qualification compares."""
    baseline = path.with_suffix('.xlsx')
    stage_editor(baseline)
    book = load_workbook(baseline)
    plan = book['Plan Inputs']
    plan[input_order.ENTRIES['B130']] = 2026
    plan[input_order.ENTRIES['B131']] = 0
    plan[input_order.ENTRIES['B132']] = .02
    note = plan[input_order.ENTRIES['C75']]
    note.value = 'Roof replacement'
    note.protection = Protection(locked=False)
    for column in 'DEF':
        for row, value in ((8, 62), (10, 67), (13, .03), (14, .02), (45, 68), (53, 105)):
            plan[input_order.ENTRIES[f'{column}{row}']] = value
    risk = book.create_sheet('Risk_Settings')
    for row, value in ((31, 1), (32, 1), (33, .015), (34, .5), (35, -.02), (36, .1)):
        risk[f'B{row}'] = value
    asset = book.create_sheet('Asset_Allocation')
    for row, values in enumerate(((.06, .16, 0, .015), (.055, .18, 0, .018), (.04, .07, .025, 0),
                                  (.025, .005, .025, 0), (.05, .12, .005, .01)), 6):
        for letter, value in zip('BCDE', values, strict=True):
            asset[f'{letter}{row}'] = value
    trial = book.create_sheet('Risk_Trials')
    trial['B3'] = 0
    details = book.create_sheet('State Details')
    details['B37'] = 'Approved policy'
    for sheet, addresses in ((risk, ('B29', 'B30', 'B32')), (asset, ('B6',)),
                             (trial, ('B3',)), (details, ('E39',))):
        sheet.protection.sheet = True
        for address in addresses:
            sheet[address].protection = Protection(locked=False)
    for column in 'DEF':
        for row in (8, 9, 10, 11, 12, 13, 25, 44, 51, 53, 126):
            plan[input_order.ENTRIES[f'{column}{row}']].protection = Protection(locked=False)
    book.save(path)
    book.close()


def specification(candidate: Path) -> dict:
    """Use one household per profile, including a cross-slot comparison."""
    cases = {}
    for name in CASES:
        state, profile = name.split('-')
        slot = 2 if state == 'mo' else 3
        column = 'DEF'[slot - 1]
        household = ({9: 60, 11: 2, 12: 150000, 25: 140000, 44: 48000, 51: 100000, 126: .6}
                     if profile == 'joint' else {11: 1, 12: 96000, 25: 80000, 44: 30000, 51: 60000})
        cases[name] = {
            'slot': slot,
            'verify': ['comparison', '{saved}'],
            'overrides': {'Plan Inputs': {input_order.ENTRIES[f'{column}{row}']: value
                                         for row, value in household.items()},
                          'State Details': {f'{column}39': 90000} if state == 'mo' else {}},
        }
    return {'fixture_mode': 'shared-state-v1', 'candidate_sha256': digest(candidate), 'seed': 2026, 'cases': cases}


class MatchedMatrixInputsTests(TestCase):
    def test_complete_receipts_refuse_a_different_tape_for_one_state(self) -> None:
        """Compare the recorded tapes even when each individual receipt is complete."""
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            candidate = root / 'candidate.xlsm'
            bundle = root / 'bundle'
            synthetic_candidate(candidate)
            spec = specification(candidate)
            write_json(root / 'spec.json', spec)
            with patch('six_state_release_matrix.check_native_package'):
                stage(candidate, root / 'spec.json', bundle)
            for name in CASES:
                run = bundle / name
                slot = spec['cases'][name]['slot']
                state, profile = case_route(name)
                result = {'outcomes': 2033, 'ranked_histories': 3, 'compared_fields': 50000,
                          'base_years': 43, 'base_compared_fields': 4200, 'return_tape_sha256': 'a' * 64,
                          'inflation_tape_sha256': ('c' if name == 'or-single' else 'b') * 64}
                for file in ('reopened.xlsm', 'native.json'):
                    (run / file).write_text(name, encoding='utf-8')
                native = '\n'.join(map(str, (slot, state, profile, 1000, 2026, 'current', 'complete', 2033, 1, 2, 3))) + '\n'
                for file in ('before.txt', 'reopened.txt'):
                    (run / file).write_text(native, encoding='utf-8')
                (run / 'financial-audit.txt').write_text(dumps(result), encoding='utf-8')
                write_json(run / 'evidence.json', {
                    'case': name, 'candidate_sha256': spec['candidate_sha256'],
                    'spec_sha256': digest(bundle / 'spec.json'), 'seed': 2026, 'pairs': 1000, 'stresses': 33,
                    'outcomes': 2033, 'slot': slot, 'excel_build': 'synthetic', 'ranked_ids': [1, 2, 3],
                    'independent': result,
                    'artifact_sha256': {file.name: digest(file) for file in run.iterdir()},
                })
            with self.assertRaises(BadZipFile):
                checked_matrix(bundle)
            with patch('six_state_release_matrix.verify_batch', return_value=(1, 2, 3)):
                with self.assertRaisesRegex(ValueError, 'Single.*different inflation tapes'):
                    checked_matrix(bundle)

    def test_compares_text_by_its_value_after_physical_reencoding(self) -> None:
        """Excel shared text and staged inline text represent the same entry."""
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            original, candidate = (root / f'{name}.xlsm' for name in ('original', 'candidate'))
            synthetic_candidate(original)
            address = input_order.ENTRIES['C75']
            with ZipFile(original) as source, ZipFile(candidate, 'w') as output:
                sheet = sheet_parts(source)['Plan Inputs']
                for part in source.infolist():
                    value = source.read(part)
                    if part.filename == sheet:
                        editor = etree.fromstring(value)
                        cell = editor.find(f'.//{q("c")}[@r="{address}"]')
                        cell.remove(cell.find(q('is')))
                        cell.set('t', 's')
                        etree.SubElement(cell, q('v')).text = '0'
                        value = etree.tostring(editor)
                    output.writestr(part, value)
                output.writestr('xl/sharedStrings.xml', f'<sst xmlns="{MAIN}"><si><t>Roof replacement</t></si></sst>')
            spec = specification(candidate)
            spec['cases']['or-single']['overrides']['Plan Inputs'][address] = 'Roof replacement'
            write_json(root / 'spec.json', spec)
            with patch('six_state_release_matrix.check_native_package'):
                stage(candidate, root / 'spec.json', root / 'bundle')
            self.assertTrue((root / 'bundle' / 'or-single' / 'input.xlsm').exists())

    def test_rejects_editing_a_protected_state_literal(self) -> None:
        """Do not let staging replace a fixed value presented as part of the state policy."""
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            candidate = root / 'candidate.xlsm'
            synthetic_candidate(candidate)
            spec = specification(candidate)
            spec['cases']['mo-joint']['overrides']['State Details']['B37'] = 1
            write_json(root / 'spec.json', spec)
            with patch('six_state_release_matrix.check_native_package'), self.assertRaisesRegex(
                ValueError, r'mo-joint.*State Details!B37.*editable'
            ):
                stage(candidate, root / 'spec.json', root / 'bundle')
            self.assertFalse((root / 'bundle').exists())

    def test_shared_evidence_requires_the_independent_full_base(self) -> None:
        """Require the 43 cash years as well as complete saved trial coverage."""
        result = {'outcomes': 2033, 'ranked_histories': 3, 'compared_fields': 50000}
        self.assertEqual(independent_result(dumps(result)), result)
        with self.assertRaisesRegex(ValueError, 'all 43 years'):
            independent_result(dumps(result), shared=True)
        result.update(base_years=43, base_compared_fields=4200)
        with self.assertRaisesRegex(ValueError, 'return and inflation tapes'):
            independent_result(dumps(result), shared=True)
        result.update(return_tape_sha256='a' * 64, inflation_tape_sha256='b' * 64)
        self.assertEqual(independent_result(dumps(result), shared=True), result)

    def test_stages_matched_inputs_across_different_slots(self) -> None:
        """Compare the selected scenario and keep legitimate state facts available."""
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            candidate = root / 'candidate.xlsm'
            synthetic_candidate(candidate)
            spec = root / 'spec.json'
            write_json(spec, specification(candidate))
            with patch('six_state_release_matrix.check_native_package'):
                stage(candidate, spec, root / 'bundle')
            self.assertTrue((root / 'bundle' / 'mo-joint' / 'input.xlsm').is_file())

    def test_refuses_changes_to_effective_common_inputs_before_staging(self) -> None:
        """Catch a state-specific change, a shortened plan, and a modified market tape."""
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            candidate = root / 'candidate.xlsm'
            synthetic_candidate(candidate)
            for tab, address, value in (('Plan Inputs', input_order.ENTRIES['F13'], .04),
                                        ('Plan Inputs', input_order.ENTRIES['F53'], 95),
                                        ('Risk_Settings', 'B32', 0),
                                        ('Asset_Allocation', 'B6', .07)):
                with self.subTest(tab=tab, address=address):
                    spec = specification(candidate)
                    spec['cases']['or-single']['overrides'].setdefault(tab, {})[address] = value
                    spec_file = root / f'{address}.json'
                    write_json(spec_file, spec)
                    with patch('six_state_release_matrix.check_native_package'), self.assertRaisesRegex(
                        ValueError, rf'or-single.*{tab}!{address}'
                    ):
                        stage(candidate, spec_file, root / 'bundle')
                    self.assertFalse((root / 'bundle').exists())

    def test_rejects_a_uniform_but_unapproved_retirement_age(self) -> None:
        """Matching inputs still need to reflect the approved ordinary plans."""
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            candidate = root / 'candidate.xlsm'
            synthetic_candidate(candidate)
            spec = specification(candidate)
            for case in spec['cases'].values():
                column = 'DEF'[case['slot'] - 1]
                case['overrides']['Plan Inputs'][input_order.ENTRIES[f'{column}10']] = 64
            write_json(root / 'spec.json', spec)
            with patch('six_state_release_matrix.check_native_package'), self.assertRaisesRegex(
                ValueError, 'ca-single.*Plan Inputs.*approved ordinary matrix'
            ):
                stage(candidate, root / 'spec.json', root / 'bundle')
            self.assertFalse((root / 'bundle').exists())
