"""Check that the Single recovery verifier rejects misleading saved states."""

from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import native_filing_desktop_acceptance as acceptance
from xlsx_read import Cell, Sheet, col_letter


def cells(**values: object) -> dict[str, SimpleNamespace]:
    """Represent selected cached cells without creating an Excel artifact."""
    return {address: SimpleNamespace(value=value) for address, value in values.items()}


class RecoveryCheckTest(TestCase):
    def test_requires_cancellation_hidden_results_and_a_newer_retry(self) -> None:
        """A partial, stale or merely repeated save is insufficient evidence."""
        with TemporaryDirectory() as folder:
            reference, before, cancelled, retry = (Path(folder, name) for name in ('ref', 'before', 'cancel', 'retry'))
            for target in (before, cancelled, retry):
                target.touch()
            prior = {'Risk_Data': cells(Z2='v3', Z4='engine', Z5='current', Z7=10, Z8='record'),
                     'Risk_Trials': cells(B3=2001.0)}
            stopped = {'Risk_Data': cells(Z1='cancelled', Z2='v3', Z4='engine', Z5='current',
                                          Z6='cancelled', Z9='Run cancelled. No new results were published.'),
                       'Risk Results': cells(B3='Run cancelled. Choose Run market risk to try again.',
                                             B7=None, F7='', F13=None),
                       'Summary': cells(K22='Run cancelled. Choose Run market risk to try again.', F12=None, K24='')}
            recovered = {'Risk_Data': cells(Z7=11, Z8='record'), 'Risk_Trials': cells(B3=2001)}
            workbooks = {before: prior, cancelled: stopped, retry: recovered}
            with (patch.object(acceptance, 'Workbook', side_effect=lambda name: nullcontext(workbooks[name])),
                  patch.object(acceptance, 'compare', return_value=5) as compare,
                  patch.object(acceptance, 'compare_restoration') as restored,
                  patch.object(acceptance, '_compare_retry_inspection') as inspected):
                self.assertEqual(acceptance.compare_recovery(reference, before, cancelled, retry), 5)
                compare.assert_any_call(reference, before)
                compare.assert_called_with(reference, retry)
                restored.assert_called_once_with(before, cancelled)
                inspected.assert_called_once_with(recovered, 2001)
                for cell, invalid, message in (
                    (prior['Risk_Trials']['B3'], 0, 'Select a completed trial'),
                    (stopped['Risk_Data']['Z6'], 'failed', 'Risk_Data!Z6'),
                    (stopped['Risk Results']['B7'], 0, 'still displays'),
                    (stopped['Summary']['K24'], 'Prior result', 'Summary!K24 still displays'),
                    (recovered['Risk_Data']['Z7'], 10, 'newer completed run'),
                    (recovered['Risk_Data']['Z8'], 'different', 'Retry assumption record'),
                ):
                    with self.subTest(message=message):
                        original, cell.value = cell.value, invalid
                        with self.assertRaisesRegex(AssertionError, message):
                            acceptance.compare_recovery(reference, before, cancelled, retry)
                        cell.value = original
                prior['Risk_Trials']['B3'].value = 1
                recovered['Risk_Trials']['B3'].value = True
                with self.assertRaisesRegex(AssertionError, 'retry inspection selector'):
                    acceptance.compare_recovery(reference, before, cancelled, retry)

    def test_retry_checks_displayed_trial_and_funding_values(self) -> None:
        """A fixed selector can still show stale trial or funding figures."""
        trials, funding = acceptance.trials, acceptance.funding
        trial = Sheet(trials.SHEET)
        detail = Sheet(funding.DATA_SHEET)
        selected = 12

        def put(sheet: Sheet, row: int, column: int, value: int) -> None:
            """Set one cached number in a synthetic saved sheet."""
            sheet.rows.setdefault(row, {})[column] = Cell(f'{col_letter(column)}{row}', value, 'n')

        for row in (trials.FIRST - 1, trials.FIRST):
            put(trial, row, 1, selected)
            put(trial, row, 7, 50_000)
            put(trial, row, 28, 46_000)
        put(trial, 3, 2, selected)
        put(detail, funding.FIRST_ROW, 1, selected)
        for row in (funding.CURRENT_ROW, funding.FIRST_ROW):
            put(detail, row, 4, 50_000)

        book = {trials.SHEET: trial, funding.DATA_SHEET: detail}
        with patch.object(acceptance, 'positions', return_value={selected: trials.FIRST}):
            acceptance._compare_retry_inspection(book, selected)
            put(trial, trials.FIRST - 1, 7, 49_000)
            with self.assertRaisesRegex(AssertionError, trials.SHEET):
                acceptance._compare_retry_inspection(book, selected)
            put(trial, trials.FIRST - 1, 7, 50_000)
            put(detail, funding.CURRENT_ROW, 4, 49_000)
            with self.assertRaisesRegex(AssertionError, funding.DATA_SHEET):
                acceptance._compare_retry_inspection(book, selected)
        self.assertEqual(trial['B3'].value, selected)
