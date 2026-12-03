"""Reconcile a saved combined-credit Oregon batch with the reviewed cash model."""

from argparse import ArgumentParser
from contextlib import closing
from dataclasses import dataclass, replace
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from io import BytesIO
import json
from math import isclose
from pathlib import Path
from subprocess import check_output
import sys
from types import SimpleNamespace
from typing import Any
from zipfile import ZipFile


REFERENCE = 'fdca318c40a203efe759b52d83ab7bf698203946'
_YEARS = 126
_FIRST_CAPTURE = 8
_MONEY_TOLERANCE = 0.005


@dataclass(frozen=True, slots=True)
class CashYear:
    """Keep separately priced cash, liability and account values for one year."""

    year: int
    price: Fraction
    living: Fraction
    medical: Fraction
    qualified_medical: Fraction
    income: Fraction
    opening_brokerage: Fraction
    opening_ira: Fraction
    brokerage_draw: Fraction
    ira_draw: Fraction
    brokerage: Fraction
    ira: Fraction
    current_tax: Fraction
    tax_due: Fraction
    tax_paid: Fraction
    bill_due: Fraction
    bill_paid: Fraction
    opening_bill: Fraction
    unpaid_tax: Fraction
    unpaid_bill: Fraction
    cut: Fraction

    @property
    def nominal(self) -> Fraction:
        """Return all closing value for the admitted two-account household."""
        return self.brokerage + self.ira

    @property
    def unpaid(self) -> Fraction:
        """Return all obligations left unpaid at close."""
        return self.unpaid_tax + self.unpaid_bill

    @property
    def repaid_bill(self) -> Fraction:
        """Apply payments to old required spending before current costs."""
        return min(self.opening_bill, self.bill_paid)

    @property
    def new_unpaid_bill(self) -> Fraction:
        """Count only the unpaid part of this year's spending."""
        return max(Fraction(0), self.bill_due - self.opening_bill - self.bill_paid + self.repaid_bill)


class Comparison:
    """Fail at the first inconsistent saved financial field."""

    def __init__(self) -> None:
        """Count only values that were actually checked."""
        self.fields = 0

    def equals(self, cell: Any, expected: object, *, tolerance: float = 0.0) -> None:
        """Require a saved literal and preserve blanks and typed identities."""
        value = cell.value
        if expected is None:
            matches = value in (None, '')
        elif isinstance(expected, (int, float, Fraction, Decimal)) and type(expected) is not bool:
            matches = type(value) in (int, float) and isclose(
                value, float(expected), rel_tol=0.0, abs_tol=tolerance,
            )
        else:
            matches = type(value) is type(expected) and value == expected
        if cell.formula is not None or not matches:
            label = float(expected) if isinstance(expected, Fraction) else expected
            raise ValueError(f'{cell.coordinate}: expected {label!r}, saved {value!r}.')
        self.fields += 1


def _load_reference(root: Path) -> None:
    """Use the pinned independent cash model and refuse changes to its source."""
    git = ('git', '-C', str(root))
    if check_output((*git, 'rev-parse', 'HEAD'), text=True).strip() != REFERENCE:
        raise ValueError(f'Use the Oregon reference at {REFERENCE}.')
    if check_output((*git, 'status', '--porcelain', '--', 'tools'), text=True).strip():
        raise ValueError('Use a clean Oregon reference tools directory.')
    sys.path.insert(0, str(root / 'tools'))


class Replay:
    """Read the staged facts once and independently generate all market paths."""

    def __init__(self, binary: bytes, book: Any, *, pairs: int) -> None:
        """Bind a verified age-62 Oregon fixture and its dated Market Paths settings."""
        from openpyxl import load_workbook
        from investment_results import CELLS as INVESTMENT_CELLS
        from oregon_dated_settlement import full_horizon_calendar
        from risk_engine.native_paths import NativeReturnModel
        from risk_engine.oregon_actual_paths import CombinedOregonPath, DatedCash, OregonHealthPricing
        from risk_engine.oregon_depleted_medicare import OregonMedicareCash
        from risk_engine.oregon_marketplace import OregonMarketplaceCoverage
        from risk_engine.oregon_sampled_medicare_horizon import (
            OregonJointMedicareCash, OregonOwnerMedicalCash, prepare_flexible_medicare_plan,
        )
        from risk_engine.paths import Guardrail, RiskInputs
        from risk_engine.scenario import _allocation, _risk_inputs
        from risk_engine.tax import TaxTables
        from state_policy import FLORIDA_POLICY

        inputs, risk = book['Inputs'], book['Risk_Settings']
        raw_profile = inputs['B137'].value
        joint = raw_profile == 'Joint'

        def amount(row: int) -> Decimal:
            """Take a finite number from the canonical selected input."""
            raw = inputs[f'B{row}'].value
            if raw in (None, ''):
                return Decimal(0)
            if type(raw) not in (int, float):
                raise ValueError(f'Inputs!B{row} must be a number.')
            result = Decimal(str(raw))
            if not result.is_finite():
                raise ValueError(f'Inputs!B{row} must be finite.')
            return result

        if (raw_profile not in ('Single', 'Joint') or inputs['B136'].value != 'OR'
                or (amount(130), amount(8), amount(10), amount(87), amount(88)) != (2026, 62, 63, 63, 64)
                or joint and amount(9) != 62 or amount(25) != amount(51)
                or any(amount(row) for row in (27, 31, 32, 33, 34, 35, 44, 46, 47, 68, 127))
                or (amount(164), amount(168), amount(169)) != (1, 1, int(joint))):
            raise ValueError('Use the reviewed Oregon two-account and full-year Medicare scenario.')
        self.end = int(amount(53))
        self.inflation = float(amount(14))
        self.living = amount(37)
        primary, spouse = amount(106), amount(107) if joint else Decimal(0)
        total = self.living + primary + spouse + sum(amount(row) for row in (112, 114))
        if joint:
            total += sum(amount(row) for row in (113, 115))
        facts = []
        for year, offset in ((2027, 160), (2028, 162)):
            if amount(offset) != 1 or amount(offset + 1) not in (0, int(joint)):
                raise ValueError('Use the confirmed Oregon Marketplace selections.')
            enrolled_spouse = amount(offset + 1) == 1
            covered = OregonMarketplaceCoverage(year=year, primary_full_year=True, spouse_full_year=enrolled_spouse)
            facts.append(DatedCash(
                covered, amount(52), total, primary + (spouse if enrolled_spouse else 0),
                amount(118 if enrolled_spouse else 119),
            ))
        self.plan = CombinedOregonPath(
            'MFJ' if joint else 'Single', 62, 62 if joint else None, int(amount(97)), amount(25), amount(26), tuple(facts),
        )
        self.medical = OregonMedicareCash(12, self.living, amount(108) + amount(110), amount(112) + amount(114))
        if joint:
            self.medical = OregonJointMedicareCash(
                self.living, OregonOwnerMedicalCash(12, amount(108) + amount(110), amount(112) + amount(114)),
                OregonOwnerMedicalCash(12, amount(109) + amount(111), amount(113) + amount(115)),
            )
        self.health = OregonHealthPricing(
            baseline_inflation=amount(14), medical_inflation=amount(132), minimum_healthcare=Decimal(0),
            marketplace_other_healthcare=tuple(item.required_spending - self.living - item.actual_covered_premium
                                               for item in self.plan.dated_cash),
        )
        self.qualified_expenses = Fraction(amount(112) + (amount(113) if joint else 0))
        self.qualified_premiums = Fraction(amount(108) + (amount(109) if joint else 0))
        cells = {cell.coordinate: cell.value for row in book['Tax_Tables'].iter_rows() for cell in row}
        self.tables = TaxTables.from_cells(cells, state_policy=FLORIDA_POLICY)
        self.calendar = full_horizon_calendar()
        with closing(load_workbook(BytesIO(binary), read_only=True, keep_links=False)) as raw:
            selections = {row: amount(row) for row in (15, 16, 131)}
            selections.update({row: book['Asset_Allocation'][INVESTMENT_CELLS[row]].value for row in (63, 64, 65, 66)})
            allocation = _allocation(raw, selections)
            self.sequence, self.stresses, self.return_basis = _risk_inputs(raw)
        self.means = allocation.means
        self.returns = NativeReturnModel(RiskInputs(
            allocation.means, allocation.volatilities, allocation.correlation, allocation.working, allocation.retirement,
        ))
        baseline = book['Asset_Allocation']['C100'].value
        if type(baseline) not in (int, float):
            raise ValueError('The Oregon retirement IRA must have a numeric baseline return.')
        self.baseline = (0.0, baseline, 0.0, 0.0)
        run = tuple(risk[f'B{row}'].value for row in range(29, 37))
        count, seed, self.volatility, vary, sd, persistence, lower, upper = run
        if (count != pairs or type(seed) not in (int, float) or not 0 <= seed < 2**32 or int(seed) != seed
                or vary != 1 or not -1 < lower <= self.inflation <= upper <= .05 or not 0 <= self.volatility <= 1
                or not 0 <= persistence < 1 or not 0 < sd <= .1 or not 65 <= self.end <= 105):
            raise ValueError('The Oregon market settings do not match the reviewed scope and expected pair count.')
        self.seed = int(seed)
        self.parameters = dict(inflation=self.inflation, vary_inflation=True, inflation_sd=sd, persistence=persistence,
                               lower=lower, upper=upper)
        self.flex = prepare_flexible_medicare_plan(
            self.plan, self.market(0), self.costs(self.end), guardrail=Guardrail(*(self.sequence[n] for n in (6, 7, 8))),
            marketplace_living=(self.living, self.living), tables=self.tables, calendar=self.calendar,
            confirm_owned_ira=True, health=self.health,
        )

    def costs(self, end: int) -> tuple[Any, ...]:
        """Reuse the separately confirmed health assumptions in each Medicare year."""
        from risk_engine.oregon_sampled_medicare_horizon import OregonMedicareCashYear

        return tuple(OregonMedicareCashYear(year, self.medical, True) for year in range(2029, 1965 + end))

    def market(self, code: int) -> tuple[Any, ...]:
        """Generate the exact fixed, flexible or named stress observations."""
        from risk_engine.oregon_actual_paths import MarketYear

        end = max(self.end, 100 if code == 2203 else 105 if code in (2204, 2205) else self.end)
        ages = tuple(range(63, end + 1))
        baseline = (self.baseline,) * len(ages)
        prices = (self.inflation,) * len(ages)
        rates = baseline
        if 1 <= code <= 2_000:
            sampled = self.returns.market_path(
                ages, 63, self.seed, (code - 1) % 1_000, self.volatility, self.return_basis, baseline, **self.parameters,
            )
            prices, rates = sampled.inflation, sampled.returns
        elif 2001 <= code <= 2013 or 2101 <= code <= 2113:
            shock = self.stresses[(code - 1) % 100]
            rates = self.returns.sequence_path(ages, 63, int(self.sequence[5]), shock, baseline)
        elif code in (2201, 2202, 2205):
            prices = ((.04 if code == 2201 else .05),) * len(ages)
            if code == 2205:
                gross = tuple(1 + max(-1, mean - .02) for mean in self.means)
                rates = (self.returns._apply(True, self.baseline, gross),) * len(ages)
        elif code not in (0, 2203, 2204, 2206, 2207):
            raise ValueError(f'Unexpected Oregon selector {code}.')
        return tuple(MarketYear(1964 + age, round(price, 12), (0., round(rate[1], 12), 0., 0.))
                     for age, price, rate in zip(ages, prices, rates, strict=True))

    def cash(self, code: int) -> tuple[CashYear, ...]:
        """Price all exact account and obligation movements for a selected path."""
        from risk_engine.oregon_sampled_medicare_horizon import continue_sampled_medicare_horizon

        market = self.market(code)
        health = replace(self.health, minimum_healthcare=Decimal({2206: 18_000, 2207: 25_000}.get(code, 0)))
        flex = self.flex if 1001 <= code <= 2000 or 2101 <= code <= 2113 else None
        path = continue_sampled_medicare_horizon(
            self.plan, market, self.costs(market[-1].year - 1964), tables=self.tables, calendar=self.calendar,
            confirm_owned_ira=True, flexible=flex, health=health,
        )
        opening = (Fraction(self.plan.opening_brokerage), Fraction(self.plan.opening_ira), Fraction(0), Fraction(0))
        zero = Fraction(0)
        rows = [CashYear(
            year=2026, price=Fraction(1), living=zero, medical=zero, qualified_medical=zero, income=zero,
            opening_brokerage=opening[0], opening_ira=opening[1], brokerage_draw=zero, ira_draw=zero,
            brokerage=opening[0], ira=opening[1], current_tax=zero, tax_due=zero, tax_paid=zero,
            bill_due=zero, bill_paid=zero, opening_bill=zero, unpaid_tax=zero, unpaid_bill=zero, cut=zero,
        )]
        for number, (quoted, facts) in enumerate(zip(path.marketplace, self.plan.dated_cash, strict=True), 1):
            price = quoted.sampled_cpi.price_index
            medical = max(Fraction(facts.required_spending - self.living), Fraction(health.minimum_healthcare))
            medical_index = health.index(number, price)
            medical *= medical_index
            income = Fraction(facts.ordinary) * price + quoted.sampled_cpi.premium_credit
            closing = (quoted.closing_brokerage, quoted.closing_ira, quoted.unpaid_tax, quoted.unpaid_spending)
            rows.append(_cash_year(quoted.year, price, Fraction(self.living) * price - quoted.living_cut, medical,
                                   self.qualified_expenses * medical_index, income, opening, closing,
                                   quoted.quote, quoted.living_cut))
            opening = closing
        for period in path.medicare:
            closing = (period.closing.brokerage, period.closing.ira, period.closing.unpaid_tax, period.closing.unpaid_spending)
            year = period.observation.year
            qualified = (self.qualified_expenses + self.qualified_premiums) * health.index(year - 2026, period.price)
            rows.append(_cash_year(year, period.price, period.spending - period.medical, period.medical,
                                   qualified, zero, opening, closing, period.settlement.quote, period.living_cut))
            opening = closing
        return tuple(rows)


def _cash_year(year: int, price: Fraction, living: Fraction, health: Fraction, qualified: Fraction, income: Fraction,
               opening: tuple[Fraction, ...], closing: tuple[Fraction, ...], quote: Any, cut: Fraction) -> CashYear:
    """Derive payments from each opening obligation, priced bill and ending debt."""
    tax = quote.exact_tax_due
    if tax is None:
        tax = Fraction(str(quote.funding.tax.tax_due))
    bill = opening[3] + living + health
    accrued = opening[2] + tax
    return CashYear(
        year, price, living, health, qualified, income, *opening[:2], quote.exact_brokerage_draw,
        quote.exact_traditional_draw, *closing[:2], tax, accrued, accrued - closing[2], bill, bill - closing[3],
        opening[3], *closing[2:], cut,
    )


def _trial_fields(rows: tuple[CashYear, ...], context: str) -> dict[int, object]:
    """Build the native aggregate outcome and both complete annual balance sequences."""
    final = rows[-1]
    gap = next((row for row in rows if row.unpaid >= Fraction(1, 100)), None)
    fields = dict(enumerate((context, 1, int(gap is None), gap.year - 1964 if gap else None,
        max(row.unpaid / row.price for row in rows), final.nominal / final.price, final.nominal,
        sum(row.cut > 0 for row in rows), sum(row.cut / row.price for row in rows)), 2))
    gap_values = (None,) * 17 if gap is None else (gap.year, gap.price,
        *(value / gap.price for value in (gap.unpaid, gap.unpaid_bill, gap.unpaid_tax, gap.bill_due, gap.tax_due,
          gap.income, min(gap.income, gap.tax_paid + gap.bill_paid))), 0, gap.qualified_medical / gap.price,
        *(value / gap.price for value in (gap.opening_brokerage, gap.brokerage_draw, gap.opening_ira, gap.ira_draw)), 0, 0)
    fields.update(enumerate(gap_values, 11))
    fields.update(enumerate((final.unpaid_tax / final.price, final.unpaid_bill / final.price, final.price,
                             gap.unpaid if gap else None, final.year - 1964), 29))
    for index in range(_YEARS):
        row = rows[index] if index < len(rows) else None
        fields[34 + index] = row.nominal / row.price if row else None
        fields[34 + _YEARS + index] = row.nominal if row else None
    fields[34 + 2 * _YEARS] = context
    return fields


def _funding_fields(row: CashYear, cumulative: Fraction) -> dict[int, object]:
    """Return the independently priced fields used by each full ranked history."""
    # Offsets match Funding_Path_Data's public worksheet field order.
    return {
        0: row.year, 1: row.year - 1964, 2: row.price, 3: row.income, 4: min(row.income, row.tax_paid + row.bill_paid),
        5: row.living, 6: 0, 7: row.medical, 8: row.bill_due, 9: row.tax_due, 10: row.qualified_medical,
        11: 0, 12: row.tax_paid, 13: row.bill_paid, 14: row.opening_brokerage if row.year > 2026 else 0,
        15: row.opening_ira if row.year > 2026 else 0, 16: 0, 17: row.brokerage_draw, 18: row.ira_draw, 19: 0,
        20: 0, 21: 0, 22: row.brokerage - row.opening_brokerage + row.brokerage_draw,
        23: row.brokerage, 24: row.ira, 25: 0, 26: 0, 27: row.nominal, 28: row.unpaid_tax, 29: row.unpaid_bill,
        30: row.new_unpaid_bill, 31: row.repaid_bill, 32: cumulative, 33: row.cut, 34: 0, 35: 0, 36: 0,
        37: row.current_tax,
    }


def audit(path: Path, *, pairs: int = 1000) -> dict[str, object]:
    """Compare the complete saved native batch and all three ranked cash histories."""
    from native_capture_layout import FUNDING_ANNUAL_FIRST, FUNDING_RECORD_COLUMN, FUNDING_YEAR_WIDTH
    from risk_engine.report import _representative_trials
    from xlsx_read import Workbook, col_letter

    if not 3 <= pairs <= 1000:
        raise ValueError('Use three to 1,000 fixed and flexible pairs for this comparison.')
    outcomes = 2 * pairs + 33
    binary = path.read_bytes()
    if path.suffix != '.xlsm':
        raise ValueError('Use the closed and reopened native Excel .xlsm file.')
    with ZipFile(BytesIO(binary)) as archive:
        if 'xl/vbaProject.bin' not in archive.namelist():
            raise ValueError('The saved Oregon workbook has no native Excel runner.')
    check = Comparison()
    with Workbook(BytesIO(binary)) as book:
        risk, trials, funding = (book[name] for name in ('Risk_Data', 'Risk_Trials', 'Funding_Path_Data'))
        if (risk['Z1'].value, risk['Z6'].value, risk['Z10'].value, risk['AB3'].value) != ('current', 'complete', pairs, outcomes):
            raise ValueError(f'The Oregon native workbook needs a current batch of {outcomes:,} outcomes.')
        context = risk['Z8'].value
        if type(context) is not str or not context or context != book['Market_Paths']['BB3'].value:
            raise ValueError('The Oregon capture context is no longer current.')
        replay = Replay(binary, book, pairs=pairs)
        check.equals(risk['Z11'], replay.seed)
        fixed = []
        codes = (*range(1, pairs + 1), *range(1001, 1001 + pairs),
                 *range(2001, 2014), *range(2101, 2114), *range(2201, 2208))
        for index, code in enumerate(codes, _FIRST_CAPTURE):
            rows = replay.cash(code)
            expected = _trial_fields(rows, context)
            check.equals(trials[f'A{index}'], code)
            try:
                for column, value in expected.items():
                    tolerance = 0.0 if column in (3, 4, 5, 9, 11, 33) else _MONEY_TOLERANCE
                    if column in (12, 31):
                        tolerance = 1e-8
                    check.equals(trials[f'{col_letter(column)}{index}'], value, tolerance=tolerance)
            except ValueError as error:
                raise ValueError(f'Oregon trial {code}: {error}') from error
            if code <= pairs:
                fixed.append(SimpleNamespace(trial=code, first_failure_age=expected[5],
                                             ending_balance_real=float(expected[7]), max_cash_shortfall=float(expected[6])))
        for row, (_, _, code) in enumerate(_representative_trials(fixed), _FIRST_CAPTURE):
            history = replay.cash(code)
            for address, value in ((f'A{row}', code), (f'B{row}', context), (f'C{row}', 1),
                                   (f'{col_letter(FUNDING_RECORD_COLUMN)}{row}', context)):
                check.equals(funding[address], value)
            cumulative = Fraction(0)
            for period in range(_YEARS):
                if period < len(history):
                    cumulative += history[period].new_unpaid_bill
                    fields = _funding_fields(history[period], cumulative)
                else:
                    fields = dict.fromkeys(range(FUNDING_YEAR_WIDTH))
                for offset, value in fields.items():
                    column = col_letter(FUNDING_ANNUAL_FIRST + period * FUNDING_YEAR_WIDTH + offset)
                    tolerance = 0.0 if offset in (0, 1) else 1e-8 if offset == 2 else _MONEY_TOLERANCE
                    try:
                        check.equals(funding[f'{column}{row}'], value, tolerance=tolerance)
                    except ValueError as error:
                        raise ValueError(f'Oregon ranked history {code} year {period}: {error}') from error
    return {'outcomes': outcomes, 'ranked_histories': 3, 'compared_fields': check.fields,
            'saved_sha256': sha256(binary).hexdigest(), 'oregon_reference': REFERENCE}


def main() -> None:
    """Read the immutable workbook and print the matrix collector's proof record."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('saved', type=Path)
    parser.add_argument('--reference-root', type=Path, required=True)
    parser.add_argument('--pairs', type=int, default=1000, help='Use the exact pair count from a smaller diagnostic run.')
    arguments = parser.parse_args()
    _load_reference(arguments.reference_root.resolve())
    print(json.dumps(audit(arguments.saved, pairs=arguments.pairs), sort_keys=True))


if __name__ == '__main__':
    main()
