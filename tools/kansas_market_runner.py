"""Generate the guarded Kansas native market runner."""

from kansas_market_workbook import CONTEXT_PREFIX, SCHEMA
from state_market_runner import state_market_runner_source
from vba_declarations import audit_vba_declarations


def kansas_market_runner_source(source: str) -> str:
    """Run Kansas retries and restoration with full calculation and verify dormant fiscal checks."""
    source = state_market_runner_source(source, state='Kansas', code='KS', schema=SCHEMA, context_prefix=CONTEXT_PREFIX)
    changes = (
        ('    Application.Calculate\n    marketCheck =',
         '    FinishTrialCalculation\n    marketCheck ='),
        ('    selector.Value2 = savedValue\n    Application.Calculate\n',
         '    selector.Value2 = savedValue\n    Application.CalculateFull\n'),
        ('    FinishTrialCalculation\n    If Not restoringInspection Then RequireKansasTrialYears book\n',
         '    If restoringInspection Then\n'
         '        Application.CalculateFull\n'
         '    Else\n'
         '        FinishTrialCalculation\n'
         '        RequireKansasTrialYears book\n'
         '    End If\n'),
        ('Dim firstRow As Long, lastRow As Long, inactive As Range\n',
         'Dim firstRow As Long, lastRow As Long, inactive As Range, kansas As Range\n'),
        ('        inactive.Calculate\n',
         '        inactive.Calculate\n'
         '        Set kansas = inactive.Parent.Range("BA" & firstRow & ":BA" & lastRow)\n'
         '        kansas.Calculate\n'
         '        If Application.WorksheetFunction.CountBlank(kansas) <> kansas.CountLarge Then\n'
         '            RaiseRunError "Inactive Kansas fiscal checks did not clear."\n'
         '        End If\n'),
    )
    for before, after in changes:
        if source.count(before) != 1:
            raise ValueError(f'Unexpected Kansas calculation anchor {before.strip()!r}.')
        source = source.replace(before, after, 1)
    audit_vba_declarations(source)
    return source
