"""Recalculate a disposable Florida state pilot and check both annual models."""

from argparse import ArgumentParser
from dataclasses import replace
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from zipfile import ZipFile

from native_model_acceptance import validate_trial
from risk_engine import funding as funding_rules
from risk_engine.annual import AnnualModel, SHORTFALL, reconcile
from risk_engine.funding import FundingInputs
from risk_engine.scenario import Scenario, ScenarioError, load_scenario
from risk_engine.tax import TaxInputs
from state_policy import (
    CALIFORNIA_POLICY, FLORIDA_POLICY, MULTI_STATE_NATIVE_SCHEMA, MULTI_STATE_PREVIEW_MARKET_DISABLED, StatePolicy,
)
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Sheet, Workbook, q, sheet_parts


CONVERSION_REQUEST = 30_000
CONVERSION_SCENARIO = {
    'B4': 1, 'D8': 60, 'D9': 58, 'D10': 61, 'D14': 0,
    'D25': 200_000, 'D26': 250_000, 'D37': 65_000, 'D47': 0, 'D48': 1,
    'D51': 150_000, 'D52': 60_000, 'D53': 61, 'D68': 0,
    'D86': 1, 'D87': 61, 'D88': 61,
    'D101': 1, 'D102': 1, 'D103': 1, 'D106': 8_000, 'D107': 6_000,
    'D116': 1, 'D117': 1, 'D118': 14_000, 'D119': 8_000, 'D120': 6_000,
    'D128': 12_000, 'D136': 'FL',
}


def calculate(source: Path, root: Path, name: str, office: str,
              *, inputs: dict[str, int | float | str | None], trial: int, targeting: dict[str, int] | None = None) -> Path:
    """Save a recalculated copy without changing its source."""
    fixture = root / f'{name}.xlsx'
    output = root / name
    output.mkdir()
    overrides = {'Inputs': inputs, 'Risk_Trials': {'B3': trial}}
    if targeting is not None:
        overrides['Income_Targeting'] = targeting
    prepare_xlsx(source, fixture, overrides, compact=True)
    return recalculate(fixture, output, output / 'profile', office, 600)


def verify_annual(path: Path, policy: StatePolicy) -> str:
    """Reconcile base and inspected annual values and keep saved risk disabled."""
    try:
        load_scenario(path)
    except ScenarioError as error:
        assert 'preview' in str(error)
    else:
        raise AssertionError('The pilot entered the ordinary risk reader.')
    scenario = load_scenario(path, allow_state_pilot=True)
    assert scenario.state_policy is policy
    model = AnnualModel(scenario)
    receipt = reconcile(model, model.run(model.baseline_returns, audit=True))
    assert receipt['years'] == 7
    with Workbook(path) as book:
        assert book['Inputs']['D128'].value == 12000
        assert book['Inputs']['B128'].value == (12000 if policy is CALIFORNIA_POLICY else 0)
        assert book['Risk_Data']['Z2'].value == MULTI_STATE_NATIVE_SCHEMA
        assert book['Market_Paths']['BB3'].value in (None, '')
        assert book['Risk Results']['B3'].value == MULTI_STATE_PREVIEW_MARKET_DISABLED
        for sheet, cell in (('Summary', 'B7'), ('Annual Detail', 'B3')):
            assert f'State tax {policy.jurisdiction} • {policy.version}' in book[sheet][cell].value
        assert 'modeled state income tax' in book['Planning Metrics']['C38'].value
        if policy is FLORIDA_POLICY:
            assert book['Projection']['AT6'].value == book['Projection']['BY5'].value == 0
            assert book['Projection']['AN6'].value > 0
        else:
            assert book['Projection']['AT6'].value > 0
    print(f'PASS {path.stem}: {receipt["values_compared"]:,} base annual values; '
          f'largest difference ${receipt["max_difference"]:.8f}.', flush=True)
    validate_trial(path, path, allow_state_pilot=True)
    return scenario.digest


def verify_print_scope(path: Path) -> None:
    """Keep fixed print footers valid for both state selections."""
    with ZipFile(path) as archive:
        parts = sheet_parts(archive)
        for sheet in ('Summary', 'Annual Detail'):
            root = ElementTree.fromstring(archive.read(parts[sheet]))
            footer = root.findtext(f'{q("headerFooter")}/{q("oddFooter")}')
            assert 'Planning estimate.' in footer and 'California' not in footer, sheet


def _verify_cells(sheet: Sheet, expected: dict[str, float | str]) -> None:
    """Require matching cached figures or exact status text on a fictional sheet."""
    for address, value in expected.items():
        actual = sheet[address].value
        if isinstance(value, str):
            assert actual == value, f'{sheet.title}!{address}: expected {value!r}, found {actual!r}'
        else:
            assert type(actual) in (int, float) and isclose(actual, value, rel_tol=0, abs_tol=SHORTFALL), (
                f'{sheet.title}!{address}: expected {value:.8f}, found {actual!r}')


def verify_conversions(path: Path, policy: StatePolicy, *, scenario: Scenario | None = None) -> None:
    """Independently price the two requested conversions for the first retirement year, by the rule before H2.

    Both conversion cases sell from a yielding brokerage account in their one year, so under
    H2 the whole year is a known H2 difference (ruling 2026-12-16). The workbook's targeting
    formulas still tax the income of the whole opening value and choose the draw to the cent,
    so the check prices the year with ``h2_undone`` (the stage S1c engine, cent search included)
    and holds every cell to that rule, which is what the formulas implement.
    """
    import h2_undone  # here, not at the top: h2_undone imports python_baseline, which needs the tools path

    with h2_undone.undone():
        _verify_conversions(path, policy, scenario=scenario)


def _verify_conversions(path: Path, policy: StatePolicy, *, scenario: Scenario | None = None) -> None:
    """Price the two requested conversions with the running engine and hold the workbook's cells to them."""
    if scenario is None:
        scenario = load_scenario(path, allow_state_pilot=True)
    assert scenario.state_policy is policy
    model = AnnualModel(scenario)
    period, = model.periods
    baseline = model.run(model.baseline_returns, audit=True)
    reconcile(model, baseline)
    assert period.age == 61 and not period.working
    (_, _, fpl) = period.aca
    assert fpl > 0, 'The conversion cases must include an eligible ACA quote.'
    opening = scenario.opening_projection
    audit = baseline.years[0].audit
    p, cash, health = (audit[name] for name in ('Projection', 'Cash_Flow', 'Healthcare'))
    income = TaxInputs(
        ordinary_income=period.wages - period.deferral - period.hsa_contribution + period.other_income,
        qualified_dividends=p['AF'], investment_interest=p['AC'],
        tax_exempt_interest=period.exempt, social_security=period.social_security,
        hsa_contribution=period.hsa_contribution, payroll_tax=period.payroll, sdi=period.sdi,
        opening_federal_loss=opening['BW'], opening_ca_loss=opening['BY'],
    )
    funding_inputs = FundingInputs(
        cash_income=cash['AB'], required_spending=cash['D'], hsa_paid=cash['E'], opening_tax_payable=cash['F'],
        taxable_available=cash['H'], traditional_available=cash['I'], roth_available=cash['J'],
        mandatory=p['T'], headroom=p['U'], opening_traditional=opening['BE'],
        basis_ratio=opening['BD'] / opening['BC'], requested_conversion=0, order=int(scenario.inputs[48]),
        conversion_allowed=p['R'] == 0, aca_actual=period.aca[0], aca_benchmark=period.aca[1], aca_fpl=fpl,
    )
    summaries = {}
    costs = []
    with Workbook(path) as book:
        for request, summary_col, row in ((0, 'B', 5), (CONVERSION_REQUEST, 'C', 55)):
            # By module attribute: inside ``h2_undone.undone`` this is the stage S1c engine's search to the cent,
            # the rule the targeting formulas implement; the whole-dollar walk is not what these cells hold.
            funding = funding_rules.solve_funding(period.year_tax, income,
                                                  replace(funding_inputs, requested_conversion=request), exact=True)
            tax = funding.tax
            assert funding.status == 'Funded' and funding.conversion == request
            assert funding.taxable_draw > 0
            assert (tax.california_tax > 0 if policy is CALIFORNIA_POLICY else tax.california_tax == 0)
            assert (funding.premium_credit > 0 if request == 0 else funding.premium_credit == 0)
            shortfall = max(0, -funding.margin)
            net_health = health['P'] - funding.premium_credit
            cost = tax.total_tax + net_health
            costs.append(cost)
            draws = funding.taxable_draw + funding.traditional_draw + funding.roth_draw
            detail = {
                'P': tax.california_tax, 'A': request, 'B': funding.conversion, 'C': 'Funded',
                'D': tax.agi, 'E': tax.aca_magi, 'F': tax.aca_magi / fpl, 'G': tax.taxable_ss,
                'H': funding.taxable_draw, 'I': funding.traditional_draw, 'J': funding.roth_draw,
                'K': funding.premium_credit, 'L': net_health, 'M': tax.federal_ordinary + tax.federal_gains,
                'N': tax.amt, 'O': tax.niit, 'Q': tax.total_tax, 'R': shortfall, 'S': cost,
                'T': cost - costs[0], 'V': max(0, opening['BE'] - funding.traditional_draw - funding.conversion),
            }
            _verify_cells(book['Conversion Detail'], {f'{column}{row}': value for column, value in detail.items()})
            summaries[summary_col] = (funding.conversion, tax.total_tax, funding.premium_credit, cost, shortfall, draws)
            _verify_cells(book['Income_Targeting'], {f'{summary_col}31': 'Funded', **{
                f'{summary_col}{row}': value for row, value in enumerate(summaries[summary_col], 24)}})
        _verify_cells(book['Income_Targeting'], {
            f'D{row}': requested - active
            for row, (active, requested) in enumerate(zip(summaries['B'], summaries['C'], strict=True), 24)
        })
    print(f'PASS {path.stem}: $0 and ${CONVERSION_REQUEST:,} conversion requests match independent '
          f'{policy.jurisdiction} tax, cash, withdrawals and ACA credit.', flush=True)


def verify_conversion_parity(source: Path, root: Path, office: str) -> None:
    """Keep the same targeting case active when switching from Florida back to California."""
    targeting = {'B5': 61, 'B21': CONVERSION_REQUEST, 'B36': CONVERSION_REQUEST}
    fl = calculate(source, root, 'conversion-fl', office, inputs=CONVERSION_SCENARIO, trial=0, targeting=targeting)
    verify_conversions(fl, FLORIDA_POLICY)
    ca = calculate(fl, root, 'conversion-ca-restored', office, inputs={'D136': 'CA'}, trial=0, targeting=targeting)
    verify_conversions(ca, CALIFORNIA_POLICY)


def main() -> None:
    """Switch CA to FL and back, then reject an invalid state."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('workbook', type=Path)
    parser.add_argument('--soffice', default='soffice')
    options = parser.parse_args()
    verify_print_scope(options.workbook)
    with TemporaryDirectory(prefix='florida-policy-parity-') as directory:
        root = Path(directory)
        ca = calculate(options.workbook, root, 'ca', options.soffice,
                       inputs={'B4': 1, 'D128': 12000, 'D136': 'CA', 'D53': 42}, trial=1)
        original = verify_annual(ca, CALIFORNIA_POLICY)
        fl = calculate(ca, root, 'fl', options.soffice, inputs={'D136': 'FL'}, trial=2201)
        assert verify_annual(fl, FLORIDA_POLICY) != original
        returned = calculate(fl, root, 'ca-restored', options.soffice,
                             inputs={'D136': 'CA', 'E136': 'FL'}, trial=1)
        assert verify_annual(returned, CALIFORNIA_POLICY) == original
        invalid = calculate(returned, root, 'invalid', options.soffice, inputs={'D136': 'fl'}, trial=1)
        with Workbook(invalid) as book:
            assert book['Inputs']['B129'].value == 'Check state tax jurisdiction'
            assert book['Market_Paths']['J3'].value == 'Check state tax jurisdiction'
            assert book['Summary']['B6'].value == 'Review the item below, then return to Inputs.'
            assert book['Projection']['AT6'].value in (None, '')
        try:
            load_scenario(invalid, allow_state_pilot=True)
        except ScenarioError as error:
            assert 'Inputs!D136' in str(error)
        else:
            raise AssertionError('The preview reader accepted lowercase Florida.')
        print('PASS lowercase Florida is rejected before projection and trial inspection.', flush=True)
        verify_conversion_parity(options.workbook, root, options.soffice)


if __name__ == '__main__':
    main()
