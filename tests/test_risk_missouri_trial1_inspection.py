"""Exercise the fixed-trial mount and its exact evidence binding."""

from hashlib import sha256
from os import link
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from lxml import etree as E

from author_model import author
from missouri_trial1_inspection import TRIAL_SHEETS, mount_missouri_trial1_inspection
from missouri_trial1_proof import CALIBRATION, CONTEXT, INSPECTION, LEDGER, RECEIPT
from package_model import pack, paths, read, x
from xlsx_read import Workbook


class MissouriTrial1InspectionTests(TestCase):
    def test_mounts_only_the_approved_calibration_and_sealed_trial(self) -> None:
        """Attach evidence to the checked market formulas, with its private tabs hidden."""
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            calibration, trial, mounted = (directory / f'{name}.xlsx' for name in ('calibration', 'trial', 'mounted'))
            source, aged = 'a' * 64, 'b' * 64
            inputs = {CONTEXT: {'B2': source, 'B3': aged, 'B4': CALIBRATION, 'B5': '=TRUE()', 'B8': 1},
                      'Risk_Data': {'Z2': CALIBRATION}, 'Market_Paths': {'A7': '=2027'}}
            draft = directory / 'draft.xlsx'
            author({'order': list(inputs), 'cells': inputs}, draft)
            with ZipFile(draft) as original, ZipFile(calibration, 'w') as cached:
                part = paths(original)[CONTEXT]
                context = read(original, part)
                ready = context.find(f'.//{x("c")}[@r="B5"]')
                ready.set('t', 'b')
                E.SubElement(ready, x('v')).text = '1'
                for name in original.namelist():
                    cached.writestr(name, pack(context) if name == part else original.read(name))
            donor = {RECEIPT: {'B2': source, 'B3': aged, 'B4': INSPECTION, 'B8': 1},
                     LEDGER: {'A9': '=Market_Paths!A7'}}
            author({'order': list(TRIAL_SHEETS), 'cells': donor}, trial)
            hashes = {'calibration_sha256': sha256(calibration.read_bytes()).hexdigest(),
                      'trial_sha256': sha256(trial.read_bytes()).hexdigest(),
                      'source_sha256': source, 'aged_sha256': aged}
            for key in hashes:
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'SHA-256'):
                    mount_missouri_trial1_inspection(calibration, trial, mounted, **(hashes | {key: 'f' * 64}))
                self.assertFalse(mounted.exists())
            with self.assertRaisesRegex(ValueError, 'recalculated calibration'):
                mount_missouri_trial1_inspection(draft, trial, mounted,
                                                **(hashes | {'calibration_sha256': sha256(draft.read_bytes()).hexdigest()}))
            write = ZipFile.writestr

            def fail_late(book: ZipFile, part: str, payload: bytes) -> None:
                """Interrupt the final worksheet copy after earlier parts have been written."""
                if part == f'xl/worksheets/moFixedTrial1{len(TRIAL_SHEETS) - 1}.xml':
                    raise OSError('interrupted ZIP write')
                write(book, part, payload)

            with patch.object(ZipFile, 'writestr', fail_late), self.assertRaisesRegex(OSError, 'interrupted ZIP write'):
                mount_missouri_trial1_inspection(calibration, trial, mounted, **hashes)
            self.assertFalse(mounted.exists())

            def concurrent_write(staged: Path, destination: Path) -> None:
                """Create a competing destination immediately before the atomic installation."""
                self.assertTrue(staged.is_file())
                destination.write_bytes(b'other build')
                link(staged, destination)

            with patch('missouri_trial1_inspection.link', concurrent_write), self.assertRaises(FileExistsError):
                mount_missouri_trial1_inspection(calibration, trial, mounted, **hashes)
            self.assertEqual(mounted.read_bytes(), b'other build')
            mounted.unlink()
            mount_missouri_trial1_inspection(calibration, trial, mounted, **hashes)
            with Workbook(mounted) as book, ZipFile(calibration) as original, ZipFile(mounted) as joined:
                self.assertEqual(book[CONTEXT]['B4'].value, INSPECTION)
                self.assertEqual(book[RECEIPT]['B4'].value, INSPECTION)
                self.assertEqual(book['Risk_Data']['Z2'].value, INSPECTION)
                self.assertEqual(book[LEDGER]['A9'].formula, 'Market_Paths!A7')
                self.assertEqual(original.read(paths(original)['Market_Paths']), joined.read(paths(joined)['Market_Paths']))
                tabs = read(joined, 'xl/workbook.xml').find(x('sheets'))
                for tab in list(tabs)[-len(TRIAL_SHEETS):]:
                    self.assertEqual(tab.get('state'), None if tab.get('name') == LEDGER else 'hidden')
