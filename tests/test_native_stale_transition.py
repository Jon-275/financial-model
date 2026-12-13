"""Check the saved stale-result evidence of a shared-state Mac case against the release workbook."""

from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

from lxml import etree

import input_order
from six_state_release_matrix import STALE_EDIT_ROW, STALE_EDIT_STEP, stale_edit, verify_stale_transition
from xlsx_read import Workbook, q, sheet_parts
from xlsx_values import write_values
from fresh_risk_fixture import fresh_risk_run


SLOT = 1  # The release example selects scenario 1.
NEW_RECORD = 'native-risk-v6|restored inputs'
# What Excel shows once the restore withholds the completed result: a stale status, hidden figures
# and the restored inputs' assumption record.
WITHHELD = {
    'Risk_Data': {'Z1': 'stale'}, 'Market_Paths': {'BB3': NEW_RECORD},
    'Summary': {'F12': '', 'K24': ''}, 'Risk Results': {'B7': '', 'F7': ''}, 'Funding_Paths': {'A6': '', 'B6': ''},
}


def with_cached_values(source: Path, destination: Path, values: dict[str, dict[str, str]]) -> None:
    """Copy a workbook and change only the saved results of formula cells, as a recalculation would."""
    with ZipFile(source) as archive, ZipFile(destination, 'x') as copy:
        parts = {sheet_parts(archive)[sheet]: cells for sheet, cells in values.items()}
        for entry in archive.infolist():
            data = archive.read(entry)
            if entry.filename in parts:
                root = etree.fromstring(data)
                for cell in root.iter(q('c')):
                    if cell.get('r') in parts[entry.filename]:
                        if cell.find(q('f')) is None:
                            raise ValueError(f'{cell.get("r")} is not a formula cell.')
                        cell.set('t', 'str')
                        cached = cell.find(q('v'))
                        if cached is None:
                            cached = etree.SubElement(cell, q('v'))
                        cached.text = parts[entry.filename][cell.get('r')]
                data = etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True)
            copy.writestr(entry, data)


class StaleTransitionTests(TestCase):
    """A completed run of the release example stands in for the edited run Excel saves first."""

    @classmethod
    def setUpClass(cls) -> None:
        """Save the edited run, the withheld restore and the rerun once."""
        directory = TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.root = Path(directory.name)
        # The run is saved as Excel saves a Mac case: an .xlsm, which the runner's identity check reads.
        cls.release = Path(copyfile(fresh_risk_run(), cls.root / 'release-run.xlsm'))
        cls.address, cls.staged = stale_edit(cls.release, SLOT)
        cls.first = cls.root / 'first.xlsm'
        write_values(cls.release, cls.first, {'Plan Inputs': {cls.address: cls.staged + STALE_EDIT_STEP}})
        cls.stale = cls.root / 'stale.xlsm'
        with_cached_values(cls.release, cls.stale, WITHHELD)
        with Workbook(cls.release) as book:
            cls.stamp = book['Risk_Data']['Z7'].value
        cls.saved = cls.root / 'reopened.xlsm'
        write_values(cls.release, cls.saved, {'Risk_Data': {'Z7': cls.stamp + 1, 'Z8': NEW_RECORD}})

    def check(self, *, first: Path | None = None, stale: Path | None = None, saved: Path | None = None) -> None:
        """Verify the transition with any of the three saves replaced."""
        verify_stale_transition(self.release, SLOT, first or self.first, stale or self.stale, saved or self.saved)

    def test_edits_the_selected_scenarios_retirement_spending(self) -> None:
        """Use the layout's row for the selected slot, not a fixed cell."""
        self.assertEqual(self.address, input_order.ENTRIES[f'D{STALE_EDIT_ROW}'])
        self.assertEqual(stale_edit(self.release, 3)[0], input_order.ENTRIES[f'F{STALE_EDIT_ROW}'])

    def test_accepts_a_withheld_result_and_a_rerun_for_the_restored_inputs(self) -> None:
        """The restore hides the retained batch, and the rerun matches the restored record."""
        self.check()

    def test_rejects_a_restore_that_leaves_the_result_current(self) -> None:
        """A result still shown as current after the input changed is not withheld."""
        current = self.root / 'current.xlsm'
        with_cached_values(self.release, current, {sheet: cells for sheet, cells in WITHHELD.items() if sheet != 'Risk_Data'})
        with self.assertRaisesRegex(ValueError, 'did not mark the completed result stale'):
            self.check(stale=current)

    def test_rejects_a_withheld_save_that_lost_the_completed_batch(self) -> None:
        """The restore keeps the prior batch's cells; it only hides them."""
        with Workbook(self.release) as book:
            trial = book['Risk_Trials']['G8'].value
        cleared = self.root / 'cleared-source.xlsm'
        write_values(self.release, cleared, {'Risk_Trials': {'G8': trial + 1}})
        changed = self.root / 'changed-batch.xlsm'
        with_cached_values(cleared, changed, WITHHELD)
        with self.assertRaisesRegex(AssertionError, 'changed the prior batch'):
            self.check(stale=changed)

    def test_rejects_a_stale_status_that_still_shows_figures(self) -> None:
        """The report must hide the prior figures, not only mark them stale."""
        shown = self.root / 'shown.xlsm'
        with_cached_values(self.release, shown, {**WITHHELD, 'Summary': {'K24': ''}})
        with self.assertRaisesRegex(AssertionError, r'Summary!F12 did not hide'):
            self.check(stale=shown)

    def test_rejects_a_rerun_of_the_edited_inputs(self) -> None:
        """The final batch must be new and belong to the restored inputs."""
        for name, values in (('same-batch', {'Risk_Data': {'Z7': self.stamp + 1}}),
                             ('other-record', {'Risk_Data': {'Z7': self.stamp + 1, 'Z8': 'native-risk-v6|other'}}),
                             ('old-stamp', {'Risk_Data': {'Z8': NEW_RECORD}})):
            with self.subTest(case=name):
                saved = self.root / f'{name}.xlsm'
                write_values(self.release, saved, values)
                with self.assertRaisesRegex(ValueError, 'does not belong to the restored inputs'):
                    self.check(saved=saved)

    def test_requires_a_completed_edited_run(self) -> None:
        """The first save must hold a completed batch with a run time to compare the rerun with."""
        unstamped = self.root / 'unstamped.xlsm'
        write_values(self.first, unstamped, {'Risk_Data': {'Z7': None}})
        with self.assertRaisesRegex(AssertionError, r'Risk_Data!Z7 needs a valid completed run time'):
            self.check(first=unstamped)

    def test_requires_exactly_one_edited_input_and_its_restore(self) -> None:
        """The first run uses only the raised amount, and the withheld save has the staged amount back."""
        with self.assertRaisesRegex(ValueError, 'changed an editor value'):
            self.check(first=self.release)
        unrestored = self.root / 'unrestored.xlsm'
        with_cached_values(self.first, unrestored, WITHHELD)
        with self.assertRaisesRegex(ValueError, 'changed an editor value'):
            self.check(stale=unrestored)
