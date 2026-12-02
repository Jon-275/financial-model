"""Create a macro-free print projection of a verified fictional workbook."""

import argparse
from datetime import datetime
from hashlib import file_digest
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from lxml import etree

from xlsx_read import Workbook, q, sheet_parts

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from check_workbook_commit import audit_sample_workbook
import input_order
from prepare_native_cache import prepare_cache_copy


MACRO_TYPE = 'application/vnd.ms-excel.sheet.macroEnabled.main+xml'
STANDARD_TYPE = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml'
PAPER_SIZES = {'letter': '1', 'a4': '9'}
DOLLAR_VIEWS = {'today': 'Today’s dollars', 'future': 'Future dollars'}
CHART = '{http://schemas.openxmlformats.org/drawingml/2006/chart}'
DRAWING = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
PORTFOLIO_CHART = 'xl/charts/chart1.xml'
CALIFORNIA_REPORT_TAX_SCOPE = 'US federal and California taxes'
FLORIDA_REPORT_TAX_SCOPE = 'US federal taxes · Florida resident'
STATE_FILING_REPORT_TAX_SCOPE = 'Single filer · US federal taxes · Florida resident'
TEXAS_REPORT_TAX_SCOPE = 'Single filer · US federal taxes · Texas resident'
SINGLE_REPORT_WORKBOOK = '761dc508a40d5d1dca4ec308403c037f07bbc88a8795f28b00ba63a4be6b3a2a'
SINGLE_REPORT_REFERENCE = 'a028a1c563da37680e93e15498484869860c140902d3339f053e57684569beba'


def verify_catalog_report(source: Path, desktop: Path) -> str:
    """Admit the fictional Texas report and its matched full-size Mac capture."""
    from check_workbook_commit import check_native_package
    from desktop_evidence import vba_identity
    from model_acceptance import check_release_package
    from multi_state_native_acceptance import compare_current
    from package_macro import verify_project
    from workbook_privacy import audit_fixture, audit_package

    check_release_package(source)
    check_native_package(source)
    audit_package(source)
    verify_project(source, state_catalog_preflight=True)
    if vba_identity(source) != vba_identity(desktop):
        raise ValueError('The Mac capture must use the same Texas runner source and libraries.')
    with Workbook(source) as book:
        audit_fixture(book, state_filing_candidate=True)
        inputs = book['Inputs']
        ordered = input_order.SHEET in book.parts
        for address, expected in {'B4': 1, 'B136': 'TX', 'B137': 'Single'}.items():
            if inputs[address].value != expected:
                raise ValueError(f'Inputs!{address} must match the fictional Texas Single example.')
        literals = {'B4': 1, 'D136': 'TX', 'D137': 'Single',
                    **{f'{column}{row}': None for column in 'DEF' for row in range(138, 142)}}
        for address, expected in literals.items():
            sheet, field = input_order.literal_location(address, ordered=ordered)
            cell = book[sheet][field]
            if cell.formula is not None or cell.value not in ((None, '') if expected is None else (expected,)):
                raise ValueError(f'{sheet}!{field} must match the fictional Texas Single example.')
    batch = compare_current(source, desktop, state='TX', profile='Single', pairs=1000, catalog=True)
    if batch.seed != 2026:
        raise ValueError('Use the matched fictional Texas market seed.')
    return TEXAS_REPORT_TAX_SCOPE


def verify_report_source(source: Path, *, california_candidate: bool = False, florida_candidate: bool = False,
                         single_reference: Path | None = None, state_filing_candidate: bool = False,
                         state_catalog_desktop: Path | None = None,
                         six_state_evidence: tuple[Path, str] | None = None) -> str | None:
    """Keep the qualified fictional Single report separate from release workbook admission."""
    if six_state_evidence is not None:
        if any((california_candidate, florida_candidate, single_reference, state_filing_candidate,
                state_catalog_desktop)):
            raise ValueError('Choose one report candidate.')
        from six_state_release_matrix import qualified_report_source

        return qualified_report_source(*six_state_evidence, source)
    if state_catalog_desktop is not None:
        if california_candidate or florida_candidate or single_reference is not None or state_filing_candidate:
            raise ValueError('Choose one report candidate.')
        return verify_catalog_report(source, state_catalog_desktop)
    if single_reference is None:
        audit_sample_workbook(source, california_candidate=california_candidate, florida_candidate=florida_candidate,
                              state_filing_candidate=state_filing_candidate)
        return None
    if california_candidate or florida_candidate or state_filing_candidate:
        raise ValueError('Choose one report candidate.')
    for path, digest in ((source, SINGLE_REPORT_WORKBOOK), (single_reference, SINGLE_REPORT_REFERENCE)):
        with path.open('rb') as stream:
            if file_digest(stream, 'sha256').hexdigest() != digest:
                raise ValueError('Use the qualified Single Mac save and its matched independent reference.')
    from native_filing_desktop_acceptance import compare

    if compare(single_reference, source) != 209_271:
        raise ValueError('The exact Single report needs the reconciled release-size batch.')
    return None


def report_context(source: Path) -> tuple[str, str]:
    """Read the saved preparation line and corresponding fictional footer date."""
    with Workbook(source) as book:
        context = book['Summary']['B6'].value
    if not isinstance(context, str) or 'Prepared ' not in context:
        raise ValueError('The saved fictional report has no preparation date.')
    date = datetime.strptime(context.rsplit('Prepared ', 1)[1], '%b %d, %Y')
    return context, f'{date:%B} {date.day}, {date:%Y}'


def report_tax_scope(verified_scope: str | None, *, florida_candidate: bool, state_filing_candidate: bool) -> str:
    """Use the verified case scope for both projection and PDF verification."""
    if verified_scope is not None:
        return verified_scope
    if state_filing_candidate:
        return STATE_FILING_REPORT_TAX_SCOPE
    return FLORIDA_REPORT_TAX_SCOPE if florida_candidate else CALIFORNIA_REPORT_TAX_SCOPE


def project(source: Path, output: Path, title: str, paper: str,
            dollar_view: str | None, fictional_footer: bool, *, calc_export: bool = False,
            california_candidate: bool = False, florida_candidate: bool = False,
            single_reference: Path | None = None, state_filing_candidate: bool = False,
            state_catalog_desktop: Path | None = None,
            six_state_evidence: tuple[Path, str] | None = None) -> None:
    """Keep the original data, chart and print ranges in an isolated workbook copy."""
    if calc_export and (title != 'Summary' or dollar_view is not None):
        raise ValueError('Calc export requires Summary and the saved dollar view. Save the desired view before exporting.')
    if source.suffix.lower() != '.xlsm' or output.suffix.lower() != '.xlsx' or output.exists() or output.is_symlink():
        raise ValueError('Use a fictional macro-enabled source and a new .xlsx output path.')
    catalog_scope = verify_report_source(source, california_candidate=california_candidate,
                                         florida_candidate=florida_candidate, single_reference=single_reference,
                                         state_filing_candidate=state_filing_candidate,
                                         state_catalog_desktop=state_catalog_desktop,
                                         six_state_evidence=six_state_evidence)
    context = report_context(source) if fictional_footer else None
    tax_scope = report_tax_scope(catalog_scope, florida_candidate=florida_candidate,
                                 state_filing_candidate=state_filing_candidate)
    reader = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True)
    with TemporaryDirectory(dir=output.parent) as temp:
        staged = Path(temp) / 'report.xlsx'
        print_source = source
        if calc_export and six_state_evidence is None:
            print_source = Path(temp) / 'verified-records.xlsm'
            with Workbook(source) as book:
                count, signature = (book['Risk_Data'][cell].value for cell in ('Z10', 'Z8'))
            checked = prepare_cache_copy(source, print_source, count, signature)
            print(f'Checked {checked:,} repeated assumption records for Calc export.')
        with ZipFile(print_source) as original, ZipFile(staged, 'x') as projected:
            parts = sheet_parts(original)
            if title not in parts or 'Summary' not in parts:
                raise ValueError('The workbook lacks the requested print worksheet.')
            workbook = etree.fromstring(original.read('xl/workbook.xml'), reader)
            relationships = etree.fromstring(original.read('xl/_rels/workbook.xml.rels'), reader)
            types = etree.fromstring(original.read('[Content_Types].xml'), reader)
            for index, sheet in enumerate(workbook.find(q('sheets'))):
                if sheet.get('name') == title:
                    selected = index
                    sheet.set('state', 'visible')
                elif sheet.get('state') != 'veryHidden':
                    sheet.set('state', 'hidden')
            for view in workbook.findall(f'.//{q("workbookView")}'):
                view.attrib.update({'activeTab': str(selected), 'firstSheet': str(selected)})
            for item in list(relationships):
                if item.get('Type', '').endswith('/vbaProject'):
                    relationships.remove(item)
            for item in list(types):
                mime = item.get('ContentType', '')
                if mime == MACRO_TYPE:
                    item.set('ContentType', STANDARD_TYPE)
                elif 'vbaProject' in mime:
                    types.remove(item)
            replacements = {'xl/workbook.xml': workbook, 'xl/_rels/workbook.xml.rels': relationships,
                            '[Content_Types].xml': types}
            for name, part in parts.items():
                sheet = etree.fromstring(original.read(part), reader)
                # The qualified Calc copy uses only the saved text and chart data.
                frozen = calc_export and six_state_evidence is not None
                if frozen:
                    if name in ('Summary', 'Report_Data'):
                        freeze_saved_print_cells(sheet)
                    else:
                        sheet.find(q('sheetData')).clear()
                if apply_view(sheet, name, title, paper, dollar_view, context, tax_scope=tax_scope) or frozen:
                    replacements[part] = sheet
            if calc_export:
                chart = etree.fromstring(original.read(PORTFOLIO_CHART), reader)
                six_state_numeric = (six_state_evidence is not None
                                     and chart.find(f'.//{CHART}cat/{CHART}numRef') is not None)
                sparse_age_labels(chart, numeric_age=single_reference is not None or six_state_numeric,
                                  horizontal_ages=single_reference is not None)
                replacements[PORTFOLIO_CHART] = chart
            for part in original.infolist():
                if part.filename == 'xl/vbaProject.bin':
                    continue
                tree = replacements.get(part.filename)
                data = etree.tostring(tree, encoding='UTF-8') if tree is not None else original.read(part)
                projected.writestr(part, data)
        output.hardlink_to(staged)


def freeze_saved_print_cells(sheet: etree._Element) -> None:
    """Render the already matched native report caches as disposable Calc display values."""
    for cell in sheet.iter(q('c')):
        formula = cell.find(q('f'))
        if formula is not None:
            cell.remove(formula)
            if cell.get('t') == 'str':
                inline_text(cell, cell.findtext(q('v')) or '')


def sparse_age_labels(chart: etree._Element, *, numeric_age: bool = False,
                      horizontal_ages: bool = False) -> None:
    """Use the saved series in the Calc print copy, with sparse category labels."""
    if numeric_age:
        for reference in chart.findall(f'.//{CHART}cat/{CHART}numRef'):
            formula = reference.find(CHART + 'f')
            cache = reference.find(CHART + 'numCache')
            if formula is None or formula.text != 'Report_Data!RMChartPortfolioAge' or cache is None:
                raise ValueError('The Single chart has an unexpected numeric age source.')
            formula.text = "'Report_Data'!RMChartPortfolioAge"
            reference.tag = CHART + 'strRef'
            cache.tag = CHART + 'strCache'
            for metadata in cache.findall(CHART + 'formatCode'):
                cache.remove(metadata)
        legend = chart.find(f'.//{CHART}legend')
        band = chart.find(f'.//{CHART}ser/{CHART}idx[@val="0"]')
        if legend is None or band is None:
            raise ValueError('The Single chart is missing its portfolio band legend.')
        entry = next(
            (item for item in legend.findall(CHART + 'legendEntry')
             if item.find(f'{CHART}idx[@val="0"]') is not None), None)
        if entry is None:
            entry = etree.Element(CHART + 'legendEntry')
            etree.SubElement(entry, CHART + 'idx', val='0')
            position = legend.find(CHART + 'legendPos')
            legend.insert(legend.index(position) + 1 if position is not None else 0, entry)
        deleted = entry.find(CHART + 'delete')
        if deleted is None:
            deleted = etree.SubElement(entry, CHART + 'delete')
        deleted.set('val', '1')
    references = chart.findall(f'.//{CHART}cat/{CHART}strRef')
    if len(references) != 4 or any(ref.findtext(CHART + 'f') != "'Report_Data'!RMChartPortfolioAge"
                                   for ref in references):
        raise ValueError('The report chart has unexpected age category references.')
    categories = [ref.findall(f'{CHART}strCache/{CHART}pt') for ref in references]
    ages = [point.findtext(CHART + 'v') for point in categories[0]]
    if (not 2 <= len(ages) <= 126 or any(not age or not age.isdecimal() for age in ages)
            or any([point.findtext(CHART + 'v') for point in series] != ages for series in categories)):
        raise ValueError('The saved report chart has inconsistent age categories.')
    first, last = int(ages[0]), int(ages[-1])
    if ages != [str(age) for age in range(first, last + 1)]:
        raise ValueError('The saved report age categories are not in year order.')
    visible = visible_ages(first, last)
    labels = [age if age in visible else '\u00a0' for age in ages]
    for reference, series in zip(references, categories, strict=True):
        for point, label in zip(series, labels, strict=True):
            point.find(CHART + 'v').text = label
        cache = reference.find(CHART + 'strCache')
        cache.tag = CHART + 'strLit'
        reference.getparent().replace(reference, cache)
    values = chart.findall(f'.//{CHART}val/{CHART}numRef')
    if len(values) != 4:
        raise ValueError('The report chart does not have four saved value series.')
    for reference in values:
        cache = reference.find(CHART + 'numCache')
        if cache is None or len(cache.findall(CHART + 'pt')) != len(labels):
            raise ValueError('The saved chart values are incomplete.')
        cache.tag = CHART + 'numLit'
        reference.getparent().replace(reference, cache)
    for skip in chart.findall(f'.//{CHART}catAx/{CHART}tickLblSkip'):
        skip.set('val', '1')
    axis_text = chart.find(f'.//{CHART}catAx/{CHART}txPr/{DRAWING}bodyPr')
    if axis_text is None:
        raise ValueError('The report chart has no age-axis text settings.')
    if horizontal_ages:
        # The older Single export needs a horizontal axis to retain its endpoint labels.
        axis_text.attrib.update({'rot': '0', 'vert': 'horz', 'wrap': 'none'})
    else:
        # A slight tilt fits long runs of categories without splitting digits.
        axis_text.attrib.update({'rot': '-2700000', 'wrap': 'none'})


def visible_ages(first: int, last: int) -> tuple[str, ...]:
    """Label the first and last ages and each intervening 15-year step."""
    return tuple(str(age) for age in (*range(first, last, 15), last))


def apply_view(sheet: etree._Element, name: str, title: str, paper: str,
               dollar_view: str | None, context: tuple[str, str] | None, *,
               tax_scope: str = CALIFORNIA_REPORT_TAX_SCOPE) -> bool:
    """Change only requested tab and print settings on a disposable worksheet."""
    changed = False
    for view in sheet.findall(f'{q("sheetViews")}/{q("sheetView")}'):
        if name == title or view.get('tabSelected') is not None:
            view.set('tabSelected', '1' if name == title else '0')
            changed = True
    if name == title:
        setup = sheet.find(q('pageSetup'))
        if setup is None:
            raise ValueError('The selected worksheet has no print layout.')
        setup.set('paperSize', PAPER_SIZES[paper])
        if context is not None:
            footer = sheet.find(f'{q("headerFooter")}/{q("oddFooter")}')
            if footer is None:
                raise ValueError('The selected worksheet has no print footer.')
            footer.text = (f'&L&"Arial,Regular"&9Fictional example · {context[1]} · {tax_scope}.'
                           '&R&"Arial,Regular"&9Page &P of &N')
            if name == 'Summary':
                cell = sheet.find(f'.//{q("c")}[@r="B6"]')
                if cell is None:
                    raise ValueError('The saved preparation line is missing.')
                inline_text(cell, context[0])
        changed = True
    if name == 'Summary' and dollar_view is not None:
        cell = sheet.find(f'.//{q("c")}[@r="K18"]')
        if cell is None or cell.find(q('f')) is not None:
            raise ValueError('The Summary dollar selector is missing or has changed.')
        inline_text(cell, DOLLAR_VIEWS[dollar_view])
        changed = True
    return changed


def inline_text(cell: etree._Element, value: str) -> None:
    """Write a display-only string on the disposable print sheet."""
    cell.set('t', 'inlineStr')
    for child in list(cell):
        cell.remove(child)
    text = etree.SubElement(etree.SubElement(cell, q('is')), q('t'))
    text.text = value
    if value != value.strip():
        text.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--sheet', choices=('Summary', 'Annual Detail'), default='Summary')
    parser.add_argument('--paper', choices=tuple(PAPER_SIZES), default='letter')
    parser.add_argument('--dollar-view', choices=tuple(DOLLAR_VIEWS),
                        help='Override the selector for a recalculated native Excel preview')
    parser.add_argument('--fictional-footer', action='store_true', help='Show the saved example preparation date in print')
    parser.add_argument('--calc-export', action='store_true', help='Encode verified repeated records for a Calc print copy')
    candidate = parser.add_mutually_exclusive_group()
    candidate.add_argument('--california-candidate', action='store_true', help='Use the audited, fictional v2 candidate')
    candidate.add_argument('--florida-candidate', action='store_true', help='Use the audited, fictional Florida v4 candidate')
    candidate.add_argument('--single-reference', type=Path, help='Verify the exact Single v3 Mac save against this reference')
    candidate.add_argument('--state-filing-candidate', action='store_true',
                           help='Use the audited fictional Single Florida v5 report')
    candidate.add_argument('--state-catalog-desktop', type=Path,
                           help='Use the fictional Texas candidate and its matched saved Mac workbook')
    candidate.add_argument('--six-state-evidence', nargs=2, metavar=('BUNDLE', 'CASE'),
                           help='Use the qualified six-state Mac matrix and example case')
    args = parser.parse_args()
    matrix = (Path(args.six_state_evidence[0]), args.six_state_evidence[1]) if args.six_state_evidence else None
    project(args.source, args.output, args.sheet, args.paper, args.dollar_view, args.fictional_footer,
            calc_export=args.calc_export, california_candidate=args.california_candidate,
            florida_candidate=args.florida_candidate, single_reference=args.single_reference,
            state_filing_candidate=args.state_filing_candidate, state_catalog_desktop=args.state_catalog_desktop,
            six_state_evidence=matrix)
    with args.output.open('rb') as exported:
        print(f'Fictional print projection SHA-256 {file_digest(exported, "sha256").hexdigest()}')
