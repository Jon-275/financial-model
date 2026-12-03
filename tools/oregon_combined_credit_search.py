"""Author the bounded automatic funding search for the combined Oregon quote."""

from collections.abc import Callable
import re
from types import ModuleType

from openpyxl.utils.cell import absolute_coordinate, get_column_letter

import oregon_combined_credit_quote as quote
from oregon_dated_settlement import Year
from published_tax import SCALARS
from risk_engine.oregon_marketplace import _PUBLISHED_BANDS, _PUBLISHED_GUIDELINE
from risk_engine.oregon_tax import _federal_agi_boundaries


SHEET = 'Oregon Funding Search'
BANK = 'Oregon Funding Calc'
SCHEMA = 'oregon-combined-credit-funding-v1'
INPUTS = {
    'B14': 'Cash income before account draws', 'B15': 'Spending including paid premiums',
    'B16': 'Opening unpaid tax', 'B17': 'Brokerage cash held at cost',
    'B18': 'Available qualifying IRA balance', 'B19': 'Required IRA withdrawal',
}
SETTLEMENT_INPUTS = {'B20': 'Opening unpaid expenses', 'B21': 'Full opening qualifying IRA balance'}
SCALE = quote.SCALE
CENT = SCALE // 100
MAX_UNITS = quote.MAX_AMOUNT * SCALE
# The prior settlement exposes exact closing brokerage units only when proved.
EXACT_CARRY_UNITS = 'E10'
# The bounded formulas use fewer than 100 binary64 operations on dollar
# amounts below $10 million. This envelope exceeds accumulated rounding
# noise and is much smaller than the minimum margin rise per active cent.
EPSILON = '0.00001'
SEARCH_STEPS = 30
_QUOTE_ADDRESS = re.compile(r'(?<![A-Z0-9$!])B(\d+)\b')


def _adapt(formula: str, resolves: Callable[[int], str]) -> str:
    """Map the quote template's B-column references to the search bank."""
    return _QUOTE_ADDRESS.sub(lambda match: resolves(int(match[1])), formula)


class _Bank:
    """Write search ranges and price every evaluated rank from the common quote."""

    def __init__(self, model: ModuleType, years: dict[int, Year], *,
                 sheet: str, bank: str, quote_sheet: str, prior: str | None) -> None:
        """Pin the quote program and reserve the top rows for search controls."""
        self.model = model
        self.sheet, self.bank, self.quote_sheet, self.prior = sheet, bank, quote_sheet, prior
        self.precision_checks: list[str] = []
        self.program = {row: formula for row, (_, formula) in quote.formulas(years).items() if row != 49}
        self.columns = {row: get_column_letter(index) for index, row in enumerate(self.program, 5)}
        self.next_row = 60

    def put(self, address: str, formula: str) -> str:
        """Expose one formula and return its written coordinate."""
        self.model.put(self.bank, address, f'={formula}')
        return address

    def quoted(self, row: int) -> str:
        """Read one dated quote input."""
        return f"'{self.quote_sheet}'!$B${row}"

    def cash(self, address: str) -> str:
        """Read one input in the dated cash editor."""
        return f"'{self.sheet}'!{address}"

    def fields(self, row: int) -> dict[int, str]:
        """Bind the per-candidate quote outputs on a bank row."""
        return {key: f'{column}{row}' for key, column in self.columns.items()}

    def price(self, request: str, enabled: str, *, worksheet_row: int | None = None) -> int:
        """Allocate a row and quote actual account draws at the requested amount."""
        if worksheet_row is None:
            worksheet_row = self.next_row
            self.next_row += 1
        row = worksheet_row
        fields = self.fields(row)

        def resolve(key: int) -> str:
            """Use the simulated IRA amount and otherwise retain the shared facts."""
            if key == 23:
                return f'C{row}/{SCALE}'
            return fields.get(key, self.quoted(key))

        def cell(column: str, formula: str) -> None:
            """Do not calculate unneeded banks or expose partial figures."""
            self.put(f'{column}{row}', f'IF({enabled},{formula},"")')

        cell('A', request)
        cell('B', f'MIN($B$5,MAX(0,A{row}-$B$7))')
        traditional = f'MIN($B$6,MAX($B$7,A{row}-B{row}))'
        if self.prior:
            traditional = f'IF(A{row}>=$B$9,$B$6,IF(A{row}<=$B$7+$B$5,$B$7,{traditional}))'
        cell('C', traditional)
        cell('D', f'($B$8+B{row}+C{row})/{SCALE}+{fields[7]}-{fields[11]}')
        for key, formula in self.program.items():
            cell(self.columns[key], f'$B$3+C{row}' if self.prior and key == 34 else _adapt(formula, resolve))
        return row

    def bisect(self, low: str, high: str, enabled: str,
               predicate: Callable[[int], str]) -> tuple[str, str]:
        """Use at most 30 steps on a cent interval of at most one billion ranks."""
        for _ in range(SEARCH_STEPS):
            row = self.next_row
            left = self.put(f'AA{row}', f'IF({enabled},{low},"")')
            right = self.put(f'AB{row}', f'IF({enabled},{high},"")')
            middle = self.put(f'AC{row}', f'IF({enabled},INT(({left}+{right})/2),"")')
            self.price(f'{middle}*{CENT}', f'AND({enabled},{left}<{right})')
            first = predicate(row)
            low = self.put(f'AD{row}', f'IF({enabled},IF({left}={right},{left},IF({first},{left},{middle}+1)),"")')
            high = self.put(f'AE{row}', f'IF({enabled},IF({left}={right},{right},IF({first},{middle},{right})),"")')
        return low, high


def _jumps(bank: _Bank, years: dict[int, Year], joint: str) -> list[str]:
    """Return the exact first cent in each new ACA or Oregon tax regime."""
    def rank(numerator: str, denominator: int, *, strict: bool = False) -> str:
        """Clip a rational income crossing into the whole-cent request range."""
        crossing = f'({numerator})/{denominator}'
        if bank.prior:
            cell = bank.put(f'P{len(bank.precision_checks)+1}', crossing)
            # A discontinuity can change a cent interval only while the IRA
            # can add income. Else it is outside the actual draw trajectory.
            relevant = f'AND($B$4,$B$6>$B$7,{cell}>=($B$5+$B$7)/{CENT}-{EPSILON}*100,' \
                       f'{cell}<=$B$9/{CENT}+{EPSILON}*100)'
            bank.precision_checks.append(f'IF({relevant},ABS({cell}-ROUND({cell},0))>2*{EPSILON}*100,TRUE())')
            crossing = cell
        first = f'INT({crossing})+1' if strict else f'-INT(-({crossing}))'
        return f'MAX(0,MIN($B$10,{first}))'

    def dollars(edge: str, *, strict: bool = False) -> str:
        """Translate an integer-dollar AGI edge after at-cost brokerage."""
        return rank(f'({edge})*{SCALE}+$B$5-$B$3', CENT, strict=strict)

    aca = [rank(f'{ratio}*$B$11+100*($B$5-$B$3)', 100*CENT, strict=ratio == 400)
           for ratio in (100, *(round(end*100) for _, end, _, _ in _PUBLISHED_BANDS))]
    single_exempt, single_caps = _federal_agi_boundaries(False)
    joint_exempt, joint_caps = _federal_agi_boundaries(True)
    tax = [dollars(f'IF({joint},{joint_exempt},{single_exempt})', strict=True)]
    tax.extend(dollars(f'IF({joint},{j},{s})') for j, s in zip(joint_caps, single_caps, strict=True))
    early = [dollars(f'$B$12+{_chart_edge(bank, years, joint, index)}', strict=True) for index in (0, 1)]
    upper = _upper_chart(bank, years, joint)
    return ['0', *aca, *tax, *early, upper, '$B$10']


def _chart_edge(bank: _Bank, years: dict[int, Year], joint: str, index: int) -> str:
    """Read the inclusive chart threshold for the selected filing and year."""
    single = _adapt(quote.dated_formula(years, f'A{21+index}'), bank.quoted)
    married = _adapt(quote.dated_formula(years, f'A{27+index}'), bank.quoted)
    return f'IF({joint},{married},{single})'


def _upper_chart(bank: _Bank, years: dict[int, Year], joint: str) -> str:
    """Find and certify both sides of the upper Oregon taxable-income jump."""
    edge = _chart_edge(bank, years, joint, 2)
    bank.put('B13', edge)
    ready = '$B$2="OK"'

    def exceeds(row: int) -> str:
        """Use the integer chart comparison when the statutory cap is binding."""
        fields = bank.fields(row)
        return (f'IF({fields[43]}-{fields[42]}>{EPSILON},'
                f'{fields[34]}>($B$12+$B$13+{fields[42]})*{SCALE},'
                f'NOT(GESTEP($B$13,{fields[45]})))')

    result, _ = bank.bisect('0', '$B$10', ready, exceeds)
    low = bank.price(f'MAX(0,{result}-1)*{CENT}', ready)
    high = bank.price(f'MIN($B$10-1,{result})*{CENT}', ready)

    def certified(row: int) -> str:
        """Reject near-equality unless an exact cap or ordinary-income bound settles it."""
        fields = bank.fields(row)
        below = f'{fields[34]}<=($B$12+$B$13)*{SCALE}'
        capped = f'{fields[43]}-{fields[42]}>{EPSILON}'
        if bank.prior:
            exact = f'OR(NOT($B$4),C{row}=$B$7,C{row}=$B$6)'
            below = f'AND({below},OR({exact},($B$12+$B$13)*{SCALE}-{fields[34]}>{EPSILON}*{SCALE}))'
            cap_gap = f'ABS({fields[34]}-($B$12+$B$13+{fields[42]})*{SCALE})'
            capped = f'AND({capped},OR({exact},{cap_gap}>{EPSILON}*{SCALE}))'
        return f'OR({below},{capped},ABS({fields[45]}-$B$13)>{EPSILON})'

    bank.put('B14', f'IF({ready},AND({certified(low)},{certified(high)}),FALSE())')
    return result


def _interval(bank: _Bank, low: str, high: str) -> tuple[int, str]:
    """Return a certified funded-first cent or the highest-margin cent of a continuous interval."""
    live = f'AND($B$2="OK",$B$14,{low}<={high})'
    endpoint = bank.price(f'({high})*{CENT}', live)
    funded = f'IF({live},GESTEP(D{endpoint},{EPSILON}),FALSE())'
    start, _ = bank.bisect(low, high, funded, lambda row: f'GESTEP(D{row},0)')
    selected = bank.price(f'IF({funded},{start},{high})*{CENT}', live)
    prior = bank.price(f'(A{selected}/{CENT}-1)*{CENT}', f'AND({funded},A{selected}>{low}*{CENT})')
    certified = (f'IF({live},AND(ABS(D{endpoint})>{EPSILON},'
                 f'IF({funded},D{selected}>{EPSILON},D{selected}<-{EPSILON}),'
                 f'IF(AND({funded},A{selected}>{low}*{CENT}),D{prior}<-{EPSILON},TRUE())),TRUE())')
    return selected, certified


def _configure_controls(bank: _Bank, years: dict[int, Year], joint: str, *, settlement: bool = False,
                        live_spending: bool = False) -> None:
    """Bind exact balances and establish that each chart predicate crosses only once."""
    bank.put('B3', f'ROUND({bank.quoted(22)}*{SCALE},0)')
    brokerage = f'ROUND({bank.cash("$B$17")}*{SCALE},0)'
    traditional = f'ROUND({bank.cash("$B$18")}*{SCALE},0)'
    if bank.prior:
        # Only a prior integer proof can bypass the positive-carry guard.
        # Integer inputs keep every rank numerator below 2^53. Nonintegral
        # crossings are at least 1/(100*CENT) from the nearest integer rank.
        exact_carry = f"'{bank.prior}'!{absolute_coordinate(EXACT_CARRY_UNITS)}"
        bank.put('B20', f'AND(_xlfn.ISFORMULA({exact_carry}),ISNUMBER({exact_carry}))')
        bank.put('B4', f"AND('{bank.prior}'!$B$24>0,NOT(B20))")
        brokerage = f'IF(B20,{exact_carry},IF(B4,{bank.cash("$B$17")}*{SCALE},{brokerage}))'
        traditional = f'MIN({traditional},ROUND({bank.cash("$B$21")}*{SCALE},0))'
    bank.put('B5', brokerage)
    bank.put('B6', traditional)
    bank.put('B7', f'ROUND({bank.cash("$B$19")}*{SCALE},0)')
    cash_rows = (14, 15, 16, 20) if settlement else (14, 15, 16)
    net = '-'.join(f'ROUND({bank.cash(f"$B${row}")}*{SCALE},0)' for row in cash_rows)
    if bank.prior:
        net = (f'ROUND({bank.cash("$B$14")}*{SCALE},0)-ROUND({bank.cash("$B$15")}*{SCALE},0)'
               f'-({bank.cash("$B$16")}+{bank.cash("$B$20")})*{SCALE}')
    bank.put('B8', net)
    bank.put('B9', 'B5+B6')
    bank.put('B10', f'INT(B9/{CENT})+1')
    bank.put('B11', f'IF({joint},{_PUBLISHED_GUIDELINE["MFJ"]},{_PUBLISHED_GUIDELINE["Single"]})*({SCALE}+{bank.quoted(17)})')
    bank.put('B12', _adapt(bank.program[44], bank.quoted))
    facts = ','.join(quote._money(bank.cash(address), linked=live_spending and address == 'B15') for address in INPUTS)
    if settlement:
        opening_ira = bank.cash('$B$21')
        current_expenses = bank.cash('$B$15')
        facts += (f',{quote._money(bank.cash("$B$20"))},{quote._money(opening_ira)},'
                  f'B6<=ROUND({opening_ira}*{SCALE},0),'
                  f'ROUND({current_expenses}*{SCALE},0)>=ROUND({bank.quoted(28)}*{SCALE},0)')
    if bank.prior:
        literal_cash = ('B14', 'B15', 'B18', 'B19')
        carried_cash = (bank.cash(address) for address in ('B16', 'B17', 'B20', 'B21'))
        facts = ','.join([*(quote._money(bank.cash(address), linked=live_spending and address == 'B15')
                            for address in literal_cash),
                          *(f'AND(ISNUMBER({address}),{address}>=0,{address}<={quote.MAX_AMOUNT})'
                            for address in carried_cash),
                          f'ROUND({current_expenses}*{SCALE},0)>=ROUND({bank.quoted(28)}*{SCALE},0)'])
    liquidity = f'AND({facts},B7<=B6,B3+B9<={MAX_UNITS})'
    # Below the second chart root target, ordinary and tentative federal tax
    # are both zero. Above either low root, federal tax rises more slowly than
    # AGI, so even losing all ACA cannot recross. The upper chart is beyond
    # the last ACA-covered AGI and uses the ordinary monotone predicate.
    lower = _chart_edge(bank, years, joint, 1)
    upper = _chart_edge(bank, years, joint, 2)
    lowest_federal_deduction = f'IF({joint},{SCALARS[231][1]},{SCALARS[232][1]})'
    lowest_amt_exemption = f'IF({joint},{SCALARS[235][1]},{SCALARS[236][1]})'
    proof = f'AND(B12+{lower}<=MIN({lowest_federal_deduction},{lowest_amt_exemption}),4*B11<(B12+{upper})*{SCALE})'
    status = (f'IF({bank.quoted(5)}<>"OK",{bank.quoted(5)},IF(NOT({liquidity}),'
              f'"Check the exact cash and account amounts",IF({proof},"OK","Oregon chart scope is unverified")))')
    if bank.prior:
        prior_status = f"'{bank.prior}'!$B$5"
        status = f'IF(OR({prior_status}="Funded",{prior_status}="Unfunded"),{status},"Settle 2027 before using 2028")'
    bank.put('B2', f'IFERROR({status},"Check the funding facts")')


def _choose(bank: _Bank, selected: list[int], certificates: list[str]) -> None:
    """Select the earliest funded request or earliest unambiguous highest margin."""
    for index, row in enumerate(selected, 1):
        bank.put(f'M{index}', f'IF(ISNUMBER(D{row}),D{row},"")')
        bank.put(f'N{index}', f'IF(AND(ISNUMBER(D{row}),D{row}>{EPSILON}),A{row},"")')
    margins = f'M1:M{len(selected)}'
    funded = f'N1:N{len(selected)}'
    bank.put('B16', f'COUNT({funded})>0')
    bank.put('B17', f'MAX({margins})')
    best = ','.join(f'IF(AND(ISNUMBER(D{row}),D{row}=B17),A{row},{MAX_UNITS+1})' for row in selected)
    bank.put('B18', f'IF(B16,MIN({funded}),MIN({best}))')
    comparable = ','.join(f'IF(AND(ISNUMBER(D{row}),D{row}>=B17-2*{EPSILON}),'
                          f'MAX(B7,A{row})=MAX(B7,B18),TRUE())' for row in selected)
    status = (f'IF(AND(B14,{",".join(certificates)},IF(B16,TRUE(),AND({comparable}))),'
              'IF(B16,"Funded","Unfunded"),"Funding comparison is too close to certify")')
    if bank.prior:
        status = f'IF(B15,{status},"Opening carry is too close to a funding boundary")'
    bank.put('B19', f'IFERROR(IF(B2<>"OK",B2,{status}),"Check the funding calculation")')


def configure(model: ModuleType, years: dict[int, Year], *, settlement: bool = False,
              sheet: str = SHEET, bank_name: str = BANK, quote_sheet: str = quote.SHEET,
              prior: str | None = None, live_spending: bool = False) -> None:
    """Add the automatic search, auditable probe bank and selected quote."""
    if prior and not settlement:
        raise ValueError('Carrying a prior Oregon cash ledger requires settlement mode.')
    model.MODULES.extend((sheet, bank_name))
    bank = _Bank(model, years, sheet=sheet, bank=bank_name, quote_sheet=quote_sheet, prior=prior)
    joint = f'EXACT({bank.quoted(16)},"Joint")'
    _configure_controls(bank, years, joint, settlement=settlement, live_spending=live_spending)
    points = _jumps(bank, years, joint)
    if prior:
        endpoint_checks = [f'ABS(({end})/{CENT}-ROUND(({end})/{CENT},0))>2*{EPSILON}*100'
                           for end in ('$B$5+$B$7', '$B$9')]
        bank.put('B15', f'OR(NOT($B$4),AND({",".join(endpoint_checks+bank.precision_checks)}))')
    # Duplicated thresholds produce empty intervals. Using first new ranks
    # makes the last cent on the old side enter a different cash comparison.
    for index, point in enumerate(points, 1):
        bank.put(f'L{index}', point)
        bank.put(f'K{index}', f'SMALL($L$1:$L${len(points)},{index})')
    selected = []
    certificates = []
    for index in range(1, len(points)):
        row, proof = _interval(bank, f'K{index}', f'K{index+1}-1')
        selected.append(row)
        certificates.append(proof)
    for request in ('0', '$B$7', '$B$7+$B$5', '$B$9'):
        row = bank.price(request, 'AND($B$2="OK",$B$14)')
        selected.append(row)
        certificates.append(f'ABS(D{row})>{EPSILON}')
    _choose(bank, selected, certificates)
    picked = bank.price('$B$18', 'OR($B$19="Funded",$B$19="Unfunded")')

    def put(address: str, value: str, style: str = 'report_caption') -> None:
        """Write the search result or a literal cash field."""
        model.put(sheet, address, value, style)

    put('A1', 'Fund a year with both Oregon credits', 'report_title')
    put('A2', 'Enter the household on Oregon Credit Quote and the cash facts below. Inspect that quote for the selected draw.')
    put('A4', 'Certified funding result', 'detail_band')
    bank_ref = f"'{bank_name}'!"
    for row, label, expression in (
        (5, 'Readiness', f'{bank_ref}B19'), (6, 'Selected request', f'{bank_ref}A{picked}/{SCALE}'),
        (7, 'Brokerage withdrawal', f'{bank_ref}B{picked}/{SCALE}'), (8, 'IRA withdrawal', f'{bank_ref}C{picked}/{SCALE}'),
        (9, 'Cash after spending and tax', f'{bank_ref}D{picked}'),
        (10, 'Unpaid spending and tax', f'MAX(0,-{bank_ref}D{picked})'),
    ):
        put(f'A{row}', label, 'label')
        if row == 5:
            put('B5', f'={expression}')
        else:
            put(f'B{row}', f'=IF(OR(B5="Funded",B5="Unfunded"),{expression},"")', 'quote_amount')
    put('A13', 'Cash and account facts', 'detail_band')
    for address, label in INPUTS.items():
        put('A' + address[1:], label, 'label')
        put(address, '', 'quote_amount_input')
    if settlement:
        put('A15', 'Current expenses including premiums', 'label')
        for address, label in SETTLEMENT_INPUTS.items():
            put('A' + address[1:], label, 'label')
            put(address, '', 'quote_amount_input')
        put('C20', 'Enter 0 when there are no expenses carried from last year.')
        put('C21', 'Include IRA money that cannot be withdrawn this year.')
    if prior:
        for opening, closing in ((16, 22), (17, 32), (20, 23), (21, 35)):
            value = f"'{prior}'!$B${closing}"
            put(f'B{opening}', f'=IF(ISNUMBER({value}),{value},"")', 'settlement_amount')
            put(f'C{opening}', 'Carried from the 2027 settlement.')
        put('A18', '2028 IRA access limit', 'label')
        put('C18', 'Enter the limit. The search uses at most the carried opening balance.')
        picked_agi = bank.fields(picked)[34]
        put('E8', f'=IF(ISNUMBER(B8),{bank_ref}{picked_agi},"")')
    put('C14', 'Enter amounts in dollars to four decimal places.')
    put('C17', 'Enter at-cost brokerage cash only.')
    put('C19', 'Enter 0 when no IRA distribution is required.')
    model.put('Risk_Data', 'Z2', SCHEMA, 'note')
    model.put('README', 'B15', 'Open Oregon Funding Search and Oregon Credit Quote for the combined estimate.', 'report_caption')
