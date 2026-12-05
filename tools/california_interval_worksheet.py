"""Build a dated California comparison with an adaptive, bounded worksheet search."""

import argparse
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from author_model import author
from california_exemption_worksheet import CaliforniaWorksheetBinding
from california_funding_worksheet import (
    CHECK, QUOTES, CaliforniaFundingCase, CandidatePlan, _case_context, _cash_before_tax, _fact,
    _quote_headers, _quote_row, _selected_results, _table_checks, _validate_case, read_case, read_tax_values,
)
import healthcare


INTERVALS = 'Funding Intervals'
MAX_DRAW = 10_000_000
DEFAULT_BUDGET = 192
_CONTROL = f"'{INTERVALS}'!"
_QUOTE = f"'{QUOTES}'!"
_CHECK = f"'{CHECK}'!"
_FIRST = 10
_SPLIT, _ADVANCE, _FUNDED, _ERROR, _FINISHED = 1, 2, 3, 4, 5
_REGIONS = 5


@dataclass(frozen=True, slots=True)
class QuotePass:
    """Contiguous worksheet instructions and quote rows for one conversion policy."""

    start: int
    quote_start: int
    budget: int
    mode: int
    fractional: int

    @property
    def end(self) -> int:
        """Return the final permitted instruction."""
        return self.start + self.budget - 1

    def pair(self, row: int) -> tuple[int, int]:
        """Return this instruction's low and high live quote rows."""
        left = self.quote_start + 2 * (row - self.start)
        return left, left + 1


def _cent_floor(amount: str) -> str:
    """Check the cents candidate against the actual available dollar amount."""
    guess = f'INT(({amount})*100)'
    return (f'IF(GESTEP({amount},{guess}/100)=0,{guess}-1,'
            f'{guess}+GESTEP({amount},({guess}+1)/100))')


def _regions() -> dict[str, object]:
    """Partition the requested draw at the common account allocation boundaries."""
    endpoints = (
        _fact('mandatory'), 'Inputs!$B$18', 'Inputs!$B$19',
        f'{_fact("traditional_available")}+{_fact("taxable_available")}', 'Inputs!$B$17',
    )
    cells = {'M1': 'First cent', 'N1': 'Last cent'}
    for row, endpoint in enumerate(endpoints, 2):
        cells[f'M{row}'] = '=0' if row == 2 else f'=N{row-1}+1'
        cells[f'N{row}'] = '=' + _cent_floor(endpoint)
    return cells


def _max_premium(left: int, right: int) -> str:
    """Bound premium credit by the lowest eligible MAGI on this interval."""
    magis = f'{_QUOTE}X{left},{_QUOTE}X{right}'
    fpl = _fact('aca_fpl')
    credit = healthcare.credit_from(
        f'MAX(MIN({magis}),{fpl})', _fact('aca_actual'), _fact('aca_benchmark'), fpl, 'Inputs!$B$3',
    )
    return f'IF(GESTEP(MAX({magis}),{fpl}),{credit},0)'


def _incumbent(row: int, first_quote: int, left: int, right: int, previous: str) -> str:
    """Track the best known quote, resolving margin ties by smaller requested draw."""
    first, last = f'F{row}', f'G{row}'
    better = f'IF(GESTEP({first},{last}),{left},{right})'
    best = f'MAX({first},{last})'
    earlier = f'IF(GESTEP({first},{last}),B{row},C{row})'
    old_margin = f'INDEX({_QUOTE}W{first_quote}:W{left-1},{previous}-{first_quote}+1)'
    old_draw = f'INDEX({_QUOTE}A{first_quote}:A{left-1},{previous}-{first_quote}+1)*100'
    tie_or_earlier = f'AND(GESTEP({best},{old_margin}),GESTEP({old_draw},{earlier}))'
    improve = f'OR(GESTEP({old_margin},{best})=0,{tie_or_earlier})'
    compare = better if previous == '0' else f'IF({previous}=0,{better},IF({improve},{better},{previous}))'
    return f'IF(D{row}="",{previous},IF(COUNT({first}:{last})<2,{previous},IF(GESTEP({first},0),{left},{compare})))'


def _walk(pass_: QuotePass, row: int, enabled: str) -> dict[str, str]:
    """Advance one DFS instruction without a recursive formula or a forward reference."""
    left, right = pass_.pair(row)
    first_quote = pass_.quote_start
    if row == pass_.start:
        position, low, high, pending = f'IF({enabled},1,"")', '$M$2', '$N$2', '0'
        prev_best = '0'
    else:
        prior = row - 1
        descends, resumes = f'E{prior}={_SPLIT}', f'E{prior}={_ADVANCE}'
        parent = f'D{prior}'

        def saved(column: str) -> str:
            """Read a deferred right sibling from an already evaluated instruction."""
            return f'INDEX({column}${pass_.start}:{column}{prior},{parent}-{pass_.start}+1)'

        old_mid = f'INT((B{prior}+C{prior})/2)'
        new_region = f'{parent}=0'
        position = f'IF({descends},A{prior},IF({resumes},IF({new_region},A{prior}+1,A{prior}),""))'
        low = (f'IF({descends},B{prior},IF({new_region},INDEX($M$2:$M$6,A{row}),'
               f'INT(({saved("B")}+{saved("C")})/2)+1))')
        high = f'IF({descends},{old_mid},IF({new_region},INDEX($N$2:$N$6,A{row}),{saved("C")}))'
        pending = f'IF({descends},{prior},IF({new_region},0,{saved("D")}))'
        prev_best = f'I{prior}'

    active = f'ISNUMBER(A{row})'
    has_cents = f'AND({active},C{row}>=B{row})'
    end = f'IF(AND(D{row}=0,A{row}={_REGIONS}),{_FINISHED},{_ADVANCE})'
    selected_score = f'INDEX({_QUOTE}W{first_quote}:W{right},I{row}-{first_quote}+1)'
    selected_tick = f'INDEX({_QUOTE}A{first_quote}:A{right},I{row}-{first_quote}+1)*100'
    excluded = f'GESTEP(H{row},MIN({selected_score},0))=0'
    tied = (f'AND({selected_score}<0,GESTEP({selected_score},H{row}),'
            f'GESTEP(B{row},{selected_tick}))')
    action = (f'IF(C{row}<B{row},{end},IF(COUNT(F{row}:H{row})<3,{_ERROR},'
              f'IF(GESTEP(F{row},0),{_FUNDED},IF(OR(B{row}=C{row},{excluded},{tied}),{end},{_SPLIT}))))')
    upper = (f'{_cash_before_tax(right, _QUOTE)}-MIN({_QUOTE}V{left},{_QUOTE}V{right})'
             f'+{_max_premium(left, right)}')
    return {
        f'A{row}': f'={position}',
        f'B{row}': f'=IF({active},{low},"")',
        f'C{row}': f'=IF({active},{high},"")',
        f'D{row}': f'=IF({active},{pending},"")',
        f'E{row}': f'=IF({active},{action},"")',
        f'F{row}': f'=IF({has_cents},{_QUOTE}W{left},"")',
        f'G{row}': f'=IF({has_cents},{_QUOTE}W{right},"")',
        f'H{row}': f'=IF(AND({has_cents},COUNT(F{row}:G{row})=2),{upper},"")',
        f'I{row}': f'=IF({active},{_incumbent(row, first_quote, left, right, prev_best)},"")',
    }


def emit_interval_pass(
    pass_: QuotePass, ready: str, binding: CaliforniaWorksheetBinding,
) -> tuple[dict[str, str], dict[str, str]]:
    """Compile a nonoverlapping control range and its shared funding quotes."""
    controls, quotes = {}, {}
    for row in range(pass_.start, pass_.end + 1):
        controls.update(_walk(pass_, row, ready))
        lower, upper = pass_.pair(row)
        active = f'AND(ISNUMBER({_CONTROL}A{row}),{_CONTROL}C{row}>={_CONTROL}B{row})'
        for quote, bound in ((lower, 'B'), (upper, 'C')):
            quotes.update(_quote_row(quote, f'{_CONTROL}{bound}{row}/100', pass_.mode, active, binding))
    fraction_active = f'AND({ready},GESTEP({_CONTROL}N6/100,Inputs!$B$17)=0)'
    quotes.update(_quote_row(pass_.fractional, 'Inputs!$B$17', pass_.mode, fraction_active, binding))
    return controls, quotes


def _pass_result(pass_: QuotePass, report_row: int) -> dict[str, str]:
    """Read the actual executed proof state and quote used by the pass."""
    r = report_row
    begin, last = pass_.start, pass_.end
    fractional = pass_.fractional
    first_quote, last_quote = pass_.pair(begin)[0], pass_.pair(last)[1]
    scores = f'{_QUOTE}W{first_quote}:W{last_quote}'
    incumbent = f'INDEX({_CONTROL}I{begin}:I{last},E{r})'
    fraction_margin = f'{_QUOTE}W{fractional}'
    action = f'INDEX({_CONTROL}E{begin}:E{last},E{r})'
    partial_available = f'GESTEP({_CONTROL}N6/100,Inputs!$B$17)=0'
    fault = f'AND({action}={_FINISHED},{partial_available},NOT(ISNUMBER({fraction_margin})))'
    read_winner = (f'IF(F{r}={_FUNDED},{incumbent},'
                   f'IF(AND(ISNUMBER({fraction_margin}),'
                   f'GESTEP(INDEX({scores},{incumbent}-{first_quote}+1),{fraction_margin})=0),'
                   f'{fractional},{incumbent}))')
    return {
        f'E{r}': f'=COUNT({_CONTROL}E{begin}:E{last})',
        f'F{r}': f'=IF(E{r}>0,IF({fault},{_ERROR},{action}),"")',
        f'G{r}': f'=IF(OR(F{r}={_FUNDED},F{r}={_FINISHED}),{read_winner},"")',
        f'H{r}': (f'=IF(ISNUMBER(G{r}),GESTEP(IF(G{r}={fractional},{fraction_margin},'
                  f'INDEX({scores},G{r}-{first_quote}+1)),0),"")'),
    }


def _receipt(
    first: QuotePass, second: QuotePass, preceding: int, tables: Mapping[str, int | float],
    binding: CaliforniaWorksheetBinding,
) -> dict[str, object]:
    """Reject unknown or incomplete proof state and expose the winning quote's own data."""
    return {
        'A1': 'California interval funding check',
        'A2': 'The search prices endpoint quotes and splits intervals when their cash bounds overlap.',
        'A4': 'Tax tables match the captured source', **_table_checks(tables),
        'A5': 'Dated case qualifies', 'B5': '=AND(Inputs!B47,B6)',
        'A6': 'California return and tax-year scope', 'B6': '=' + binding.ready('Inputs!$B$3', 'Inputs!$B$4'),
        'A7': 'Search proof complete', 'B7': '=AND(B5,ISNUMBER(B9))',
        'A8': 'Retry without conversion',
        'B8': '=AND(ISNUMBER(G25),H25=0,Inputs!B12,Inputs!B42>0,Inputs!B40>0,NOT(Inputs!B13))',
        'A9': 'Selected quote row', 'B9': '=IF(B5,IF(B8,G26,G25),"")',
        'A10': 'Funding status',
        'B10': ('=IF(NOT(B5),"Outside candidate scope",IF(B7,'
                'IF(IF(B8,H26,H25)=1,"Funded","Unfunded"),'
                f'IF(IF(B8,F26,F25)={_ERROR},"Check quotes","Search limit reached")))'),
        'A21': 'Preceding request margin', 'B21': f'=IF(ISNUMBER(B9),{_QUOTE}W{preceding},"")',
        'D24': 'Search pass', 'E24': 'Instructions', 'F24': 'Last action', 'G24': 'Winner quote', 'H24': 'Funded',
        'D25': 'Requested', 'D26': 'Without conversion',
        **_pass_result(first, 25), **_pass_result(second, 26), **_selected_results(),
    }


def interval_plan(
    case: CaliforniaFundingCase, tables: Mapping[str, int | float], *, budget: int = DEFAULT_BUDGET,
) -> CandidatePlan:
    """Compile an auditable worksheet search with at most the stated instructions per pass."""
    if type(budget) is not int or not 1 <= budget <= 512:
        raise ValueError('Choose 1 through 512 worksheet instructions per conversion pass.')
    _validate_case(case, tables, MAX_DRAW)
    inputs, binding = _case_context(case, tables, MAX_DRAW * 100)
    fraction = 2 + 4 * budget
    first = QuotePass(_FIRST, 2, budget, 1, fraction)
    second = QuotePass(_FIRST + budget, 2 + 2 * budget, budget, 0, fraction + 1)
    preceding = fraction + 2
    interval_cells = _regions()
    headers = ('Region', 'Low cent', 'High cent', 'Deferred split', 'Action',
               'Low margin', 'High margin', 'Margin upper bound', 'Incumbent quote')
    interval_cells.update({f'{column}{_FIRST-1}': label for column, label in zip('ABCDEFGHI', headers, strict=True)})
    quotes = _quote_headers()
    for pass_, ready in ((first, f'{_CHECK}$B$5'), (second, f'{_CHECK}$B$8')):
        controls, candidates = emit_interval_pass(pass_, ready, binding)
        interval_cells.update(controls)
        quotes.update(candidates)
    winner = f'{_CHECK}B9'
    amount = f'{_CHECK}B11'
    prior = f'IF(OR({winner}={fraction},{winner}={fraction+1}),{_CONTROL}N6,ROUND({amount}*100,0)-1)/100'
    mode = f'INDEX({_QUOTE}D$2:D{fraction+1},{winner}-1)'
    quotes.update(_quote_row(preceding, prior, mode, f'AND(ISNUMBER({winner}),{amount}>0)', binding))
    return {
        'order': [CHECK, 'Inputs', INTERVALS, QUOTES, 'Tax_Tables'],
        'cells': {CHECK: _receipt(first, second, preceding, tables, binding), 'Inputs': inputs,
                  INTERVALS: interval_cells, QUOTES: quotes, 'Tax_Tables': dict(tables)},
        'column_widths': {CHECK: (42, 26), 'Inputs': (42, 72), INTERVALS: (16,) * 14, QUOTES: (17,) * 36},
    }


def main() -> None:
    """Author a new comparison workbook from dated tables and fictional case inputs."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('case', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--budget', type=int, default=DEFAULT_BUDGET)
    args = parser.parse_args()
    if args.output.suffix.lower() != '.xlsx':
        parser.error('Save to a new macro-free .xlsx workbook.')
    author(interval_plan(read_case(args.case), read_tax_values(args.source), budget=args.budget), args.output)


if __name__ == '__main__':
    main()
