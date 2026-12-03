"""Settle later Joint cash years from a verified 2033 owned IRA close."""

from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal, localcontext
from fractions import Fraction
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook

from missouri_2033_joint import Missouri2033JointSettlement, settle_missouri_2033_joint
from missouri_age65_binding import SHARED_LAYOUT
from missouri_market_path import MissouriMarketCase, MissouriMarketClose, MissouriMarketYear, _Period, _close_market_year, _fund_path_year
from missouri_market_source import _workbook_bytes
from missouri_retirement_medical import MissouriRetirementMedical, _whole_cash, require_zero_irmaa, require_zero_irmaa_source
from ordered_input_reader import OrderedInputWorkbook
from risk_engine.missouri_annual import MissouriAnnualOpening, MissouriOpeningOwner, pay_missouri_cash
from risk_engine.missouri_exact_cash import CashAmount
from risk_engine.missouri_ordered_inputs import _expenses
from risk_engine.missouri_required_distribution import MissouriRequiredDistribution, read_missouri_required_distribution
from risk_engine.missouri_tax_forecast import MissouriLaterJointPolicy


@dataclass(frozen=True, slots=True, kw_only=True)
class MissouriLaterCashInputs:
    """Keep the dated fiscal forecast, observed rates and actual healthcare costs."""

    rates: MissouriMarketYear
    policy: MissouriLaterJointPolicy
    medical: tuple[MissouriRetirementMedical, MissouriRetirementMedical]
    living_budget: Decimal
    requested_access: Decimal
    no_new_income_or_accounts: bool

    def __post_init__(self) -> None:
        """Keep both owners, the cash year and the inspected financial scope."""
        if (not isinstance(self.rates, MissouriMarketYear) or not isinstance(self.policy, MissouriLaterJointPolicy)
                or self.rates.year != self.policy.year or self.no_new_income_or_accounts is not True):
            raise ValueError('Use matched dated Missouri forecasts, market rates and no new income or accounts.')
        _whole_cash(self.living_budget)
        _whole_cash(self.requested_access)
        if (type(self.medical) is not tuple or len(self.medical) != 2
                or any(not isinstance(row, MissouriRetirementMedical) for row in self.medical)
                or tuple((row.owner_number, row.year) for row in self.medical)
                != ((1, self.policy.year), (2, self.policy.year))):
            raise ValueError('Supply dated full-year Medicare costs in actual Joint filer order.')


@dataclass(frozen=True, slots=True)
class MissouriLaterCashYear:
    """Retain the actual income used for Medicare, minimum draw and closing ledger."""

    rates: MissouriMarketYear
    price_index: Decimal
    lookback_magi: Decimal
    dated_expenses: Decimal
    distribution: MissouriRequiredDistribution
    opening: MissouriAnnualOpening
    closing: MissouriAnnualOpening
    taxable_settlement: MissouriMarketClose | None


def _indexed(amount: Decimal, price: Fraction) -> CashAmount:
    """Index a whole-cent expense and round ties up without binary conversion."""
    value = Fraction(_whole_cash(amount).cents) * price + Fraction(1, 2)
    return CashAmount(value.numerator // value.denominator, 0)


def _source_expenses(source: Path, case: MissouriMarketCase, years: tuple[int, ...]) -> tuple[Decimal, ...]:
    """Read only the dated expenses and verified Medicare table from the original source."""
    payload = _workbook_bytes(source)
    if sha256(payload).hexdigest() != case.identity.source_sha256:
        raise ValueError('Use the unchanged reviewed workbook for later dated expenses.')
    with closing(load_workbook(BytesIO(payload), read_only=True, keep_links=False)) as book:
        require_zero_irmaa_source(book['Tax_Tables'])
        editor = OrderedInputWorkbook(book, expected_layout=SHARED_LAYOUT).inputs
        return tuple(_expenses(editor, year=year) for year in years)


def continue_missouri_later_ira(
    source: Path, case: MissouriMarketCase, prefix: Missouri2033JointSettlement,
    years: tuple[MissouriLaterCashInputs, ...],
) -> tuple[MissouriLaterCashYear, ...]:
    """Run a dated fixed-spending retirement path through depletion or age 105.

    The same owned IRA and two low-surcharge Medicare enrollees continue.
    The supplied market path begins after the verified 2033 fixed case.
    Every statutory draw comes from the actual previous nominal close.
    """
    if (not isinstance(case, MissouriMarketCase) or not isinstance(prefix, Missouri2033JointSettlement)
            or prefix.prefix.history.identity != case.identity):
        raise ValueError('Use the reviewed unshocked 2033 cash close for the same workbook and owners.')
    if (type(years) is not tuple or not years or any(not isinstance(row, MissouriLaterCashInputs) for row in years)
            or tuple(row.policy.year for row in years) != tuple(range(2034, 2034 + len(years)))):
        raise ValueError('Supply consecutive dated Missouri cash years starting in 2034.')
    previous_index = prefix.policy.federal_index
    for row in years:
        if row.policy.federal_index < previous_index or row.policy.state_chart != prefix.policy.state_chart:
            raise ValueError('Use a nondecreasing federal forecast with the approved Missouri chart.')
        previous_index = row.policy.federal_index
    if prefix != settle_missouri_2033_joint(
        source, case, prefix.prefix.policy, prefix.prefix.facts, prefix.policy, prefix.facts,
    ):
        raise ValueError('Carry the exact verified 2033 cash close into the later Missouri path.')
    owner = case.traditional_owner
    distribution_policy = read_missouri_required_distribution(
        source, source_sha256=case.identity.source_sha256, opening=case.opening,
        scenario_number=case.identity.scenario_number, traditional_owner=owner, regular_owned_ira=True,
    )
    expenses = _source_expenses(source, case, tuple(row.policy.year for row in years))
    opening, price = prefix.closing.closing, prefix.closing.price_index
    magi = {
        2032: Decimal(str(prefix.prefix.annual.funding.quote.federal.agi)),
        2033: Decimal(str(prefix.annual.funding.quote.federal.agi)),
    }
    results = []
    with localcontext() as precision:
        # A 36-year path of 12-place observations fits exactly within this precision.
        precision.prec = 550
        for row, expense in zip(years, expenses, strict=True):
            year = row.policy.year
            price *= 1 + row.rates.inflation
            lookback = magi[year - 2]
            require_zero_irmaa(lookback, Fraction(price), Fraction(0), row.medical)
            balance = opening.owners[owner - 1].balance
            access = min(balance, row.requested_access)
            minimum = distribution_policy.requirement(opening, accessible_balance=access)
            ages = tuple(person.age + 1 for person in opening.owners)
            zero = Decimal(0)
            if balance:
                period = _Period(row.policy, ages, (zero, zero), zero, row.living_budget, expense,
                                 tuple(person.cash_cost.dollars for person in row.medical), access)
                funding = _fund_path_year(case, opening, period, price,
                                          minimum_draw_cents=minimum.minimum_draw_cents)
                taxable = _close_market_year(funding, row.rates, price, owner)
                closing = taxable.closing
                magi[year] = Decimal(str(funding.funding.quote.federal.agi))
            else:
                taxable = None
                bills = (_indexed(row.living_budget, Fraction(price)).dollars + _indexed(expense, Fraction(price)).dollars
                         + sum(person.cash_cost.dollars for person in row.medical))
                prepayment = MissouriAnnualOpening(
                    year=year + 1, filing=opening.filing, cash=opening.cash,
                    owners=tuple(MissouriOpeningOwner(person.owner_number, person.age + 1, zero) for person in opening.owners),
                )
                _, closing = pay_missouri_cash(opening, prepayment, zero, bills)
                magi[year] = zero
            results.append(MissouriLaterCashYear(row.rates, price, lookback, expense, minimum, opening, closing, taxable))
            opening = closing
    return tuple(results)
