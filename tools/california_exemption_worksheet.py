"""Worksheet expression for the Form 540 line 32 AGI limitation."""

from dataclasses import dataclass

from risk_engine.california_exemption import CaliforniaExemptionPolicy, REDUCTION_PER_EXEMPTION


SCHEMA = 'ca-form-540-exemption-steps-v1'


@dataclass(frozen=True, slots=True)
class CaliforniaWorksheetBinding:
    """Bind the credit calculation to a dated California return and source."""

    policy: CaliforniaExemptionPolicy
    state: str
    version: str
    source_ready: str

    def ready(self, year: str, filing: str) -> str:
        """Require the caller's current dates, filing, and source confirmation."""
        policy = self.policy
        published = ',Tax_Tables!$B$219=1' if policy.year == 2026 else ''
        return (f'AND(EXACT({self.state},"CA"),EXACT({self.version},"{SCHEMA}"),'
                f'ISNUMBER({year}),{year}={policy.year},EXACT({filing},"{policy.filing_status}"),'
                f'ISLOGICAL({self.source_ready}),{self.source_ready}=TRUE(){published})')

    def credit(self, federal_agi: str) -> str:
        """Supply exemption counts and amounts from the reviewed return facts."""
        policy = self.policy
        return exemption_credit_formula(
            federal_agi, str(policy.threshold), str(policy.interval), str(policy.adult_exemptions),
            str(policy.adult_credit), str(policy.dependents), str(policy.dependent_credit),
        )


def exemption_credit_formula(
    federal_agi: str, threshold: str, interval: str, adult_exemptions: str, adult_credit: str,
    dependents: str, dependent_credit: str,
) -> str:
    """Price the two credit groups from aligned, dated dollar and count expressions."""
    steps = f'ROUNDUP(MAX(0,ROUND({federal_agi},0)-({threshold}))/({interval}),0)'
    reduction = f'{REDUCTION_PER_EXEMPTION}*{steps}'
    return (f'MAX(0,({adult_credit})-({adult_exemptions})*{reduction})'
            f'+MAX(0,({dependent_credit})-({dependents})*{reduction})')
