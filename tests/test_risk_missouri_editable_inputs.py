"""Verify the active Missouri input facts and the market signature source."""

import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from openpyxl import Workbook as AuthorWorkbook

from missouri_editable_inputs import DETAILS, FACTS, POLICY, active_fact, configure, context_refs
from xlsx_read import Workbook, scan_errors


SOFFICE = os.environ.get('SOFFICE_BIN') or shutil.which('soffice')


class MissouriEditableInputTests(TestCase):
    def test_each_fact_is_in_the_selected_market_context(self) -> None:
        """Sign only the selected and applicable details, including literal zero."""
        self.assertEqual(len(context_refs()), len(FACTS))
        for fact, (label, expression) in zip(FACTS, context_refs(), strict=True):
            self.assertEqual(label, fact.label)
            self.assertIn(f'INDEX(\'{DETAILS}\'!$D${fact.row}:$F${fact.row},1,Inputs!$B$4)', expression)
            self.assertTrue(expression.startswith('IF(EXACT(Inputs!$B$136,"MO"),'))

    @skipUnless(SOFFICE, 'LibreOffice Calc is required for worksheet reconciliation')
    def test_a_changed_profile_rechecks_only_the_applicable_scenario_entries(self) -> None:
        """Check blanks, literal zeros, pasted text, formulas and irrelevant spouse facts."""
        defaults = {'F31': 1, 'F32': .15, 'F33': 0, 'F34': .5, 'F35': 1, 'F36': .5, 'F37': 0}
        scenarios = (
            ('MO', 'Joint', 3, {}, 'OK'),
            ('MO', 'Joint', 2, {}, FACTS[0].missing),
            ('MO', 'Joint', 3, {'F32': None}, FACTS[1].missing),
            ('MO', 'Joint', 3, {'F33': '0'}, FACTS[2].missing),
            ('MO', 'Joint', 3, {'F34': '=0.5'}, FACTS[3].missing),
            ('MO', 'Joint', 3, {'F35': 0}, 'OK'),
            ('MO', 'Joint', 3, {'F37': None}, FACTS[6].missing),
            ('MO', 'Joint', 3, {'F34': 1, 'F37': 'Dormant'}, 'OK'),
            ('MO', 'Single', 3, {'F32': 'Dormant', 'F33': None, 'F34': None, 'F37': None}, 'OK'),
            ('KS', 'Joint', 3, {'F31': None}, None),
        )
        with TemporaryDirectory() as folder:
            root = Path(folder)
            calculated = root / 'calc'
            calculated.mkdir()
            paths = []
            for index, (state, filing, slot, overrides, _expected) in enumerate(scenarios):
                book = AuthorWorkbook()
                inputs = book.active
                inputs.title = 'Inputs'
                details = book.create_sheet(DETAILS)
                policy = book.create_sheet(POLICY)

                def put(sheet: str, address: str, value: object, _style: str | None) -> None:
                    """Author the same formulas used by the workbook compiler."""
                    book[sheet][address] = value

                configure(put)
                for address, value in {'B4': slot, 'B136': state, 'B137': filing,
                                       'B25': 50_000, 'B26': 70_000, 'B32': 0, 'B33': 0,
                                       'B44': 10_000, 'B52': 20_000, 'B127': 0}.items():
                    inputs[address] = value
                for address, value in (defaults | overrides).items():
                    details[address] = value
                policy['A39'] = '=' + active_fact('social', fallback='1')
                path = root / f'case-{index}.xlsx'
                book.save(path)
                paths.append(path)
            result = subprocess.run(
                [SOFFICE, f'-env:UserInstallation={(root / "profile").as_uri()}', '--headless',
                 '--convert-to', 'xlsx', '--outdir', str(calculated), *(str(path) for path in paths)],
                check=True, capture_output=True, text=True, timeout=60,
            )
            for path, (state, filing, _slot, _overrides, expected) in zip(paths, scenarios, strict=True):
                with self.subTest(path=path.name):
                    self.assertTrue((calculated / path.name).exists(), result.stdout + result.stderr)
                    with Workbook(calculated / path.name) as saved:
                        scan_errors(saved)
                        self.assertEqual(saved[POLICY]['B5'].value or None, expected)
                        if state == 'MO' and expected == 'OK':
                            self.assertEqual(saved[POLICY]['A39'].value, 1 if filing == 'Single' else 0)
