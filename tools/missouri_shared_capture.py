"""Connect the reviewed Missouri trial receipts to the common risk and funding vectors."""

from collections import defaultdict
from collections.abc import Callable
from decimal import Decimal
from zipfile import ZipFile

import input_order

from openpyxl.utils.cell import get_column_letter

from missouri_dual_profile import _FilingRoute, _SHA256, _private_sheets, _shared_receipt
from missouri_mount_parts import _cells, _literal, _write
from missouri_retirement_receipt import (
    BODY_COLUMNS, CAPTURE_FIRST_COL, CAPTURE_FIRST_ROW, RETIREMENT_RECEIPT,
)
from native_capture import ANNUAL_CAPACITY
from package_model import pack, paths, read, shared_strings, x


SHEET = RETIREMENT_RECEIPT
STATE = 'EXACT(Inputs!$B$136,"MO")'
PERIODS = f"'{SHEET}'!$B$5"
READY = f"'{SHEET}'!$B$6"
_FIRST_TRIAL_ROW = 5


def _receipt(field: str, row: int) -> str:
    """Address a typed column by the established Missouri receipt name."""
    column = get_column_letter(CAPTURE_FIRST_COL + BODY_COLUMNS.index(field))
    return f"'{SHEET}'!{column}{row}"


def _record(row: int) -> dict[str, str]:
    """Read one reviewed cash record and its exact nominal dollar equivalents."""
    fields = {field: _receipt(field, row) for field in BODY_COLUMNS}
    for label, column in zip(('Living', 'One time', 'Medical', 'Accessible'), ('AW', 'AX', 'AY', 'AZ'), strict=True):
        fields[label] = f"'{SHEET}'!{column}{row}"
    names = {'opening': 'opening IRA cents', 'draw': 'IRA draw cents', 'closing': 'closing IRA cents'}
    for moment, label in names.items():
        first, second = (fields[f'Owner {owner} {label}'] for owner in (1, 2))
        fields[f'IRA {moment}'] = f'SUM({first},{second})/100'
        fields[f'IRA {moment} cents'] = f'SUM({first},{second})'
    return fields


def _compile(put: Callable[[str, str, str], None]) -> None:
    """Populate native model columns without changing another state's formula."""
    put('Trial_Inputs', 'B70', f'IF({READY},{PERIODS},0)')
    put('Trial_Inputs', 'B53', f'IF({READY},B8+{PERIODS}-1,"")')
    projection = lambda col, row: f'Trial_Projection!{col}{row}'
    cash = lambda col, row: f'Trial_Cash_Flow!{col}{row}'
    for elapsed in range(ANNUAL_CAPACITY):
        row = _FIRST_TRIAL_ROW + elapsed
        previous = row - 1
        receipt = _record(CAPTURE_FIRST_ROW + max(0, elapsed - 1))
        active = f'AND({READY},{elapsed}<{PERIODS})'
        income = f'{receipt["Ordinary income cents"]}/100'
        account_open = receipt['Opening cash']
        account_close = receipt['Closing cash'] if elapsed else account_open
        reserve = receipt['IRA closing'] if elapsed else receipt['IRA opening']
        tax = receipt['Current tax due']
        balances = {
            'B': receipt['Fiscal year'] if elapsed else 'Inputs!$B$130',
            'C': f'Inputs!$B$8+{elapsed}',
            'G': receipt['Price index'] if elapsed else '1',
            'BC': account_close, 'BD': account_close, 'BE': reserve,
            'BH': f'SUM(BC{row},BE{row})', 'BN': f'BH{row}/G{row}',
        }
        # The admitted Missouri case contains taxable cash and a single
        # traditional owner account, with no Roth, HSA or conversion flows.
        balances.update(dict.fromkeys(('BF', 'BG', 'Y', 'N', 'M', 'AA'), '0'))
        flows = dict.fromkeys(('E', 'J', 'U'), '0')
        if elapsed:
            balances.update({
                'I': income, 'W': receipt['IRA draw'], 'AV': tax, 'AW': receipt['Living'],
                'AX': receipt['One time'], 'BA': receipt['Medical'],
                'V': f'MAX(0,{account_open}-{account_close})',
                'BB': f'MAX(0,{account_close}-{account_open})',
                'BR': f'SUM({cash("O",row)},{cash("Q",row)})',
            })
            flows.update({
                'C': income, 'D': f'{receipt["Current bills due cents"]}/100+{receipt["Opening bills due"]}',
                'F': receipt['Opening tax due'], 'H': account_open, 'I': receipt['Accessible'], 'M': tax,
                'N': f'SUM({receipt["Prior tax paid"]},{receipt["Current tax paid"]})',
                'O': receipt['Closing tax due'],
                'P': f'SUM({receipt["Prior bills paid"]},{receipt["Current bills paid"]})',
                'Q': receipt['Closing bills due'], 'AR': receipt['Opening bills due'],
                'AS': receipt['Prior bills paid'], 'AT': receipt['Current bills paid'],
                'AU': f'MAX(0,{receipt["Current bills due cents"]}/100-AT{row})',
                'AV': f'SUM(AV{previous},AU{row})',
                'U': f'H{row}+C{row}+{projection("W",row)}-N{row}-P{row}-{projection("BC",row)}',
            })
            cut = f'{receipt["Living cost cut cents"]}/100'
            put('Market_Paths', f'AE{row + 1}', f'IF({active},{cut},"")')
            put('Market_Paths', f'AF{row + 1}', f'IF({active},AE{row + 1}/{projection("G",row)},"")')
            ira_return = (f'(ROUND(({receipt["IRA opening cents"]}-{receipt["IRA draw cents"]})'
                          f'*(1+{receipt["Traditional return"]}),0)-{receipt["IRA closing cents"]})/100')
            differences = (
                f'{receipt["Fiscal year"]}-{projection("B",previous)}-1', ira_return,
                f'{account_open}-{projection("BC",previous)}',
                f'{receipt["IRA opening"]}-{projection("BE",previous)}',
                f'{receipt["Opening tax due"]}-{cash("O",previous)}',
                f'{receipt["Opening bills due"]}-{cash("Q",previous)}',
                f'{cash("U",row)}',
                f'{cash("F",row)}+{cash("M",row)}-{cash("N",row)}-{cash("O",row)}',
                f'{cash("D",row)}-{cash("P",row)}-{cash("Q",row)}',
                f'{projection("G",previous)}*(1+{receipt["Inflation"]})-{projection("G",row)}',
                f'{receipt["Living"]}+{receipt["One time"]}+{receipt["Medical"]}-{receipt["Current bills due cents"]}/100',
                f'{projection("BH",row)}-{projection("BC",row)}-{projection("BE",row)}',
            )
        else:
            balances.update(dict.fromkeys(('I', 'V', 'W', 'AV', 'AW', 'AX', 'BA', 'BB', 'BR'), '0'))
            flows.update(dict.fromkeys(('C', 'D', 'F', 'H', 'I', 'M', 'N', 'O', 'P', 'Q', 'AR', 'AS', 'AT', 'AU', 'AV'), '0'))
            differences = (
                f'{receipt["Fiscal year"]}-{projection("B",row)}-1',
                f'{receipt["Owner 1 opening age"]}-{projection("C",row)}',
                f'{account_open}-{projection("BC",row)}', f'{receipt["IRA opening"]}-{projection("BE",row)}',
                f'{projection("BH",row)}-{projection("BC",row)}-{projection("BE",row)}',
                f'{projection("BH",row)}-{projection("BN",row)}',
                f'{projection("W",row)}', f'{cash("O",row)}', f'{cash("Q",row)}',
                f'{projection("G",row)}-1', f'{cash("C",row)}', f'{cash("P",row)}',
            )
        flows['AM'] = '"OK"'
        for sheet, fields in (
            ('Trial_Projection', balances), ('Trial_Cash_Flow', flows), ('Trial_Healthcare', {'Q': '0', 'T': '""'}),
        ):
            for column, value in fields.items():
                put(sheet, f'{column}{row}', f'IF({active},{value},"")')
        for number, difference in enumerate(differences, 14):
            put('Trial_Checks', f'{get_column_letter(number)}{row}', f'IF({active},ROUND({difference},8),"")')


def _formulas() -> dict[str, dict[str, str]]:
    """Collect all expected common risk expressions from the typed receipt."""
    formulas: dict[str, dict[str, str]] = defaultdict(dict)

    def put(sheet: str, address: str, expression: str) -> None:
        """Collect exactly the formulas that the Missouri bridge owns."""
        formulas[sheet][address] = expression

    _compile(put)
    return formulas


def _require_receipt(archive: ZipFile) -> None:
    """Check the complete typed selector and annual receipt before wrapping formulas."""
    catalog = paths(archive)
    if SHEET not in catalog:
        raise ValueError('Assemble the actual Missouri receipts before connecting the trial ledger.')
    strings = shared_strings(archive)
    plan = _cells(read(archive, catalog[input_order.SHEET]))
    receipt = read(archive, catalog[SHEET])
    actual = _cells(receipt)
    protection = receipt.find(x('sheetProtection'))
    workbook = read(archive, 'xl/workbook.xml')
    tabs = {node.get('name'): node for node in workbook.find(x('sheets'))}
    if protection is None or protection.get('sheet') != '1' or tabs[SHEET].get('state') != 'hidden':
        raise ValueError('The Missouri retirement receipt must be hidden and protected.')
    routes = []
    for slot, (column, profile) in enumerate((('D', 'Single'), ('E', 'Joint')), 1):
        digest = _literal(actual.get(f'D{slot + 1}'), strings)
        age = _literal(plan.get(input_order.ENTRIES[f'{column}8']), strings)
        if (not isinstance(digest, str) or not _SHA256.fullmatch(digest)
                or type(age) is not Decimal or not 60 <= age <= 65 or age != age.to_integral_value()):
            raise ValueError(f'The reviewed Missouri {profile} receipt identity is incomplete.')
        end_year = 2026 + 105 - int(age)
        private = _private_sheets(end_year)
        prefix = f'M{profile[0]} '
        aliases = [f'{prefix}{index:03d}' for index in range(1, len(private) + 1)]
        present = {name for name in catalog if name.startswith(prefix)}
        if set(aliases) != present or any(tabs[name].get('state') != 'hidden' for name in present):
            raise ValueError(f'The reviewed Missouri {profile} worksheets are missing or exposed.')
        selected = aliases[private.index(SHEET)]
        routes.append(_FilingRoute(slot, profile, {}, '', '', selected, digest, end_year))
    if routes[0].digest == routes[1].digest:
        raise ValueError('Use different reviewed workbooks for Missouri Single and Joint.')
    expected = _shared_receipt(*routes)
    for address, value in expected.items():
        node = actual.get(address)
        if value.startswith('='):
            valid = node is not None and node.findtext(x('f')) == value[1:]
        else:
            valid = _literal(node, strings) == value
        if not valid:
            raise ValueError(f'The Missouri retirement receipt changed at {address}.')
    populated = {code for code, node in actual.items() if node.find(x('f')) is not None
                 or node.find(x('is')) is not None or node.findtext(x('v'))}
    if populated != expected.keys():
        raise ValueError('The Missouri retirement receipt contains unapproved data.')


def compile_parts(archive: ZipFile) -> dict[str, bytes]:
    """Apply the receipt links to an assembled macro-free workbook."""
    _require_receipt(archive)
    catalog = paths(archive)
    strings = shared_strings(archive)
    result: dict[str, bytes] = {}
    for name, cells in _formulas().items():
        part = catalog[name]
        sheet = read(archive, part)
        original = _cells(sheet)
        for address, expression in cells.items():
            node = original.get(address)
            fallback = node.findtext(x('f')) if node is not None else None
            if fallback is None:
                current = _literal(node, strings)
                if type(current) is bool:
                    fallback = 'TRUE()' if current else 'FALSE()'
                elif isinstance(current, str):
                    fallback = '"' + current.replace('"', '""') + '"'
                else:
                    fallback = str(current) if current is not None else '""'
            _write(sheet, address, f'=IF({STATE},{expression},{fallback})', original)
        result[part] = pack(sheet)
    return result


def verify_parts(archive: ZipFile, *, approved_source: ZipFile | None = None) -> None:
    """Check all active formulas and, with the approved source, each fallback."""
    _require_receipt(archive)
    catalog = paths(archive)
    if approved_source is not None:
        approved = compile_parts(approved_source)
        for sheet in _formulas():
            if archive.read(catalog[sheet]) != approved[catalog[sheet]]:
                raise ValueError(f'The Missouri bridge changed the approved worksheet {sheet}.')
        return
    for name, cells in _formulas().items():
        authored = _cells(read(archive, catalog[name]))
        for address, expression in cells.items():
            cell = authored.get(address)
            formula = cell.findtext(x('f')) if cell is not None else None
            if formula is None or not formula.startswith(f'IF({STATE},{expression},'):
                raise ValueError(f'The Missouri bridge changed at {name}!{address}.')
