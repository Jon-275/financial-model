"""Generate the guarded Kansas native market runner."""

from kansas_market_workbook import CONTEXT_PREFIX, SCHEMA, VARIABLE_CONTEXT_PREFIX
from state_policy import KANSAS_INVESTED_NATIVE_SCHEMA, KANSAS_VARIABLE_CPI_NATIVE_SCHEMA
from state_market_runner import state_market_runner_source
from vba_declarations import audit_vba_declarations


def kansas_market_runner_source(source: str, *, variable_cpi: bool = False, invested: bool = False) -> str:
    """Run Kansas retries and restoration with full calculation and verify dormant fiscal checks."""
    schema = KANSAS_VARIABLE_CPI_NATIVE_SCHEMA if variable_cpi else SCHEMA
    prefix = VARIABLE_CONTEXT_PREFIX if variable_cpi else CONTEXT_PREFIX
    if invested:
        if variable_cpi:
            raise ValueError('Use the separate Kansas invested runner identity.')
        from kansas_invested_native import CONTEXT_PREFIX as INVESTED_CONTEXT
        schema, prefix = KANSAS_INVESTED_NATIVE_SCHEMA, INVESTED_CONTEXT
    source = state_market_runner_source(source, state='Kansas', code='KS', schema=schema, context_prefix=prefix)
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
    if invested:
        original = "The trial's tax years do not match the Kansas policy calendar."
        if source.count(original) != 1:
            raise ValueError('The invested Kansas runner needs the selected receipt check.')
        source = source.replace(original, 'The tax years or invested brokerage settlement did not reconcile.', 1)
    audit_vba_declarations(source)
    return source
