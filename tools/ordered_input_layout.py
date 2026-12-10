"""Format the visible input editor and transfer Excel validations to its entries."""

from copy import deepcopy
import re

from lxml import etree as ET
from openpyxl.formula.tokenizer import Tokenizer
from openpyxl.formula.translate import Translator
from openpyxl.utils.cell import coordinate_from_string, get_column_letter, range_boundaries

import input_order
import report_layout
from state_policy import WORKBOOK_JURISDICTION_ROW

X = report_layout.X
_CELL = re.compile(r'(\$?)([A-Z]{1,3})(\$?)([0-9]+)')


def _formula(text: str, origin: str, cell: str) -> str:
    """Keep validation references attached to the editable cells after relocation.

    A reference to another sheet (the state list on Tax_Tables) stays where it points.
    """
    tokens = Tokenizer(Translator('=' + text, origin=origin).translate_formula(cell))
    for token in tokens.items:
        if token.type == 'OPERAND' and token.subtype == 'RANGE' and '!' not in token.value:
            match = _CELL.fullmatch(token.value)
            if match is None:
                raise ValueError(f'Unsupported validation reference {token.value!r}')
            target = input_order.ENTRIES[match[2] + match[4]]
            column, row = _CELL.fullmatch(target).groups()[1::2]
            token.value = f'{match[1]}{column}{match[3]}{row}'
    return ''.join(token.value for token in tokens.items)


def _validations(root: ET._Element, model: ET._Element, *, prepared_missouri: bool,
                 missouri_intake: bool) -> None:
    """Copy each rule and adjust its relative formula before moving each input."""
    layouts = model.find(X + 'dataValidations')
    section = report_layout._replace(root, 'dataValidations', ('hyperlinks', 'printOptions', 'pageMargins'))
    prepared = {'D136': 'MO', 'E136': 'MO', 'D137': 'Single', 'E137': 'Joint'} if prepared_missouri else {}
    for rule in layouts:
        areas = rule.get('sqref').split()
        origin = areas[0].split(':')[0]
        for area in areas:
            left, upper, right, lower = range_boundaries(area)
            for row in range(upper, lower + 1):
                for column in range(left, right + 1):
                    source = f'{get_column_letter(column)}{row}'
                    updated = deepcopy(rule)
                    updated.set('sqref', input_order.ENTRIES[source])
                    for item in updated:
                        item.text = _formula(item.text, origin, source)
                    if source in prepared:
                        choice = prepared[source]
                        updated.find(X + 'formula1').text = f'"{choice}"'
                        updated.set('error', f'Choose {choice} for this prepared Missouri example.')
                    if missouri_intake and row == WORKBOOK_JURISDICTION_ROW:
                        choices = updated.find(X + 'formula1')
                        choices.text = f'{choices.text[:-1]},MO"'
                        updated.set('error', 'Choose a state from the list.')
                    section.append(updated)
    section.set('count', str(len(section)))


def apply(root: ET._Element, model: ET._Element, styles: dict, numbers: list[str], active_fill: int,
          *, state_details_sheet: str | None = None, prepared_missouri: bool = False,
          missouri_intake: bool = False) -> None:
    """Apply the editor's layout, number formats, navigation and validation."""
    report_layout._columns(root, (39, 16, 13, 15, 15, 16, 43, 31))
    view = root.find(f'{X}sheetViews/{X}sheetView')
    view.set('zoomScale', '90')
    view.set('zoomScaleNormal', '90')
    view.find(X + 'pane').set('ySplit', '6')
    view.find(X + 'pane').set('topLeftCell', 'A7')
    selection = view.find(X + 'selection')
    selection.set('activeCell', 'A7')
    selection.set('sqref', 'A7')
    model_formats = {
        cell.get('r'): numbers[int(cell.get('s', '0'))]
        for cell in model.find(X + 'sheetData').iter(X + 'c')
    }
    inputs = {cell.get('r'): cell for cell in root.find(X + 'sheetData').iter(X + 'c')}
    for source, address in input_order.ENTRIES.items():
        code = '0' if int(source[1:]) in (95, 96) else model_formats[source]
        inputs[address].set('s', styles['input_value', code])
    for source, row in input_order.ROWS.items():
        if source not in input_order.SHARED:
            code = '0' if source in (95, 96) else model_formats[f'B{source}']
            inputs[f'B{row}'].set('s', styles['input_selected', code])
        inputs[f'A{row}'].set('s', styles['input_label', '0'])
    inputs['B4'].set('s', styles['report_active'])
    first = input_order.EXPENSE_FIRST
    last = first + 7
    headings = input_order.HEADINGS
    report_layout._rows(root, last, 31, {1: 38, 2: 27, 3: 29, 4: 25, 5: 23, 6: 28,
                                         input_order.EXPENSE_HEADING + 1: 43,
                                         **dict.fromkeys(headings.values(), 26)})
    report_layout._merges(root, ['A2:G2', 'A3:G3', 'C4:F4', 'C5:D5', 'E5:F5',
                                  *(f'A{row}:G{row}' for row in headings.values()),
                                  f'G{first}:G{first + 2}'])
    sheet = f"'{input_order.SHEET}'!"
    report_layout._link(root, {
        'A5': f"{sheet}A{headings['Household and plan dates']}",
        'B5': f'{sheet}H8',
        'C5': f"{sheet}A{headings['Savings and contributions']}",
        'E5': f"{sheet}A{headings['Investment and cost assumptions']}",
        'G5': f'{sheet}G{last}',
        'G4': 'Summary!B3',
        f"A{headings['Review your plan'] + 1}": 'Summary!B3',
        **{f'H{row}': f'{sheet}A{heading}' for row, heading in enumerate(headings.values(), 8)},
        f'H{7 + len(headings)}': f'{sheet}G{last}',
        **({'H19': f"'{state_details_sheet}'!A1"} if state_details_sheet else {}),
    })
    _validations(root, model, prepared_missouri=prepared_missouri, missouri_intake=missouri_intake)
    addresses = ' '.join(target for source, target in input_order.ENTRIES.items()
                         if source[0] in 'DEF')
    block = ET.Element(X + 'conditionalFormatting', sqref=addresses)
    rule = ET.SubElement(block, X + 'cfRule', type='expression', priority='1', dxfId=str(active_fill))
    ET.SubElement(rule, X + 'formula').text = '$B$4=COLUMN()-3'
    root.find(X + 'dataValidations').addprevious(block)


def retarget_links(root: ET._Element) -> None:
    """Keep visible navigation out of the hidden calculation grid."""
    for link in root.findall(f'{X}hyperlinks/{X}hyperlink'):
        location = link.get('location', '')
        if location.startswith('Inputs!'):
            old = location.removeprefix('Inputs!')
            _, row = coordinate_from_string(old)
            target = input_order.ROWS.get(row, input_order.SECTION_START)
            link.set('location', f"'{input_order.SHEET}'!A{target}")
