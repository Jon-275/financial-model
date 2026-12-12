"""Shared tax expressions for annual funding and conversion comparisons.

The compiler assigns result columns; this policy only consumes named references.
It models ordinary W-2 wages, proportional long-term sales, qualified dividends,
the standard deduction, and MFJ/single filing. Unsupported tax features are not
implicitly added to a scenario. See the accompanying tax policy notes.
"""

from collections.abc import Callable
from dataclasses import dataclass

from openpyxl.utils.cell import absolute_coordinate

from input_validation import WORKBOOK_HOUSEHOLD_PROFILE_ROW
import kansas_state_quote
import missouri_state_quote
import oregon_shared_quote
import oregon_state_quote
import published_tax
import state_catalog
import state_filing
import state_quote_slots
import state_rules
import state_tax_table
from filing_risk_identity import WORKBOOK_FILING_SCHEMA_CELL, WORKBOOK_FILING_SCHEMA_LABEL, WORKBOOK_FILING_SCHEMA_LABEL_CELL
from risk_engine.kansas_tax import (
    KANSAS_JOINT_AMOUNTS, KANSAS_LOWER_RATE, KANSAS_SINGLE_AMOUNTS, KANSAS_UPPER_RATE,
)
from state_policy import (
    CALIFORNIA_POLICY, KANSAS_CANDIDATE_POLICY, KANSAS_PLANNING_POLICY, MISSOURI_POLICY,
    WORKBOOK_CA_POLICY_VERSION_CELL, WORKBOOK_JURISDICTION_ERROR,
    FLORIDA_POLICY, MULTI_STATE_WORKBOOK_SCHEMA, WORKBOOK_FLORIDA_POLICY_VERSION_CELL,
    WORKBOOK_FLORIDA_POLICY_VERSION_LABEL,
    WORKBOOK_JURISDICTION_LABEL, WORKBOOK_JURISDICTION_NOTE, WORKBOOK_JURISDICTION_ROW, WORKBOOK_STATE_POLICY_SCHEMA,
    WORKBOOK_STATE_POLICY_SCHEMA_CELL, WORKBOOK_STATE_POLICY_SELECTION, WORKBOOK_STATE_POLICY_SELECTOR_FORMULA,
    WORKBOOK_STATE_POLICY_TABLE_LABELS,
)

EXTRA_HEADERS = {
    "FedCapitalIncome": "Federal capital income in AGI",
    "ClosingFedLoss": "Federal capital loss carryforward",
    "CaCapitalIncome": "California capital income in AGI",
    "ClosingCaLoss": "California capital loss carryforward",
    "AmtTaxable": "AMT taxable after exemption",
    "AmtPreferential": "AMT income eligible for gain rates",
    "AmtTentative": "Tentative minimum tax",
    "CaAgi": "State adjusted gross income",
    "CaExemptionCredit": "State exemption credit",
    # The state return's steps, the same columns for every state; append new keys, never insert.
    "StateDeduction": "State deduction",
    "FederalTaxSubtraction": "State federal tax subtraction",
    "TaxBeforeCredit": "State tax before credit",
}

# The selected candidate's amounts posted on Projection. The state return steps stay on
# the funding sheets; every extra key is posted or named here, so none is dropped silently.
PROJECTION_EXTRA = {'FedCapitalIncome': 'BV', 'ClosingFedLoss': 'BW', 'CaCapitalIncome': 'BX',
                    'ClosingCaLoss': 'BY', 'AmtTaxable': 'BZ', 'AmtPreferential': 'CA',
                    'AmtTentative': 'CB', 'CaAgi': 'CC', 'CaExemptionCredit': 'CD'}
CANDIDATE_ONLY = ('StateDeduction', 'FederalTaxSubtraction', 'TaxBeforeCredit')
if set(PROJECTION_EXTRA) | set(CANDIDATE_ONLY) != set(EXTRA_HEADERS) or set(PROJECTION_EXTRA) & set(CANDIDATE_ONLY):
    raise ValueError('Every extra candidate key is posted on Projection or named as candidate only.')
# A quote that reads the shared state tax table also writes the primary owner's share of
# state taxable income in its own column, since the tax before credit reads it many times.
TABLE_HEADERS = {'StateOwnerShare': "Primary owner's share of state taxable income (%)"}
KANSAS_CANDIDATE_HEADERS = {
    'KansasAgi': 'Kansas adjusted gross income',
    'KansasStandardDeduction': 'Kansas standard deduction',
    'KansasPersonalExemption': 'Kansas personal exemption',
    'KansasTaxable': 'Kansas taxable income',
    'KansasIncomeTax': 'Kansas income tax',
}
KANSAS_CHECK_CELL = '$AX$1'
KANSAS_READY = 'Kansas case ready'
KANSAS_NEEDS_FACTS = 'Check Kansas year, policy and income facts'


@dataclass(frozen=True, slots=True)
class KansasWorksheetInputs:
    """Resolve the required Kansas evidence inputs to worksheet addresses."""

    jurisdiction: str
    policy_version: str
    full_year_residence: str
    standard_deduction: str
    matching_capital_basis: str
    supported_items: str
    exempt_retirement: str
    us_obligation_interest: str
    non_kansas_municipal_interest: str
    kpers_contributions: str
    planning_year: int | None = None
    with_state_columns: bool = False
    policy_ref: Callable[[str], str] | None = None
    clear_dormant_check: bool = False


@dataclass(frozen=True, slots=True)
class StateQuoteBuild:
    """The state quotes one compile year can price, chosen once by the compiler.

    ``multi_state`` dispatches every state amount through one CHOOSE slot.
    ``kansas`` and ``oregon`` give those states' worksheet facts; a state with
    none gets a declared zero entry. ``index`` replaces the Inputs jurisdiction
    index when the facts select the state from another cell. ``amounts`` is where
    the year's state amounts are (``year_amounts``) when the quote reads the table.
    """

    multi_state: bool = False
    kansas: KansasWorksheetInputs | None = None
    oregon: oregon_state_quote.OregonWorksheetInputs | None = None
    index: str | None = None
    amounts: state_rules.YearAmounts | None = None

    def reads_table(self) -> bool:
        """Return whether the quote prices every state from the shared state tax table."""
        return self.multi_state and self.kansas is None and self.oregon is None

    def selectors(self) -> tuple[str, ...]:
        """Return the jurisdiction cells the quoted states read, other than Inputs."""
        selectors = []
        if self.kansas is not None and self.kansas.jurisdiction != _STATE:
            selectors.append(self.kansas.jurisdiction)
        if self.oregon is not None and self.oregon.active != f'EXACT({_STATE},"OR")':
            selectors.append(self.oregon.active)
        return tuple(selectors)


@dataclass(frozen=True, slots=True)
class StateQuoteInputs:
    """Resolve the filing, year and proposed transaction for one workbook candidate.

    References identify cells or expressions in the candidate being evaluated.
    Money is in nominal dollars. Opening state carry belongs to the previous
    settled year, while federal AGI and realized gain belong to this candidate.
    The caller owns the location of every input and where the quote is posted.
    """

    ref: Callable[[str], str]
    build: StateQuoteBuild = StateQuoteBuild()


def kansas_candidate_scope(p: Callable[[str], str], federal_loss: str, california_loss: str,
                           facts: KansasWorksheetInputs, *,
                           index_check: Callable[[str], str] | None = None) -> str:
    """Check tax year, filing and classified facts before any Kansas funding quote."""
    filing, age, spouse, year, index = (p(field) for field in ('F', 'C', 'D', 'B', 'H'))
    policy, fiscal_year, exponent = KANSAS_CANDIDATE_POLICY, KANSAS_CANDIDATE_POLICY.published_income_year, ''
    if facts.planning_year is not None:
        policy = KANSAS_PLANNING_POLICY
        fiscal_year = facts.planning_year
        exponent = f'^{fiscal_year - 2026}'
    inflation, published = 'Inputs!$B$14', 'Tax_Tables!$B$219'
    expected_index = f'(1+{inflation}){exponent}'
    fixed_check = (f'ABS({index}-{expected_index})<=0.000000000001*MAX({index},{expected_index})'
                   if exponent else f'ABS({index}-(1+{inflation}))<=0.000000000001*MAX({index},1+{inflation})')
    ordinary = f'({p("I")}-{p("J")}-{p("K")}+{p("O")})'
    positive_or_zero = (
        facts.exempt_retirement, facts.us_obligation_interest, facts.non_kansas_municipal_interest,
        facts.kpers_contributions, p('I'), p('J'), p('K'), p('O'), p('AC'), p('AF'), p('AG'), p('N'),
        p('AR'), federal_loss, age, spouse,
    )
    checked = (*positive_or_zero, california_loss, p('AU'), year, index, inflation, published)
    attestations = (facts.full_year_residence, facts.standard_deduction, facts.matching_capital_basis,
                    facts.supported_items)
    checks = (
        f'EXACT({facts.jurisdiction},"{policy.jurisdiction}")',
        f'EXACT({facts.policy_version},"{policy.version}")',
        f'{year}={fiscal_year}', f'{published}=1', f'{inflation}>-1', f'{index}>0',
        index_check(fixed_check) if index_check is not None else fixed_check,
        f'OR(AND(EXACT({filing},"Single"),{spouse}=0),EXACT({filing},"MFJ"))',
        f'{age}=INT({age})', f'{spouse}=INT({spouse})', f'{california_loss}=0', f'{p("AU")}=0',
        *(f'ISLOGICAL({value})' for value in attestations),
        *(f'{value}=TRUE()' for value in attestations),
        *(f'ISNUMBER({value})' for value in checked),
        *(f'{value}>=0' for value in positive_or_zero),
        f'{p("J")}+{p("K")}<={p("I")}',
        f'{facts.exempt_retirement}<={ordinary}',
        f'{facts.us_obligation_interest}<={p("AC")}',
        f'{facts.non_kansas_municipal_interest}<={p("AG")}',
    )
    return f'IFERROR(AND({",".join(checks)}),FALSE())'


def _kansas_candidate_formulas(p: Callable[[str], str], single: str,
                               facts: KansasWorksheetInputs) -> dict[str, str]:
    """Use the signed federal AGI and the shared Kansas 2027 schedule."""
    solo, joint = KANSAS_SINGLE_AMOUNTS, KANSAS_JOINT_AMOUNTS
    def figure(key: str, value: int | float) -> str:
        """Use the authorized policy table only in the receipt workbook."""
        return facts.policy_ref(key) if facts.policy_ref is not None else str(value)

    aged = f'--({p("C")}>=65)'
    taxable = p('AS' if facts.with_state_columns else 'KansasTaxable')
    threshold = f'IF({single},{figure("single_band", solo.lower_band_limit)},{figure("joint_band", joint.lower_band_limit)})'
    agi = (f'{p("AK")}-{p("AI")}-{facts.exempt_retirement}-{facts.us_obligation_interest}'
           f'+{facts.non_kansas_municipal_interest}+{facts.kpers_contributions}')
    deduction = (f'IF({single},{figure("single_deduction", solo.standard_deduction)}+{figure("single_age", solo.age_addition)}*{aged},'
                 f'{figure("joint_deduction", joint.standard_deduction)}+{figure("joint_age", joint.age_addition)}*'
                 f'({aged}+--({p("D")}>=65)))')
    exemption = f'IF({single},{figure("single_exemption", solo.personal_exemption)},{figure("joint_exemption", joint.personal_exemption)})'
    tax = (f'{figure("lower_rate", KANSAS_LOWER_RATE)}*MIN({taxable},{threshold})'
           f'+{figure("upper_rate", KANSAS_UPPER_RATE)}*MAX(0,{taxable}-{threshold})')
    if facts.with_state_columns:
        return {'AS': f'MAX(0,{agi}-{deduction}-{exemption})', 'AT': tax}
    return {
        'KansasAgi': agi,
        'KansasStandardDeduction': deduction,
        'KansasPersonalExemption': exemption,
        'KansasTaxable': f'MAX(0,{p("KansasAgi")}-{p("KansasStandardDeduction")}-{p("KansasPersonalExemption")})',
        'KansasIncomeTax': tax,
    }

LOSS_LIMIT = 'Tax_Tables!$B$190'
MEDICARE_SINGLE = 'Tax_Tables!$B$191'
CA_CREDIT_MFJ_THRESHOLD = 'Tax_Tables!$B$192'
CA_CREDIT_SINGLE_THRESHOLD = 'Tax_Tables!$B$193'
CA_CREDIT_STEP = 'Tax_Tables!$B$194'
CA_CREDIT_REDUCTION = 'Tax_Tables!$B$195'
_STATE = f'Inputs!$B${WORKBOOK_JURISDICTION_ROW}'
STATE_INDEX = state_quote_slots.jurisdiction_index(_STATE)
_CALIFORNIA_ACTIVE = f'EXACT({_STATE},"{CALIFORNIA_POLICY.jurisdiction}")'

def _tax_input_check(*, with_single_filing_profile=False, with_multi_state_policy=False):
    joint_pay = 'COUNT(INDEX(D126:F128,0,B4))=3,B126>=0,B126<=1'
    single_pay = 'COUNT(INDEX(D127:F128,0,B4))=2'
    if with_multi_state_policy:
        needs_ca_loss = f'IF({_CALIFORNIA_ACTIVE},COUNT(INDEX(D128:F128,1,B4))=1,TRUE())'
        joint_pay = f'COUNT(INDEX(D126:F127,0,B4))=2,B126>=0,B126<=1,{needs_ca_loss}'
        single_pay = f'AND(COUNT(INDEX(D127:F127,1,B4))=1,{needs_ca_loss})'
    earner_count = 'OR(B11=1,B11=2)'
    if with_single_filing_profile:
        solo = f'EXACT(B{WORKBOOK_HOUSEHOLD_PROFILE_ROW},"Single")'
        joint_pay = f'IF({solo},{single_pay},AND({joint_pay}))'
        earner_count = f'IF({solo},TRUE(),{earner_count})'
    return (f'IFERROR(IF(AND({joint_pay},MIN(B127:B128)>=0,{earner_count},'
            'ISNUMBER(B51),B51>=0,OR(B25>0,B51=0)),'
            '"OK","Check tax inputs"),"Check tax inputs")')


def opening_loss_refs(r):
    """Prior-year unused losses, anchored for a shared candidate formula."""
    if r < 6:
        raise ValueError('The opening position has no tax candidate.')
    return {
        'OpeningFedLoss': f'Projection!$BW${r-1}',
        'OpeningCaLoss': f'Projection!$BY${r-1}',
    }


def capital_agi_expr(realized, opening_loss):
    """Signed capital line in AGI: net gain or capped net capital loss."""
    return f'MAX(-{LOSS_LIMIT},({realized})-({opening_loss}))'


def aca_magi_expr(ordinary_before_ss, qualified_dividends, gross_ss, tax_exempt, realized, opening_fed_loss):
    """Taxable SS plus its ACA add-back equals total gross SS."""
    capital = capital_agi_expr(realized, opening_fed_loss)
    return f'SUM(({ordinary_before_ss}),({qualified_dividends}),({gross_ss}),({tax_exempt}),{capital})'


def _tier_tax(taxable, index, lo, hi, year):
    base = 2026 if lo in (30, 160) else 2027
    slopes = f'Tax_Tables!$D${lo}:$D${hi}'

    def tax_on_floors(column, factor):
        floors = f'(Tax_Tables!${column}${lo}:${column}${hi}*({factor}))'
        return f'SUMPRODUCT(--(({taxable})>{floors}),(({taxable})-{floors}),{slopes})'

    published_index = f'({index})/(1+Inputs!$B$14)' if base == 2027 else index
    # Excel's legacy array evaluation can reduce an IF inside SUMPRODUCT
    # to a scalar. Select the tax total after each SUMPRODUCT instead.
    return f'IF({published_tax.use(year, base)},{tax_on_floors("E", published_index)},{tax_on_floors("C", index)})'


def _bracket_tax(taxable, single, index, single_rows, joint_rows, year):
    return f'IF({single},{_tier_tax(taxable,index,*single_rows,year)},{_tier_tax(taxable,index,*joint_rows,year)})'


def _gain_tax(ordinary, eligible, single, index, year):
    stacked = _bracket_tax(f'{ordinary}+{eligible}',single,index,(154,156),(17,19),year)
    ordinary_band = _bracket_tax(ordinary,single,index,(154,156),(17,19),year)
    return f'({stacked}-{ordinary_band})'


def _amt_rates(amount, index, year):
    upper = published_tax.indexed('Tax_Tables!$B$85','Tax_Tables!$B$239',year,index)
    return f'(Tax_Tables!$B$83*MIN({amount},{upper})+Tax_Tables!$B$84*MAX(0,{amount}-{upper}))'


def _closing_loss(realized, opening, capital_income, agi, deduction):
    """Schedule D carryover worksheet: don't consume loss that sheltering from the standard deduction made unused."""
    # Loss claimed is -capital_income when negative. The carryover worksheet
    # adds that claim back to signed taxable income before capping usage.
    claim = f'MAX(0,-{capital_income})'
    used = f'MIN({claim},MAX(0,{agi}-{deduction}+{claim}))'
    return f'MAX(0,{opening}-{realized}-{used})'


def state_quote_v1(inputs: StateQuoteInputs) -> dict[str, str]:
    """Author state income, liability, and closing carry for one proposed draw.

    The shared annual and selected-trial compiler use the same quote. A
    California quote includes its own capital and exemption calculations.
    Florida and Texas owe no state income tax. Keep the existing Kansas
    diagnostic on its checked schedule while its settlement is migrated.
    The dated Oregon quote uses the same candidate's federal tax and credit.
    A multi-state build without Kansas or Oregon worksheet facts prices every
    state from the shared state tax table; with facts, each state keeps its entry.
    """
    def p(key: str) -> str:
        """Resolve a reference without changing its precedence in a formula."""
        return f'({inputs.ref(key)})'

    single = f'{p("F")}="Single"'
    index, year = p('H'), p('B')
    ca_std = published_tax.indexed(f'IF({single},Tax_Tables!$B$178,Tax_Tables!$B$42)',f'IF({single},Tax_Tables!$B$242,Tax_Tables!$B$241)',year,index,2026)
    ca_cap = p('CaCapitalIncome')
    realized, agi = p('AE'), p('AK')
    ca_taxable = p('AS')
    ca_senior_count = f'(IF({p("C")}>=65,1,0)+IF(AND(NOT({single}),{p("D")}>=65),1,0))'
    ca_count = f'(IF({single},1,2)+{ca_senior_count})'
    ca_old = f'IF({single},{CA_CREDIT_SINGLE_THRESHOLD},{CA_CREDIT_MFJ_THRESHOLD})'
    # Form 540 line 32: the credit per exemption falls by $6 for each $2,500 of federal AGI
    # over the threshold, or part of one. A forecast year indexes the 2026 threshold and
    # credit once and rounds each to the dollar, so every market path's own index applies.
    ca_phaseout_threshold = f'ROUND({published_tax.indexed(ca_old,f"ROUND({ca_old}*{published_tax.CALIFORNIA_CREDIT_THRESHOLD_GROWTH_2026},0)",year,index,2026)},0)'
    ca_unit = f'ROUND({published_tax.indexed("Tax_Tables!$B$179","Tax_Tables!$B$244",year,index,2026)},0)'
    ca_steps = f'ROUNDUP(MAX(0,ROUND({agi},0)-{ca_phaseout_threshold})/{CA_CREDIT_STEP},0)'
    # California's steps: no federal tax subtraction. Taxable income subtracts the deduction
    # step plus 0, and tax subtracts the credit from the step before it, which keeps every bit.
    formulas = {
        'AS': f'MAX(0,{p("CaAgi")}-({p("StateDeduction")}+{p("FederalTaxSubtraction")}))',
        'AT': f'MAX(0,{p("TaxBeforeCredit")}-{p("CaExemptionCredit")})',
        'CaCapitalIncome': capital_agi_expr(realized, p('OpeningCaLoss')),
        'ClosingCaLoss': _closing_loss(realized, p('OpeningCaLoss'), ca_cap, p('CaAgi'), ca_std),
        'CaAgi': f'SUM({p("AD")},{p("K")},{ca_cap},{p("AF")})',
        'CaExemptionCredit': f'{ca_count}*MAX(0,{ca_unit}-{CA_CREDIT_REDUCTION}*{ca_steps})',
        'StateDeduction': ca_std,
        'FederalTaxSubtraction': '0',
        'TaxBeforeCredit': f'{_bracket_tax(ca_taxable,single,index,(160,168),(30,38),year)}+MAX(0,{ca_taxable}-Tax_Tables!$B$45)*Tax_Tables!$B$44',
    }
    build = inputs.build
    if build.reads_table():
        return _table_quote(build, p, single, formulas)
    if build.multi_state:
        # One CHOOSE per slot: FL and TX owe no income tax, so their quotes are empty;
        # a state without a quote in this year gives #N/A rather than a zero tax.
        entries = {CALIFORNIA_POLICY.jurisdiction: formulas, 'FL': {}, 'TX': {}}
        for code, entry in STATE_ENTRIES.items():
            if (quoted := entry(build, inputs.ref, p, single)) is not None:
                entries[code] = quoted
        if build.index is None and build.selectors():
            raise ValueError('A state selector other than Inputs needs its own state quote index.')
        return state_quote_slots.dispatch(build.index or STATE_INDEX, entries)
    if build.kansas is not None:
        formulas = dict.fromkeys(formulas, '0') | _kansas_candidate_formulas(p, single, build.kansas)
    if oregon := build.oregon:
        for key, formula in oregon_state_quote.quote_fields(oregon, inputs.ref).items():
            existing = formulas.get(key, '""')
            formulas[key] = f'IF({oregon.active},{formula},{existing})'
    return formulas


def _table_column(build: StateQuoteBuild) -> state_rules.Column:
    """Return the table column the build reads: H, or the state at the build's own index."""
    return state_rules.column() if build.index is None else state_rules.selected_by(build.index)


def year_amounts(ref: Callable[[str], str], build: StateQuoteBuild, amounts: state_rules.YearAmounts) -> dict[str, str]:
    """Return the year's state amounts for a build that reads the table, placed at ``amounts``.

    ``ref`` resolves the year's Projection codes (B, C, D, F, H, AL).
    """
    def p(key: str) -> str:
        """Resolve a reference without changing its precedence in a formula."""
        return f'({ref(key)})'

    return state_rules.year_amounts(p, f'{p("F")}="Single"', _table_column(build), amounts)


def _table_quote(build: StateQuoteBuild, p: Callable[[str], str], single: str,
                 california: dict[str, str]) -> dict[str, str]:
    """Price every state with one set of formulas that read the shared state tax table.

    The selected state's column (H, or the build's own state index) gives every rate and
    threshold, and the year amounts block (``build.amounts``) every indexed amount. Per
    state stay only what is not one: California and Missouri AGI, and the California
    capital loss carry. FL and TX come out 0 through the table's 'Levies an income tax'
    row; a state outside the list is #N/A through the index.
    """
    if (y := build.amounts) is None:
        raise ValueError('A quote that reads the state tax table needs its year amounts block.')
    index = build.index or f'{state_tax_table.SHEET}!{absolute_coordinate(state_tax_table.INDEX_CELL)}'
    col = _table_column(build)
    agis = {CALIFORNIA_POLICY.jurisdiction: state_rules.california_agi(p),
            MISSOURI_POLICY.jurisdiction: missouri_state_quote.state_agi(p, single)}
    generic_agi = state_rules.state_agi(p, y)
    agi = f'CHOOSE({index},' + ','.join(agis.get(code, generic_agi)
                                        for code in state_quote_slots.DISPATCH_ORDER) + ')'
    carry = state_quote_slots.dispatch(index, {CALIFORNIA_POLICY.jurisdiction: {
        key: california[key] for key in ('CaCapitalIncome', 'ClosingCaLoss')}} | dict.fromkeys(
        state_quote_slots.DISPATCH_ORDER[1:], {}))
    share = p('StateOwnerShare')
    return {
        'AS': state_rules.taxable_income(p, y),
        'AT': state_rules.income_tax(p, col, y, credit=p('CaExemptionCredit')),
        **carry,
        'CaAgi': agi,
        'CaExemptionCredit': state_rules.exemption_credit(p, col, y),
        'StateDeduction': state_rules.state_deduction(p, col, y),
        'FederalTaxSubtraction': state_rules.federal_tax_step(p, col, y),
        'TaxBeforeCredit': state_rules.tax_before_credit(p, col, y, share),
    }


def _kansas_entry(build: StateQuoteBuild, ref: Callable[[str], str], p: Callable[[str], str],
                  single: str) -> dict[str, str] | None:
    """Price Kansas from the household's own figures, or from a preview's worksheet facts."""
    del ref
    if build.kansas is None:
        return kansas_state_quote.quote_fields(p, single)
    if not build.kansas.with_state_columns or build.kansas.planning_year is None:
        raise ValueError('The Kansas annual candidate uses a separate worksheet mode.')
    return _kansas_candidate_formulas(p, single, build.kansas)


def _oregon_entry(build: StateQuoteBuild, ref: Callable[[str], str], p: Callable[[str], str],
                  single: str) -> dict[str, str]:
    """Price Oregon from the household's own figures, or from a preview's dated schedule."""
    if build.oregon is None:
        return oregon_shared_quote.quote_fields(p, single)
    return oregon_state_quote.quote_fields(build.oregon, ref)


def _missouri_entry(build: StateQuoteBuild, ref: Callable[[str], str], p: Callable[[str], str],
                    single: str) -> dict[str, str]:
    """Price Missouri from the household's own figures in every year."""
    del build, ref
    return missouri_state_quote.quote_fields(p, single)


# The quote registry: every state other than California that prices its own slots.
# FL and TX owe no income tax.
STATE_ENTRIES: dict[str, Callable[[StateQuoteBuild, Callable[[str], str], Callable[[str], str], str],
                                  dict[str, str] | None]] = {
    'KS': _kansas_entry, 'OR': _oregon_entry, 'MO': _missouri_entry,
}

def unquoted_states(build: StateQuoteBuild) -> tuple[str, ...]:
    """Return the dispatch states that have no quote in this build; their slots are #N/A."""
    if not build.multi_state:
        return ()
    quoted = {CALIFORNIA_POLICY.jurisdiction, 'FL', 'TX'} | {
        code for code, entry in STATE_ENTRIES.items() if entry(build, str, str, '') is not None}
    return tuple(code for code in state_quote_slots.DISPATCH_ORDER if code not in quoted)


def candidate_formulas(ref: Callable[[str], str], build: StateQuoteBuild = StateQuoteBuild()) -> dict[str, str]:
    """Return formulas without '='. Caller resolves every key to a cell/expression.

    Existing Projection codes identify inputs and outputs. The extra keys are
    listed in EXTRA_HEADERS; OpeningFedLoss and OpeningCaLoss are input refs.
    AD is ordinary income before Social Security and before any capital loss.
    The disposable Kansas mode requires a checked annual funding block.
    """
    def p(key: str) -> str:
        """Resolve the federal candidate field as a parenthesized reference."""
        return f'({ref(key)})'

    single = f'{p("F")}="Single"'
    idx = p('H')
    year = p('B')
    regular_base = p('AM')
    fed_std = p('AL')
    fed_cap = p('FedCapitalIncome')
    amount = p('AE')
    agi = p('AK')
    social = p('N')
    ordinary_tax = p('AN')
    ordinary_before_ss = p('AD')
    dividends = p('AF')
    low_ss = f'IF({single},Tax_Tables!$B$176,Tax_Tables!$B$135)'
    high_ss = f'IF({single},Tax_Tables!$B$177,Tax_Tables!$B$136)'
    taxable = f'MAX(0,{agi}-{fed_std})'
    regular_gain_part = f'MAX(0,{agi}-{fed_std}-{regular_base})'
    regular_cap_tax = _gain_tax(regular_base,regular_gain_part,single,idx,year)
    full_ordinary_tax = _bracket_tax(taxable,single,idx,(144,150),(6,12),year)
    amt_base = p('AmtTaxable')
    amt_preferred = p('AmtPreferential')
    amt_normal_part = f'({amt_base}-{amt_preferred})'
    amt_split_tax = f'{_amt_rates(amt_normal_part,idx,year)}+{_gain_tax(regular_base,amt_preferred,single,idx,year)}'
    amt_exemption = published_tax.indexed(f'IF({single},Tax_Tables!$B$174,Tax_Tables!$B$80)',f'IF({single},Tax_Tables!$B$236,Tax_Tables!$B$235)',year,idx)
    amt_phaseout = published_tax.indexed(f'IF({single},Tax_Tables!$B$175,Tax_Tables!$B$81)',f'IF({single},Tax_Tables!$B$238,Tax_Tables!$B$237)',year,idx)
    net_investment = f'MAX(0,SUM({p("AC")},{dividends},{fed_cap}))'
    state = state_quote_v1(StateQuoteInputs(ref, build))
    tax_exempt_interest = p('AG')
    common_tax = f'{ordinary_tax},{p("AO")},{p("AP")},{p("AQ")},{p("AR")}'
    total_tax = f'SUM({common_tax},{p("AT")},{p("AU")})'
    if build.kansas is not None and not build.multi_state:
        # The standalone Kansas diagnostic does not include the legacy AU line.
        state_tax = p('AT' if build.kansas.with_state_columns else 'KansasIncomeTax')
        total_tax = f'SUM({common_tax},{state_tax})'

    # Keep the expression order used by the compiler to assign shared cells.
    return {
        'AE': f'{p("V")}*(1-{p("AB")})',
        'AH': f'SUM({ordinary_before_ss},{fed_cap},{dividends},{tax_exempt_interest},0.5*{social})',
        'AI': f'MIN(Tax_Tables!$B$138*{social},MIN(Tax_Tables!$B$137*MIN(MAX(0,{p("AH")}-{low_ss}),{high_ss}-{low_ss}),Tax_Tables!$B$137*{social})+Tax_Tables!$B$138*MAX(0,{p("AH")}-{high_ss}))',
        'AJ': f'{ordinary_before_ss}+{p("AI")}+MIN(0,{fed_cap})',
        'AK': f'SUM({p("AJ")},MAX(0,{fed_cap}),{dividends})',
        'AM': f'MAX(0,{p("AJ")}-{fed_std})',
        'AN': _bracket_tax(regular_base,single,idx,(144,150),(6,12),year),
        'AO': f'MAX(0,MIN({regular_cap_tax},{full_ordinary_tax}-{ordinary_tax}))',
        'AP': f'Tax_Tables!$B$74*MIN({net_investment},MAX(0,{agi}-IF({single},Tax_Tables!$B$173,Tax_Tables!$B$75)))',
        'AQ': f'MAX(0,{p("AmtTentative")}-{ordinary_tax}-{p("AO")})',
        'AS': state.pop('AS'),
        'AT': state.pop('AT'),
        'AV': total_tax,
        'FedCapitalIncome': capital_agi_expr(amount,p('OpeningFedLoss')),
        'ClosingFedLoss': _closing_loss(amount,p('OpeningFedLoss'),fed_cap,agi,fed_std),
        'CaCapitalIncome': state.pop('CaCapitalIncome'),
        'ClosingCaLoss': state.pop('ClosingCaLoss'),
        'AmtTaxable': f'MAX(0,{agi}-MAX(0,{amt_exemption}-Tax_Tables!$B$82*MAX(0,{agi}-{amt_phaseout})))',
        'AmtPreferential': f'MIN({amt_base},MAX(0,{fed_cap})+{dividends})',
        'AmtTentative': f'MIN({_amt_rates(amt_base,idx,year)},{amt_split_tax})',
        **state,
        **({'StateOwnerShare': missouri_state_quote.owner_share(p, single)} if build.reads_table() else {}),
    }


def configure_workbook_state_policy(put: Callable[[str, str, str, str], None],
                                    *, with_single_filing_profile: bool = False, with_multi_state_policy: bool = False,
                                    with_state_filing: bool = False, with_state_catalog: bool = False,
                                    with_oregon_preview: bool = False, with_shared_kansas: bool = False,
                                    with_shared_quote: bool = False) -> None:
    """Author the state selector and verify the policy before annual calculations run.

    ``with_shared_quote`` admits every state of the shared state quote (Missouri among
    them) and checks the quote contract and version literals; the Kansas preview implies it.
    """
    with_shared_quote = with_shared_quote or with_shared_kansas
    # A catalog build without the Oregon preview prices every state from the shared table,
    # so it admits every state the table lists.
    table_states = with_state_catalog and not with_oregon_preview
    if with_state_filing and not (with_single_filing_profile and with_multi_state_policy):
        raise ValueError('The combined tax gate requires both state and household filing inputs.')
    if with_state_catalog and not with_state_filing:
        raise ValueError('The state catalog requires the combined filing controls.')
    if with_oregon_preview and not with_state_catalog:
        raise ValueError('The Oregon preview requires the state catalog.')
    if with_shared_quote and not with_oregon_preview:
        raise ValueError('The shared state quote requires the Oregon catalog.')
    row = WORKBOOK_JURISDICTION_ROW
    code = CALIFORNIA_POLICY.jurisdiction
    selected = WORKBOOK_STATE_POLICY_SELECTION
    put('Inputs', f'A{row}', WORKBOOK_JURISDICTION_LABEL, 'label')
    put('Inputs', f'B{row}', '=' + WORKBOOK_STATE_POLICY_SELECTOR_FORMULA, 'input_active')
    for column in 'DEF':
        put('Inputs', f'{column}{row}', code, 'input')
    note = 'Use CA for California or FL for Florida. The household must live there all year.'
    if with_state_catalog:
        note = 'Choose California, Florida or Texas for a full-year resident.'
    if with_oregon_preview:
        note = 'Choose the state you lived in all year. OR uses the Oregon annual preview.'
    if with_shared_kansas:
        note = 'Choose the state you lived in all year. Use State Details for Oregon or Kansas.'
    if table_states:
        note = state_tax_table.admission_note()
    put('Inputs', f'G{row}', note if with_multi_state_policy else WORKBOOK_JURISDICTION_NOTE, 'note')

    schema_ref = f'Tax_Tables!{absolute_coordinate(WORKBOOK_STATE_POLICY_SCHEMA_CELL)}'
    version_ref = f'Tax_Tables!{absolute_coordinate(WORKBOOK_CA_POLICY_VERSION_CELL)}'
    schema = MULTI_STATE_WORKBOOK_SCHEMA if with_multi_state_policy else WORKBOOK_STATE_POLICY_SCHEMA
    if with_state_catalog:
        schema = state_catalog.WORKBOOK_SCHEMA
    if with_oregon_preview:
        schema = state_catalog.OREGON_WORKBOOK_SCHEMA
    if with_shared_kansas:
        schema = state_catalog.KANSAS_WORKBOOK_SCHEMA
    put('Tax_Tables', WORKBOOK_STATE_POLICY_SCHEMA_CELL, schema, 'note')
    put('Tax_Tables', WORKBOOK_CA_POLICY_VERSION_CELL, CALIFORNIA_POLICY.version, 'note')
    for cell, label in WORKBOOK_STATE_POLICY_TABLE_LABELS:
        put('Tax_Tables', cell, label, 'label')

    scenario_formulas = ','.join(f'_xlfn.ISFORMULA(${column}${row})' for column in 'DEF')
    admitted = f'EXACT($B${row},"{code}")'
    expected_selection = f'"{code}"'
    if with_multi_state_policy:
        policies = state_catalog.POLICIES if with_state_catalog else (CALIFORNIA_POLICY, FLORIDA_POLICY)
        if with_oregon_preview:
            policies = state_catalog.OREGON_POLICIES
        if with_shared_quote:
            policies = (*state_catalog.KANSAS_PREVIEW_POLICIES, MISSOURI_POLICY)
        admitted = 'OR(' + ','.join(f'EXACT($B${row},"{policy.jurisdiction}")' for policy in policies) + ')'
        if table_states:
            admitted = state_tax_table.admitted(f'$B${row}')
        expected_selection = f'$B${row}'
    checks = (f'EXACT($A${row},"{WORKBOOK_JURISDICTION_LABEL}"),_xlfn.ISFORMULA($B${row}),'
              f'{admitted},EXACT({selected},{expected_selection}),'
              f'NOT(CHOOSE($B$4,{scenario_formulas})),'
              f'NOT(_xlfn.ISFORMULA({schema_ref})),EXACT({schema_ref},"{schema}"),'
              f'NOT(_xlfn.ISFORMULA({version_ref})),EXACT({version_ref},"{CALIFORNIA_POLICY.version}")')
    if with_multi_state_policy:
        florida_ref = f'Tax_Tables!{absolute_coordinate(WORKBOOK_FLORIDA_POLICY_VERSION_CELL)}'
        label_cell = f'A{WORKBOOK_FLORIDA_POLICY_VERSION_CELL[1:]}'
        put('Tax_Tables', label_cell, WORKBOOK_FLORIDA_POLICY_VERSION_LABEL, 'label')
        put('Tax_Tables', WORKBOOK_FLORIDA_POLICY_VERSION_CELL, FLORIDA_POLICY.version, 'note')
        checks += (f',NOT(_xlfn.ISFORMULA({florida_ref})),'
                   f'EXACT({florida_ref},"{FLORIDA_POLICY.version}")')
    if with_state_catalog:
        markers = state_catalog.OREGON_MARKERS if with_oregon_preview else state_catalog.MARKERS
        if with_shared_kansas:
            markers = state_catalog.KANSAS_CATALOG_MARKERS
        for cell, value in markers:
            put('Tax_Tables', cell, value, 'label' if cell.startswith('A') else 'note')
            reference = f'Tax_Tables!{absolute_coordinate(cell)}'
            match = (f'EXACT({reference},"{value}")' if isinstance(value, str)
                     else f'AND(ISNUMBER({reference}),{reference}={value})')
            checks += f',NOT(_xlfn.ISFORMULA({reference})),{match}'
        if table_states:
            # The catalog's state list and count are the table's header, so neither can drift from it.
            joined = '&","&'.join(f'Tax_Tables!${cell[0]}${cell[1:]}' for cell in state_catalog.TABLE_CODE_CELLS)
            states, count = (f'Tax_Tables!{absolute_coordinate(cell)}'
                             for cell in (state_catalog.STATES_CELL, state_catalog.COUNT_CELL))
            checks += f',EXACT({states},{joined}),{count}=COUNTA({state_tax_table.state_codes()})'
    if with_shared_quote:
        put('Tax_Tables', state_quote_slots.IDENTITY_LABEL_CELL, state_quote_slots.IDENTITY_LABEL, 'label')
        put('Tax_Tables', state_quote_slots.IDENTITY_CELL, state_quote_slots.CONTRACT, 'note')
        identity = f'Tax_Tables!{absolute_coordinate(state_quote_slots.IDENTITY_CELL)}'
        checks += f',NOT(_xlfn.ISFORMULA({identity})),EXACT({identity},"{state_quote_slots.CONTRACT}")'
        put('Tax_Tables', state_quote_slots.MISSOURI_VERSION_LABEL_CELL, state_quote_slots.MISSOURI_VERSION_LABEL, 'label')
        put('Tax_Tables', state_quote_slots.MISSOURI_VERSION_CELL, MISSOURI_POLICY.version, 'note')
        missouri = f'Tax_Tables!{absolute_coordinate(state_quote_slots.MISSOURI_VERSION_CELL)}'
        checks += f',NOT(_xlfn.ISFORMULA({missouri})),EXACT({missouri},"{MISSOURI_POLICY.version}")'
    if with_multi_state_policy:
        # The dispatched state slots read the shared table, so every multi-state build has it.
        state_tax_table.configure(put)
    error = f'"{WORKBOOK_JURISDICTION_ERROR}"'
    tax_inputs = _tax_input_check(with_single_filing_profile=with_single_filing_profile,
                                  with_multi_state_policy=with_multi_state_policy)
    if with_state_filing:
        filing_label = f'Tax_Tables!{absolute_coordinate(WORKBOOK_FILING_SCHEMA_LABEL_CELL)}'
        filing_version = f'Tax_Tables!{absolute_coordinate(WORKBOOK_FILING_SCHEMA_CELL)}'
        filing_checks = (f'NOT(_xlfn.ISFORMULA({filing_label})),EXACT({filing_label},"{WORKBOOK_FILING_SCHEMA_LABEL}"),'
                         f'NOT(_xlfn.ISFORMULA({filing_version})),EXACT({filing_version},"{state_filing.FILING_SCHEMA}")')
        tax_inputs = f'IF(AND({filing_checks}),{tax_inputs},"Check household filing setup on Inputs")'
    if table_states:
        tax_inputs = (f'IF({state_tax_table.unpriced_plan("$B$130")},{state_tax_table.unpriced_message()},'
                      f'{tax_inputs})')
    if with_oregon_preview:
        oregon_status = absolute_coordinate(state_catalog.OREGON_STATUS)
        oregon_check = (f'IF(AND(_xlfn.ISFORMULA({oregon_status}),ISTEXT({oregon_status})),'
                        f'{oregon_status},"Check Oregon preview inputs")')
        tax_inputs = (f'IF(EXACT($B${row},"OR"),IF(EXACT({oregon_check},"OK"),'
                      f'{tax_inputs},{oregon_check}),{tax_inputs})')
    put('Inputs', 'B129', f'=IFERROR(IF(AND({checks}),{tax_inputs},{error}),{error})', 'note')


def configure(m, wb, *, with_single_filing_profile=False, with_multi_state_policy=False, with_oregon_preview=False,
              with_state_table=False):
    """Write Phase 2 tax inputs, sources, non-candidate payroll and basis ledger.

    ``with_state_table`` prices employee state payroll (Projection AU) from the shared state
    tax table for the selected state; otherwise only California charges SDI.
    """
    if with_oregon_preview:
        from oregon_workbook import ACTIVE as oregon_active, payroll_wages
    s = 'Inputs'
    m.put(s,'A125','TAX AND TAXABLE ACCOUNT','band')
    for r,label,default,note in (
        (126,'Primary share of combined wages',0.5,'Used in joint years with two earners. One earner or a single filer uses all modeled wages.'),
        (127,'Opening federal capital loss carryforward',0,'Enter the unused loss from the prior federal return as a positive amount.'),
        (128,'Opening California capital loss carryforward',0,'Enter the unused loss from the prior California return as a positive amount.'),
    ):
        m.put(s,f'A{r}',label,'label')
        m.put(s,f'B{r}',f'=INDEX($D{r}:$F{r},1,$B$4)','percent_active' if r==126 else 'input_active')
        for col in 'DEF':
            m.put(s,f'{col}{r}',default,'percent_input' if r==126 else 'input')
        m.put(s,f'G{r}',note,'note')
        m.put(s,f'H{r}',f'=IF(AND(D{r}=E{r},E{r}=F{r}),"","VARIES")','note')
    if with_multi_state_policy:
        m.put(s, 'B128', f'=IF({_CALIFORNIA_ACTIVE},INDEX($D128:$F128,1,$B$4),0)', 'input_active')
        m.put(s, 'G128', 'For California, enter the unused loss from the prior state return. Florida does not use this amount.',
              'note')
    if with_oregon_preview:
        m.put(s, 'G128', 'For California only. Enter the unused loss from the prior California return.', 'note')
    m.put(s,'A129','Tax inputs','label')
    m.put(s,'B129','='+_tax_input_check(with_single_filing_profile=with_single_filing_profile,
                                       with_multi_state_policy=with_multi_state_policy),'note')
    m.put(s,'G129','A positive opening cost basis requires a positive opening taxable balance.','note')
    m.put(s,'G51','Enter adjusted basis. It may exceed market value. Sales release basis in proportion to the amount sold.','note')

    tax = 'Tax_Tables'
    for r,label,value,note in (
        (190,'Annual net capital loss deduction limit (MFJ or single)',3000,'IRS Topic 409; California Schedule D (540), line 9. Nominal limit.'),
        (191,'Additional Medicare tax threshold (Single)',200000,'IRS Topic 560. Nominal threshold. Household liability uses filing status.'),
        (192,'California exemption credit phaseout start (MFJ, 2025)',504411,'FTB 2025 Form 540, AGI Limitation Worksheet. Forecast indexes this threshold.'),
        (193,'California exemption credit phaseout start (Single, 2025)',252203,'FTB 2025 Form 540, AGI Limitation Worksheet. Forecast indexes this threshold.'),
        (194,'California exemption credit AGI phaseout increment',2500,'FTB 2025 Form 540. Each increment or part of one reduces the credit.'),
        (195,'California exemption credit reduction per exemption and increment',6,'FTB 2025 Form 540. Applied per exemption for each increment or part of one.'),
    ):
        m.put(tax,f'A{r}',label,'label')
        m.put(tax,f'B{r}',value,'money')
        m.put(tax,f'D{r}',note,'note')
    m.put(tax,'A20','Source: IRS Rev. Proc. 2025-32. Gains and qualified dividends stack above ordinary taxable income. The model includes NIIT.')
    m.put(tax,'A26','AMT exemption (MFJ) — see section 10 for modeled rules')
    m.put(tax,'D51','SSA contribution and benefit base; capped per earner. Future bases use the tax index proxy.')
    m.put(tax,'D80','IRS Rev. Proc. 2025-32; Form 6251 ordinary and preferential tax computations.')

    s='Projection'
    for col,label in {'AB':'Basis per taxable dollar','AE':'Realized gain or loss','AQ':'Additional federal AMT',
                      'AR':'Payroll tax by earner','BT':'Primary wages','BU':'Spouse wages',
                      **{col:EXTRA_HEADERS[key] for key,col in PROJECTION_EXTRA.items()},
                      'CE':'Taxable basis removed','CF':'Basis added to retained investments'}.items():
        m.put(s,f'{col}4',label,'header')
    if with_state_table:
        m.put(s,'AU4','State payroll tax','header')
    for r in range(5,m.END+1):
        prev=r-1
        raw = {
            'AB': ('IF(Inputs!$B$25>0,Inputs!$B$51/Inputs!$B$25,0)' if r==5
                   else f'IF(BC{prev}>0,BD{prev}/BC{prev},0)'),
            'BT': f'IF(OR(F{r}="Single",Inputs!$B$11=1),I{r},I{r}*Inputs!$B$126)',
            'BU': f'I{r}-BT{r}',
            'CE': '0' if r==5 else f'IF(V{r}>=BC{prev},BD{prev},MIN(BD{prev},V{r}*AB{r}))',
            'CF': '0' if r==5 else f'IF(BC{r}>0,BB{r}+IF(BC{prev}>0,(AF{r}+AC{r})*(MAX(0,BC{prev}-V{r})/BC{prev}),0),0)',
        }
        if r>5:
            year=f'B{r}'; idx=f'H{r}'
            wage_cap=published_tax.indexed('Tax_Tables!$B$51','Tax_Tables!$B$240',year,idx)
            limit=f'IF(F{r}="Single",{MEDICARE_SINGLE},Tax_Tables!$B$54)'
            raw['AR'] = f'IF(E{r}="Working",Tax_Tables!$B$50*(MIN(BT{r},{wage_cap})+MIN(BU{r},{wage_cap}))+Tax_Tables!$B$52*I{r}+Tax_Tables!$B$53*MAX(0,I{r}-{limit}),0)'
            if with_oregon_preview and r == 6:
                primary, spouse = payroll_wages(f'BT{r}', f'BU{r}', f'K{r}')
                covered = f'({primary}+{spouse})'
                oregon_fica = (f'IF(E{r}="Working",Tax_Tables!$B$50*(MIN({primary},{wage_cap})+MIN({spouse},{wage_cap}))'
                               f'+Tax_Tables!$B$52*{covered}+Tax_Tables!$B$53*MAX(0,{covered}-{limit}),0)')
                raw['AR'] = f'IF({oregon_active},{oregon_fica},{raw["AR"]})'
            sdi_rate = f'IF({published_tax.use(year, 2027)},Tax_Tables!$B$251,Tax_Tables!$B$46)'
            if with_multi_state_policy:
                sdi_rate = f'IF({_CALIFORNIA_ACTIVE},{sdi_rate},0)'
            state_payroll = f'I{r}*{sdi_rate}'
            if with_state_table:
                state_payroll = state_tax_table.employee_payroll(year, f'I{r}', f'BT{r}', f'BU{r}', wage_cap)
            raw['AU'] = f'IF(E{r}="Working",{state_payroll},0)'
            std_joint=published_tax.indexed('Tax_Tables!$B$23','Tax_Tables!$B$231',year,idx)
            std_single=published_tax.indexed('Tax_Tables!$B$171','Tax_Tables!$B$232',year,idx)
            add_joint=published_tax.indexed('Tax_Tables!$B$24','Tax_Tables!$B$233',year,idx)
            add_single=published_tax.indexed('Tax_Tables!$B$172','Tax_Tables!$B$234',year,idx)
            raw['AL']=f'IF(F{r}="Single",{std_single}+IF(C{r}>=65,{add_single},0),{std_joint}+(--(C{r}>=65)+--(D{r}>=65))*{add_joint})'
            # Preserve basis through a price decline. Only selling releases
            # it; after complete liquidation no stale basis remains.
            raw['BD']=f'IF(BC{r}>0,MAX(0,BD{prev}-CE{r})+CF{r},0)'
        for col,formula in raw.items():
            m.put(s,f'{col}{r}',m.active(r,formula),'money' if col in ('BT','BU','CE','CF') else None)


def bind_projection(m, candidate_final_ref):
    """Expose accepted candidate tax measures; bind after the funding pass.

    candidate_final_ref(year_row, semantic_key) returns the selected candidate
    cell address (without leading '=').
    """
    for r in range(5,m.END+1):
        for key,col in PROJECTION_EXTRA.items():
            value = ({'ClosingFedLoss':'Inputs!$B$127','ClosingCaLoss':'Inputs!$B$128'}.get(key,'0')
                     if r==5 else candidate_final_ref(r,key))
            m.put('Projection',f'{col}{r}',m.active(r,value),'money')
