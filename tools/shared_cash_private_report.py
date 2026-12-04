"""Give the paired private writer access to the authored native report formulas."""

import re
from zipfile import ZipFile

from lxml.etree import _Element, SubElement
from openpyxl.utils.cell import absolute_coordinate, column_index_from_string, coordinate_from_string

import native_return_precision as precision
import risk_presentation as risk
import plan_report
from input_order import SHEET as INPUTS, editor_instructions
from native_package import D, install_buttons
from package_model import pack, paths, read, x
from shared_cash_native_source import MOUNTED_EDITOR, SCHEMA
from shared_cash_private_writer import INSTALL_MARKER as WRITER_MARKER


CELL = 'Z15'
MARKER = 'retirement-risk-private-six-state-report-v1'
STABLE_MARKER = 'retirement-risk-private-six-state-report-log1p-v1'
SHEETS = ('Summary', 'Report_Data', risk.SHEET)
DRAWING = 'xl/drawings/drawing1.xml'
BUTTONS = {'[0]!RunMarketRisk': 'Run market risk', '[0]!CancelMarketRisk': 'Cancel'}
ROUTE = 'Market_Paths!$AL$3'
LEGACY_CAPTION = 'IF(' + risk.NATIVE + ',' + risk.status_message() + ',"These tests require the macro-enabled workbook release.")'
CAPTIONS = {'Summary': ('F13', 'B31', 'K22'), risk.SHEET: ('B3', 'B4')}


def _literal(address: str, value: str) -> str:
    """Use only a literal trusted workbook marker."""
    return f'AND(NOT(_xlfn.ISFORMULA({address})),EXACT({address},"{value}"))'


IDENTITY = 'Risk_Data!$AA$5'
CURRENT = 'Risk_Data!$AA$6'
IDENTITY_FORMULA = '=AND(' + ','.join((
    _literal('Risk_Data!$Z$2', SCHEMA), _literal('Risk_Data!$Z$12', WRITER_MARKER),
    _literal('Risk_Data!$Z$15', MARKER), _literal(f"'{INPUTS}'!$J$1", MOUNTED_EDITOR),
)) + ')'
CURRENT_FORMULA = f'=AND({risk.CURRENT},{IDENTITY},EXACT({ROUTE},"OK"))'
CAPTION = (f'IF({IDENTITY},IF(EXACT({ROUTE},"OK"),{risk.status_message()},{ROUTE}),'
           '"Use the matching private workbook and market runner.")')
DATA_CAPTION = (f'=IF(AND({IDENTITY},EXACT({ROUTE},"OK")),'
                f'"Choose Run market risk on Summary to refresh the captured paths.",{CAPTION})')
DATA_FORMULAS = {'AA4': DATA_CAPTION, 'AA5': IDENTITY_FORMULA, 'AA6': CURRENT_FORMULA}
REPLACEMENTS = {
    LEGACY_CAPTION: CAPTION,
    f'AND({risk.CURRENT},{risk.NATIVE})': CURRENT,
    risk.status_message(): CAPTION,
    risk.NATIVE: IDENTITY,
    risk.CURRENT: CURRENT,
}
TOKEN = re.compile('|'.join(re.escape(token) for token in REPLACEMENTS))


def data_formulas(*, stable_parameters: bool = False) -> dict[str, str]:
    """Bind report freshness to the exact live and saved calibrated return contexts."""
    if not stable_parameters:
        return DATA_FORMULAS
    active_precision = f'Market_Paths!{absolute_coordinate(precision.MARKER_CELL)}'
    match = (
        _literal('Risk_Data!$Z$2', SCHEMA), _literal('Risk_Data!$Z$12', precision.WRITER_MARKER),
        _literal('Risk_Data!$Z$15', STABLE_MARKER), _literal(f"'{INPUTS}'!$J$1", MOUNTED_EDITOR),
        _literal(active_precision, precision.MARKER),
    )
    live, saved = 'Market_Paths!$BB$3', 'Risk_Data!$Z$8'
    checks = (
        risk.CURRENT, IDENTITY, f'EXACT({ROUTE},"OK")',
        f'_xlfn.ISFORMULA({live})', f'ISTEXT({live})', f'NOT(_xlfn.ISFORMULA({saved}))',
        f'EXACT(LEFT({live},{len(precision.CONTEXT_PREFIX)}),"{precision.CONTEXT_PREFIX}")',
        f'EXACT({saved},{live})',
    )
    return {**DATA_FORMULAS, 'AA5': '=IFERROR(AND(' + ','.join(match) + '),FALSE())',
            'AA6': '=IFERROR(AND(' + ','.join(checks) + '),FALSE())'}


def _formulas(sheet: _Element) -> list[tuple[str, _Element]]:
    """Return physical worksheet formulas and their anchored addresses."""
    return [(cell.attrib['r'], formula) for cell in sheet.iter(x('c'))
            if (formula := cell.find(x('f'))) is not None and formula.text]


def _writer_captions() -> dict[tuple[str, str], str]:
    """Regenerate the status captions previously replaced by preview messages."""
    captions = {}

    def collect(sheet: str, address: str, value: str, _style: str) -> None:
        """Save the normal caption for each designated location."""
        if address in CAPTIONS.get(sheet, ()):
            captions[sheet, address] = editor_instructions(value)

    plan_report.configure(collect, with_state_filing=True)
    risk.configure(collect, plan_report.display_dollars, plan_report.price_index_at, plan_report.FUTURE_VIEW)
    short = risk.short_status()
    captions['Summary','F13'] = captions['Summary','F13'].replace(
        short,f'IF(AND({IDENTITY},EXACT({ROUTE},"OK")),{short},"Market risk unavailable")')
    instructions = 'Choose Run market risk on Summary after reviewing your inputs.'
    captions[risk.SHEET,'B4'] = captions[risk.SHEET,'B4'].replace(
        f'"{instructions}"',f'IF(AND({IDENTITY},EXACT({ROUTE},"OK")),"{instructions}","")')
    return captions


def _bind(sheet: _Element, title: str) -> None:
    """Use saved native prices and hide every stressed calculation unless current."""
    matched = False
    for address, formula in _formulas(sheet):
        previous = formula.text
        if not TOKEN.search(previous):
            continue
        matched = True
        if title == 'Summary' and address == 'B100' and LEGACY_CAPTION not in previous:
            raise ValueError('The native stress caption did not match its authored source.')
        formula.text = TOKEN.sub(lambda found: REPLACEMENTS[found.group()],previous)
        cell = formula.getparent()
        cache = cell.find(x('v'))
        if cache is not None:
            cell.remove(cache)
    if not matched:
        raise ValueError(f'{title} has no authored native report formulas.')


def write_cell(sheet: _Element, address: str, value: str) -> None:
    """Replace a reviewed cell while retaining the style and worksheet row."""
    current = sheet.find(f'.//{x("c")}[@r="{address}"]')
    if current is None:
        _, number = coordinate_from_string(address)
        row = sheet.find(f'{x("sheetData")}/{x("row")}[@r="{number}"]')
        if row is None:
            raise ValueError(f'The reviewed worksheet is missing the row containing {address}.')
        current = SubElement(row, x('c'), r=address)
        row[:] = sorted(row, key=lambda cell: column_index_from_string(coordinate_from_string(cell.get('r'))[0]))
    else:
        for child in list(current):
            current.remove(child)
    current.attrib.pop('t', None)
    if value.startswith('='):
        SubElement(current, x('f')).text = value[1:]
    else:
        current.set('t', 'inlineStr')
        SubElement(SubElement(current, x('is')), x('t')).text = value


def installed_parts(archive: ZipFile) -> dict[str, bytes]:
    """Bind only report formulas in the same package whose finance graph was verified."""
    parts = paths(archive)
    changes = {}
    captions = _writer_captions()
    for title in SHEETS:
        path = parts[title]
        sheet = read(archive,path)
        for address in CAPTIONS.get(title,()):
            write_cell(sheet,address,captions[title,address])
        _bind(sheet,title)
        changes[path] = pack(sheet)
    drawing = read(archive,DRAWING)
    install_buttons(drawing)
    changes[DRAWING] = pack(drawing)
    return changes


def verify_layout(archive: ZipFile) -> None:
    """Refuse reports with unguarded native reads or stale stress captions."""
    parts = paths(archive)
    for title in SHEETS:
        formulas = {address: formula.text for address, formula in _formulas(read(archive,parts[title]))}
        if any(risk.NATIVE in formula or risk.CURRENT in formula.replace(CURRENT,'')
               for formula in formulas.values()):
            raise ValueError(f'{title} contains a legacy native report gate.')
        samples = {'Summary': ('F13','B31','K22','B100','B118','E104','H114'),
                   'Report_Data': ('AF2','AG127','AH127'), risk.SHEET: ('B3','B4','F13','J13','F183','J183')}[title]
        for address in samples:
            formula = formulas.get(address,'')
            # The final Report_Data row and Risk Results final path still depend on a complete saved record.
            requires_caption = (title,address) in (('Summary','B100'),('Summary','B31'),
                                                       ('Summary','K22'),(risk.SHEET,'B3'))
            if CURRENT not in formula or (requires_caption and CAPTION not in formula):
                raise ValueError(f'{title}!{address} lacks its exact private report gate.')
    drawing = read(archive,DRAWING)
    linked = []
    for anchor in drawing:
        shape = anchor.find(D+'sp')
        if shape is None or shape.get('macro') not in BUTTONS:
            continue
        properties = shape.find(f'{D}nvSpPr/{D}cNvPr')
        layout = anchor.find(D+'clientData')
        if properties is None or layout is None or layout.get('fPrintsWithSheet') != '0':
            raise ValueError('The private market controls must stay outside the printed report.')
        linked.append((shape.get('macro'), properties.get('name')))
    if sorted(linked) != sorted(BUTTONS.items()):
        raise ValueError('The private report requires exactly one control for each market macro.')
