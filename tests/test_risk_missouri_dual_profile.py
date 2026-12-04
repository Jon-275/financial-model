"""Verify the protected two-route mount and optionally replay the retained workbook."""

from decimal import Decimal
from hashlib import sha256
from os import environ
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch
from zipfile import ZipFile

from lxml.etree import Element, SubElement, fromstring

import input_order
from missouri_dual_profile import MissouriFilingSource, _matching_inputs, _mount, mount_missouri_filing_pair
from missouri_live_retirement import stage_missouri_live_retirement
from missouri_mount_parts import _cells, _literal
from missouri_retirement_receipt import RETIREMENT_RECEIPT, RETIREMENT_VERSION
from missouri_shared_capture import STATE, _formulas, compile_parts
from package_model import pack, paths, read, shared_strings, x
from shared_cash_native_source import (
    AL3, MOUNTED_EDITOR, RETIREMENT_SOURCE_ONLY, require_empty_saved_targets, require_retirement_source_bytes, require_source,
)
from shared_cash_private_report import DRAWING, SHEETS as REPORT_SHEETS, installed_parts as compile_report_parts
from test_risk_kansas_variable_cpi import tamper_formula
from test_risk_missouri_retirement_reference import retirement_years
from test_risk_missouri_retirement_source_authorization import author_dated_and_named, build_prepared_source
from test_risk_ordered_state_catalog_preflight import build
from workbook_protection import uses_default_worksheet_format
from xlsx_values import write_values


FIXTURES = environ.get('MISSOURI_MOUNT_FIXTURES')
OPTION = '--test-ordered-six-state-native-source'
COMMON = '793e660f67e830265237720bb2d9ba846d9b8b6929462ec834e844a8014d678e'
SINGLE = '45ce1e510007ae1850c31c84fb7a70f4f4e53e2a83275c30b2cb0a5c98577d0f'
JOINT = '1c3156923588a1c05391ea85d9dca9c45f4ef1f70cb61a454dc9c9405243da1f'
MOUNTED = '124e7d153e3feea14c301ed52fde84a9d308c9d845ddf5bed60ca3c9dbf9b6d8'


def digest(filename: Path) -> str:
    """Check the physical package before interpreting any input values."""
    return sha256(filename.read_bytes()).hexdigest()


def physical_literals(archive: ZipFile) -> dict[str, object]:
    """Read input fields from the exact entered workspace without using caches."""
    entries = set(input_order.ENTRIES.values())
    plan = _cells(read(archive, paths(archive)[input_order.SHEET]))
    strings = shared_strings(archive)
    return {address: _literal(cell, strings) for address, cell in plan.items()
            if address in entries and cell.find(x('f')) is None}


def authored_value(value: object) -> object:
    """Preserve integral selectors as integer cells during the replay."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return value


def build_checkout_donors(prepared: Path, root: Path):
    """Build each fictional donor and retain the inputs for the independent oracle."""
    for profile in ('Single', 'Joint'):
        nominal, _, named, request = author_dated_and_named(prepared, root, profile)
        years = retirement_years(request._fixed._case, single=profile == 'Single')
        raw = root / f'{profile.lower()}-native.xlsx'
        stage_missouri_live_retirement(nominal, named, request, years, raw,
                                       named_sha256=digest(named), end_age=75)
        yield MissouriFilingSource(raw, digest(raw)), nominal, request, years


def mount_checkout_profiles(root: Path) -> tuple[Path, Path, list[MissouriFilingSource]]:
    """Author and attach both complete fictional filing donors from checkout."""
    prepared = build_prepared_source(root)
    donors = [donor for donor, *_ in build_checkout_donors(prepared, root)]
    mounted = root / 'mounted.xlsx'
    mount_missouri_filing_pair(prepared, *donors, mounted, approved_common_sha256=digest(prepared), retirement=True)
    return prepared, mounted, donors


def expected_receipt_routes() -> str:
    """Describe the two workbook slots and the empty fallback for their receipt."""
    choice = "'Plan Inputs'!B4"
    branches = []
    for slot, column, filing, alias in ((1, 'D', 'Single', 'MS'), (2, 'E', 'Joint', 'MJ')):
        state, profile = (f"'Plan Inputs'!{column}{row}" for row in (9, 10))
        formulas = ','.join(f'_xlfn.ISFORMULA({cell})' for cell in (choice, state, profile))
        branches.append(f'''IF(AND(EXACT(Inputs!$B$136,"MO"),ISNUMBER({choice}),{choice}={slot},'''
                        f'''EXACT({state},"MO"),EXACT({profile},"{filing}"),NOT(OR({formulas}))),'{alias}'!B6,''')
    return ''.join(branches) + 'FALSE()))'


class MissouriDualProfileGuards(TestCase):
    def test_forecast_tabs_use_default_formats_at_every_level(self) -> None:
        """Check fixed formatting on the generated private calculation sheets."""
        sheet = Element(x('worksheet'))
        column = SubElement(SubElement(sheet, x('cols')), x('col'), min='1', max='1')
        row = SubElement(SubElement(sheet, x('sheetData')), x('row'), r='1')
        cell = SubElement(row, x('c'), r='A1')
        self.assertTrue(uses_default_worksheet_format(sheet))
        for node, attribute in ((column, 'style'), (row, 's'), (cell, 's')):
            node.set(attribute, '1')
            self.assertFalse(uses_default_worksheet_format(sheet))
            node.set(attribute, '0')
        self.assertTrue(uses_default_worksheet_format(sheet))

    def test_mounts_two_strict_donors_from_checkout(self) -> None:
        """Build both complete filing donors and mount them without archived inputs."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            prepared, mounted, donors = mount_checkout_profiles(root)
            require_retirement_source_bytes(mounted.read_bytes(), mounted=True)
            with ZipFile(prepared) as source, ZipFile(mounted) as result:
                self.assertEqual(physical_literals(result), physical_literals(source))
                tabs = paths(result)
                receipt = _cells(read(result, tabs[RETIREMENT_RECEIPT]))
                self.assertEqual(tuple(_literal(receipt[cell], []) for cell in ('D2', 'D3')),
                                 tuple(donor.sha256 for donor in donors))
                routes = re.sub(r"'(M[JS]) [0-9]{3}'!B6", r"'\1'!B6", receipt['B6'].findtext(x('f')))
                self.assertEqual(routes, expected_receipt_routes())
                market = _cells(read(result, tabs['Market_Paths']))
                self.assertEqual(_literal(market['AL3'], shared_strings(result)), RETIREMENT_SOURCE_ONLY)
                self.assertEqual(len(tabs.keys() - paths(source).keys()), 377)
                self.assertNotIn('xl/vbaProject.bin', result.namelist())
                compiled = compile_parts(result)
                captures = _formulas()
                self.assertEqual(set(compiled), {tabs[sheet] for sheet in captures})
                for sheet, address in (('Trial_Inputs', 'B70'), ('Trial_Projection', 'W6'),
                                       ('Trial_Cash_Flow', 'Q6')):
                    part = tabs[sheet]
                    fallback = _cells(read(result, part))[address].findtext(x('f'))
                    formula = _cells(fromstring(compiled[part]))[address].findtext(x('f'))
                    self.assertEqual(formula, f'IF({STATE},{captures[sheet][address]},{fallback})')
                report = compile_report_parts(result)
                self.assertEqual(set(report), {DRAWING, *(tabs[sheet] for sheet in REPORT_SHEETS)})

            legacy = root / 'legacy.xlsx'
            with patch('missouri_dual_profile._require_dated_minimum') as check_minimum:
                _mount(prepared.read_bytes(), *donors, legacy, protected_source=False)
                check_minimum.assert_not_called()
            self.assertTrue(legacy.exists())

            formats_part = 'xl/styles.xml'
            unlocked = root / 'unlocked-default.xlsx'
            with ZipFile(prepared) as original, ZipFile(unlocked, 'x') as edited:
                formats = read(original, formats_part)
                default = formats.find(x('cellXfs'))[0]
                inherited = formats.find(x('cellStyleXfs'))[int(default.get('xfId', '0'))]
                protection = inherited.find(x('protection'))
                if protection is None:
                    protection = SubElement(inherited, x('protection'))
                protection.set('locked', '0')
                for name in original.namelist():
                    edited.writestr(name, pack(formats) if name == formats_part else original.read(name))
            refused = root / 'refused-default-style.xlsx'
            with self.assertRaisesRegex(ValueError, 'locked default cell format'):
                mount_missouri_filing_pair(
                    unlocked, *donors, refused, approved_common_sha256=digest(unlocked), retirement=True,
                )
            self.assertFalse(refused.exists())

            for address in ('J6', 'U9'):
                with self.subTest(address=address):
                    altered, refused = (root / f'{name}-{address}.xlsx' for name in ('edited', 'refused'))
                    tamper_formula(donors[0].path, altered, 'Missouri 2038 Draw', address, '0')
                    with self.assertRaisesRegex(ValueError, 'original Missouri required withdrawal'):
                        mount_missouri_filing_pair(
                            prepared, MissouriFilingSource(altered, digest(altered)), donors[1], refused,
                            approved_common_sha256=digest(prepared), retirement=True,
                        )
                    self.assertFalse(refused.exists())

            physical = root / 'text-lookalike.xlsx'
            with ZipFile(prepared) as original, ZipFile(physical, 'x') as edited:
                part = paths(original)[input_order.SHEET]
                worksheet = read(original, part)
                address = input_order.ENTRIES['D26']
                cell = _cells(worksheet)[address]
                self.assertIs(type(_literal(cell, [])), Decimal)
                cell.set('t', 'str')
                for name in original.namelist():
                    edited.writestr(name, pack(worksheet) if name == part else original.read(name))
            refused = root / 'refused-text-lookalike.xlsx'
            with self.assertRaisesRegex(ValueError, 'differs from the reviewed Missouri Single inputs'):
                mount_missouri_filing_pair(
                    physical, *donors, refused, approved_common_sha256=digest(physical), retirement=True,
                )
            self.assertFalse(refused.exists())

            book_part = 'xl/workbook.xml'
            for index, alias in enumerate(('MS 001', 'ms 001')):
                with self.subTest(alias=alias):
                    unlocked = root / f'unlocked-{index}.xlsx'
                    with ZipFile(mounted) as original, ZipFile(unlocked, 'x') as edited:
                        part = paths(original)['MS 001']
                        worksheet = read(original, part)
                        worksheet.remove(worksheet.find(x('sheetProtection')))
                        book = read(original, book_part)
                        tab = book.find(f"{x('sheets')}/{x('sheet')}[@name='MS 001']")
                        tab.set('name', alias)
                        changed = {part: pack(worksheet), book_part: pack(book)}
                        for name in original.namelist():
                            edited.writestr(name, changed[name] if name in changed else original.read(name))
                    with self.assertRaisesRegex(ValueError, 'must stay hidden and locked'):
                        require_retirement_source_bytes(unlocked.read_bytes(), mounted=True)

    def test_mount_requires_approved_common_bytes_before_reading_routes(self) -> None:
        """A matching name does not authorize a replacement workbook."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source, proposed = root / 'source.xlsx', root / 'out.xlsx'
            source.write_bytes(b'different workbook')
            absent = MissouriFilingSource(root / 'absent.xlsx', SINGLE)
            with self.assertRaisesRegex(ValueError, 'exact approved common'):
                mount_missouri_filing_pair(source, absent, absent, proposed, approved_common_sha256=COMMON)
            self.assertFalse(proposed.exists())

    def test_shared_literals_reject_boolean_and_formula_substitutes(self) -> None:
        """An entered $1 cannot be replaced by TRUE or a formula returning 1."""
        numeric = Element(x('c'), r='B42')
        SubElement(numeric, x('v')).text = '1'
        binary = Element(x('c'), r='B42', t='b')
        SubElement(binary, x('v')).text = '1'
        derived = Element(x('c'), r='B42')
        SubElement(derived, x('f')).text = '1'
        literal, boolean, formula = ({'B42': cell} for cell in (numeric, binary, derived))
        self.assertTrue(_matching_inputs(literal, [], literal, [], ('B42',)))
        self.assertFalse(_matching_inputs(boolean, [], literal, [], ('B42',)))
        with self.assertRaisesRegex(ValueError, 'Expected a literal'):
            _matching_inputs(formula, [], literal, [], ('B42',))


@skipUnless(FIXTURES, 'Set MISSOURI_MOUNT_FIXTURES to the exact retained fictional workbook directory.')
class MissouriDualProfileReplay(TestCase):
    def test_exact_replay_and_protected_compiler_mount(self) -> None:
        """Replay every archived part, then check the real private compiler integration."""
        fixtures = Path(FIXTURES)
        common = fixtures / 'closed-dual-ready.xlsx'
        archived = fixtures / 'closed-dual-assembled.xlsx'
        single = MissouriFilingSource(fixtures / 'single-raw.xlsx', SINGLE)
        joint = MissouriFilingSource(fixtures / 'joint-raw.xlsx', JOINT)
        self.assertEqual(digest(common), COMMON)
        self.assertEqual(digest(archived), MOUNTED)

        with TemporaryDirectory() as directory:
            root = Path(directory)
            historical = root / 'historical.xlsx'
            _mount(common.read_bytes(), single, joint, historical, protected_source=False)
            with ZipFile(historical) as replay, ZipFile(archived) as approved:
                self.assertEqual(len(replay.namelist()), 442)
                self.assertEqual(replay.namelist(), approved.namelist())
                for part in approved.namelist():
                    self.assertEqual(replay.read(part), approved.read(part), part)

            pristine = build(root / 'protected', OPTION)
            prepared, mounted = root / 'prepared.xlsx', root / 'mounted.xlsx'
            with ZipFile(common) as approved, ZipFile(pristine) as compiler:
                previous = physical_literals(compiler)
                edits = {address: authored_value(value) for address, value in physical_literals(approved).items()
                         if previous.get(address) != value}
            write_values(pristine, prepared, {input_order.SHEET: edits})
            prepared_digest = digest(prepared)
            mount_missouri_filing_pair(prepared, single, joint, mounted, approved_common_sha256=prepared_digest)
            self.verify_mount(prepared, mounted)
            with self.assertRaisesRegex(ValueError, 'Market_Paths!|Plan Inputs!'):
                require_source(mounted)
            refused = root / 'refused.xlsx'
            with self.assertRaisesRegex(ValueError, 'exact approved Missouri Single'):
                mount_missouri_filing_pair(prepared, MissouriFilingSource(single.path, JOINT), joint, refused,
                                           approved_common_sha256=prepared_digest)
            changed = root / 'changed.xlsx'
            write_values(prepared, changed, {input_order.SHEET: {'B42': 1}})
            with self.assertRaisesRegex(ValueError, 'different shared Plan Inputs'):
                mount_missouri_filing_pair(changed, single, joint, refused, approved_common_sha256=digest(changed))
            self.assertFalse(refused.exists())

    def verify_mount(self, prepared: Path, mounted: Path) -> None:
        """Assert the calc-only sheets, unmounted runner gate, and unchanged input values."""
        with ZipFile(prepared) as compiler, ZipFile(mounted) as result:
            self.assertEqual(physical_literals(result), physical_literals(compiler))
            require_empty_saved_targets(result)
            tabs = paths(result)
            added = tabs.keys() - paths(compiler).keys()
            self.assertEqual(len(added), 377)
            added_nodes = {sheet.get('name'): sheet for sheet in read(result, 'xl/workbook.xml').find(x('sheets'))
                           if sheet.get('name') in added}
            self.assertEqual(set(added_nodes), added)
            for name, node in added_nodes.items():
                self.assertEqual(node.get('state'), 'hidden', name)
                self.assertEqual(read(result, tabs[name]).find(x('sheetProtection')).get('sheet'), '1', name)
            receipt = _cells(read(result, tabs[RETIREMENT_RECEIPT]))
            self.assertEqual(_literal(receipt['B2'], []), RETIREMENT_VERSION)
            self.assertEqual((_literal(receipt['D2'], []), _literal(receipt['D3'], [])), (SINGLE, JOINT))
            self.assertIn('MS ', receipt['B3'].findtext(x('f')))
            self.assertIn('MJ ', receipt['B3'].findtext(x('f')))
            market = _cells(read(result, tabs['Market_Paths']))
            self.assertEqual(market['AL3'].findtext(x('f')), AL3[1:])
            editor = read(result, tabs[input_order.SHEET])
            self.assertEqual(_literal(_cells(editor)[input_order.MARKER], []), MOUNTED_EDITOR)
            dropdowns = {rule.get('sqref'): rule.findtext(x('formula1')) for rule in editor.iter(x('dataValidation'))}
            self.assertEqual([dropdowns[cell] for cell in ('D9', 'E9', 'F9', 'D10', 'E10', 'F10')],
                             ['"MO"', '"MO"', '"CA,FL,TX,OR,KS"', '"Single"', '"Joint"', '"Joint,Single"'])
