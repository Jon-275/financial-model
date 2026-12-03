"""Stage and independently reconcile the private Kansas invested native candidate."""

from argparse import ArgumentParser
from pathlib import Path

from kansas_invested_native import CONTEXT_PREFIX
from kansas_market_receipt import MAX_AGE, SHEET as RECEIPT
from kansas_native_acceptance import check_runner, compare_row, pair_count, require
from native_capture_acceptance import same
from native_capture_layout import (
    ANNUAL_CAPACITY, FUNDING_ANNUAL_FIRST, FUNDING_RECORD_COLUMN, FUNDING_YEAR_WIDTH,
    TRIAL_ANNUAL_FIRST, TRIAL_RECORD_COLUMN,
)
from native_excel_acceptance import positions
from package_macro import package_macro
from risk_engine.paths import TrialOutcome
from risk_engine.report import _representative_trials
from state_policy import KANSAS_INVESTED_NATIVE_SCHEMA
from test_risk_kansas_invested_live_trial import INVESTMENTS, Settlement, reference
from test_risk_kansas_invested_stresses import PROFILES, STRESS_SETTINGS, stress_references, stressed_market
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook


def setup(profile: str, pairs: int) -> tuple[dict, int, dict]:
    """Select the exact fictional owner data and the inspection to restore."""
    settings = {**STRESS_SETTINGS, 'B29': pairs}
    selector = 2205 if profile == 'single' else 1004 if pairs >= 4 else 1001
    return PROFILES[profile], selector, settings


def stage(source: Path, destination: Path, profile: str, pairs: int) -> None:
    """Prepare exact raw inputs and embed the dedicated private runner."""
    inputs, selector, settings = setup(profile, pairs)
    raw = destination.with_suffix('.xlsx')
    prepare_xlsx(source, raw, {'Inputs': inputs, 'Risk_Settings': settings,
                               'Asset_Allocation': INVESTMENTS, 'Risk_Trials': {'B3': selector}})
    package_macro(raw, destination, kansas_invested_preflight=True)


def check_receipt(book: Workbook, inputs: dict, settings: dict, selector: int) -> str:
    """Verify raw selected facts, the saved policy header and all typed fiscal years."""
    for sheet, expected in (('Inputs', inputs), ('Risk_Settings', settings), ('Asset_Allocation', INVESTMENTS),
                            ('Risk_Trials', {'B3': selector}), ('Risk_Data', {'Z2': KANSAS_INVESTED_NATIVE_SCHEMA})):
        for ref, value in expected.items():
            observed = book[sheet][ref]
            require(observed.formula is None and type(observed.value) is not bool and observed.value == value,
                    f'{sheet}!{ref} differs from the fictional source.')
    context = book['Market_Paths']['BB3'].value
    require(isinstance(context, str) and context.startswith(CONTEXT_PREFIX)
            and context == book['Risk_Data']['Z8'].value, 'The private saved financial identity differs.')
    sheet = book[RECEIPT]
    require(all(sheet[cell].value is True for cell in ('B3', 'B4', 'B5', 'B7'))
            and sheet['B6'].value == 'matching', 'The signed Kansas receipt does not match.')
    header = (
        'tkansas-market-receipt-v3', 1, 't'+inputs['D137'], 'tKS', 'tks-individual-2027-nominal-v1', 2027,
        'tHold the published 2027 Kansas amounts and rates', 'tYes', inputs['D149'], 2026, 95, 98, 2029, 2036,
        2027, 105, 3605, 850, 9160, 23000, 8240, 700, 18320, 46000, .052, .0558,
        'tinvested brokerage with matched basis', settings['B32'],
        *(settings[f'B{row}'] for row in range(33, 37)), 'tYes', inputs['D25'], inputs['D51'], inputs['D127'],
    )
    values = list(header)
    for year in range(2027, 2037):
        values += [year, 2027, 'tPublished' if year == 2027 else 'tNominal forecast', 'tks-individual-2027-nominal-v1']
    values.extend([''] * (len(header) + 4 * MAX_AGE - len(values)))
    values.extend((inputs['D9'] if inputs['D137'] == 'Joint' else 'b',
                   inputs['D52'], inputs['D87'], inputs['D88']))
    for index, value in enumerate(values):
        row, column = 9 + index // 4, index % 4
        live, saved = (sheet[f'{zone[column]}{row}'] for zone in ('EFGH', 'JKLM'))
        if value == '':
            matches = live.value in ('', None) and saved.value in ('', None)
        elif type(value) in (int, float):
            matches = all(type(cell.value) in (int, float) and cell.value == value for cell in (live, saved))
        else:
            matches = live.value == saved.value == value
        require(saved.formula is None and matches, f'Typed Kansas receipt differs at row {row}, field {column+1}.')
    return context


def trial_fields(code: int, context: str, annual: list[Settlement], opening: float) -> tuple[dict[int, object], TrialOutcome]:
    """Translate the independent rounded display, nominal balances and gaps to the existing capture contract."""
    index = [year.projection['H'] for year in annual]
    nominal = [year.closing_portfolio for year in annual]
    today = [balance/cpi for balance, cpi in zip(nominal, index, strict=True)]
    unpaid = [year.unpaid for year in annual]
    gaps = [amount/cpi for amount, cpi in zip(unpaid, index, strict=True)]
    cuts = [year.market['AE']/cpi for year, cpi in zip(annual, index, strict=True)]
    failure = next((i for i, value in enumerate(unpaid) if value >= .01), None)
    first = None if failure is None else annual[failure].projection['C']
    fields = {
        1: code, 2: context, 3: 1, 4: int(first is None), 5: first, 6: max(gaps), 7: today[-1], 8: nominal[-1],
        9: sum(cut > 0 for cut in cuts), 10: sum(cuts), 29: 0, 30: gaps[-1], 31: index[-1],
        32: None if failure is None else unpaid[failure], 33: annual[-1].projection['C'], TRIAL_RECORD_COLUMN: context,
    }
    if failure is not None:
        fields.update({11: annual[failure].projection['B'], 12: index[failure],
                       13: gaps[failure], 14: gaps[failure], 15: 0})
    for start, balances in ((TRIAL_ANNUAL_FIRST, today), (TRIAL_ANNUAL_FIRST + ANNUAL_CAPACITY, nominal)):
        fields.update({start+i: value for i, value in enumerate((opening, *balances, None))})
    return fields, TrialOutcome(code, first, today[-1], max(gaps))


def funding_fields(code: int, context: str, annual: list[Settlement]) -> dict[int, object]:
    """Project the independently selected ranked ledgers into their stored columns."""
    fields = {1: code, 2: context, 3: 1, FUNDING_RECORD_COLUMN: context}
    selected = {0: 'B', 1: 'C', 2: 'H', 17: 'V', 18: 'W', 23: 'BC', 24: 'BE', 27: 'BH', 37: 'AV'}
    for i, year in enumerate(annual, 1):
        start = FUNDING_ANNUAL_FIRST + i * FUNDING_YEAR_WIDTH
        fields.update({start + position: year.projection[column] for position, column in selected.items()})
        fields[start+29] = year.unpaid
    fields[FUNDING_ANNUAL_FIRST + (len(annual)+1)*FUNDING_YEAR_WIDTH] = None
    return fields


def check_batch(book: Workbook, profile: str, pairs: int) -> None:
    """Reconcile every stored path, ranked cash ledger and restored signed inspection."""
    inputs, selector, settings = setup(profile, pairs)
    context = check_receipt(book, inputs, settings, selector)
    captures = positions(book)
    tables, divisors, medicare = stress_references()
    base = reference(tables, inputs, 0, settings, divisors=divisors, medicare=medicare)
    fixed = {}
    checked = 0
    for code, row in captures.items():
        market = stressed_market(inputs, code, settings) if code >= 2001 else None
        annual = reference(tables, inputs, code, settings, base, path=market, divisors=divisors, medicare=medicare)
        fields, outcome = trial_fields(code, context, annual, inputs['D25']+inputs['D26'])
        checked += compare_row(book['Risk_Trials'], row, fields)
        if code <= pairs:
            fixed[code] = (outcome, annual)
        if code == selector:
            require(book['Trial_Inputs']['B70'].value == len(annual)+1 and book['Risk_Trials']['C7'].value == 1,
                    'The selected invested trial was not restored.')
            for r, expected in enumerate(annual, 6):
                for col in ('B', 'V', 'W', 'AE', 'AS', 'AT', 'BC', 'BD', 'BV', 'BW', 'BY', 'CE', 'CF'):
                    require(same(book['Trial_Projection'][f'{col}{r}'].value, expected.projection[col]),
                            f'The restored invested trial differs at Trial_Projection!{col}{r}.')
                    checked += 1
    ranked = _representative_trials(tuple(item[0] for item in fixed.values()))
    for row, (_, _, code) in enumerate(ranked, 8):
        checked += compare_row(book['Funding_Path_Data'], row, funding_fields(code, context, fixed[code][1]))
    print(f'{profile}-{pairs}: {len(captures)} captures, three ranked ledgers, {checked} independent fields.')


def main() -> None:
    """Stage an exact candidate or reconcile a separate workbook saved in Excel."""
    cli = ArgumentParser(description=__doc__)
    cli.add_argument('profile', choices=tuple(PROFILES))
    cli.add_argument('file', type=Path)
    cli.add_argument('--pairs', type=pair_count, default=5)
    cli.add_argument('--stage', type=Path, metavar='AUTHORED_XLSX')
    args = cli.parse_args()
    if args.stage is not None:
        stage(args.stage, args.file, args.profile, args.pairs)
        return
    check_runner(args.file, invested=True)
    with Workbook(args.file) as book:
        check_batch(book, args.profile, args.pairs)


if __name__ == '__main__':
    main()
