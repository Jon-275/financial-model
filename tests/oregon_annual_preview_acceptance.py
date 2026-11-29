"""Prepare and verify independent one-year Oregon desktop fixtures."""

from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from zipfile import ZipFile

from fixtures import COMMON
from risk_engine.scenario import ScenarioError, load_state_runtime_scenario
from state_catalog import OREGON_MARKET_DISABLED, OREGON_PREVIEW_SCHEMA, OREGON_TRIAL_DISABLED
from workbook_recalc import recalculate
from xlsx_acceptance import prepare_xlsx
from xlsx_read import Workbook, q, sheet_parts


@dataclass(frozen=True, slots=True)
class Case:
    """Filing, wages, spending and independently calculated results."""

    profile: str
    wages: int
    spending: float
    net_wages: float
    federal_payroll: float
    federal_income: float
    state_income: float
    traditional_draw: float
    surplus: float
    opening_traditional: float = 0
    marketplace_credit: float = 0
    opening_brokerage: float = 0


# Fixed 2027 federal tables and the nominal Oregon legislative forecast.
# Retirement draws were solved directly inside the applicable marginal brackets.
# Working cash subtracts Oregon payroll and then pays federal and Oregon income tax.
CASES = {
    'single': Case('Single', 0, 50_000, 0, 0, 4_792.4852, 3_878.21967,
                   58_670.71, .00513, opening_traditional=100_000),
    'joint': Case('Joint', 0, 70_000, 0, 0, 5_101.6324, 4_878.63079,
                  79_980.27, .00681, opening_traditional=100_000),
    'single-wages': Case('Single', 60_000, 40_000, 59_556, 4_590, 4_952, 3_980.575,
                         0, 6_033.425),
    'joint-wages': Case('Joint', 80_000, 60_000, 79_392, 6_120, 5_104, 4_880.15,
                        0, 3_287.85),
    'joint-aca': Case('Joint', 0, 69_980, 0, 0, 5_890.1584, 5_835.6164609,
                      86_551.32, .0002351, opening_traditional=90_000, marketplace_credit=5_154.455096),
    'single-medicare-wages': Case('Single', 60_000, 40_000, 59_556, 4_590, 4_700, 3_897.625,
                                  0, 6_368.375),
    'single-aca-cutoff': Case('Single', 0, 61_152.945, 0, 0, 5_412.8, 4_749.875,
                              63_840, .002, opening_traditional=100_000,
                              marketplace_credit=7_475.552, opening_brokerage=10_000.07),
}


def prepare(source: Path, directory: Path, state: str) -> None:
    """Create workbook copies starting from Florida or Oregon."""
    directory.mkdir(parents=True, exist_ok=True)
    for name, case in CASES.items():
        joint = case.profile == 'Joint'
        earners = 2 if joint and case.wages else 1
        primary_wage = case.wages / earners
        overrides = {
            'Inputs': {
                **COMMON['Inputs'], 'B130': 2026, 'B131': 0,
                'D7': f'Oregon {case.profile} test', 'D8': 62, 'D9': 60,
                'D10': 64 if case.wages else 63, 'D11': earners, 'D12': case.wages,
                'D25': case.opening_brokerage, 'D26': case.opening_traditional,
                'D51': case.opening_brokerage,
                'D36': case.spending if case.wages else 0,
                'D37': case.spending if not case.wages else 0,
                'D53': 63, 'D98': 0, 'D101': 0, 'D126': .5, 'D127': 0, 'D128': 0,
                'D136': state, 'D137': case.profile, 'D139': 'MFJ' if joint else 'Single',
                'D141': 2026, 'D143': primary_wage, 'D144': 2_000 if case.wages else 0,
                'D145': case.wages - primary_wage, 'D146': 2_000 if earners == 2 else 0,
            },
            'Asset_Allocation': COMMON['Asset_Allocation'],
            'Tax_Tables': {'B219': 1},
            'Risk_Trials': {'B3': 0},
        }
        if case.marketplace_credit:
            overrides['Inputs'].update({
                'D101': 1, 'D102': 1, 'D103': 1, 'D104': 65, 'D105': 65,
                'D106': 5_000, 'D107': 5_000, 'D116': 1, 'D117': 1, 'D118': 14_000,
            })
        if name == 'single-medicare-wages':
            # At age 65 the planner disallows the requested payroll HSA amount.
            overrides['Inputs'].update({
                'D8': 64, 'D10': 66, 'D34': 1_000, 'D53': 65, 'D101': 1, 'D104': 65, 'D121': 1,
            })
        if name == 'single-aca-cutoff':
            overrides['Inputs'].update({'D106': 10_000, 'D119': 14_000, 'D132': 0})
            overrides['Risk_Trials']['B3'] = 1
        prepare_xlsx(source, directory / f'mac-oregon-{name}.xlsx', overrides)


def _verify_dropdown(path: Path) -> None:
    """Read the Excel validation rule after the application saved the workbook."""
    with ZipFile(path) as archive:
        assert 'xl/vbaProject.bin' not in archive.namelist(), 'The annual preview must be macro-free.'
        inputs = ElementTree.fromstring(archive.read(sheet_parts(archive)['Inputs']))
        validations = inputs.find(q('dataValidations'))
        for address, expected in (('D136:F136', 'CA,FL,TX,OR'), ('D137:F137', 'Joint,Single')):
            rule, = (item for item in validations if item.get('sqref') == address)
            assert rule.get('type') == 'list' and rule.findtext(q('formula1')).strip('"') == expected, address


def verify(path: Path, name: str) -> None:
    """Compare the actual Excel cash year with independent expected dollars."""
    case = CASES[name]
    _verify_dropdown(path)
    tax = case.federal_payroll + case.federal_income + case.state_income
    with Workbook(path) as book:
        expected = {
            'Inputs': {'B70': 2, 'B129': 'OK', 'B136': 'OR', 'B137': case.profile, 'B142': 'OK', 'B147': 'OK'},
            'Projection': {'B6': 2027, 'F6': 'MFJ' if case.profile == 'Joint' else 'Single',
                           'I6': case.wages, 'K6': 0, 'V6': case.opening_brokerage,
                           'W6': case.traditional_draw, 'Z6': 0,
                           'AN6': case.federal_income, 'AR6': case.federal_payroll, 'AT6': case.state_income,
                           'AV6': tax, 'BB6': case.surplus, 'BE6': case.opening_traditional-case.traditional_draw},
            'Cash_Flow': {'AC6': case.marketplace_credit, 'AN6': case.net_wages,
                          'M6': tax, 'N6': tax, 'O6': 0, 'Q6': 0, 'AM6': 'OK'},
            'Healthcare': {'R6': case.marketplace_credit},
            'Market_Paths': {'AL3': OREGON_MARKET_DISABLED, 'AL4': OREGON_TRIAL_DISABLED},
            'Risk_Data': {'Z2': OREGON_PREVIEW_SCHEMA},
            'Oregon_Funding': {'B12': case.opening_brokerage + case.traditional_draw, 'B14': case.state_income,
                               'B15': case.wages-case.net_wages, 'B17': case.surplus},
        }
        if name == 'single-aca-cutoff':
            expected['Healthcare'].update({'AC6': 63_840, 'AD6': 4, 'S6': 2_524.448})
            expected['Planning Metrics'] = {'B25': 'YES'}
            expected['Trial_Inputs'] = {'B70': 0}
        for sheet, figures in expected.items():
            for cell, value in figures.items():
                actual = book[sheet][cell].value
                label = f'{name} {sheet}!{cell}: expected {value!r}, got {actual!r}'
                if isinstance(value, str):
                    assert actual == value, label
                else:
                    assert type(actual) in (int, float) and isclose(actual, value, rel_tol=0, abs_tol=.00001), label
        assert 'Oregon income forecast' in book['Summary']['B7'].value
        assert 'State OR' in book['Annual Detail']['B3'].value
        assert book['Projection']['B7'].value in (None, '')
        assert book['Risk_Data']['Z1'].value == 'invalid'
        if name == 'single-aca-cutoff':
            assert all(book['Trial_Healthcare'][cell].value in (None, '') for cell in ('AC6', 'R6'))
    try:
        load_state_runtime_scenario(path)
    except ScenarioError as error:
        assert 'preview' in str(error), error
    else:
        raise AssertionError('The Oregon annual preview entered native runtime admission.')
    print(f'PASS {name}: Oregon income tax ${case.state_income:,.2f}, '
          f'payroll charges ${case.wages-case.net_wages:,.2f}, traditional draw ${case.traditional_draw:,.2f}.')


def verify_calc(source: Path, soffice: str) -> None:
    """Recalculate and check the same full synthetic workbooks in independent Calc sessions."""
    with TemporaryDirectory(prefix='oregon-annual-preview-') as temporary:
        directory = Path(temporary).resolve()
        prepare(source, directory, 'OR')

        def compare(name: str) -> None:
            """Keep each formula engine process and its cache isolated."""
            target = directory / name
            target.mkdir()
            workbook = recalculate(directory / f'mac-oregon-{name}.xlsx', target,
                                   target / 'profile', soffice, 360)
            verify(workbook, name)

        with ThreadPoolExecutor(max_workers=2) as pool:
            for job in [pool.submit(compare, name) for name in CASES]:
                job.result()


def main() -> None:
    """Prepare fictional copies or check a saved desktop result."""
    parser = ArgumentParser(description=__doc__)
    tasks = parser.add_subparsers(dest='task', required=True)
    create = tasks.add_parser('prepare')
    create.add_argument('source', type=Path)
    create.add_argument('directory', type=Path)
    create.add_argument('--state', choices=('FL', 'OR'), default='FL')
    check = tasks.add_parser('verify')
    check.add_argument('workbook', type=Path)
    check.add_argument('case', choices=CASES)
    calc = tasks.add_parser('verify-calc')
    calc.add_argument('source', type=Path)
    calc.add_argument('--soffice', default='soffice')
    args = parser.parse_args()
    if args.task == 'prepare':
        prepare(args.source, args.directory, args.state)
    elif args.task == 'verify':
        verify(args.workbook, args.case)
    else:
        verify_calc(args.source, args.soffice)


if __name__ == '__main__':
    main()
