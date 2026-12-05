"""Worksheet expression for the Form 540 line 32 AGI limitation."""

from risk_engine.california_exemption import REDUCTION_PER_EXEMPTION


def exemption_credit_formula(
    federal_agi: str, threshold: str, interval: str, adult_exemptions: str, adult_credit: str,
    dependents: str, dependent_credit: str,
) -> str:
    """Price the two credit groups from aligned, dated dollar and count expressions."""
    steps = f'ROUNDUP(MAX(0,ROUND({federal_agi},0)-({threshold}))/({interval}),0)'
    reduction = f'{REDUCTION_PER_EXEMPTION}*{steps}'
    return (f'MAX(0,({adult_credit})-({adult_exemptions})*{reduction})'
            f'+MAX(0,({dependent_credit})-({dependents})*{reduction})')
