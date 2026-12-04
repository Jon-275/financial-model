"""Guard each later Oregon Medicare cash year on the same dated ledger."""

from collections.abc import Mapping
from types import ModuleType

from openpyxl.utils.cell import column_index_from_string, coordinate_from_string

from formula_sources import VALUE_COLUMN
from funding_search import ROWS, detail_address
from oregon_dated_settlement import Year
from oregon_ira_credit_worksheet import CREDIT_COLUMN
from oregon_sampled_cpi_comparison import ira_observation
import oregon_shared_combined_route as route
from oregon_shared_probe_binding import _same
from oregon_trial_medicare import SETTLED
from risk_engine.oregon_retirement_income_credit import _LAST_CREDIT_YEAR
from state_catalog import OREGON_SAMPLED_LAST_AGE, OREGON_SAMPLED_OPENING_AGE


FIRST_YEAR = 2030
LAST_YEAR = 2026 + OREGON_SAMPLED_LAST_AGE - OREGON_SAMPLED_OPENING_AGE
FIRST_LEDGER_ROW = 9
_DISTRIBUTION_AGE = 75
_FIRST_DISTRIBUTION_YEAR = 2026 + _DISTRIBUTION_AGE - OREGON_SAMPLED_OPENING_AGE
# This is the Uniform Lifetime Table already in the workbook template.
_DIVISORS = (24.6, 23.7, 22.9, 22, 21.1, 20.2, 19.4, 18.5, 17.7, 16.8, 16, 15.2,
             14.4, 13.7, 12.9, 12.2, 11.5, 10.8, 10.1, 9.5, 8.9, 8.4, 7.8, 7.3,
             6.8, 6.4, 6, 5.6, 5.2, 4.9, 4.6)


def configure(
    model: ModuleType, policies: Mapping[int, Year], *, trial: bool,
) -> dict[int, tuple[str, str]]:
    """Link the funded or depleted cash close to each admitted Medicare year."""
    prefix = 'Trial_' if trial else ''
    requests = f'{prefix}Inputs!$B$70'
    cash, projection = (prefix + name for name in ('Cash_Flow', 'Projection'))
    funding, healthcare = (prefix + name for name in ('Funding_Calc', 'Healthcare'))
    sheet = 'Oregon Medicare 2030' if trial else 'Oregon Annual Medicare 2030'
    active = route.STATE if trial else route.ACTIVE
    settled = SETTLED if trial else f'AND({route.MEDICARE_ENABLED},EXACT({cash}!$AM$8,"OK"))'
    model.MODULES.append(sheet)
    model.put(sheet, 'A1', 'Oregon Medicare cash from 2030', 'report_title')
    model.put(sheet, 'A2', '2030 status', 'label')
    model.put(sheet, 'A3', '2030 inputs match', 'label')
    model.put(sheet, 'A4', '2030 cash reconciled', 'label')
    rates = 'Tax_Tables!$B$101:$B$131'
    distributions = _distribution_schedule(model, sheet)

    periods: dict[int, tuple[str, str]] = {}
    proofs: dict[int, str] = {}
    for year in range(FIRST_YEAR, LAST_YEAR + 1):
        policy = policies[year]
        if (policy.year != year or not policy.full_horizon or policy.marketplace
                or policy.ira_credit != (year <= _LAST_CREDIT_YEAR)):
            raise ValueError(f'Use the dated Oregon schedule and enacted credit scope for {year}.')
        offset = year - FIRST_YEAR
        row, control = FIRST_LEDGER_ROW + offset, 2 + 3 * offset
        last = 1 + (row - 5) * ROWS
        requested = f'AND({active},{requests}>={row - 4})'
        previous = f'OR(NOT({active}),{settled})'
        proof = proofs[row] = f"'{sheet}'!$B${control + 1}"
        own_age = f'IF({prefix}Inputs!$B$97=1,{projection}!$C${row},{projection}!$D${row})'
        unaided_ira = f'{projection}!$BE${row - 1}'
        mandatory = f'{projection}!$T${row}'
        post_rmd = f'AND({distributions},ISNUMBER({mandatory}),{mandatory}>=0,{mandatory}<={unaided_ira})'
        pre = _continued_inputs(projection, cash, healthcare, row, year, policy, trial=trial)
        conditions = (requested, settled, *pre, f'IF({own_age}<{_DISTRIBUTION_AGE},{_same(mandatory, "0")},{post_rmd})')
        status = f'{funding}!{detail_address(f"Z{last}")}'
        priced = f'AND({proof},OR(EXACT({status},"Funded"),EXACT({status},"Unfunded")))'
        if offset:
            model.put(sheet, f'A{control}', f'{year} status', 'label')
            model.put(sheet, f'A{control + 1}', f'{year} inputs match', 'label')
            model.put(sheet, f'A{control + 2}', f'{year} cash reconciled', 'label')
        model.put(sheet, f'B{control + 1}', f'=IFERROR(AND({",".join(conditions)}),FALSE())')
        model.put(sheet, f'B{control + 2}', f'=IFERROR(AND({priced},EXACT({cash}!$AM${row},"OK")),FALSE())')
        settled = f"'{sheet}'!$B${control + 2}"
        model.put(sheet, f'B{control}', f'=IF({requested},IF({settled},"Current",'
                  f'"Review the {year} Oregon Medicare and funding inputs"),"")')
        periods[row] = priced, previous
        old = model.cells[cash][f'AM{row}'][1:]
        model.put(cash, f'AM{row}', f'=IF({requested},IF({priced},{old},"Review"),{old})')
        credit = f'{funding}!{detail_address(f"{CREDIT_COLUMN}{last}")}' if policy.ira_credit else '0'
        model.put(cash, f'AX{row}', f'=IF(AND({requested},{priced}),{credit},"")', 'cents')
        # The Medicare entry verifies each owner's opening age. The prior-year
        # settlement guard keeps rejected households out of the divisor lookup.
        if year >= _FIRST_DISTRIBUTION_YEAR:
            old = model.cells[projection][f'S{row}'][1:]
            rmd = f'MIN({unaided_ira},ROUNDUP({unaided_ira}/INDEX({rates},{own_age}-74),2))'
            model.put(projection, f'S{row}', f'=IF({requested},IF({distributions},{rmd},""),{old})')

    for address, value in tuple(model.cells[funding].items()):
        column, row = coordinate_from_string(address)
        # The shared source cache is beyond the dated search rows.
        ledger_row = 6 + (row - 2) // ROWS
        if ledger_row in proofs and column_index_from_string(column) < VALUE_COLUMN - 1:
            if isinstance(value, str) and value.startswith('='):
                model.put(funding, address, f'=IF(OR(NOT({active}),{proofs[ledger_row]}),{value[1:]},"")')
    return periods


def _distribution_schedule(model: ModuleType, sheet: str) -> str:
    """Require the reviewed table and owned IRA distribution age before using a divisor."""
    checks = tuple(f'AND(ISNUMBER(Tax_Tables!$B${row}),Tax_Tables!$B${row}={divisor},'
                   f'NOT(_xlfn.ISFORMULA(Tax_Tables!$B${row})))'
                   for row, divisor in enumerate(_DIVISORS, 101))
    model.put(sheet, 'D3', 'Required distribution schedule', 'label')
    model.put(sheet, 'E3', f'=IFERROR(AND(Inputs!$B$67={_DISTRIBUTION_AGE},{",".join(checks)}),FALSE())')
    return f"'{sheet}'!$E$3"


def _continued_inputs(
    projection: str, cash: str, healthcare: str, row: int, year: int, policy: Year, *, trial: bool,
) -> tuple[str, ...]:
    """Bind one actual date, continuing owners, prior liabilities and sampled observations."""
    prior = lambda name, column: f'{name}!${column}${row - 1}'
    current = lambda name, column: f'{name}!${column}${row}'
    joint = f'EXACT({current(projection, "F")},"MFJ")'
    stated_health = current(healthcare, 'P')
    schedule = policy.schedule('verified')
    conditions = (
        f'{current(projection, "B")}={year}', f'AND(_xlfn.ISFORMULA({schedule}),{schedule})',
        f'EXACT({current(healthcare, "D")},"Medicare")', f'{current(healthcare,"W")}=1',
        f'IF({joint},AND(EXACT({current(healthcare,"E")},"Medicare"),{current(healthcare,"X")}=1),'
        f'{current(healthcare,"X")}=0)',
        f'AND(ISNUMBER({stated_health}),{stated_health}>0)',
        *(_same(current(healthcare, column), '0') for column in 'LMNO'),
        *(_same(current(cash, target), prior(source, column)) for source, target, column in (
            (cash, 'F', 'O'), (cash, 'AR', 'Q'), (projection, 'H', 'BC'), (projection, 'I', 'BE'),
        )),
        *(_same(current(cash, key), '0') for key in ('E', 'J', 'AB')),
        *(_same(current(projection, key), '0') for key in ('I', 'J', 'L', 'N', 'O', 'AC', 'AF', 'AG')),
    )
    if trial:
        market = row + 1
        observed_price = f'Market_Paths!$F${market}'
        observed_ira = f'Market_Paths!$AB${market}'
        nominal = f'(Market_Paths!$G${row}*(1+{observed_price}))'
        conditions += (
            f'Market_Paths!$A${market}={year}', f'Market_Paths!$D$3>={row - 4}',
            f'AND(_xlfn.ISFORMULA({observed_price}),ISNUMBER({observed_price}),'
            f'{observed_price}>-1,{observed_price}<=0.05)', ira_observation(observed_ira),
            *(_same(f'Market_Paths!${column}${market}', '0') for column in ('AA', 'AC', 'AD')),
            route._matches(f'Market_Paths!$G${market}', nominal),
        )
    return conditions
