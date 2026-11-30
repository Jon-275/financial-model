"""Exercise the independent Oregon reference with the native market path set."""

from argparse import ArgumentParser
from dataclasses import replace
from decimal import Decimal
from json import dumps
from pathlib import Path
from time import perf_counter

from filing_profile import PROFILE_ROW
from native_bootstrap import MAX_STRESS_END_AGE, RunSettings, build_captures
from native_funding_paths import DATA_SHEET, FIRST_ROW, LAST_ROW, SIGNATURE
from risk_engine.oregon_calendar import OregonCalendarYear, OregonPolicyCalendar
from risk_engine.oregon_projection import OregonProjectionModel, OregonProjectionYear
from risk_engine.scenario import _projection_phase, load_scenario
from state_catalog import OREGON_POLICY

OPENING_YEAR = 2026
OPENING_AGE = 62
END_AGE = 70
SEED = 2026


def market_fixture(profile: str) -> OregonProjectionModel:
    """Provide fictional signed brokerage, ordinary income and exact stress coverage."""
    base = load_scenario(Path(__file__).resolve().parents[1] / 'workbook/retirement-model.xlsm')
    joint = profile == 'Joint'
    retirement_age = 65 if joint else 64
    inputs = {**base.inputs, PROFILE_ROW: profile, 8: OPENING_AGE, 9: 61 if joint else 0,
              10: retirement_age, 11: 2 if joint else 1, 14: 0, 32: 0, 33: 0, 34: 0, 35: 0,
              38: 0, 44: 0, 45: 126, 46: 0, 47: 0, 48: 1, 52: 0, 53: END_AGE, 54: 999, 55: 0,
              63: 0, 64: 0, 65: 0, 66: 0, 67: 75, 68: 0, 70: END_AGE - OPENING_AGE + 1,
              97: 1, 98: 0, 101: 1, 104: 65, 105: 65, 121: 1, 130: OPENING_YEAR, 132: 0}
    filing = 'MFJ' if joint else 'Single'
    opening = {**base.opening_projection, 'B': OPENING_YEAR, 'BC': 40_000, 'BD': 32_000, 'BE': 500_000,
               'BG': 0, 'BH': 540_000, 'BW': 0, 'BY': 0}
    roth = {**base.opening_roth,
            **dict.fromkeys(('AC', 'AD', 'AE', 'AF', 'AG', 'AH', 'AI', 'AJ', 'AK', 'AL'), 0)}
    annual, facts = [], []
    schedule = [OregonCalendarYear(year=OPENING_YEAR + 1)]
    for age in range(OPENING_AGE + 1, MAX_STRESS_END_AGE + 1):
        elapsed = age - OPENING_AGE
        year = OPENING_YEAR + elapsed
        template = base.years[min(2, elapsed) - 1]
        working = age < retirement_age
        primary = (200_000 if joint else 60_000) if working else 0
        spouse = 100_000 if joint and working else 0
        spending = (250_000 if joint else 46_100) if working else (72_000 if joint else 50_000)
        projection = {
            **template.projection, 'A': elapsed, 'B': year, 'C': age, 'D': 61 + elapsed if joint else 0,
            'E': _projection_phase(elapsed, age, retirement_age), 'F': filing, 'G': 1, 'H': 1,
            'I': primary + spouse, 'J': 0, 'K': 0, 'L': 0, 'N': 0, 'O': 0, 'AG': 0,
            'AW': spending, 'AX': 0, 'BT': primary, 'BU': spouse,
        }
        health = {**template.health, **dict.fromkeys('FGHIJKLMNOWX', 0), 'Z': filing}
        annual.append(replace(template, row=5 + elapsed, year=year, projection=projection, health=health))
        facts.append(OregonProjectionYear(
            year=year, primary_hours=2_000 if working else 0,
            spouse_hours=2_000 if working and joint else 0, aca_eligible=False,
        ))
        if elapsed >= 2:
            schedule.append(OregonCalendarYear(
                year=year, cpi_u_average=Decimal(330) * Decimal('1.02') ** (elapsed - 2),
                cpi_observed_through_year=2026, cpi_source='Fictional independent market fixture',
                paid_leave_total_rate=.01, statewide_hours_rate=.024, payroll_source_year=2027,
                payroll_source='Fictional continuation of the dated payroll rates',
            ))
    calendar = OregonPolicyCalendar(years=tuple(schedule))
    scenario = replace(base, state_policy=OREGON_POLICY, inputs=inputs, opening_projection=opening,
                       opening_roth=roth, years=tuple(annual), retained_investment_basis=True)
    return OregonProjectionModel(scenario, calendar, tuple(facts), stress_through_age=MAX_STRESS_END_AGE)


def verify(profile: str, pairs: int) -> dict[str, int | float | str]:
    """Reconcile the paired paths, built-in stresses and ranked funding rows."""
    model = market_fixture(profile)
    settings = RunSettings(pairs, SEED, 1., True, .01, .3, -.02, .08)
    identity = model.oregon_calendar.identity
    started = perf_counter()
    captures = build_captures(model, settings, END_AGE, identity, 46000.0, progress=None)
    trials = captures['Risk_Trials']
    codes = sorted(value for key, value in trials.items() if key[0] == 'A' and key[1:].isdigit())
    expected = [*range(1, pairs + 1), *range(1001, 1001 + pairs), *range(2001, 2014),
                *range(2101, 2114), *range(2201, 2208)]
    if codes != expected or captures['Risk_Data']['Z10'] != pairs:
        raise AssertionError('The Oregon market reference did not capture the complete requested path set.')
    ranked = captures[DATA_SHEET]
    for row in range(FIRST_ROW, LAST_ROW + 1):
        if (ranked.get(f'A{row}') not in range(1, pairs + 1)
                or ranked.get(f'B{row}') != identity or ranked.get(f'{SIGNATURE}{row}') != identity):
            raise AssertionError('A ranked Oregon funding path has an invalid trial or calendar identity.')
    return {'profile': profile, 'pairs': pairs, 'stress_count': 33, 'seed': SEED,
            'capture_cells': sum(map(len, captures.values())), 'seconds': perf_counter() - started}


def main() -> None:
    """Run the synthetic reference at small or full scale."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('profile', choices=('Single', 'Joint'))
    parser.add_argument('--pairs', type=int, choices=(1, 100, 1000), default=1000)
    options = parser.parse_args()
    print(dumps(verify(options.profile, options.pairs)))


if __name__ == '__main__':
    main()
