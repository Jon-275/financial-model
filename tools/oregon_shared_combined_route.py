"""Route one certified Oregon selection into the common cash projection."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial
from types import ModuleType
from typing import Literal
from openpyxl.utils.cell import coordinate_from_string
from openpyxl.workbook.workbook import Workbook

import oregon_combined_credit_bound as bound
import oregon_combined_credit_path as path
import oregon_combined_credit_quote as quote
import oregon_combined_credit_search as search
import oregon_shared_live_annual as live_annual
import oregon_shared_marketplace_cutoff as cutoff
import oregon_shared_wide_prefix as wide
from funding_search import ROWS, detail_address
from input_order import ENTRIES, SHEET as PLAN_INPUTS
from oregon_dated_settlement import Year
from oregon_shared_exhaustive_search import FIRST, LAST, _column
from state_catalog import (
    OREGON_SAMPLED_PERIODS,
    ORDERED_SHARED_COMBINED_CREDIT_SCHEMA, ORDERED_SHARED_CREDIT_CUTOFF_SCHEMA,
    ORDERED_SHARED_CREDIT_TRIAL_SCHEMA, ORDERED_SHARED_CREDIT_UPPER_SCHEMA,
    ORDERED_SHARED_OR_KS_LIVE_SCHEMA, ORDERED_SHARED_OR_KS_TRIAL_SCHEMA, ORDERED_OR_KS_MEDICARE_SCHEMAS,
    ORDERED_OREGON_SAMPLED_CPI_SCHEMA, ORDERED_OREGON_AUTOMATIC_CPI_SCHEMA, ORDERED_OREGON_COMMON_CPI_SCHEMA,
    ORDERED_OREGON_COMMON_MEDICARE_SCHEMA,
)

FIRST_YEAR, LAST_YEAR = 2027, 2028
FIRST_ROW = 6
LIVE_SCHEMAS = (ORDERED_SHARED_OR_KS_LIVE_SCHEMA, ORDERED_SHARED_OR_KS_TRIAL_SCHEMA, *ORDERED_OR_KS_MEDICARE_SCHEMAS,
                ORDERED_OREGON_SAMPLED_CPI_SCHEMA, ORDERED_OREGON_AUTOMATIC_CPI_SCHEMA,
                ORDERED_OREGON_COMMON_CPI_SCHEMA, ORDERED_OREGON_COMMON_MEDICARE_SCHEMA)
READY = f"EXACT('{bound.SHEET}'!$B$2,\"Current\")"
MEDICARE_STATUS = f"'{bound.SHEET}'!$B$3"
MEDICARE_ENABLED = f'EXACT({MEDICARE_STATUS},"Current")'
STATE = 'EXACT(Inputs!$B$136,"OR")'
# The older ordinary scope still validates account order, ages and withdrawals.
_ORDINARY_CELL = f"'{bound.SHEET}'!$B$4"
ORDINARY = f'AND(_xlfn.ISFORMULA({_ORDINARY_CELL}),ISLOGICAL({_ORDINARY_CELL}),{_ORDINARY_CELL})'
ACTIVE = f'AND({STATE},NOT({ORDINARY}))'
_CASH_TOLERANCE = '0.00000002'
_CASH = Callable[[str], str]
_EARLY_PREVIEWS = (ORDERED_SHARED_COMBINED_CREDIT_SCHEMA, ORDERED_SHARED_CREDIT_CUTOFF_SCHEMA)


def _schema_check(schema: str) -> str:
    """Check this exact ordered private workbook identity."""
    return f'AND(NOT(_xlfn.ISFORMULA(Risk_Data!$Z$2)),EXACT(Risk_Data!$Z$2,"{schema}"))'


def _ref(sheet: str, row: int) -> str:
    """Reference one signed or selected bank value."""
    return f"'{sheet}'!$B${row}"


def _matches(computed: str, confirmed: str) -> str:
    """Reconcile nominal $0.0001 values computed in a different operation order."""
    return f'AND(ISNUMBER({computed}),ISNUMBER({confirmed}),ABS({computed}-{confirmed})<={_CASH_TOLERANCE})'


@dataclass(frozen=True, slots=True)
class Selection:
    """Link a supported dated quote to the final common funding row."""

    year: int
    trial: bool = False
    period_enabled: str | None = None

    @property
    def sheet(self) -> str:
        """Name the internal bank associated with this exact calendar year."""
        return f'Oregon {"Trial" if self.trial else "Shared"} {self.year}'

    def value(self, row: int) -> str:
        """Address a bank output without changing the shared column geometry."""
        return _ref(self.sheet, row)

    def work(self, key: int) -> str:
        """Read an intermediate only from the certified candidate row."""
        column = _column(key)
        return f"INDEX('{self.sheet}'!${column}${FIRST}:${column}${LAST},{self.value(14)}-{FIRST}+1)"

    def ready(self) -> str:
        """Prove that a feasible or fully priced shortfall candidate was selected."""
        return f'ISNUMBER({self.value(14)})'

    def active(self) -> str:
        """Select the combined route only for a potentially eligible Oregon plan."""
        return f'AND({ACTIVE},{self.period_enabled})' if self.period_enabled else ACTIVE

    def fields(self) -> dict[str, str]:
        """Use the same certified tax, draws and margin in every common consumer."""
        return {
            'V': self.value(8), 'W': self.value(9), 'Y': '0',
            'AK': self.work(6), 'AM': self.work(38), 'AN': self.work(40),
            'AQ': f'MAX(0,{self.work(41)}-{self.work(40)})',
            'AS': self.work(45), 'AT': self.work(9), 'AV': self.value(10),
            'OregonDeduction': self.work(44), 'OregonFederal': self.work(43),
            'OregonSubtraction': self.work(42), 'OregonGross': self.work(46),
            'OregonExemption': self.work(47), 'AcaMagi': self.work(6),
            'PremiumCredit': self.value(11), 'FundingMargin': self.value(12),
        }


def select(
    model: ModuleType, year: Year, years: dict[int, Year], *,
    p: _CASH, prior: _CASH, cash: _CASH, health: _CASH, active: str,
    schema: str = ORDERED_SHARED_COMBINED_CREDIT_SCHEMA,
) -> Selection:
    """Build the certified selection from actual pre-selection annual inputs."""
    runtime = schema in LIVE_SCHEMAS
    selection = Selection(year.year, period_enabled=active if runtime else None)
    first = year.year == FIRST_YEAR
    quote_sheet = quote.SHEET if first else path.QUOTE
    search_sheet = search.SHEET if first else path.SEARCH

    def signed(row: int) -> str:
        """Read the current verified dated amount or household fact."""
        return live_annual.signed(year.year, row) if runtime else _ref(quote_sheet, row)

    expenses = signed(30) if runtime else _ref(search_sheet, 15)
    facts = {
        'year': p('B'), 'filing': p('F'), 'inflation_bps': f'ROUND(Inputs!$B$14*{quote.SCALE},0)' if not first else '0',
        'primary_age': p('C'), 'spouse_age': p('D'), 'owner': 'Inputs!$B$97',
        'ordinary': signed(22), 'primary_covered': health('U'), 'spouse_covered': health('V'),
        'premium': signed(28), 'benchmark': signed(29), 'expenses': expenses,
        'unpaid_expenses': cash('AR'), 'unpaid_tax': cash('F'), 'mandatory': p('T'),
        'ira': cash('I'), 'brokerage': cash('H'), 'basis': prior('BD'),
        'carry_verified': 'FALSE()' if first else Selection(FIRST_YEAR).ready(),
    }
    worksheet_checks = [
        ACTIVE, active, READY, _schema_check(schema),
        f'OR(EXACT({p("E")},"Bridge"),EXACT({p("E")},"Pre-Medicare"))',
        f'{cash("E")}=0', f'{cash("J")}=0',
        f'Asset_Allocation!$C$99=0', f'Asset_Allocation!$C$100=0',
        _matches(p('O'), signed(22)), _matches(cash('C'), signed(22)),
        _matches(f'({cash("D")}-{cash("AR")})', expenses),
        _matches(health('M'),signed(28)), _matches(health('N'),signed(29)),
    ]
    if not first:
        worksheet_checks.append(Selection(FIRST_YEAR).ready())
    model.put(selection.sheet, 'A1', f'Oregon {year.year} shared withdrawal check', 'report_title')
    source = 'Uses current Plan Inputs and State Details.' if runtime else 'Use the matching confirmed household and cash amounts.'
    model.put(selection.sheet, 'A2', source, 'report_caption')
    basis = ('Published 2027 federal schedule and 2027 indexed Oregon estimate' if first else
             '2028 forecast using prior-year inflation and the Oregon CPI assumption')
    model.put(selection.sheet, 'A3', basis, 'report_caption')
    model.put(selection.sheet, 'B13', f'=IFERROR(AND({",".join(worksheet_checks)}),FALSE())')
    model.MODULES.append(selection.sheet)
    cutoff_modes = (ORDERED_SHARED_CREDIT_CUTOFF_SCHEMA, ORDERED_SHARED_CREDIT_TRIAL_SCHEMA,
                    ORDERED_SHARED_CREDIT_UPPER_SCHEMA, *LIVE_SCHEMAS)
    compiler = (partial(cutoff.configure, include_upper=runtime or schema==ORDERED_SHARED_CREDIT_UPPER_SCHEMA,
                        guard_unavailable=schema==ORDERED_SHARED_CREDIT_TRIAL_SCHEMA, gate_unready=runtime)
                if schema in cutoff_modes else wide.configure)
    opening_spouse = live_annual.signed(FIRST_YEAR,19) if runtime else _ref(quote.SHEET,19)
    compiler(model,selection.sheet,year,years,live=facts.__getitem__,signed=signed,receipt_ready='$B$13',
             opening_spouse_age=None if first else opening_spouse)
    if schema in _EARLY_PREVIEWS:
        # These controls read the opening capacity or the quote inputs before a candidate exists.
        gate = READY if first else f'AND({READY},{prior_ready()})'
        for address, fallback in (('T2','""'), ('V2','""'), (f'C{wide.BROKER}','FALSE()')):
            if original := model.cells[selection.sheet].get(address):
                model.put(selection.sheet,address,f'=IF({gate},{original[1:]},{fallback})')
    return selection


def scope(model: ModuleType, ordinary_scope: str, *, schema: str = ORDERED_SHARED_COMBINED_CREDIT_SCHEMA) -> None:
    """Admit current raw combined facts before any annual formula is evaluated."""
    checks = []
    for row in (26,32,33):
        address = ENTRIES[f'D{row}']
        raw = bound._Field(PLAN_INPUTS,address,True).ref()
        checks.append(f'AND(NOT(ISBLANK({raw})),ISNUMBER({raw}),NOT(_xlfn.ISFORMULA({raw})),'
                      f'{raw}=0,Inputs!$B${row}=0)')
    model.put(bound.SHEET,'A4','No opening IRA or contributions','label')
    model.put(bound.SHEET,'B4',f'=IFERROR(AND({",".join(checks)}),FALSE())')
    model.put('Inputs', 'B147',
              f'=IFERROR(IF({ACTIVE},IF({_schema_check(schema)},IF({READY},"OK",\'{bound.SHEET}\'!$B$2),'
              f'"Restore the Oregon workbook version"),{ordinary_scope[1:]}),'
              '"Check Oregon combined-credit inputs")', 'note')


def settlement(model: ModuleType, baseline: ModuleType, *, schema: str | None = None) -> None:
    """Keep the common settlement coherent when any dated selection is withheld."""
    model.put('Cash_Flow','AX4','Oregon retirement-income credit','header')
    outputs = (
        ('Cash_Flow', ('C','M','N','O','P','Q','R','S','T','U','V','Y','Z','AC','AD','AE','AF','AG',
                       'AH','AI','AJ','AK','AL','AS','AT','AU','AV','AW')),
        ('Projection', ('M','Q','Z','BB','BC','BD','BE','BH','BJ','BN','BO','BR')),
    )
    early_preview = schema in _EARLY_PREVIEWS
    if early_preview:
        # These are closing amounts or calculations that need a settled withdrawal.
        # The Roth access inputs through T still have to be usable during selection.
        outputs += (
            ('Cash_Flow', ('W',)), ('Projection', ('BF','BI','BL','BM','CF')),
            ('Healthcare', ('S','AC','AD','AF')),
            ('Roth_Access', 'U V W X Y Z AA AB AC AD AE AF AG AH AI AJ AK AL AM AN AO AP'.split()),
        )
    for year in (FIRST_YEAR,LAST_YEAR):
        selection = Selection(year)
        row = FIRST_ROW + year - FIRST_YEAR
        valid = f'OR(NOT({ACTIVE}),{selection.ready()})'
        # These amounts depend on the chosen candidate and must not expose
        # zero or a partial ordinary ledger when a combined proof refuses.
        for sheet, columns in outputs:
            for column in columns:
                address = f'{column}{row}'
                original = model.cells[sheet].get(address) or baseline[sheet][address].value
                assert isinstance(original,str) and original.startswith('='), (sheet,address)
                expression = original[1:]
                if year == FIRST_YEAR and sheet == 'Projection' and column == 'BE':
                    closing = f'(ROUND({model.pj("BE",row-1)}*{quote.SCALE},0)-ROUND({selection.value(9)}*{quote.SCALE},0))/{quote.SCALE}'
                    expression = f'IF({ACTIVE},{closing},{expression})'
                model.put(sheet,address,f'=IF({valid},{expression},"")')
        check = f'AM{row}'
        old_check = model.cells['Cash_Flow'][check][1:]
        model.put('Cash_Flow',check,model.active(row,f'IF({valid},{old_check},"Review")'))
        model.put('Cash_Flow',f'AX{row}',f'=IF(AND({ACTIVE},{selection.ready()}),{selection.work(8)},"")','cents')
    if early_preview:
        _withhold_second_opening(model, baseline)
        gate_private_search(model)
        _withhold_preview_trial_selection(model)
    model.put('Risk_Trials','C7',base_only_capture(model.cells['Risk_Trials']['C7']))


def base_only_capture(original: str) -> str:
    """Withhold the combined-credit capture unless a separate trial verifier admits it."""
    return f'=IF({ACTIVE},0,{original[1:]})'


def prior_ready(year: int = FIRST_YEAR, *, trial: bool = False) -> str:
    """Keep other routes open and require a certified close for combined Oregon."""
    selection = Selection(year,trial=trial)
    sheet = 'Trial_Projection' if trial else 'Projection'
    row = FIRST_ROW + year - FIRST_YEAR
    return f'OR(NOT({ACTIVE}),AND({selection.ready()},ISNUMBER({sheet}!$BE${row})))'


def _withhold_second_opening(model: ModuleType, baseline: ModuleType) -> None:
    """Stop opening arithmetic when the prior certified closing balance is absent."""
    prior = prior_ready()
    row = FIRST_ROW + 1
    for sheet, columns in (
        ('Cash_Flow', ('J','K','AA')),
        ('Projection', ('U','X','AC','AF')),
        ('Roth_Access', 'DEFGHIJKLMNOPQRST'),
    ):
        for column in columns:
            address = f'{column}{row}'
            original = model.cells[sheet].get(address) or baseline[sheet][address].value
            assert isinstance(original,str) and original.startswith('='), (sheet,address)
            model.put(sheet,address,f'=IF({prior},{original[1:]},"")')


def gate_private_search(model: ModuleType) -> None:
    """Keep unsigned or unrolled auxiliary search banks dormant."""
    for sheet, ready in (
        (search.BANK,READY),
        (path.BANK,f'AND({READY},OR(EXACT(\'{path.settlement.SHEET}\'!$B$5,"Funded"),'
                   f'EXACT(\'{path.settlement.SHEET}\'!$B$5,"Unfunded")))'),
    ):
        for address, original in tuple(model.cells[sheet].items()):
            if isinstance(original,str) and original.startswith('='):
                model.put(sheet,address,f'=IF({ready},{original[1:]},"")')


def _withhold_preview_trial_selection(model: ModuleType) -> None:
    """Do not feed an annual selected request into the disabled trial grid."""
    sheet = 'Trial_Funding_Calc'
    for row in (FIRST_ROW, FIRST_ROW+1):
        final = model.group(row) + ROWS - 1
        for column in 'ABCD':
            address = detail_address(f'{column}{final}')
            original = model.cells[sheet][address]
            model.put(sheet,address,f'=IF({ACTIVE},"",{original[1:]})')


def editor_status(model: ModuleType, *, medicare: bool = False, extended: bool = False,
                  allow_marketplace_only: bool = False) -> None:
    """Explain a failed selected year without revealing an ordinary estimate."""
    original = model.cells[PLAN_INPUTS]['A3'][1:]
    ready = (f'OR(NOT({live_annual.CONTINUATION}),{MEDICARE_ENABLED})'
             if allow_marketplace_only else MEDICARE_ENABLED)
    status = f'IF({ready},{original},"2029: "&{MEDICARE_STATUS})' if medicare else original
    for year in (LAST_YEAR,FIRST_YEAR):
        selection = Selection(year)
        status = f'IF({selection.ready()},{status},"{year}: "&{selection.value(6)})'
    periods = 4 if medicare else 3
    first = 3 if allow_marketplace_only else 4
    on_scope = (f'AND(Inputs!$B$70>={first},Inputs!$B$70<={OREGON_SAMPLED_PERIODS})'
                if extended else f'Inputs!$B$70={periods}')
    model.put(PLAN_INPUTS,'A3',f'=IF(AND({ACTIVE},{on_scope}),{status},{original})')


def withhold_incomplete(
    model: ModuleType, baseline: Workbook, *, scope: Literal['annual', 'historical', 'live trial'] = 'historical',
    medicare_ready: str | None = None,
    later_medicare: Mapping[int, tuple[str, str]] | None = None,
) -> None:
    """Stop unaudited downstream stages before they can consume missing amounts."""
    outputs = {
        'Cash_Flow': 'C M N O P Q R S T U V W Y Z AC AD AE AF AG AH AI AJ AK AL AS AT AU AV AW',
        'Projection': 'M Q Z BB BC BD BE BF BH BI BJ BL BM BN BO BQ BR BS CE CF CI CJ',
        'Roth_Access': 'U V W X Y Z AA AB AC AD AE AF AG AH AI AJ AK AL AM AN AO AP',
        'Healthcare': 'S AC AD AF',
        'Checks': 'C D E F G H K L M N O P Q R S T U V W X Y',
    }
    closing_outputs = {'Projection': ('BH','BI','BJ','BN','BQ','BS'), 'Checks': ('O','X','Y')}
    stages = {'annual': (False,), 'historical': (False, True), 'live trial': (True,)}
    for trial in stages[scope]:
        combined_prefix = 'Trial_' if trial else ''
        previous = prior_ready(trial=trial)
        periods = [(6,Selection(FIRST_YEAR,trial=trial).ready(),None), (7,Selection(LAST_YEAR,trial=trial).ready(),previous)]
        if medicare_ready is not None:
            periods.append((8,medicare_ready,prior_ready(LAST_YEAR,trial=trial)))
        if later_medicare is not None:
            periods.extend((row, *gates) for row, gates in later_medicare.items())
        for name, fields in outputs.items():
            sheet = combined_prefix + name
            for row, ready, preceding in periods:
                authored = model.cells[sheet]
                existing = ({cell.coordinate:cell.value for items in baseline[sheet].iter_rows(min_row=row,max_row=row)
                             for cell in items if cell.value is not None} if sheet in baseline.sheetnames else {})
                dated = {address:value for address,value in (existing|authored).items()
                         if coordinate_from_string(address)[1] == row
                         and isinstance(value,str) and value.startswith('=')}
                current = f'OR(NOT({ACTIVE}),{ready})'
                for address, original in dated.items():
                    column = coordinate_from_string(address)[0]
                    guard = current if column in fields.split() else None
                    if scope == 'live trial' and row == FIRST_ROW and column in closing_outputs.get(name, ()):
                        guard = previous
                    if preceding is not None:
                        guard = preceding if guard is None else f'AND({preceding},{guard})'
                    if guard is not None:
                        model.put(sheet,address,f'=IF({guard},{original[1:]},"")')
            if name == 'Cash_Flow' and trial and scope == 'historical':
                for row, year in ((6,FIRST_YEAR),(7,LAST_YEAR)):
                    check = f'AM{row}'
                    original = model.cells[sheet][check][1:]
                    ready = Selection(year,trial=True).ready()
                    model.put(sheet,check,f'=IF(OR(NOT({ACTIVE}),{ready}),{original},"Review")')
    if scope != 'live trial':
        for address in ('B41','B47'):
            metrics = model.cells['Planning Metrics']
            model.put('Planning Metrics',address,
                      f'=IF(OR(NOT({ACTIVE}),Report_Data!$Q$2>0),{metrics[address][1:]},"")')
    if scope == 'historical':
        for address in ('AH8','AI8'):
            market = model.cells['Market_Paths']
            model.put('Market_Paths',address,
                      f'=IF(AND({prior_ready()},{prior_ready(trial=True)}),{market[address][1:]},"")')


def settle_medicare(
    model: ModuleType, baseline: Workbook, *, status: str, credit: str, joint_medicare: bool = False,
    later_medicare: Mapping[int, tuple[str, str]] | None = None, allow_marketplace_only: bool = False,
) -> None:
    """Admit only actual Medicare cash after both earlier plans have closed."""
    previous = prior_ready(LAST_YEAR)
    spouse = 'Healthcare!$X$8=0'
    if joint_medicare:
        spouse = f'IF(EXACT(Inputs!$B$137,"Joint"),AND(Healthcare!$X$8=1,EXACT(Healthcare!$E$8,"Medicare")),{spouse})'
    clinical = ('AND(Healthcare!$A$8=2029,EXACT(Healthcare!$D$8,"Medicare"),Healthcare!$W$8=1,'
                f'{spouse},COUNT(Healthcare!$L$8:$P$8)=5,'
                'Healthcare!$M$8=0,Healthcare!$N$8=0,Healthcare!$O$8=0,Healthcare!$P$8>0)')
    model.put(bound.SHEET,'A3','2029 Medicare year','label')
    continuing = f'AND({ACTIVE},{live_annual.CONTINUATION})' if allow_marketplace_only else ACTIVE
    model.put(bound.SHEET,'B3',f'=IF({continuing},IF({previous},IF({clinical},'
              'IF(Healthcare!$L$8=0,"Current","Review the Medicare surcharge"),'
              '"Confirm 2029 Medicare without Marketplace coverage"),"Close both earlier Oregon years"),"")')
    priced = f'AND({MEDICARE_ENABLED},OR(EXACT({status},"Funded"),EXACT({status},"Unfunded")))'
    valid = f'OR(NOT({ACTIVE}),{priced})'
    reconciliation = model.cells['Cash_Flow']['AM8'][1:]
    model.put('Cash_Flow','AM8',model.active(8,f'IF({valid},{reconciliation},"Review")'))
    model.put('Cash_Flow','AX8',f'=IF(AND({ACTIVE},{priced}),{credit},"")','cents')
    withhold_incomplete(model, baseline, scope='annual', medicare_ready=priced, later_medicare=later_medicare)
