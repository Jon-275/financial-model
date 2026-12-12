"""Reconcile the exact fictional Kansas native smoke cases after an Excel save."""

from argparse import ArgumentParser, ArgumentTypeError
from pathlib import Path
import re
from xml.etree.ElementTree import fromstring
from zipfile import ZipFile

from pyopenvba import ExcelFile

from kansas_market_receipt import SHEET as RECEIPT, _FIRST_HEADER, _HOUSEHOLD_ROW
from kansas_market_runner import kansas_market_runner_source
from kansas_market_workbook import CONTEXT_PREFIX, SCHEMA, VARIABLE_CONTEXT_PREFIX
from multi_state_native_acceptance import check_hidden_risk_results
from native_capture_acceptance import same
from native_excel_acceptance import positions, same_saved_value
from native_capture_layout import (
    ANNUAL_CAPACITY, FUNDING_ANNUAL_FIRST, FUNDING_RECORD_COLUMN, FUNDING_YEAR_WIDTH,
    TRIAL_ANNUAL_FIRST, TRIAL_RECORD_COLUMN,
)
from risk_engine.paths import TrialOutcome
from risk_engine.report import _representative_trials
from risk_engine.tax import TaxTables
from state_policy import KANSAS_PLANNING_POLICY, KANSAS_VARIABLE_CPI_NATIVE_SCHEMA
from test_risk_kansas_standard_stresses import ALLOCATION, INPUTS, SETTINGS, KansasStressTests, dated
from xlsx_read import Workbook, col_letter
from fresh_risk_fixture import fresh_risk_workbook



def desktop_vba(text: str) -> tuple[str, ...]:
    """Normalize only the casing Excel rewrites in reviewed members and built-ins."""
    split = re.compile(r'("(?:[^"\n]|"")*")')
    cases = re.compile(r'\.(?:count|hasformula|column|name|areas)\b|\b(?:left)(?=\$\()', re.IGNORECASE)
    return tuple(''.join(token if i % 2 else cases.sub(lambda match: match[0].lower(), token)
                         for i, token in enumerate(split.split(line))) for line in text.splitlines())

CASES = {
    'single-2': (INPUTS, 2205),
    'joint-2': ({**INPUTS, 'D137': 'Joint', 'D97': 2}, 0),
    'joint-short-only': ({**INPUTS, 'D137': 'Joint', 'D9': 99, 'D97': 2}, 1),
}
VARIABLE_SETTINGS = {**SETTINGS, 'B32': 1, 'B33': .021, 'B34': .45, 'B35': -.025, 'B36': .12}
VARIABLE_SELECTORS = {'single-2': 2, 'joint-2': 1003}


def case_setup(case: str, pairs: int, *, variable_cpi: bool = False) -> tuple[dict, int, dict]:
    """Return only the declared literal settings for the selected proof profile."""
    inputs, selector = CASES[case]
    if variable_cpi:
        selector = VARIABLE_SELECTORS[case]
    return inputs, selector, {**(VARIABLE_SETTINGS if variable_cpi else SETTINGS), 'B29': pairs}


def require(condition: bool, message: str) -> None:
    """Report the specific scope or financial field that failed."""
    if not condition:
        raise ValueError(message)


def references() -> tuple[TaxTables, dict[int, float]]:
    """Read approved federal data and the independent Kansas income policy."""
    with Workbook(fresh_risk_workbook()) as source:
        fiscal = {cell.coordinate: cell.value for row in source['Tax_Tables'].iter_rows()
                  for cell in row if type(cell.value) in (int, float)}
    return TaxTables.from_cells(fiscal, state_policy=KANSAS_PLANNING_POLICY), {
        age: fiscal[f'B{99 + age - 73}'] for age in range(93, 106)
    }


def check_inputs(book: Workbook, case: str, *, pairs: int = SETTINGS['B29'], stale: bool = False,
                 variable_cpi: bool = False) -> None:
    """Read the selected inputs as literals and verify the published workbook markers."""
    inputs, selector, settings = case_setup(case, pairs, variable_cpi=variable_cpi)
    facts = {**inputs, 'D149': inputs['D149'] + 1000} if stale else inputs
    schema = KANSAS_VARIABLE_CPI_NATIVE_SCHEMA if variable_cpi else SCHEMA
    for sheet, cells in (('Inputs', facts), ('Risk_Settings', settings), ('Asset_Allocation', ALLOCATION),
                         ('Risk_Trials', {'B3': selector}), ('Risk_Data', {'Z2': schema})):
        for ref, value in cells.items():
            observed = book[sheet][ref]
            require(observed.formula is None and type(observed.value) is not bool and observed.value == value,
                    f'{sheet}!{ref} differs from the fictional source.')


def check_policy(book: Workbook, inputs: dict[str, object], *, variable_cpi: bool = False) -> None:
    """Check every saved receipt value, including typed currency and inactive dates."""
    version = 'v2' if variable_cpi else 'v1'
    header = (f'tkansas-market-receipt-{version}', 1, 't' + inputs['D137'], 'tKS',
              'tks-individual-2027-nominal-v1', 2027, 'tHold the published 2027 Kansas amounts and rates',
              'tYes', inputs['D149'], 2026, 95, 98, 2029, 2036, 2027, 105,
              3605, 850, 9160, 23000, 8240, 700, 18320, 46000, .052, .0558, 'tcash brokerage at cost', int(variable_cpi))
    if variable_cpi:
        header += tuple(VARIABLE_SETTINGS[f'B{row}'] for row in range(33, 37))
    expected = [*header]
    for year in range(2027, 2037):
        expected.extend((year, 2027, 'tPublished' if year == 2027 else 'tNominal forecast',
                         'tks-individual-2027-nominal-v1'))
    household = _HOUSEHOLD_ROW + int(variable_cpi)
    expected.extend([''] * (4 * (household - _FIRST_HEADER) - len(expected)))
    spouse = inputs['D9'] if inputs['D137'] == 'Joint' else 'b'
    expected.extend((spouse, inputs['D52'], inputs['D87'], inputs['D88']))
    sheet = book[RECEIPT]
    for index, value in enumerate(expected):
        year_row, column = _FIRST_HEADER + index // 4, index % 4
        live, saved = (sheet[f'{zone[column]}{year_row}'] for zone in ('EFGH', 'JKLM'))
        if value == '':
            matches = live.value in ('', None) and saved.value in ('', None)
        elif type(value) in (int, float):
            matches = all(type(cell.value) in (int, float) and cell.value == value for cell in (live, saved))
        else:
            matches = live.value == saved.value == value
        require(saved.formula is None and matches,
                f'Kansas policy receipt row {year_row} differs from the expected field {column + 1}.')
    require(all(sheet[key].value is True for key in ('B3', 'B4', 'B5', 'B7'))
            and sheet['B6'].value == 'matching', 'The saved Kansas policy receipt must match.')


def compare_row(sheet: object, row: int, expected: dict[int, object]) -> int:
    """Compare independently priced values to the named capture row."""
    for column, value in expected.items():
        cell = sheet[f'{col_letter(column)}{row}']
        matching = (type(cell.value) in (int, float) and cell.value == value
                    if column in (1, 3) else same(cell.value, value))
        require(cell.formula is None and matching, f'{sheet.title}!{cell.coordinate} differs from the independent result.')
    return len(expected)


def check_batch(book: Workbook, case: str, *, pairs: int = SETTINGS['B29'], variable_cpi: bool = False) -> None:
    """Reconcile each stored primary path and the independently ranked funding paths."""
    check_inputs(book, case, pairs=pairs, variable_cpi=variable_cpi)
    inputs, selector, settings = case_setup(case, pairs, variable_cpi=variable_cpi)
    check_policy(book, inputs, variable_cpi=variable_cpi)
    context = book['Market_Paths']['BB3'].value
    prefix = VARIABLE_CONTEXT_PREFIX if variable_cpi else CONTEXT_PREFIX
    require(isinstance(context, str) and context.startswith(prefix)
            and context == book['Risk_Data']['Z8'].value, 'The saved financial identity differs.')
    require(book[RECEIPT]['B5'].value is True and book['Risk_Trials']['C7'].value == bool(selector),
            'The inspection selector or calculated fiscal coverage was not restored.')
    table, funding = book['Risk_Trials'], book['Funding_Path_Data']
    taxes, divisors = references()
    reference = KansasStressTests()
    base = reference.reference(taxes, divisors, inputs, 0)
    opening = inputs['D25'] + inputs['D26']
    fixed = {}
    checked = 0
    captured = positions(book)
    for code, row in captured.items():
        annual = reference.reference(taxes, divisors, inputs, code, base, market_settings=settings)
        facts = [{(sheet, column): value for sheet, column, value, _ in year.cells} for year in annual]
        index = [('Trial_Projection', 'H'), ('Trial_Projection', 'C'), ('Trial_Cash_Flow', 'Q')]
        price, ages, unpaid = (tuple(year[key] for year in facts) for key in index)
        cut = tuple(year['Market_Paths', 'AE'] / cpi for year, cpi in zip(facts, price, strict=True))
        real_balance = tuple(y.closing_balance / cpi for y, cpi in zip(annual, price, strict=True))
        deficits = tuple(q / cpi for q, cpi in zip(unpaid, price, strict=True))
        failure = next((i for i, amount in enumerate(unpaid) if amount >= .01), None)
        first_age = None if failure is None else ages[failure]
        fields = {1: code, 2: context, 3: 1, 4: int(failure is None), 5: first_age,
                  6: max(deficits), 7: real_balance[-1], 8: annual[-1].closing_balance,
                  9: sum(amount > 0 for amount in cut), 10: sum(cut), 29: 0, 30: deficits[-1],
                  31: price[-1], 32: None if failure is None else unpaid[failure],
                  33: ages[-1], TRIAL_RECORD_COLUMN: context}
        if failure is not None:
            i = failure
            fields.update({11: facts[i]['Trial_Projection', 'B'], 12: price[i],
                           13: deficits[i], 14: deficits[i], 15: 0})
        for start, values in ((TRIAL_ANNUAL_FIRST, real_balance),
                              (TRIAL_ANNUAL_FIRST + ANNUAL_CAPACITY, tuple(y.closing_balance for y in annual))):
            fields.update({start: opening, **{start + i: number for i, number in enumerate(values, 1)}})
            fields[start + len(values) + 1] = None
        checked += compare_row(table, row, fields)
        if code <= pairs:
            outcome = TrialOutcome(code, first_age, real_balance[-1], max(deficits))
            fixed[code] = (outcome, facts)

    ranked = _representative_trials(tuple(outcome for outcome, _ in fixed.values()))
    for row, (_, _, code) in enumerate(ranked, 8):
        _, years = fixed[code]
        fields = {1: code, 2: context, 3: 1, FUNDING_RECORD_COLUMN: context}
        for offset, cash_year in enumerate(years, 1):
            group = FUNDING_ANNUAL_FIRST + offset * FUNDING_YEAR_WIDTH
            members = {0: ('Trial_Projection', 'B'), 1: ('Trial_Projection', 'C'), 2: ('Trial_Projection', 'H'),
                       17: ('Trial_Projection', 'V'), 18: ('Trial_Projection', 'W'),
                       23: ('Trial_Projection', 'BC'), 24: ('Trial_Projection', 'BE'),
                       27: ('Trial_Projection', 'BH'), 29: ('Trial_Cash_Flow', 'Q'),
                       37: ('Trial_Projection', 'AV')}
            fields.update({group + position: cash_year[key] for position, key in members.items()})
        checked += compare_row(funding, row, fields)
    fixture = f"{case.removesuffix('-2')}-{pairs}"
    print(f'{fixture}: {len(captured)} captured trials, three ranked ledgers, {checked} independent fields.')


def check_unchanged(prior: Workbook, later: Workbook, status: str, *, pairs: int = SETTINGS['B29'],
                    variable_cpi: bool = False) -> None:
    """Check that a stale or failed replacement preserves the prior stored result."""
    require(later['Risk_Data']['Z1'].value == status, f'The report must be {status}.')
    require(prior['Market_Paths']['BB3'].value == later['Market_Paths']['BB3'].value,
            'The retained-case comparison requires identical shared financial assumptions.')
    if status == 'stale':
        require(later[RECEIPT]['B7'].value is False, 'The active pension edit must invalidate the state receipt.')
    check_hidden_risk_results(prior, later)
    limits = {'Risk_Trials': (8, 8 + 2 * pairs + 32, 1, TRIAL_RECORD_COLUMN),
              'Funding_Path_Data': (8, 10, 1, FUNDING_RECORD_COLUMN),
              RECEIPT: (_FIRST_HEADER, _HOUSEHOLD_ROW + int(variable_cpi), 10, 13), 'Risk_Data': (7, 11, 26, 26)}
    for name, (first, last, left, right) in limits.items():
        for row in range(first, last + 1):
            if name == 'Risk_Data' and row == 9:
                continue  # The failure or refresh message describes the later attempt.
            for column in range(left, right + 1):
                address = f'{col_letter(column)}{row}'
                before, after = prior[name][address], later[name][address]
                require(before.formula is None and after.formula is None and same_saved_value(before.value, after.value),
                        f'{name}!{address} changed in the retained batch.')


def check_runner(saved: Path, *, variable_cpi: bool = False, invested: bool = False) -> None:
    """Verify the saved file still has the reviewed code despite Excel metadata changes."""
    base = (dated.ROOT / 'tools/vba/RunMarketRisk.bas').read_text()
    expected = kansas_market_runner_source(base, variable_cpi=variable_cpi, invested=invested)
    with ZipFile(saved) as archive:
        sheet_count = len(fromstring(archive.read('xl/workbook.xml')).findall('{*}sheets/{*}sheet'))
    with ExcelFile(saved) as package:
        modules = package.vba_modules()
        require(set(modules) == {'MarketRiskRunner', 'ThisWorkbook', *(f'Sheet{i}' for i in range(1, sheet_count + 1))}
                and desktop_vba(modules.pop('MarketRiskRunner')) == desktop_vba(expected)
                and not package.forms(), 'Excel evidence needs the exact reviewed Kansas runner.')
        require(all(not line.strip() or line.startswith('Attribute VB_')
                    for source in modules.values() for line in source.splitlines()),
                'Excel evidence contains unexpected document code.')


def pair_count(text: str) -> int:
    """Require the same whole-number pair bounds as the workbook."""
    try:
        count = int(text)
    except ValueError:
        raise ArgumentTypeError('Use a whole pair count between 1 and 1,000.') from None
    if not 1 <= count <= 1000:
        raise ArgumentTypeError('Use a whole pair count between 1 and 1,000.')
    return count


def main() -> None:
    """Verify a current batch or its retained stale or failed replacement."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('case', choices=('single', 'joint', 'single-2', 'joint-2'))
    parser.add_argument('--pairs', type=pair_count, default=SETTINGS['B29'])
    parser.add_argument('--variable-cpi', action='store_true')
    parser.add_argument('saved', type=Path)
    parser.add_argument('--prior', type=Path)
    parser.add_argument('--status', choices=('current', 'stale', 'failed'), default='current')
    args = parser.parse_args()
    case = args.case if args.case.endswith('-2') else f'{args.case}-2'
    check_runner(args.saved, variable_cpi=args.variable_cpi)
    with Workbook(args.saved) as later:
        if args.status == 'current':
            check_batch(later, case, pairs=args.pairs, variable_cpi=args.variable_cpi)
        else:
            require(args.prior is not None, 'Retained result checks need the prior verified save.')
            with Workbook(args.prior) as prior:
                check_batch(prior, case, pairs=args.pairs, variable_cpi=args.variable_cpi)
                check_inputs(later, case, pairs=args.pairs, stale=args.status == 'stale', variable_cpi=args.variable_cpi)
                check_unchanged(prior, later, args.status, pairs=args.pairs, variable_cpi=args.variable_cpi)
                print(f'{args.case}: {args.status} status retains every saved result and receipt.')


if __name__ == '__main__':
    main()
