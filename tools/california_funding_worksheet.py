"""Build a macro-free, bounded California funding comparison for maintainers."""

import argparse
from collections.abc import Mapping
from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
import json
from math import ceil, isfinite
from pathlib import Path
from typing import TypedDict

from openpyxl import load_workbook

from author_model import author
from california_exemption_worksheet import SCHEMA, CaliforniaWorksheetBinding
import funding_search
import healthcare
from risk_engine.california_exemption import CaliforniaExemptionPolicy
from risk_engine.funding import FundingInputs
from risk_engine.tax import TaxInputs, TaxTables
import tax_policy


CHECK = 'Funding Check'
QUOTES = 'Funding Quotes'
MAX_DRAW = 25

_FACT_ROWS = {
    'ordinary_income': 20, 'qualified_dividends': 21, 'investment_interest': 22,
    'tax_exempt_interest': 23, 'social_security': 24, 'hsa_contribution': 25,
    'payroll_tax': 26, 'sdi': 27, 'opening_federal_loss': 28, 'opening_ca_loss': 29,
    'cash_income': 31, 'required_spending': 32, 'hsa_paid': 33, 'opening_tax_payable': 34,
    'taxable_available': 35, 'traditional_available': 36, 'roth_available': 37,
    'mandatory': 38, 'headroom': 39, 'opening_traditional': 40, 'basis_ratio': 41,
    'requested_conversion': 42, 'aca_actual': 43, 'aca_benchmark': 44, 'aca_fpl': 45,
}
_SIGNED = {'ordinary_income', 'investment_interest', 'tax_exempt_interest', 'cash_income'}


@dataclass(frozen=True, slots=True)
class CaliforniaFundingCase:
    """An already classified return with opening balances expressed in dollars."""

    policy: CaliforniaExemptionPolicy
    income: TaxInputs
    cash: FundingInputs
    primary_age: int
    spouse_age: int
    inflation: float = 0.0
    tax_index: float = 1.0
    retain_conversion: bool = False


class CandidatePlan(TypedDict):
    """Cell assignments and column widths consumed by the workbook author."""

    order: list[str]
    cells: dict[str, dict[str, object]]
    column_widths: dict[str, tuple[int, ...]]


def read_tax_values(source: Path) -> dict[str, int | float]:
    """Copy only numeric tax-table cells, without personal workbook inputs or macros."""
    with closing(load_workbook(source, read_only=True, data_only=True, keep_links=False)) as workbook:
        return {cell.coordinate: cell.value for row in workbook['Tax_Tables'].iter_rows()
                for cell in row if type(cell.value) in (int, float)}


def _fact(name: str) -> str:
    """Return the anchored worksheet location of a normalized cash or income fact."""
    return f'Inputs!$B${_FACT_ROWS[name]}'


def _cash_before_tax(row: int, quote_sheet: str = '') -> str:
    """Return the shared gross margin before current tax and premium credit."""
    return (f'{_fact("cash_income")}+SUM({quote_sheet}E{row}:G{row})-{_fact("required_spending")}'
            f'+{_fact("hsa_paid")}-{_fact("opening_tax_payable")}')


def _case_inputs(case: CaliforniaFundingCase, limit: int, source_id: str) -> dict[str, object]:
    """Link reviewed return identity, classifications and one bounded opening."""
    cash, policy = case.cash, case.policy
    inputs = {
        'A1': 'California funding inputs', 'A3': 'Calendar tax year', 'B3': policy.year,
        'A4': 'Return filing status', 'B4': policy.filing_status,
        'A5': 'State', 'B5': 'CA', 'A6': 'Exemption method', 'B6': SCHEMA,
        'A7': 'Tax table fingerprint', 'B7': source_id,
        'A8': 'Primary year-end age', 'B8': case.primary_age,
        'A9': 'Spouse year-end age', 'B9': case.spouse_age,
        'A10': 'Federal tax index', 'B10': case.tax_index,
        'A11': 'Withdrawal order', 'B11': cash.order,
        'A12': 'Conversion eligible', 'B12': cash.conversion_allowed,
        'A13': 'Keep the requested conversion policy', 'B13': case.retain_conversion,
        'A14': 'Federal inflation assumption', 'B14': case.inflation,
        'A15': 'Confirmed adult exemptions', 'B15': policy.adult_exemptions,
        'A16': 'Confirmed dependent exemptions', 'B16': policy.dependents,
        'A17': 'Current accessible balance', 'B17': '=SUM(B35:B37)',
        'A18': 'Brokerage begins after draw',
        'B18': '=' + funding_search.brokerage_start(traditional='B36', mandatory='B38', headroom='B39', order='B11'),
        'A19': 'Brokerage ends at draw', 'B19': '=B18+B35',
    }
    controls = []
    for name, row in _FACT_ROWS.items():
        inputs[f'A{row}'] = name.replace('_', ' ').capitalize()
        inputs[f'B{row}'] = getattr(cash if row >= 31 else case.income, name)
        checks = [f'ISNUMBER(B{row})', f'ABS(B{row})<=100000000']
        if name not in _SIGNED:
            checks.append(f'B{row}>=0')
        controls.extend(checks)
    bound = f'AND(B17<={limit / 100},B38<=B36,OR(B11=1,B11=2),ISNUMBER(B11))'
    age = 'AND(ISNUMBER(B8),B8=INT(B8),B8>=18,B8<=125,ISNUMBER(B9),B9=INT(B9),B9<=125)'
    spouse = 'B9=0' if policy.filing_status == 'Single' else 'B9>=18'
    source = f'EXACT(B7,"{source_id}")'
    inputs.update({
        'A47': 'Valid opening and input scope',
        'B47': (f'=IFERROR(AND({bound},{age},{spouse},{source},ISLOGICAL(B12),ISLOGICAL(B13),'
                f'ISNUMBER(B10),B10>0,ISNUMBER(B14),B14>-1,B15={policy.adult_exemptions},'
                f'B16={policy.dependents},{",".join(controls)}),FALSE())'),
    })
    return inputs


def _table_checks(tables: Mapping[str, int | float]) -> dict[str, str]:
    """Bind the numeric worksheet values to the same snapshot used to price Python."""
    checks = [f'AND(ISNUMBER(Tax_Tables!{key}),GESTEP(Tax_Tables!{key},{value}),GESTEP({value},Tax_Tables!{key}))'
              for key, value in tables.items()]
    groups = {f'D{5 + index // 24}': '=AND(' + ','.join(checks[index:index + 24]) + ')'
              for index in range(0, len(checks), 24)}
    return {'B4': f'=AND(D5:D{4 + len(groups)})', **groups}


def _quote_row(row: int, draw: str, mode: int | str, active: str, binding: CaliforniaWorksheetBinding) -> dict[str, str]:
    """Price the live worksheet ticket through the common account, tax and health formulas."""
    i = 'Inputs!$B$'
    cols = funding_search.columns(tax_policy)
    source = {
        'B': f'{i}3', 'F': f'{i}4', 'C': f'{i}8', 'D': f'{i}9', 'H': f'{i}10',
        'K': _fact('hsa_contribution'), 'AB': _fact('basis_ratio'), 'AC': _fact('investment_interest'),
        'AF': _fact('qualified_dividends'), 'AG': _fact('tax_exempt_interest'), 'N': _fact('social_security'),
        'AR': _fact('payroll_tax'), 'AU': _fact('sdi'), 'AL': f'{i}46',
        'OpeningFedLoss': _fact('opening_federal_loss'), 'OpeningCaLoss': _fact('opening_ca_loss'),
    }

    def ref(field: str) -> str:
        """Resolve a shared calculation key to its input or its current quote."""
        return source[field] if field in source else f'{cols[field]}{row}'

    taxable, traditional, roth = funding_search.account_draws(
        f'A{row}', mandatory=_fact('mandatory'), brokerage=_fact('taxable_available'),
        traditional=_fact('traditional_available'), roth=_fact('roth_available'),
        brokerage_start=f'{i}18', brokerage_end=f'{i}19',
        traditional_end=f'({_fact("traditional_available")}+{_fact("taxable_available")})', capacity=f'{i}17',
    )
    conversion = funding_search.capped_conversion(
        allowed=f'AND({mode}=1,{i}12)', opening=_fact('opening_traditional'), draw=f'F{row}',
        requested=_fact('requested_conversion'), order=f'{i}11', headroom=_fact('headroom'), mandatory=_fact('mandatory'),
    )
    formulas = {
        'V': taxable, 'W': traditional, 'Y': roth, 'AA': conversion,
        'AD': f'{_fact("ordinary_income")}+F{row}+H{row}+{_fact("investment_interest")}',
        **tax_policy.candidate_formulas(ref, california_exact=binding),
        'AcaMagi': f'N{row}+{_fact("social_security")}-L{row}+{_fact("tax_exempt_interest")}',
        'PremiumCredit': healthcare.credit_from(
            f'X{row}', _fact('aca_actual'), _fact('aca_benchmark'), _fact('aca_fpl'), f'{i}3',
        ),
        'FundingMargin': f'{_cash_before_tax(row)}-V{row}+Y{row}',
    }
    return {
        f'A{row}': f'=IF({active},{draw},"")',
        f'D{row}': f'=IF(ISNUMBER(A{row}),{mode},"")',
        f'AJ{row}': f'=IF(ISNUMBER(W{row}),GESTEP(W{row},0),"")',
        **{f'{cols[key]}{row}': f'=IF(ISNUMBER(A{row}),{formula},"")' for key, formula in formulas.items()},
    }


def _quote_rows(first: int, limit: int, mode: int, ready: str, binding: CaliforniaWorksheetBinding) -> dict[str, str]:
    """Generate one live candidate ticket per available cent and a final fractional balance."""
    cells = {}
    capacity = 'Inputs!$B$17'
    for cents in range(limit + 1):
        draw = f'{cents / 100:g}'
        cells.update(_quote_row(first + cents, draw, mode, f'AND({ready},GESTEP({capacity},{draw}))', binding))
    final = f'AND({ready},OR(GESTEP({capacity},ROUND({capacity},2))=0,GESTEP(ROUND({capacity},2),{capacity})=0))'
    cells.update(_quote_row(first + limit + 1, capacity, mode, final, binding))
    return cells


def _check_cells(first: int, second: int, limit: int, tables: Mapping[str, int | float]) -> dict[str, object]:
    """Verify quote coverage, then report the chosen row from the selected conversion pass."""
    quote = f"'{QUOTES}'!"
    end = first + limit + 1
    last = second + limit + 1
    funded1, funded2 = f'{quote}AJ{first}:AJ{end}', f'{quote}AJ{second}:AJ{last}'
    margins1, margins2 = f'{quote}W{first}:W{end}', f'{quote}W{second}:W{last}'

    def selected_row(start: int, margins: str, funded: str) -> str:
        """Select the earliest feasible draw or first maximum-margin fallback."""
        return (f'{start}-1+IF(COUNTIF({funded},1)>0,MATCH(1,{funded},0),'
                f'MATCH(MAX({margins}),{margins},0))')

    cells = {
        'A1': 'California exemption and funding check',
        'A2': 'The bounded comparison prices every available cent up to the authored limit.',
        'A4': 'Tax tables match the captured source', **_table_checks(tables),
        'A5': 'Dated case qualifies', 'B5': '=AND(Inputs!B47,B6)',
        'A6': 'California return and tax-year scope',
        'A7': 'Requested policy quotes complete',
        'B7': f'=AND(B5,COUNT({margins1})>0,COUNT({quote}A{first}:A{end})=COUNT({margins1}))',
        'A8': 'Retry without conversion',
        'B8': (f'=AND(B7,Inputs!B12,Inputs!B42>0,Inputs!B40>0,NOT(Inputs!B13),'
               f'COUNTIF({funded1},1)=0)'),
        'A9': 'Selected quote row',
        'B9': (f'=IF(B7,IF(B8,IF(AND(COUNT({margins2})>0,COUNT({quote}A{second}:A{last})=COUNT({margins2})),'
               f'{selected_row(second, margins2, funded2)},""),{selected_row(first, margins1, funded1)}),"")'),
        'A10': 'Funding status',
        'B10': f'=IF(NOT(B5),"Outside candidate scope",IF(NOT(ISNUMBER(B9)),"Check quotes",'
               f'IF(INDEX({quote}AJ:AJ,B9)=1,"Funded","Unfunded")))',
        'A21': 'Preceding request margin',
        'B21': (f'=IF(AND(ISNUMBER(B9),B11>0),INDEX({quote}W:W,'
                f'IF(OR(B9={end},B9={last}),IF(B8,{second},{first})+INT(B11*100),B9-1)),"")'),
    }
    cells.update(_selected_results())
    return cells


def _selected_results() -> dict[str, str]:
    """Bind the reported financial measures to the winning live quote row."""
    quote = f"'{QUOTES}'!"
    outputs = (
        ('Requested draw', 'A'), ('Taxable withdrawal', 'E'), ('Traditional withdrawal', 'F'),
        ('Roth withdrawal', 'G'), ('Roth conversion', 'H'), ('Federal adjusted gross income', 'N'),
        ('California exemption credit', 'AI'), ('California income tax', 'U'), ('Current total tax', 'V'),
        ('Funding margin', 'W'), ('Marketplace MAGI', 'X'), ('Marketplace credit', 'Y'),
    )
    cells = {}
    for row, (label, column) in enumerate(outputs, 11):
        if row >= 21:
            row += 1
        cells[f'A{row}'] = label
        cells[f'B{row}'] = f'=IF(ISNUMBER(B9),INDEX({quote}{column}:{column},B9),"")'
    return cells


def _validate_case(
    case: CaliforniaFundingCase, tables: Mapping[str, int | float], maximum_draw: int,
) -> Decimal:
    """Verify the bounded facts and rate tables used by either comparison search."""
    cash, policy = case.cash, case.policy
    if policy.filing_status not in ('Single', 'MFJ') or type(case.income) is not TaxInputs:
        raise ValueError('The common worksheet settles Single and Joint California tax facts.')
    for name in _FACT_ROWS:
        amount = getattr(cash if _FACT_ROWS[name] >= 31 else case.income, name)
        if (type(amount) not in (int, float) or not isfinite(amount) or abs(amount) > 100000000
                or name not in _SIGNED and amount < 0):
            raise ValueError(f'Enter an eligible numeric value for {name}.')
    total = sum(Decimal(str(value)) for value in (cash.taxable_available, cash.traditional_available, cash.roth_available))
    if total > maximum_draw:
        raise ValueError(f'The worksheet comparison supports up to ${maximum_draw:,} of available draws.')
    year_tax = TaxTables.from_cells(tables).for_year(
        policy.year, case.inflation, case.tax_index, policy.filing_status, case.primary_age, case.spouse_age,
        california_exemption=policy,
    )
    year_tax.check_california_funding_rates(marketplace=min(cash.aca_actual, cash.aca_benchmark, cash.aca_fpl) > 0)
    return total


def _case_context(
    case: CaliforniaFundingCase, tables: Mapping[str, int | float], limit: int,
) -> tuple[dict[str, object], CaliforniaWorksheetBinding]:
    """Bind the prepared returns and rate snapshot to a single set of input cells."""
    fingerprint = sha256(json.dumps(dict(tables), sort_keys=True).encode()).hexdigest()
    binding = CaliforniaWorksheetBinding(
        case.policy, 'Inputs!$B$5', 'Inputs!$B$6', f"'{CHECK}'!$B$4",
    )
    assignments = _case_inputs(case, limit, fingerprint)
    assignments['A46'] = 'Federal standard deduction'
    assignments['B46'] = '=' + tax_policy.federal_standard_deduction('B3', 'B10', 'B4', 'B8', 'B9')
    return assignments, binding


def _quote_headers() -> dict[str, object]:
    """Apply the shared candidate column labels to either search implementation."""
    quote_headings = [*funding_search.BASE_HEADERS, *tax_policy.EXTRA_HEADERS.values(), 'Funded quote']
    return {f'{column}1': heading for column, heading in zip(
        (*'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'AA', 'AB', 'AC', 'AD', 'AE', 'AF', 'AG', 'AH', 'AI', 'AJ'),
        quote_headings, strict=True,
    )}


def candidate_plan(case: CaliforniaFundingCase, tables: Mapping[str, int | float]) -> CandidatePlan:
    """Compile a bounded live worksheet using the same input snapshot as the Python reference."""
    limit = ceil(_validate_case(case, tables, MAX_DRAW) * 100)
    assignments, binding = _case_context(case, tables, limit)
    first, second = 2, limit + 4
    check = _check_cells(first, second, limit, tables)
    check['B6'] = '=' + binding.ready('Inputs!$B$3', 'Inputs!$B$4')
    ready = f"'{CHECK}'!$B$5"
    quotes = _quote_headers()
    quotes.update(_quote_rows(first, limit, 1, ready, binding))
    quotes.update(_quote_rows(second, limit, 0, f"'{CHECK}'!$B$8", binding))
    return {
        'order': [CHECK, 'Inputs', QUOTES, 'Tax_Tables'],
        'cells': {CHECK: check, 'Inputs': assignments, QUOTES: quotes, 'Tax_Tables': dict(tables)},
        'column_widths': {CHECK: (42, 26), 'Inputs': (42, 72), QUOTES: (17,) * 36},
    }


def read_case(path: Path) -> CaliforniaFundingCase:
    """Read explicitly classified fictional inputs for a California comparison."""
    values = json.loads(path.read_text(encoding='utf-8'))
    return CaliforniaFundingCase(**{
        **values, 'policy': CaliforniaExemptionPolicy(**values['policy']),
        'income': TaxInputs(**values['income']), 'cash': FundingInputs(**values['cash']),
    })


def main() -> None:
    """Build a disposable comparison from a published table and a fictional JSON case."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('case', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    if args.output.suffix.lower() != '.xlsx':
        parser.error('Save the comparison to a new macro-free .xlsx file.')
    author(candidate_plan(read_case(args.case), read_tax_values(args.source)), args.output)


if __name__ == '__main__':
    main()
