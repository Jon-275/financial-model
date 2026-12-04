"""Compile a connected Missouri Joint workbook through required withdrawals and depletion."""

from decimal import Decimal, localcontext
from fractions import Fraction
from pathlib import Path

from author_model import author
from missouri_2032_cash_workbook import _JointCashInputs, _joint_cash_sheets, linked_cash_sheets
from missouri_2033_cash_workbook import CASE, CASH, cash_2033_sheets
from missouri_2033_joint import Missouri2033JointSettlement
from missouri_later_ira import (
    MissouriLaterCashInputs, MissouriLaterCashYear, _indexed, continue_missouri_later_ira, continue_missouri_later_single,
)
from missouri_market_path import MissouriMarketCase, MissouriMarketPath, _Period, _fund_path_year


def _names(year: int) -> tuple[str, str, str, str]:
    """Match the existing dated input, tax, withdrawal and cash layout."""
    return (f'Missouri {year} Inputs', f'Missouri {year} Taxes', f'Missouri {year} Draw', f'Missouri {year} Cash')


def author_missouri_later_cash(
    source: Path, case: MissouriMarketCase, prefix: Missouri2033JointSettlement,
    years: tuple[MissouriLaterCashInputs, ...], output: Path,
) -> tuple[MissouriLaterCashYear, ...]:
    """Recalculate taxable and depleted cash on linked sheets against the independent path."""
    if output.suffix != '.xlsx' or output.exists():
        raise ValueError('Use a new macro-free destination for the reviewed Missouri cash chain.')
    path = continue_missouri_later_ira(source, case, prefix, years)
    sheets = cash_2033_sheets(source, prefix, case._tables)
    _compile_fixed_years(sheets, case, years, path, prior_sheets=(CASE, CASH))
    author({'order': list(sheets), 'cells': sheets}, output)
    return path


def author_missouri_later_single_cash(
    source: Path, case: MissouriMarketCase, observed: MissouriMarketPath,
    years: tuple[MissouriLaterCashInputs, ...], output: Path, *, baseline_inflation: Fraction,
) -> tuple[MissouriLaterCashYear, ...]:
    """Start the reviewed Single workbook at the actual end of its working years."""
    if output.suffix != '.xlsx' or output.exists():
        raise ValueError('Use a new macro-free destination for the reviewed Missouri cash chain.')
    path = continue_missouri_later_single(source, case, observed, years, baseline_inflation=baseline_inflation)
    sheets: dict[str, dict[str, object]] = {}
    _compile_fixed_years(sheets, case, years, path)
    author({'order': list(sheets), 'cells': sheets}, output)
    return path


def _compile_fixed_years(
    sheets: dict[str, dict[str, object]], case: MissouriMarketCase, years: tuple[MissouriLaterCashInputs, ...],
    path: tuple[MissouriLaterCashYear, ...], *, prior_sheets: tuple[str, str] | None = None,
) -> None:
    """Connect each reviewed cash close and its owner's required withdrawal."""
    owner = 'BC'[case.traditional_owner - 1]
    for checked, row in zip(path, years, strict=True):
        medical = tuple(person.cash_cost.dollars for person in row.medical)
        if checked.taxable_settlement is None:
            ages = tuple(person.age + 1 for person in checked.opening.owners)
            zero = Decimal(0)
            period = _Period(row.policy, ages, (zero,) * len(ages), zero, row.living_budget, checked.dated_expenses,
                             medical, zero)
            with localcontext() as precision:
                precision.prec = len(checked.price_index.as_tuple().digits) + 32
                annual = _fund_path_year(
                    case, checked.opening, period, checked.price_index, require_worksheet_width=False,
                )
            if (any(annual.funding.owner_draw_cents) or annual.funding.quote.cash_tax_due
                    or annual.next_opening != checked.closing):
                raise ValueError('The zero-access Missouri worksheet does not match the cash-only close.')
        else:
            annual = checked.taxable_settlement.settlement
        year = row.policy.year
        layout = _names(year)
        distribution = checked.distribution
        divisor = int(distribution.divisor.scaleb(1)) if distribution.divisor is not None else 0
        checked_input = _JointCashInputs(
            annual, row.policy, case.identity.source_sha256, case.traditional_owner, row.requested_access,
            row.living_budget, checked.dated_expenses, sum(medical, Decimal(0)),
            checked.lookback_magi, Decimal(0), float(format(checked.price_index, '.15g')),
            float(row.rates.traditional_return),
        )
        # Round the reviewed nominal expenses before Excel converts the price to binary.
        price = Fraction(checked.price_index)
        indexed_bills = _indexed(row.living_budget, price).cents, _indexed(checked.dated_expenses, price).cents
        evidence = {
            'A34': 'Current inflation', 'B34': float(row.rates.inflation),
            'A35': 'First required distribution year', 'B35': distribution.first_year,
            'A36': 'Required distribution in cents', 'B36': distribution.minimum_draw_cents,
            'A37': 'Table III divisor in tenths', 'B37': divisor,
            'A38': 'Traditional owner age at year end', 'B38': distribution.age,
        }
        links = {'B36': f'=IF(B37>0,QUOTIENT({owner}31*10+B37-1,B37),0)'}
        if prior_sheets is None:
            dated = _joint_cash_sheets(checked_input, case._tables, layout, evidence=evidence,
                                       input_links=links, indexed_bills=indexed_bills)
        else:
            dated = linked_cash_sheets(checked_input, case._tables, layout, prior_sheets=prior_sheets,
                                       evidence=evidence, current_links=links, indexed_bills=indexed_bills)
        sheets.update(dated)
        prior_sheets = (layout[0], layout[3])
