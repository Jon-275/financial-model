"""Reject a capture whose unpaid balance chain still holds the previous trial's tail.

In a Mac Excel run (fl-joint, trial 1457), Application.CalculateFull left
Trial_Cash_Flow!Q at the final row and Trial_Projection!CJ with trial 1453's
values. Every account closing reconciled ($0 in both trials), so the runner
published the stale largest and ending unpaid balances. The runner now rechecks
the unpaid chain from the cash ledger to the captured fields before it accepts
a primary capture, and a mismatch takes the existing ordered retry.
"""

from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from openpyxl import Workbook
from openpyxl.utils import get_column_letter
from pyopenvba.apps.excel import ExcelApplication
from pyopenvba.exceptions import VBARuntimeError

import model_plan
import native_capture
from package_macro import SOURCE

RUNNER = SOURCE.read_text(encoding='ascii')
YEARS = 3
OPENING_AGE = 60
FINAL_PRICE = 2.314217608302359
# The correct trial 1457 ending unpaid spending, today's dollars, and its nominal amount.
FRESH_REAL = 464127.0245762654
FRESH_NOMINAL = 1074090.932763375
# Trial 1453's tail, which Excel left in place after the full calculation.
STALE_REAL = 520199.19016138575
STALE_NOMINAL = 1070936.1117698648
FIRST_YEAR_FIELD = 33
ANNUAL_CAPACITY = 126
WIDTH = FIRST_YEAR_FIELD + 2 * ANNUAL_CAPACITY
# A ranked funding path: each year holds 38 fields; the closing portfolio, then outstanding tax and spending.
PATH_YEAR_WIDTH = 38
PATH_BALANCE_FIELD = 2 + 28
PATH_WIDTH = 2 + YEARS * PATH_YEAR_WIDTH

HARNESS = '''
Private mLastFundingYears As Long
Private mAttempts As String
Private mRepairOnRetry As Boolean

Public Function Check() As String
    Dim values As Variant, batch As Variant, detail As String
    values = ThisWorkbook.Worksheets("Risk_Trials").Range("A1").Resize(1, WIDTH).Value2
    If CaptureBalancesAgree(ThisWorkbook, values, True, batch, 0, detail) Then
        Check = "OK"
    Else
        Check = detail
    End If
End Function

Public Function CheckPath() As String
    Dim values As Variant, batch As Variant, detail As String
    values = ThisWorkbook.Worksheets("Risk_Paths").Range("A1").Resize(1, PATH_WIDTH).Value2
    batch = ThisWorkbook.Worksheets("Risk_Trials").Range("A1").Resize(1, WIDTH).Value2
    If CaptureBalancesAgree(ThisWorkbook, values, False, batch, 1, detail) Then
        CheckPath = "OK"
    Else
        CheckPath = detail
    End If
End Function

Public Function Capture(ByVal repair As Boolean) As String
    Dim values As Variant, batch As Variant, source As Range
    mRepairOnRetry = repair
    Set source = ThisWorkbook.Worksheets("Risk_Trials").Range("A1").Resize(1, WIDTH)
    values = CaptureTrial(ThisWorkbook, ThisWorkbook.Worksheets("Risk_Trials").Range("A3"), source, 1457, "context", True, batch, 0, 0)
    Capture = mAttempts & "|" & CStr(values(1, MAX_UNPAID_FIELD) = FRESH_REAL)
End Function

Public Sub SetCell(ByVal sheet As String, ByVal address As String, ByVal value As Double)
    ThisWorkbook.Worksheets(sheet).Range(address).Value2 = value
End Sub

Private Sub FinishTrialCalculation()
    mAttempts = mAttempts & "F"
End Sub

Private Sub RecalculateTrialYears(ByVal book As Workbook)
    ' The ordered calculation refreshes the tail and the capture that reads it.
    mAttempts = mAttempts & "O"
    If Not mRepairOnRetry Then Exit Sub
    With book.Worksheets("Trial_Cash_Flow")
        .Range("Q7").Value2 = FRESH_NOMINAL
        .Range("V7").Value2 = FRESH_NOMINAL
    End With
    With book.Worksheets("Trial_Projection")
        .Range("Z7").Value2 = FRESH_NOMINAL
        .Range("BR7").Value2 = FRESH_NOMINAL
        .Range("CJ7").Value2 = FRESH_REAL
    End With
    With book.Worksheets("Risk_Trials")
        .Cells(1, MAX_UNPAID_FIELD).Value2 = FRESH_REAL
        .Cells(1, ENDING_UNPAID_SPENDING_FIELD).Value2 = FRESH_REAL
    End With
End Sub

Private Sub CheckCancelled()
End Sub

Private Function AssumptionRecord(ByVal book As Workbook) As String
    AssumptionRecord = "context"
End Function

Private Sub ValidateCaptureRecord(ByRef values As Variant, ByVal code As Long, ByVal context As String)
End Sub

Private Sub RaiseRunError(ByVal message As String)
    Err.Raise 1250, "UnpaidChainTest", message
End Sub
'''


def procedure(name: str) -> str:
    """Return one procedure of the published market risk runner."""
    match = re.search(rf'^Private (Function|Sub) {name}\(.*?^End \1$', RUNNER, re.M | re.S)
    if match is None:
        raise AssertionError(f'Missing runner procedure: {name}')
    return match[0]


def constants() -> str:
    """Return the runner's constant declarations and the fixture's own values."""
    declared = '\n'.join(line for line in RUNNER.splitlines()
                         if line.startswith('Private Const ') and 'vbObjectError' not in line)
    return '\n'.join((declared, f'Private Const WIDTH As Long = {WIDTH}',
                      f'Private Const PATH_WIDTH As Long = {PATH_WIDTH}',
                      f'Private Const FRESH_NOMINAL As Double = {FRESH_NOMINAL!r}',
                      f'Private Const FRESH_REAL As Double = {FRESH_REAL!r}'))


MODULE = '\n'.join(('Option Explicit', constants(), HARNESS, *(procedure(name) for name in (
    'CaptureTrial', 'CaptureBalancesAgree', 'UnpaidChainAgree', 'AnnualClosingsAgree', 'AtTrialAge',
    'RepeatsPriorEnding', 'SameCaptureValue', 'UpdateInactiveFunding', 'WholeNumber', 'IsNumericInput',
    'RequireText'))))


def fixture(*, stale: bool) -> ExcelApplication:
    """Build a three-year trial whose final unpaid tail is fresh or left from trial 1453."""
    book = Workbook()
    book.active.title = 'Trial_Inputs'
    book['Trial_Inputs']['B70'] = YEARS
    book.create_sheet('Inputs')['B8'] = OPENING_AGE
    checks = book.create_sheet('Trial_Checks')
    for row in range(5, 5 + YEARS):
        for column in range(14, 26):  # N:Y, every account closing reconciles.
            checks.cell(row, column, '=0')
    unpaid = STALE_NOMINAL if stale else FRESH_NOMINAL
    # Row 5 opens the plan; rows 6 and 7 follow the ledger: F = prior O, AR = prior Q,
    # Q = MAX(0, D-E-P), V = O+Q, Z = BR = V and CJ = BR/G.
    rows = (
        dict(D=0.0, E=0.0, F=0.0, O=0.0, P=0.0, Q=0.0, V=0.0, AR=0.0, G=1.0, CJ=0.0),
        dict(D=1000.0, E=200.0, F=0.0, O=50.0, P=500.0, Q=300.0, V=350.0, AR=0.0, G=1.5, CJ=350.0 / 1.5),
        dict(D=FRESH_NOMINAL + 3500.0, E=1000.0, F=50.0, O=0.0, P=2500.0, Q=unpaid, V=unpaid, AR=300.0,
             G=FINAL_PRICE, CJ=STALE_REAL if stale else FRESH_REAL),
    )
    ledger = ((100.0, 100.0), (150.0, 100.0), (185.0, 80.0))
    cells = []
    for row, (amounts, (nominal, real)) in enumerate(zip(rows, ledger, strict=True), 5):
        cells += [('Trial_Cash_Flow', f'{column}{row}', amounts[column])
                  for column in ('D', 'E', 'F', 'O', 'P', 'Q', 'V', 'AR')]
        cells += [('Trial_Projection', f'{column}{row}', value) for column, value in (
            ('G', amounts['G']), ('Z', amounts['V']), ('BR', amounts['V']), ('CJ', amounts['CJ']),
            ('BH', nominal), ('BN', real))]
        balance = PATH_BALANCE_FIELD + (row - 5) * PATH_YEAR_WIDTH
        cells += [('Risk_Paths', f'{get_column_letter(balance + offset)}1', value) for offset, value in (
            (0, nominal), (1, amounts['O']), (2, amounts['Q']))]
        cells += [('Risk_Trials', f'{get_column_letter(FIRST_YEAR_FIELD + row - 5)}1', real),
                  ('Risk_Trials', f'{get_column_letter(FIRST_YEAR_FIELD + ANNUAL_CAPACITY + row - 5)}1', nominal)]
    captured = STALE_REAL if stale else FRESH_REAL
    cells += [('Risk_Trials', f'{get_column_letter(field)}1', value) for field, value in (
        (5, captured), (6, ledger[-1][1]), (7, ledger[-1][0]), (28, 0.0), (29, captured))]
    for sheet in ('Trial_Cash_Flow', 'Trial_Projection', 'Risk_Trials', 'Risk_Paths'):
        book.create_sheet(sheet)
    with TemporaryDirectory() as directory:
        path = Path(directory) / 'trial.xlsx'
        book.save(path)
        app = ExcelApplication.open(path, with_vba=False)
    app.add_module(MODULE, name='UnpaidChainTest')
    # Write the amounts at run time: the saved file would keep only 15 significant digits.
    for sheet, address, value in cells:
        app.run('SetCell', sheet, address, value)
    return app


class CaptureUnpaidChainTests(unittest.TestCase):
    def test_stale_unpaid_tail_is_rejected(self) -> None:
        """The trial 1457 capture with trial 1453's final unpaid tail does not verify."""
        self.assertEqual(fixture(stale=True).run('Check'),
                         f'The unpaid spending balance did not reconcile at age {OPENING_AGE + YEARS - 1}.')

    def test_consistent_trial_passes(self) -> None:
        """The same trial with its own unpaid tail (CJ = AD = 464,127.02) verifies."""
        self.assertEqual(fixture(stale=False).run('Check'), 'OK')

    def test_each_link_and_captured_field_is_checked(self) -> None:
        """A single stale link or captured field names itself and its age."""
        final = OPENING_AGE + YEARS - 1
        for sheet, address, value, label, age in (
            ('Trial_Projection', 'CJ7', STALE_REAL, "The unpaid balance in today's dollars", final),
            ('Trial_Projection', 'BR7', STALE_NOMINAL, 'The essential funding shortfall', final),
            ('Trial_Cash_Flow', 'V7', STALE_NOMINAL, 'The unpaid balance in future dollars', final),
            ('Trial_Cash_Flow', 'AR7', 0.0, 'The unpaid spending carried from the prior year', final),
            ('Trial_Cash_Flow', 'F7', 0.0, 'The unpaid tax carried from the prior year', final),
            ('Risk_Trials', 'E1', STALE_REAL, "The largest unpaid balance in today's dollars", final),
            ('Risk_Trials', 'AB1', 1.0, "The ending unpaid tax in today's dollars", final),
            ('Risk_Trials', 'AC1', STALE_REAL, "The ending unpaid spending in today's dollars", final),
        ):
            with self.subTest(cell=f'{sheet}!{address}'):
                app = fixture(stale=False)
                app.run('SetCell', sheet, address, value)
                self.assertEqual(app.run('Check'), f'{label} did not reconcile at age {age}.')

    def test_ranked_path_checks_the_unpaid_chain(self) -> None:
        """A ranked funding path with a stale unpaid tail, or stale outstanding amounts, does not verify."""
        final = OPENING_AGE + YEARS - 1
        self.assertEqual(fixture(stale=False).run('CheckPath'), 'OK')
        self.assertEqual(fixture(stale=True).run('CheckPath'),
                         f'The unpaid spending balance did not reconcile at age {final}.')
        last = PATH_BALANCE_FIELD + (YEARS - 1) * PATH_YEAR_WIDTH
        for offset, label in ((1, 'The ranked outstanding tax'), (2, 'The ranked outstanding spending')):
            with self.subTest(label=label):
                app = fixture(stale=False)
                app.run('SetCell', 'Risk_Paths', f'{get_column_letter(last + offset)}1', STALE_NOMINAL)
                self.assertEqual(app.run('CheckPath'), f'{label} did not reconcile at age {final}.')

    def test_unpaid_spending_allows_only_sub_cent_differences(self) -> None:
        """Q = MAX(0, D-E-P) takes two subtractions; half a cent is the limit."""
        for shift, expected in ((0.004, 'OK'), (0.006, 'The unpaid spending balance did not reconcile at age 62.')):
            with self.subTest(shift=shift):
                app = fixture(stale=False)
                app.run('SetCell', 'Trial_Cash_Flow', 'D7', FRESH_NOMINAL + 3500.0 + shift)
                self.assertEqual(app.run('Check'), expected)

    def test_stale_tail_takes_the_ordered_retry(self) -> None:
        """A rejected first capture is recalculated in order and published only if it then verifies."""
        self.assertEqual(fixture(stale=True).run('Capture', True), 'FO|True')
        with self.assertRaisesRegex(VBARuntimeError, 'Trial 1457 could not be verified. The unpaid spending balance'):
            fixture(stale=True).run('Capture', False)

    def test_checked_identities_match_the_generated_formulas(self) -> None:
        """The runner's links are the formulas the trial ledger and capture are built from."""
        with patch.object(model_plan, 'put') as put:
            model_plan.cash_ledger()
        cash = {call.args[1]: call.args[2] for call in put.call_args_list if call.args[0] == 'Cash_Flow'}
        for address, formula in (('Q7', 'MAX(0,D7-E7-P7)'), ('V7', 'O7+Q7'), ('F7', 'O6'), ('AR7', 'Q6')):
            self.assertEqual(cash[address], f'=IF(7-4>Inputs!$B$70,"",{formula})')
        self.assertEqual(native_capture.FIELDS[4], 'Largest unpaid balance, today’s dollars')
        self.assertEqual(native_capture.FIELDS[27], 'Ending unpaid tax, today’s dollars')
        self.assertEqual(native_capture.FIELDS[28], 'Ending unpaid spending, today’s dollars')
        capture = Path(native_capture.__file__).read_text(encoding='utf-8')
        for formula in ("f'MAX({p(\"CJ\")})'", "f'{end(cash(\"O\"))}/{end(p(\"G\"))}'",
                        "f'{end(cash(\"Q\"))}/{end(p(\"G\"))}'", "f'=IF({row}-4<={n},BR{row}/G{row},\"\")'"):
            self.assertIn(formula, capture)
        plan = Path(model_plan.__file__).read_text(encoding='utf-8')
        self.assertIn("'Z':cf('V',r)", plan)
        self.assertIn("'BR':f'Z{r}'", plan)


if __name__ == '__main__':
    unittest.main()
