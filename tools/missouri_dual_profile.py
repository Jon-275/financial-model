"""Mount two separately verified Missouri filing routes on one common workbook."""

from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from os import link
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree as E
from openpyxl.utils.cell import get_column_letter

import input_order
from author_model import author
from missouri_later_cash_workbook import _names
from missouri_retirement_receipt import (
    AUX_COLUMNS, BODY_COLUMNS, CAPTURE_FIRST_COL, CAPTURE_FIRST_ROW, RETIREMENT_RECEIPT, RETIREMENT_VERSION,
)
from missouri_reusable_trial import NAMED_LEDGER, NAMED_SELECTOR_LINKS
from missouri_mount_parts import (
    AGE65_BINDING, CALCULATIONS, CASES, SEARCHES, _cells, _literal, _mount_parts, _no_macros, _prepared_route, _write,
)
from missouri_trial1_proof import CONTEXT, RECEIPT, _raw_path_formulas, _sheet_names
from package_model import pack, paths, read, shared_strings, x
from shared_cash_native_source import MOUNTED_EDITOR, require_retirement_source_bytes, require_source_bytes
from workbook_protection import WorksheetProtection


_MO = 'EXACT(Inputs!$B$136,"MO")'
_MARKET_COLUMNS = ('A', 'D', 'E', 'F', 'V', 'W', 'X', 'Y', 'Z', 'AB')
_MARKET_PERIODS = 46
_SHA256 = re.compile(r'[0-9a-f]{64}')


@dataclass(frozen=True, slots=True)
class MissouriFilingSource:
    """Name the exact staged and reviewed bytes for one filing profile."""

    path: Path
    sha256: str


@dataclass(slots=True)
class _FilingRoute:
    """Carry a verified profile's isolated worksheet references through assembly."""

    slot: int
    profile: str
    sheets: dict[str, E._Element]
    market_gate: str
    context: str
    receipt: str
    digest: str
    end_year: int

    @property
    def selected(self) -> str:
        """Prove the exact physical scenario slot before using its cash sheets."""
        return _prepared_route(self.slot, self.profile)


def _private_sheets(end_year: int) -> tuple[str, ...]:
    """Enumerate only the isolated worksheets that make up an approved Missouri proof."""
    return (
        *CASES, *CALCULATIONS, *SEARCHES[1:], 'Prepared Evidence', AGE65_BINDING,
        *(f'Missouri {year} Evidence' for year in range(2029, 2032)),
        CONTEXT, RECEIPT, NAMED_LEDGER,
        *(name for year in range(2027, 2032) for name in (*_sheet_names(year), f'MO Trial {year} Search')),
        RETIREMENT_RECEIPT, *(name for year in range(2032, end_year + 1) for name in _names(year)),
    )


def _retarget_formula(formula: str, aliases: dict[str, str]) -> str:
    """Rename only sheet-qualified references, leaving authored literals and facts intact."""
    for original, alias in aliases.items():
        formula = formula.replace(f"'{original}'!", f"'{alias}'!")
    return formula


def _matching_inputs(
    actual: dict[str, E._Element], actual_strings: list[str],
    expected: dict[str, E._Element], expected_strings: list[str], addresses: tuple[str, ...],
) -> bool:
    """Compare exact editable cell types and values without coercing booleans."""
    for address in addresses:
        found = _literal(actual.get(address), actual_strings)
        approved = _literal(expected.get(address), expected_strings)
        if type(found) is not type(approved) or found != approved:
            return False
    return True


def _require_dated_minimum(
    inputs: dict[str, E._Element], draw: dict[str, E._Element], input_name: str, owner: Decimal,
) -> None:
    """Prove the existing owner-specific withdrawal floor before accepting editable donor sheets."""
    owner_balance = 'BC'[int(owner) - 1] + '31'
    floor = f'IF(B37>0,QUOTIENT({owner_balance}*10+B37-1,B37),0)'
    rows = sorted(int(cell[2:]) for cell in draw if cell.startswith('AB') and cell[2:].isdigit() and int(cell[2:]) >= 9)
    message = f'Use the original Missouri required withdrawal formulas and intervals in {input_name}.'
    if (not rows or rows != list(range(9, rows[-1] + 1))
            or 'B36' not in inputs or 'J6' not in draw or inputs['B36'].findtext(x('f')) != floor
            or draw['J6'].findtext(x('f')) != f"'{input_name}'!B36"):
        raise ValueError(message)
    previous = -1
    for row in rows:
        low, high = (_literal(draw.get(f'{column}{row}'), []) for column in ('AB', 'V'))
        lower_bound = f'U{row}'
        if (type(low) is not Decimal or type(high) is not Decimal or not low.is_finite() or not high.is_finite()
                or low != previous + 1 or high != high.to_integral_value() or high < low or lower_bound not in draw
                or draw[lower_bound].findtext(x('f')) != f'IF(ISNUMBER($J$6),MAX($J$6,AB{row}),$B$6+1)'):
            raise ValueError(message)
        previous = high
    ceiling = _literal(inputs.get('B39'), [])
    if type(ceiling) is not Decimal or not ceiling.is_finite() or ceiling != previous:
        raise ValueError(message)


def _route_source(
    common: ZipFile, route: MissouriFilingSource, profile: str, common_shape: dict[str, str],
    slot_required: int, *, retirement: bool = False,
) -> _FilingRoute:
    """Authenticate the exact bound source before mapping every private sheet."""
    payload = route.path.read_bytes()
    if route.path.suffix != '.xlsx' or sha256(payload).hexdigest() != route.sha256:
        raise ValueError(f'Use the exact approved Missouri {profile} source bytes.')
    with ZipFile(BytesIO(payload)) as donor:
        _no_macros(donor)
        donor_tabs, common_tabs = paths(donor), paths(common)
        strings = shared_strings(donor)
        if not {CONTEXT, RECEIPT, AGE65_BINDING, RETIREMENT_RECEIPT}.issubset(donor_tabs):
            raise ValueError(f'The reviewed Missouri {profile} source is missing a receipt or binding.')
        context = _cells(read(donor, donor_tabs[CONTEXT]))
        receipt = _cells(read(donor, donor_tabs[RECEIPT]))
        binding = _cells(read(donor, donor_tabs[AGE65_BINDING]))
        retirement = _cells(read(donor, donor_tabs[RETIREMENT_RECEIPT]))
        slot = _literal(context.get('B6'), strings)
        source, aged = (_literal(context.get(cell), strings) for cell in ('B2', 'B3'))
        if (type(slot) is not Decimal or slot != slot_required or _literal(context.get('B7'), strings) != profile
                or any(not isinstance(digest, str) or not _SHA256.fullmatch(digest) for digest in (source, aged))
                or _literal(binding.get('B4'), strings) != slot or _literal(binding.get('B5'), strings) != profile
                or _literal(binding.get('B2'), strings) != source
                or _literal(receipt.get('B2'), strings) != source or _literal(receipt.get('B3'), strings) != aged
                or any(_literal(sheet.get(address), strings) != RETIREMENT_VERSION
                       for sheet, address in ((context, 'B4'), (receipt, 'B4'), (retirement, 'B2')))
                or any(address not in cells or not cells[address].findtext(x('f'))
                       for cells, addresses in ((context, ('B5', 'D5')), (retirement, ('B3', 'B4', 'B5', 'B6')))
                       for address in addresses)):
            raise ValueError(f'The reviewed Missouri {profile} binding is incomplete.')
        plans = input_order.SHEET
        required = _cells(read(donor, donor_tabs[plans]))
        inputs = _cells(read(common, common_tabs[plans]))
        common_strings = shared_strings(common)
        column = 'DEF'[int(slot) - 1]
        logical_places = tuple(entry for logical, entry in input_order.ENTRIES.items() if logical.startswith(column))
        if not _matching_inputs(inputs, common_strings, required, strings, logical_places):
            raise ValueError(f'The common Plan Inputs slot {int(slot)} differs from the reviewed Missouri {profile} inputs.')
        common_entries = tuple(entry for logical, entry in input_order.ENTRIES.items()
                               if logical != 'B4' and (logical.startswith('B') or 75 <= int(logical[1:]) <= 82))
        if not _matching_inputs(inputs, common_strings, required, strings, common_entries):
            raise ValueError(f'The reviewed Missouri {profile} path needs different shared Plan Inputs.')
        profile_plan = _cells(read(donor, donor_tabs['Inputs']))
        common_plan = _cells(read(common, common_tabs['Inputs']))
        for logical in ('B4', 'B8', 'B14', 'B15', 'B16', 'B130', 'B136', 'B137',
                        *(name for name in input_order.ENTRIES if name.startswith(column))):
            expected = profile_plan.get(logical)
            found = common_plan.get(logical)
            if (expected is None or found is None or expected.findtext(x('f')) != found.findtext(x('f'))):
                raise ValueError(f'The shared scenario entry at Inputs!{logical} has a different calculation.')
        opening = _literal(required[input_order.ENTRIES[f'{column}8']], strings)
        if type(opening) is not Decimal or not 60 <= opening <= 65 or opening != opening.to_integral_value():
            raise ValueError(f'Use the reviewed Missouri {profile} opening age.')
        end_year = 2026 + 105 - int(opening)
        if (common_shape != _raw_path_formulas(payload, periods=_MARKET_PERIODS, columns=_MARKET_COLUMNS, opening=('F6',))
                or any(name not in donor_tabs for name in _private_sheets(end_year))):
            raise ValueError(f'Re-author the Missouri {profile} proofs from the common market formula source.')
        if retirement:
            owner = _literal(required[input_order.ENTRIES[f'{column}97']], strings)
            if type(owner) is not Decimal or owner not in ((1,) if profile == 'Single' else (1, 2)):
                raise ValueError(f'Use the reviewed Missouri {profile} traditional owner.')
            for year in range(2032, end_year + 1):
                inputs_name, _, draw_name, _ = _names(year)
                inputs, draw = (_cells(read(donor, donor_tabs[name])) for name in (inputs_name, draw_name))
                _require_dated_minimum(inputs, draw, inputs_name, owner)
        market = _cells(read(donor, donor_tabs['Market_Paths']))
        random = _cells(read(donor, donor_tabs['Random_Numbers']))
        expected_selectors = tuple('=' + (node.findtext(x('f')) or '') for node in (market['B3'], random['B3']))
        if expected_selectors != NAMED_SELECTOR_LINKS:
            raise ValueError('Use the approved common Missouri market and random selectors.')
        names = {name: f'M{profile[0]} {index:03d}' for index, name in enumerate(_private_sheets(end_year), 1)}
        sheets = {}
        for old, alias in names.items():
            sheet = read(donor, donor_tabs[old])
            if any(cell.get('s') is not None or cell.get('t') == 's' for cell in sheet.iter(x('c'))):
                raise ValueError('Use the unstyled private Missouri forecast tabs.')
            for cell in sheet.iter(x('f')):
                cell.text = _retarget_formula(cell.text or '', names)
            sheets[alias] = sheet
        gate = market['J3'].findtext(x('f'))
        if not gate:
            raise ValueError(f'The reviewed Missouri {profile} source is missing its market gate.')
        return _FilingRoute(int(slot), profile, sheets, _retarget_formula(gate, names), names[CONTEXT], names[RETIREMENT_RECEIPT],
                            route.sha256, end_year)


def _choice(first: _FilingRoute, second: _FilingRoute, address: str, fallback: str) -> str:
    """Return only values from the matching and physically selected filing route."""
    return f"IF({first.selected},'{first.receipt}'!{address},IF({second.selected},'{second.receipt}'!{address},{fallback}))"


def _shared_receipt(first: _FilingRoute, second: _FilingRoute) -> dict[str, str]:
    """Provide the canonical native bridge with one scoped Missouri receipt."""
    blank = '""'
    cells = {
        'A1': 'Missouri retirement receipt', 'A2': 'Version', 'B2': RETIREMENT_VERSION,
        'A3': 'Selected trial', 'B3': f'={_choice(first, second, "B3", blank)}',
        'A4': 'Market inputs ready', 'B4': f'={_choice(first, second, "B4", "FALSE()")}',
        'A5': 'Selected calendar rows', 'B5': f'={_choice(first, second, "B5", "0")}',
        'A6': 'Completed retirement path', 'B6': f'={_choice(first, second, "B6", "FALSE()")}',
        'D2': first.digest, 'D3': second.digest,
    }
    row_limit = CAPTURE_FIRST_ROW + max(first.end_year, second.end_year) - 2027
    for index, title in enumerate((*BODY_COLUMNS, *AUX_COLUMNS), CAPTURE_FIRST_COL):
        column = get_column_letter(index)
        cells[f'{column}{CAPTURE_FIRST_ROW - 1}'] = title
        for row in range(CAPTURE_FIRST_ROW, row_limit + 1):
            address = f'{column}{row}'
            cells[address] = f'=IF(AND($B$6,{row-CAPTURE_FIRST_ROW + 1}<$B$5),{_choice(first, second, address, "0")},"")'
    return cells


def _market_parts(common: ZipFile, first: _FilingRoute, second: _FilingRoute) -> dict[str, bytes]:
    """Dispatch the exact validated path generator while keeping all neighbor formulas."""
    tabs = paths(common)
    part = tabs['Market_Paths']
    market = read(common, part)
    cells = _cells(market)
    stage = f"'{RETIREMENT_RECEIPT}'!"
    active = f"OR(AND({first.selected},'{first.context}'!B5),AND({second.selected},'{second.context}'!B5))"
    refusal = '"Review the prepared Missouri filing profile"'
    gate = f'IF({first.selected},{first.market_gate},IF({second.selected},{second.market_gate},{refusal}))'
    _write(market, 'D3', f'=IF({_MO},IF({active},{stage}B5,0),{cells["D3"].findtext(x("f"))})')
    admitted = f'=IF({_MO},{gate},{cells["J3"].findtext(x("f"))})'
    if len(admitted) > 8192:
        raise ValueError('The dual Missouri market guard exceeds the workbook formula limit.')
    _write(market, 'J3', admitted)
    # Missouri cuts come from the independently guarded cash rows. This branch
    # can calculate before the common Trial_Inputs horizon is connected.
    last = max(first.end_year, second.end_year)
    for date in range(2027, last + 1):
        row = date - 2020
        value, price = f'{stage}AF{row+2}', f'{stage}AG{row+2}'
        captured = f'AND({stage}$B$6,ISNUMBER({value}),ISNUMBER({price}),{price}>0)'
        for col, formula in (('AE', f'{value}/100'), ('AF', f'AE{row}/{price}')):
            address = f'{col}{row}'
            _write(market, address, f'=IF({_MO},IF({captured},{formula},0),{cells[address].findtext(x("f"))})')
    return {part: pack(market)}


def _scope_prepared_dropdowns(editor: E._Element, *, retirement: bool = False) -> None:
    """Keep the two reviewed profiles selectable without offering a third Missouri route."""
    wanted = {
        input_order.ENTRIES['D136']: ('"CA,FL,TX,OR,KS"', '"MO"', 'Keep Missouri in its prepared slot.'),
        input_order.ENTRIES['E136']: ('"CA,FL,TX,OR,KS"', '"MO"', 'Keep Missouri in its prepared slot.'),
        input_order.ENTRIES['D137']: ('"Joint,Single"', '"Single"', 'Keep the Missouri Single filing profile.'),
        input_order.ENTRIES['E137']: ('"Joint,Single"', '"Joint"', 'Keep the Missouri Joint filing profile.'),
    }
    for rule in editor.iter(x('dataValidation')):
        address = rule.get('sqref')
        if address not in wanted:
            continue
        former, approved, message = wanted.pop(address)
        allowed = rule.find(x('formula1'))
        expected = approved if retirement else former
        if rule.get('type') != 'list' or allowed is None or allowed.text != expected:
            raise ValueError(f'The prepared Missouri dropdown at {address} has changed.')
        if not retirement:
            allowed.text = approved
            rule.set('error', message)
    if wanted:
        raise ValueError('The private editor no longer has the four prepared Missouri dropdowns.')


def mount_missouri_filing_pair(
    common: Path, single: MissouriFilingSource, joint: MissouriFilingSource, output: Path, *,
    approved_common_sha256: str, retirement: bool = False,
) -> None:
    """Attach only approved Missouri receipts to the exact clean protected source."""
    payload = common.read_bytes()
    if common.suffix != '.xlsx' or sha256(payload).hexdigest() != approved_common_sha256:
        raise ValueError('Use the exact approved common Missouri source bytes.')
    if retirement:
        require_retirement_source_bytes(payload)
    else:
        require_source_bytes(payload)
    _mount(payload, single, joint, output, protected_source=True, retirement=retirement)


def _mount(
    common_bytes: bytes, single: MissouriFilingSource, joint: MissouriFilingSource, output: Path, *,
    protected_source: bool, retirement: bool = False,
) -> None:
    """Assemble receipts after the calling boundary authenticates source provenance."""
    if output.suffix != '.xlsx' or output.exists():
        raise ValueError('Use a separate new macro-free Missouri workbook destination.')
    shape = _raw_path_formulas(common_bytes, periods=_MARKET_PERIODS, columns=_MARKET_COLUMNS, opening=('F6',))
    with ZipFile(BytesIO(common_bytes)) as base, TemporaryDirectory(dir=output.parent) as folder:
        _no_macros(base)
        first = _route_source(base, single, 'Single', shape, 1, retirement=retirement)
        second = _route_source(base, joint, 'Joint', shape, 2, retirement=retirement)
        known = {name.casefold() for name in paths(base)}
        new = {name.casefold() for name in (RETIREMENT_RECEIPT, *first.sheets, *second.sheets)}
        if known & new:
            raise ValueError('Use separate Missouri scenario slots and an unmounted common source.')
        selector, random = (_cells(read(base, paths(base)[name]))['B3'] for name in ('Market_Paths', 'Random_Numbers'))
        if tuple('=' + (node.findtext(x('f')) or '') for node in (selector, random)) != NAMED_SELECTOR_LINKS:
            raise ValueError('Use the source workbook with the approved common native random selector.')
        staged, receipt = Path(folder) / 'dual.xlsx', Path(folder) / 'receipt.xlsx'
        author({'order': [RETIREMENT_RECEIPT], 'cells': {RETIREMENT_RECEIPT: _shared_receipt(first, second)}}, receipt)
        with ZipFile(receipt) as artifact:
            route = read(artifact, paths(artifact)[RETIREMENT_RECEIPT])
        mounted = {**first.sheets, **second.sheets, RETIREMENT_RECEIPT: route}
        styles = read(base, 'xl/styles.xml')
        formats = styles.find(x('cellXfs'))
        default = formats[0].find(x('protection')) if formats is not None and len(formats) else None
        if default is not None and default.get('locked') in ('0', 'false'):
            raise ValueError('The common workbook needs a locked default format for the Missouri worksheets.')
        protection = WorksheetProtection(styles)
        for name, sheet in mounted.items():
            protection.apply(name, sheet)
        changed = _market_parts(base, first, second)
        changed.update(_mount_parts(base, mounted))
        if protected_source:
            part = paths(base)[input_order.SHEET]
            editor = read(base, part)
            _scope_prepared_dropdowns(editor, retirement=retirement)
            if not retirement:
                _write(editor, input_order.MARKER, MOUNTED_EDITOR)
                changed[part] = pack(editor)
        book = E.fromstring(changed['xl/workbook.xml'])
        for entry in book.find(x('sheets')):
            if entry.get('name') in mounted:
                entry.set('state', 'hidden')
        changed['xl/workbook.xml'] = pack(book)
        with ZipFile(staged, 'x', ZIP_DEFLATED) as result:
            for member in base.infolist():
                result.writestr(member, changed.pop(member.filename) if member.filename in changed else base.read(member.filename))
            for part, data in changed.items():
                result.writestr(part, data)
        link(staged, output)
