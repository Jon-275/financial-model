"""Compare disposable Single and survivor annual trials with the Python model.

The trial sheets' formulas tax brokerage income on the whole opening value; the engine taxes it
on what a sale leaves invested (H2). As ``annual.reconcile`` does (owner ruling of 2026-12-16),
each trial's audited values are compared in the years before its first brokerage sale with a
yield, read from the trial's own sale column, and the later years are counted and printed as
known H2 differences. An engine whose first yielding sale is another year is refused, and the
number of compared years is pinned per case (``PREFIX``). What H2 cannot move is checked in
every year: the household identity, the filing status, the spouse age, the pre-cut living
costs and the medical cash floor.
"""

import argparse
from pathlib import Path
from shutil import which
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
from typing import Any

from single_profile_acceptance import BASE, ROOT
import funding_s3
from native_model_acceptance import TrialScope, walk_moves
from filing_profile import MARKET_DISABLED_REASON
from model_acceptance import validate_model
from risk_engine.annual import compared_prefix
from risk_engine.market import PathSpec, path_model
from risk_engine.native_annual import NativeAnnualModel
from risk_engine.native_paths import NativeReturnModel
from risk_engine.paths import Guardrail, RiskInputs
from risk_engine.scenario import load_scenario
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook

FIXTURES = {
    'single-fixed': ('Single', 2001),
    'single-flexible': ('Single', 2101),
    'single-medical': ('Single', 2206),
    'single-inflation': ('Single', 2201),
    'survivor-flexible': ('Joint', 2101),
    'survivor-medical': ('Joint', 2206),
    'invalid-profile': ('single', 2101),
}
RISK_SETTINGS = {'B5': 2, 'B6': 1, 'B7': .5, 'B8': .8, 'B14': -.55}
# Per case: the years before its first brokerage sale with a yield, whose audited values are compared.
PREFIX = {'single-fixed': 1, 'single-flexible': 1, 'single-medical': 1, 'single-inflation': 1,
          'survivor-flexible': 1, 'survivor-medical': 1}
# Audited values of one trial year.
VALUES_A_YEAR = 96


def build_draft(root: Path) -> Path:
    """Compile and package an unbootstrapped test workbook."""
    template = ROOT / 'workbook/build-template.xlsx'
    plan, xml, draft = (root / name for name in ('plan.json', 'authored.xlsx', 'draft.xlsx'))
    steps = (
        ('model_plan.py', template, plan, '--test-single-native-profile'),
        ('author_model.py', plan, xml),
        ('package_model.py', template, plan, xml, draft),
    )
    for tool, *args in steps:
        run([executable, str(ROOT / 'tools' / tool), *map(str, args)], check=True, capture_output=True)
    return draft


def calculate(draft: Path, root: Path, name: str, profile: str, trial: int, office: str) -> Path:
    """Save each fictional case from a fresh copy and a fresh Calc profile."""
    inputs = {
        9: 62, 25: 300_000, 38: 12_000, 39: 2040, 40: 12, 51: 300_000,
        137: profile,
    }
    overrides = {
        'Inputs': {'B4': 1, **{f'D{row}': value for row, value in (BASE | inputs).items()}},
        'Risk_Trials': {'B3': trial},
        'Risk_Settings': RISK_SETTINGS,
    }
    source = root / f'{name}.xlsx'
    output = root / name
    output.mkdir()
    prepare_xlsx(draft, source, overrides, compact=True)
    return recalculate(source, output, output / 'profile', office, 600)


def close(expected: float, actual: object, where: tuple[object, ...], tolerance: float = .01) -> None:
    """Compare worksheet values numerically and name the first disagreement."""
    assert isinstance(actual, (int, float)), (*where, actual, expected)
    assert abs(expected - actual) <= tolerance, (*where, actual, expected)


def compare_trial(path: Path, profile: str, trial: int) -> None:
    """Check live trial ledger, spending triggers, reserve, and publication guard."""
    with Workbook(path) as workbook:
        market = workbook['Market_Paths']
        scope = TrialScope(workbook)
        assert market['AL3'].value == MARKET_DISABLED_REASON
        assert workbook['Risk_Data']['Z1'].value == 'invalid'
        assert workbook['Risk_Trials']['C7'].value == 0
        assert workbook['Funding_Path_Data']['C7'].value == 0
        if profile not in ('Single', 'Joint'):
            assert market['AL4'].value == 'Check household identity for the annual trial'
            assert scope['Inputs']['B70'].value == 0
            assert scope['Projection']['CH5'].value in (None, '')
            print(f'PASS {path.stem}: live trial and published results withheld.', flush=True)
            return
        assert market['AL4'].value == market['J3'].value == 'OK'
        assert scope['Inputs']['B137'].value == profile
        assert scope['Projection']['CH5'].value == profile
        assert scope['Projection']['F5'].value == ('Single' if profile == 'Single' else 'MFJ')
        assert scope['Roth_Access']['E5'].value == (0 if profile == 'Single' else 4_000)
        validate_model(scope, include_reports=False)

        scenario = load_scenario(path, allow_household_diagnostic=True)
        calendar = NativeAnnualModel(scenario)
        end_age = int(scope['Inputs']['B53'].value)
        years = end_age - calendar.opening_age
        constant_rate = .04 if trial == 2201 else scenario.inputs[14]
        medical_floor = 18_000 if trial == 2206 else 0
        annual = path_model(calendar.plan_inputs,
                            PathSpec(trial, (), (constant_rate,) * years, end_age, float(medical_floor), False))
        if trial in (2001, 2101):
            allocation = scenario.allocation
            engine = NativeReturnModel(RiskInputs(allocation.means, allocation.volatilities,
                                                  allocation.correlation, allocation.working, allocation.retirement))
            returns = engine.sequence_path(annual.ages, max(annual.opening_age + 1, annual.retirement_age),
                                           int(scenario.sequence[5]), scenario.stress_returns[0],
                                           annual.baseline_returns)
        else:
            returns = annual.baseline_returns
        def run_plan() -> Any:
            """Run the trial's path on the engine as it stands, with the planned openings of its own baseline."""
            options = {}
            if trial == 2101:
                baseline = calendar.run(calendar.baseline_returns)
                options = {
                    'guardrail': Guardrail(*(scenario.sequence[i] for i in (6, 7, 8))),
                    'planned_openings': calendar.planned_openings(baseline),
                }
            return annual.run(returns, audit=True, **options)

        # The trial sheets choose each draw to the cent, so they are held to the engine with the cent search
        # put back (the walk undone); the engine as it runs is counted beside it, never held to the sheet
        # (lead ruling of 2026-12-17, until unit K-5).
        with funding_s3.undone():
            expected = run_plan()
        shown = run_plan()
        walk_differing, walk_values, walk_years, walk_largest = walk_moves([year.audit for year in shown.years],
                                                                 [year.audit for year in expected.years])
        sold = [{column: scope['Projection'][f'{column}{row}'].value or 0 for column in ('V', 'AC', 'AF')}
                for row in range(6, 6 + len(expected.years))]
        # One rule for both sides, as reconcile has: a disagreement is compared up to the earlier year only
        # when the two taxable withdrawals agree there, and refused otherwise.
        prefix = compared_prefix(sold, [year.audit['Projection'] for year in expected.years])[0]
        cuts = reserves = count = later = h2_differing = 0
        for position, (row, (year, period)) in enumerate(enumerate(zip(expected.years, annual.periods, strict=True), 6)):
            cuts += year.real_cut > 0
            reserves += scope['Healthcare'][f'AH{row}'].value > 0
            # H2 moves no household identity, filing status, spouse age, living cost or medical floor: every year.
            identity = 'Single' if profile == 'Single' else 'Survivor' if period.survivor else 'Joint'
            projection = scope['Projection']
            assert projection[f'CH{row}'].value == identity, (path.stem, row)
            assert projection[f'F{row}'].value == period.filing_status, (path.stem, row)
            assert projection[f'D{row}'].value == market[f'C{row + 1}'].value == period.spouse_age, (path.stem, row)
            close(period.core_spending, projection[f'CK{row}'].value, ('pre-cut living costs', row))
            if medical_floor and not period.working:
                scale = scenario.inputs[57] if period.survivor else 1
                full_cost = scope['Healthcare'][f'P{row}'].value - scope['Healthcare'][f'K{row}'].value
                close(medical_floor * scale, full_cost, ('medical cash floor', row))
            if position >= prefix:
                for sheet, values in year.audit.items():
                    for column, value in values.items():
                        later += 1
                        actual = scope[sheet][f'{column}{row}'].value
                        h2_differing += not isinstance(actual, (int, float)) or abs(value - actual) > .01
                continue
            # The cut follows the balances, which H2 moves from the first sale on.
            close(year.real_cut * period.cpi, market[f'AE{row + 1}'].value, ('spending cut', row))
            for sheet, values in year.audit.items():
                for column, value in values.items():
                    close(value, scope[sheet][f'{column}{row}'].value, (sheet, row, column))
                    count += 1
        assert (cuts > 0) == (trial == 2101), (path.stem, cuts)
        assert (reserves > 0) == bool(medical_floor), (path.stem, reserves)
        assert prefix == PREFIX[path.stem], (path.stem, 'compared years', prefix, PREFIX[path.stem])
        assert count == VALUES_A_YEAR * prefix, (path.stem, count, prefix)
        assert later == VALUES_A_YEAR * (len(expected.years) - prefix), (path.stem, later)
        print(f'PASS {path.stem}: {count} annual values in {prefix} years, {cuts} years with cuts, {reserves} with a '
              f'reserve; {later} values in {len(expected.years) - prefix} years from the first brokerage sale with a '
              f'yield are known H2 differences ({h2_differing} differ by more than a cent); held to the engine under '
              f'cent requests; whole-dollar requests move {walk_differing} of {walk_values} values by more than a cent in '
              f'{walk_years} years (largest {walk_largest:.2f}).', flush=True)


def main() -> None:
    """Run all independent comparisons, or selected cases for focused diagnosis."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case', action='append', choices=FIXTURES)
    parser.add_argument('--work-dir', type=Path, help='Optional new directory for retaining disposable files.')
    args = parser.parse_args()
    office = which('soffice')
    if office is None:
        parser.error('LibreOffice Calc is required.')
    with TemporaryDirectory() as directory:
        root = Path(directory) if args.work_dir is None else args.work_dir.resolve()
        if args.work_dir is not None:
            root.mkdir()
        draft = build_draft(root)
        for name in dict.fromkeys(args.case or FIXTURES):
            profile, trial = FIXTURES[name]
            compare_trial(calculate(draft, root, name, profile, trial, office), profile, trial)


if __name__ == '__main__':
    main()
