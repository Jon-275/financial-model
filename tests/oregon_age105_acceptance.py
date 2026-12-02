"""Reconcile the dated Oregon worksheet to the independent exact cash model."""

from argparse import ArgumentParser
from decimal import Decimal
from math import isclose
from pathlib import Path
import sys


def reconcile(path: Path) -> None:
    """Use the saved observation tape and original raw cash inputs for every dated quote."""
    from risk_engine.oregon_actual_paths import CombinedOregonPath, DatedCash, MarketYear
    from risk_engine.oregon_depleted_medicare import OregonMedicareCash
    from risk_engine.oregon_marketplace import OregonMarketplaceCoverage
    from risk_engine.oregon_sampled_medicare_horizon import (
        OregonJointMedicareCash, OregonMedicareCashYear, OregonOwnerMedicalCash, continue_sampled_medicare_horizon,
    )
    from test_risk_oregon_variable_cpi import OregonVariableCpiTests
    from xlsx_read import Workbook, scan_errors

    reference = OregonVariableCpiTests()
    reference.setUpClass()
    with Workbook(path) as book:
        scan_errors(book)
        inputs, settings, market = (book[name] for name in ('Inputs', 'State Details', 'Market_Paths'))
        projection, cash, health = (book[name] for name in ('Trial_Projection', 'Trial_Cash_Flow', 'Trial_Healthcare'))
        def observed(row: int) -> Decimal:
            """Read a reviewed fictional input from the reopened workbook."""
            return Decimal(str(inputs[f'B{row}'].value))

        if (inputs['B136'].value != 'OR' or inputs['B137'].value not in ('Single', 'Joint')
                or inputs['B53'].value != 105 or book['Risk_Trials']['C7'].value != 0):
            raise ValueError(f'{path.name} does not contain the reviewed Oregon age-105 inspection.')
        joint = inputs['B137'].value == 'Joint'
        living, primary, spouse = observed(37), observed(106), observed(107)
        total = living + primary + observed(112) + observed(114)
        if joint:
            total += spouse + observed(113) + observed(115)
        filing = 'MFJ' if joint else 'Single'
        years = tuple(range(2027, 2070))
        dates = []
        for year, coverage in zip(years[:2], (7, 9), strict=True):
            spouse_enrolled = joint and settings[f'E{coverage}'].value == 1
            dates.append(DatedCash(
                OregonMarketplaceCoverage(year=year, primary_full_year=True, spouse_full_year=spouse_enrolled),
                observed(52), total, primary + (spouse if spouse_enrolled else 0), observed(118 if spouse_enrolled else 119),
            ))
        household = CombinedOregonPath(
            filing, 62, 62 if joint else None, int(observed(97)), observed(25), observed(26), tuple(dates),
        )
        tape = tuple(
            MarketYear(year, market[f'F{index}'].value, tuple(market[f'{col}{index}'].value for col in ('AA','AB','AC','AD')))
            for index, year in enumerate(years, 7)
        )
        medical = OregonMedicareCash(12, living, observed(108) + observed(110), observed(112) + observed(114))
        if joint:
            medical = OregonJointMedicareCash(
                living,
                OregonOwnerMedicalCash(12, observed(108) + observed(110), observed(112) + observed(114)),
                OregonOwnerMedicalCash(12, observed(109) + observed(111), observed(113) + observed(115)),
            )
        result = continue_sampled_medicare_horizon(
            household, tape, tuple(OregonMedicareCashYear(year, medical, True) for year in years[2:]),
            tables=reference.fixture.tables, calendar=reference.fixture.calendar, confirm_owned_ira=True,
        )
        count = 0
        for row, state in enumerate(result.medicare, 8):
            closing, quote = state.closing, state.settlement
            pairs = (
                (projection, 'W', quote.quote.exact_traditional_draw),
                (projection, 'AV', quote.funding.tax.tax_due),
                (projection, 'BC', closing.brokerage),
                (projection, 'BE', closing.ira),
                (projection, 'T', state.mandatory),
                (cash, 'O', closing.unpaid_tax),
                (cash, 'Q', closing.unpaid_spending),
                (cash, 'AX', quote.retirement_credit.credit),
                (health, 'P', state.medical),
                (health, 'Y', state.lookback_magi),
            )
            if cash[f'AM{row}'].value != 'OK':
                raise ValueError(f'{path.name} has an incomplete cash result in row {row}.')
            for sheet, column, expected in pairs:
                address = f'{column}{row}'
                actual = sheet[address].value
                if type(actual) not in (int, float) or not isclose(actual, float(expected), abs_tol=1e-7, rel_tol=1e-12):
                    raise ValueError(f'{path.name} {state.observation.year} {address} has {actual}, expected {float(expected)}.')
                count += 1
        if count != 410:
            raise ValueError(f'{path.name} has {count} verified fields, expected 410.')
        print(path.name, filing, len(result.medicare), 'dated Medicare years,', count,
              'compared cells, first distribution', projection['T18'].value,
              'age-105 IRA', projection['BE48'].value, flush=True)


def main() -> None:
    """Resolve the archived independent calculation and check the reopened copies."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('oracle', type=Path)
    parser.add_argument('workbooks', nargs='+', type=Path)
    args = parser.parse_args()
    oracle = args.oracle.resolve()
    if not (oracle / 'tools/risk_engine/oregon_sampled_medicare_horizon.py').is_file():
        parser.error('Use the archived Oregon independent calculation checkout.')
    sys.path[:0] = [str(oracle / 'tools'), str(oracle / 'tests')]
    for workbook in args.workbooks:
        reconcile(workbook)


if __name__ == '__main__':
    main()
