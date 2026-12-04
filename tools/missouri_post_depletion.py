"""Extend the reviewed Missouri Joint base path after both IRAs are depleted."""

from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook

from missouri_2032_joint import Missouri2032JointFacts, Missouri2032JointSettlement, settle_missouri_2032_joint
from missouri_age65_binding import missouri_ordered_layout
from missouri_market_path import MissouriMarketCase, MissouriMarketYear
from missouri_market_source import _workbook_bytes
from missouri_retirement_medical import MissouriRetirementMedical, _whole_cash, require_zero_irmaa_source
from ordered_input_reader import OrderedInputWorkbook
from risk_engine.missouri_annual import MissouriAnnualOpening, MissouriOpeningOwner, pay_missouri_cash
from risk_engine.missouri_exact_cash import CashAmount
from risk_engine.missouri_ordered_inputs import _expenses, _integer, _literal
from risk_engine.missouri_tax_forecast import Missouri2032JointPolicy


_FIRST_YEAR = 2033
_LAST_YEAR = 2069
_PRIMARY_AGE_2032 = 68


@dataclass(frozen=True, slots=True, kw_only=True)
class MissouriDepletedYear:
    """One full Missouri Joint year with no active income, assets or distributions.

    The input attestation also excludes new taxes outside the reviewed scope,
    survivor transitions and long-term care. Medical amounts are supplied as
    nominal cash for both continuing owners and are not priced from MAGI here.
    """

    year: int
    year_end_ages: tuple[int, int]
    inflation: Decimal
    prior_return_year: int
    prior_magi: Decimal
    jointly_retired_without_income_or_assets: bool
    medical: tuple[MissouriRetirementMedical, MissouriRetirementMedical]

    def __post_init__(self) -> None:
        """Require exact dates, both owners, explicit scope and one inflation rate."""
        if (type(self.year) is not int or not _FIRST_YEAR <= self.year <= _LAST_YEAR
                or type(self.year_end_ages) is not tuple or len(self.year_end_ages) != 2
                or any(type(age) is not int or not 65 <= age <= 106 for age in self.year_end_ages)
                or self.jointly_retired_without_income_or_assets is not True):
            raise ValueError('Confirm the continuing depleted Missouri Joint year and both owner ages.')
        MissouriMarketYear(self.year, Decimal(0), self.inflation)
        if type(self.prior_return_year) is not int or self.prior_return_year != self.year - 2:
            raise ValueError('Use the Joint Medicare lookback year exactly two years earlier.')
        _whole_cash(self.prior_magi)
        if (type(self.medical) is not tuple or len(self.medical) != 2
                or any(not isinstance(record, MissouriRetirementMedical) for record in self.medical)
                or tuple((record.owner_number, record.year) for record in self.medical) != ((1, self.year), (2, self.year))):
            raise ValueError('Provide one dated medical record for each owner in actual owner order.')
        if not self.prior_magi and any(record.irmaa for record in self.medical):
            raise ValueError('A positive IRMAA is incompatible with zero verified MAGI in this scope.')


@dataclass(frozen=True, slots=True)
class MissouriDepletedCashYear:
    """Retain the dated index, input bills, actual payments, and both sides of the carry."""

    facts: MissouriDepletedYear
    price_index: Fraction
    opening: MissouriAnnualOpening
    living_costs: CashAmount
    dated_expenses: CashAmount
    medical_costs: CashAmount
    prior_tax_paid: CashAmount
    prior_bills_paid: CashAmount
    current_bills_paid: CashAmount
    closing: MissouriAnnualOpening

    @property
    def current_bills(self) -> CashAmount:
        """Combine indexed household and dated costs with nominal medical cash."""
        return self.living_costs + self.dated_expenses + self.medical_costs


@dataclass(frozen=True, slots=True)
class MissouriDepletedHorizon:
    """Expose annual results only after the complete path has reconciled."""

    prefix: Missouri2032JointSettlement
    years: tuple[MissouriDepletedCashYear, ...]


def _indexed(amount: Decimal, price: Fraction) -> CashAmount:
    """Round a nonnegative indexed amount to whole cents, with ties up."""
    cents = Fraction(_whole_cash(amount).cents) * price + Fraction(1, 2)
    return CashAmount(cents.numerator // cents.denominator, 0)


def _settle_year(opening: MissouriAnnualOpening, facts: MissouriDepletedYear, price: Fraction,
                 living: Decimal, expense: Decimal) -> MissouriDepletedCashYear:
    """Pay older tax and bills before current bills, and carry debts separately."""
    indexed_living, indexed_expense = _indexed(living, price), _indexed(expense, price)
    medical = facts.medical[0].cash_cost + facts.medical[1].cash_cost
    prepayment = MissouriAnnualOpening(
        year=opening.year + 1, filing=opening.filing,
        owners=tuple(MissouriOpeningOwner(owner.owner_number, owner.age + 1, Decimal(0)) for owner in opening.owners),
        cash=opening.cash,
    )
    paid, closing = pay_missouri_cash(opening, prepayment, Decimal(0),
                                      (indexed_living + indexed_expense + medical).dollars)
    prior_tax, _, prior_bills, current_bills = map(CashAmount.from_dollars, paid)
    return MissouriDepletedCashYear(facts, price, opening, indexed_living, indexed_expense, medical,
                                    prior_tax, prior_bills, current_bills, closing)


def _source_expenses(
    source: Path, case: MissouriMarketCase, years: tuple[int, ...], *,
    zero_irmaa: bool = False, retirement_age: int | None = None,
) -> tuple[Decimal, ...]:
    """Bind future expenses, the selected retirement age and the exact Medicare table."""
    payload = _workbook_bytes(source)
    if sha256(payload).hexdigest() != case.identity.source_sha256:
        raise ValueError('Use the unchanged reviewed workbook for future dated expenses.')
    with BytesIO(payload) as data, closing(load_workbook(data, read_only=True, keep_links=False)) as book:
        if zero_irmaa:
            require_zero_irmaa_source(book['Tax_Tables'])
        editor = OrderedInputWorkbook(book, expected_layout=missouri_ordered_layout(book)).inputs
        if retirement_age is not None:
            column = 'DEF'[case.identity.scenario_number - 1]
            actual = _integer(_literal(editor, f'{column}10', 'Retirement age'), 'Retirement age', 0, 125)
            if actual != retirement_age:
                raise ValueError('Start the continuation at the authenticated retirement age.')
        return tuple(_expenses(editor, year=year) for year in years)


def continue_missouri_depleted_joint(
    source: Path, case: MissouriMarketCase, policy: Missouri2032JointPolicy, facts: Missouri2032JointFacts,
    years: tuple[MissouriDepletedYear, ...], *, end_age: int,
) -> MissouriDepletedHorizon:
    """Verify the 2032 base and settle only the fully depleted continuation.

    Each row supplies the new year's inflation and complete nominal medical
    bills. The verified unshocked prefix fixes the opening CPI at one. This
    calculation neither prices new taxable flows nor models a native stress.
    """
    if (type(end_age) is not int or end_age not in (100, 105)
            or type(years) is not tuple or any(not isinstance(row, MissouriDepletedYear) for row in years)
            or tuple(row.year for row in years) != tuple(range(_FIRST_YEAR, _FIRST_YEAR + end_age - _PRIMARY_AGE_2032))):
        raise ValueError('Supply consecutive annual facts through primary age 100 or 105.')
    prefix = settle_missouri_2032_joint(source, case, policy, facts)
    opening = prefix.annual.next_opening
    if any(owner.balance != 0 for owner in opening.owners):
        raise ValueError('Both owned traditional balances must be exactly zero at the 2032 close.')
    expenses = _source_expenses(source, case, tuple(row.year for row in years))
    magi = {
        2031: Decimal(str(prefix.history.years[-1].settlement.funding.quote.federal.agi)),
        2032: Decimal(str(prefix.annual.funding.quote.federal.agi)),
    }
    price, results = Fraction(1), []
    for year, expense in zip(years, expenses, strict=True):
        if year.year != opening.year or year.year_end_ages != tuple(owner.age + 1 for owner in opening.owners):
            raise ValueError(f'Match the actual carried owner ages and cash year for {year.year}.')
        if year.prior_magi != magi.get(year.prior_return_year, Decimal(0)):
            raise ValueError(f'Match the verified Joint lookback MAGI for {year.prior_return_year}.')
        price *= 1 + Fraction(year.inflation)
        settled = _settle_year(opening, year, price, facts.living_spending, expense)
        results.append(settled)
        opening = settled.closing
    return MissouriDepletedHorizon(prefix, tuple(results))
