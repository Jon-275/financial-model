"""Bind a private Missouri owned-IRA draw floor to its dated workbook source."""

from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.worksheet._read_only import ReadOnlyWorksheet

from missouri_age65_binding import missouri_ordered_layout
from missouri_market_source import _workbook_bytes
from ordered_input_reader import OrderedInputWorkbook
from .missouri_annual import MissouriAnnualOpening
from .missouri_ordered_inputs import _integer, _literal


# 26 CFR 1.401(a)(9)-2(b)(2)(vi) and 1.408-8(b), Treasury Decision 10001.
# https://www.irs.gov/irb/2024-33_IRB
_START_AGE = 75
_LAST_TABLE_AGE = 120
_TEMPLATE = Path(__file__).resolve().parents[2] / 'workbook' / 'build-template.xlsx'


@dataclass(frozen=True, slots=True)
class MissouriRequiredDistribution:
    """Keep the payee, divisor and exact withdrawal floor with one cash year."""

    year: int
    owner_number: int
    age: int
    first_year: int
    prior_balance: Decimal
    divisor: Decimal | None
    minimum_draw_cents: int


@dataclass(frozen=True, slots=True)
class MissouriOwnedIraPolicy:
    """Reuse the authenticated Table III and opening owner identity across paths."""

    source_sha256: str
    scenario_number: int
    opening_year: int
    filing: str
    owner_number: int
    birth_years: tuple[int, ...]
    divisor_tenths: tuple[int, ...]

    def requirement(self, opening: MissouriAnnualOpening, *, accessible_balance: Decimal) -> MissouriRequiredDistribution:
        """Pay the whole-cent ceiling of the same owner's prior nominal close divided by the age factor."""
        if (not isinstance(opening, MissouriAnnualOpening) or opening.filing != self.filing
                or opening.year <= self.opening_year
                or tuple(opening.year - 1 - owner.age for owner in opening.owners) != self.birth_years):
            raise ValueError('Match the carried Missouri filing and owner ages to the reviewed source.')
        if any(owner.balance and owner.owner_number != self.owner_number for owner in opening.owners):
            raise ValueError('Only the selected owner may carry a traditional balance in this Missouri case.')
        owner = opening.owners[self.owner_number - 1]
        if (not isinstance(accessible_balance, Decimal) or not accessible_balance.is_finite()
                or not 0 <= accessible_balance <= owner.balance):
            raise ValueError('Supply actual accessible cash from the selected traditional account.')
        age = owner.age + 1
        first_year = self.birth_years[self.owner_number - 1] + _START_AGE
        if age < _START_AGE:
            return MissouriRequiredDistribution(opening.year, self.owner_number, age, first_year, owner.balance, None, 0)
        factor = self.divisor_tenths[min(age, _LAST_TABLE_AGE) - _START_AGE]
        raw_cents = Fraction(owner.balance) * 1_000 / factor
        minimum = (raw_cents.numerator + raw_cents.denominator - 1) // raw_cents.denominator
        if minimum > Fraction(accessible_balance) * 100:
            raise ValueError('The mandatory draw exceeds the selected owner’s accessible whole cents.')
        return MissouriRequiredDistribution(opening.year, self.owner_number, age, first_year, owner.balance,
                                            Decimal(factor).scaleb(-1), minimum)


def _table_iii(sheet: ReadOnlyWorksheet) -> tuple[int, ...]:
    """Load literal age and divisor pairs from the common workbook's two Table III ranges."""
    ranges = ((101, 131, 1, 2, 75), (99, 113, 7, 8, 106))
    factors = []
    for first, last, age_column, factor_column, start_age in ranges:
        rows = sheet.iter_rows(min_row=first, max_row=last, min_col=age_column, max_col=factor_column)
        for age, (key, value) in enumerate(rows, start_age):
            if (key.data_type != 'n' or type(key.value) is not int or key.value != age
                    or value.data_type != 'n' or type(value.value) not in (int, float)):
                raise ValueError('Use literal age and divisor values from the workbook’s reviewed Table III.')
            tenths = Fraction(str(value.value)) * 10
            if tenths.denominator != 1 or not 0 < tenths <= 300:
                raise ValueError('Use one positive tenth-precision divisor per age in the reviewed Table III.')
            factors.append(tenths.numerator)
    if len(factors) != _LAST_TABLE_AGE - _START_AGE + 1:
        raise ValueError('The workbook’s reviewed Table III is incomplete.')
    return tuple(factors)


def read_missouri_required_distribution(
    source: Path, *, source_sha256: str, opening: MissouriAnnualOpening, scenario_number: int, traditional_owner: int,
    regular_owned_ira: bool, spouse_sole_beneficiary: bool | None = None,
) -> MissouriOwnedIraPolicy:
    """Admit the exact source, account owner and age-75 Table III policy for the private route.

    The caller confirms one fully taxable owned traditional IRA and same-year
    payment. The scope excludes inherited or employer accounts, deferred first
    distributions, and Joint Life Table II. Later balances come from the dated
    path's own closing ledger.
    """
    if regular_owned_ira is not True or (spouse_sole_beneficiary is not None and type(spouse_sole_beneficiary) is not bool):
        raise ValueError('Confirm one fully taxable owned traditional IRA and its applicable beneficiary facts.')
    if not isinstance(opening, MissouriAnnualOpening) or type(traditional_owner) is not int:
        raise ValueError('Supply the authenticated opening ledger and actual traditional account owner.')
    payload = _workbook_bytes(source)
    if sha256(payload).hexdigest() != source_sha256:
        raise ValueError('Use the exact reviewed Missouri workbook source for the required distribution.')
    with closing(load_workbook(BytesIO(payload), read_only=True, keep_links=False)) as book:
        ordered = OrderedInputWorkbook(book, expected_layout=missouri_ordered_layout(book))
        editor = ordered.inputs
        choice = _integer(_literal(editor, 'B4', 'Active scenario'), 'Active scenario', 1, 3)
        column = 'DEF'[choice - 1]
        filing = 'Joint' if opening.filing == 'MFJ' else 'Single'
        if (type(scenario_number) is not int or choice != scenario_number
                or _literal(editor, f'{column}136', 'State') != 'MO'
                or _literal(editor, f'{column}137', 'Filing profile') != filing):
            raise ValueError('Match the selected Missouri scenario and filing to the reviewed source.')
        owner_number = _integer(_literal(editor, f'{column}97', 'Traditional owner'), 'Traditional owner', 1, len(opening.owners))
        if (traditional_owner != owner_number
                or any(owner.balance and owner.owner_number != owner_number for owner in opening.owners)):
            raise ValueError('Match the actual traditional owner and single owned balance to the reviewed source.')
        year = _integer(_literal(editor, 'B130', 'Opening year'), 'Opening year', 2026, 9874)
        ages = tuple(_integer(_literal(editor, f'{column}{row}', 'Owner age'), 'Owner age', 0, 125)
                     for row in range(8, 8 + len(opening.owners)))
        if year != opening.year - 1 or ages != tuple(owner.age for owner in opening.owners):
            raise ValueError('Match the workbook opening year and each actual owner age.')
        birth_years = tuple(year - age for age in ages)
        start_age = _integer(_literal(editor, f'{column}67', 'Required distribution age'), 'Required distribution age', 1, 125)
        if start_age != _START_AGE or birth_years[owner_number - 1] < 1960:
            raise ValueError('The reviewed Missouri owned IRA scope uses the age 75 birth cohort.')
        if (filing == 'Joint' and ages[owner_number - 1] - ages[2 - owner_number] > 10
                and spouse_sole_beneficiary is not False):
            raise ValueError('Confirm eligibility for the Uniform Lifetime Table III before calculating this IRA.')
        factors = _table_iii(book['Tax_Tables'])
    with closing(load_workbook(_TEMPLATE, read_only=True, keep_links=False)) as template:
        if factors != _table_iii(template['Tax_Tables']):
            raise ValueError('The source Table III differs from the approved workbook table.')
    return MissouriOwnedIraPolicy(source_sha256, choice, year, opening.filing, owner_number, birth_years, factors)
