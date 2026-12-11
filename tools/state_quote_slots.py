"""The workbook side of state-quote-v1: one field list, one dispatch, one length limit.

Every multi-state candidate cell that holds a state amount is a slot. A slot is
``CHOOSE(index, CA, FL, TX, KS, OR, MO)``, where the index matches the jurisdiction
inside the slot: a separate index cell would widen every year's native refresh
window. CHOOSE evaluates only the selected entry, so
an inactive state's formulas and inputs cannot change a result. A state with no
quote in this compile or year gives #N/A in every slot, never a zero tax. A state
that has a quote declares the slots it does not use as ``0`` (Florida and Texas
owe no income tax, so their quote is empty). A jurisdiction outside the list
also gives #N/A. Without Kansas or Oregon worksheet facts the slots read the shared
state tax table instead (``tax_policy._table_quote``): only state AGI and the California
capital loss carry still CHOOSE by state.
"""

from __future__ import annotations

from collections.abc import Mapping

from openpyxl.formula.tokenizer import Tokenizer


CONTRACT = 'state-quote-v1'
# The workbook states the contract its formulas were authored for in one literal
# cell. The input gate checks it, and the market assumption record includes it.
IDENTITY_LABEL_CELL = 'A276'
IDENTITY_CELL = 'B276'
IDENTITY_LABEL = 'State quote contract'
MISSOURI_VERSION_LABEL_CELL = 'A277'
MISSOURI_VERSION_CELL = 'B277'
MISSOURI_VERSION_LABEL = 'Missouri state tax policy version'

# Python result field -> workbook candidate key. The Python StateQuoteResult must
# list exactly these fields plus NOT_SLOTTED; a test checks the two agree.
SLOTS: dict[str, str] = {
    'state_agi': 'CaAgi',
    'capital_income': 'CaCapitalIncome',
    'taxable': 'AS',
    'exemption_credit': 'CaExemptionCredit',
    'income_tax': 'AT',
    'closing_state_loss': 'ClosingCaLoss',
    'state_deduction': 'StateDeduction',
    'federal_tax_subtraction': 'FederalTaxSubtraction',
    'tax_before_credit': 'TaxBeforeCredit',
}
NOT_SLOTTED: dict[str, str] = {
    'payroll': 'Employee state payroll is the same for every candidate, so Projection AU posts it outside the '
               'candidate rows.',
    'kansas': 'The Kansas return detail is a Python audit record with no candidate column.',
}

# Entry order inside every CHOOSE.
DISPATCH_ORDER: tuple[str, ...] = ('CA', 'FL', 'TX', 'KS', 'OR', 'MO')

MAX_FORMULA_LENGTH = 6_000
MAX_NESTING = 64
# A quote that reads the shared state tax table keeps each return step and each of the
# year's state amounts short enough to read: the compiler checks them in every build mode.
STEP_KEYS = ('CaAgi', 'StateDeduction', 'FederalTaxSubtraction', 'AS', 'TaxBeforeCredit', 'CaExemptionCredit', 'AT')
MAX_STEP_LENGTH = 1_500
MAX_AMOUNT_LENGTH = 400


def jurisdiction_index(jurisdiction: str) -> str:
    """Return the position of the jurisdiction in DISPATCH_ORDER, or #N/A.

    EXACT is case sensitive, so "ca" or a blank cell is refused rather than matched.
    """
    formula = 'NA()'
    for position, code in reversed(list(enumerate(DISPATCH_ORDER, 1))):
        formula = f'IF(EXACT({jurisdiction},"{code}"),{position},{formula})'
    return formula


def dispatch(index: str, entries: Mapping[str, Mapping[str, str]]) -> dict[str, str]:
    """Build one CHOOSE slot per key from each state's formulas.

    ``entries`` maps a jurisdiction to its formulas by candidate key. A state in
    ``entries`` gets the literal 0 for a key it does not use; a state missing from
    ``entries`` has no quote here and gets NA() for every key.
    """
    unknown = set(entries) - set(DISPATCH_ORDER)
    if unknown:
        raise ValueError(f'State quote entries name jurisdictions outside the dispatch list: {sorted(unknown)}.')
    keys = list(dict.fromkeys(key for code in DISPATCH_ORDER for key in entries.get(code, {})))
    return {
        key: f'CHOOSE({index},' + ','.join(entries[code].get(key, '0') if code in entries else 'NA()'
                                           for code in DISPATCH_ORDER) + ')'
        for key in keys
    }


def nesting_depth(formula: str) -> int:
    """Return the deepest level of nested function calls and parentheses."""
    depth = deepest = 0
    for token in Tokenizer('=' + formula.lstrip('=')).items:
        if token.subtype == 'OPEN':
            depth += 1
            deepest = max(deepest, depth)
        elif token.subtype == 'CLOSE':
            depth -= 1
    return deepest


def check_formula_limits(key: str, formula: str, limit: int = MAX_FORMULA_LENGTH) -> None:
    """Refuse a candidate formula longer than ``limit`` (6,000) characters or nested over 64 levels."""
    if len(formula) > limit:
        raise ValueError(f'The {key} candidate formula has {len(formula):,} characters; '
                         f'the limit is {limit:,}. Give the state a dedicated slot.')
    if (depth := nesting_depth(formula)) > MAX_NESTING:
        raise ValueError(f'The {key} candidate formula nests {depth} levels; the limit is {MAX_NESTING}.')
