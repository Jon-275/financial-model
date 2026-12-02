"""Connect the reviewed combined filing runner to the ordered literal inputs."""

import input_order
from filing_risk_identity import FILING_ROWS
from state_policy import WORKBOOK_JURISDICTION_ROW
from vba_declarations import audit_vba_declarations


def runner_source(source: str, *, version: str = input_order.NATIVE_VERSION) -> str:
    """Validate the layout and read literal state and filing controls."""
    selector = '    If inputs.Range("B4").HasFormula Then RaiseRunError "Choose a literal scenario number on Inputs."\n'
    changes = (
        (selector, ''),
        ('WholeNumber(inputs.Range("B4").Value2, 1, 3, "Choose scenario 1, 2 or 3 on Inputs.")',
         'WholeNumber(OrderedEntry(inputs, inputs.Range("B4")).Value2, 1, 3, "Choose scenario 1, 2 or 3 on Plan Inputs.")'),
        ('With inputs.Cells(STATE_INPUT_ROW, selected + 3)',
         'With OrderedEntry(inputs, inputs.Cells(STATE_INPUT_ROW, selected + 3))'),
        ('Set raw = inputs.Cells(row, selected + 3)', 'Set raw = OrderedEntry(inputs, inputs.Cells(row, selected + 3))'),
        ('    RecalculateStateSelection book, jurisdiction\n',
         '    book.Worksheets("Inputs").Calculate\n    RecalculateStateSelection book, jurisdiction\n'),
    )
    for index, (before, after) in enumerate(changes):
        expected = 2 if index <= 1 else 1
        if source.count(before) != expected:
            raise ValueError('The ordered runner preflight anchor differs from the reviewed combined runner.')
        source = source.replace(before, after)
    coordinates = ('B4', *(f'{col}{row}' for row in (WORKBOOK_JURISDICTION_ROW, *FILING_ROWS) for col in 'DEF'))
    cases = '\n'.join(f'        Case "{old}": address = "{input_order.absolute_coordinate(input_order.ENTRIES[old])}"'
                      for old in coordinates)
    source += f'''
Private Function OrderedEntry(ByVal inputs As Worksheet, ByVal canonical As Range) As Range
    Dim address As String, qualified As String, expected As String
    RequireStateLiteral inputs.Range("{input_order.MARKER}"), "{version}", _
        "Use the matching ordered workbook and runner."
    Select Case canonical.Address(False, False)
{cases}
        Case Else: RaiseRunError "A required ordered input is missing."
    End Select
    qualified = "'{input_order.SHEET}'!" & address
    expected = "=IF(ISBLANK(" & qualified & ")," & Chr$(34) & Chr$(34) & "," & qualified & ")"
    If Not canonical.HasFormula Then RaiseRunError "A required ordered input link is missing."
    RequireText canonical.Formula, expected, "A required ordered input link has changed."
    Set OrderedEntry = inputs.Parent.Worksheets("{input_order.SHEET}").Range(address)
    If OrderedEntry.HasFormula Then RaiseRunError "Enter a literal value on Plan Inputs."
End Function
'''
    source = input_order.editor_instructions(source)
    audit_vba_declarations(source)
    return source
