"""Write a read-only, fictional one-year California MFS funding workbook."""

from argparse import ArgumentParser
from collections.abc import Iterable
from decimal import Context, Decimal, ROUND_HALF_EVEN, localcontext
from hashlib import sha256
from os import link
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from typing import cast

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.worksheet import Worksheet

from cell_numbers import CellNumbers
from mfs_synthetic_manifest import MANIFEST_SCHEMA, ManifestError, MfsFundingManifest, parse_manifest, read_manifest
from risk_engine.mfs_allocation import LOSS_LIMIT, MfsCashTrial, UnsupportedMfsCase, evaluate_mfs_trial
from risk_engine.mfs_tax import Mfs2026Return, fund_mfs_2026, price_mfs_2026_return


SCHEMA = 'mfs-2026-one-year-v1'
SHEETS = ('MFS Diagnostic', 'MFS Inputs', 'MFS Returns', 'MFS Audit')
MONEY = '$#,##0.00;($#,##0.00)'
MARGIN = '$#,##0.0000;($#,##0.0000)'
CellValue = str | int | Decimal | None


def _rows(sheet: Worksheet, values: Iterable[tuple[CellValue, ...]], numbers: CellNumbers, *,
          literal: bool = False) -> None:
    """Populate plain inputs and format calculated amounts consistently.

    Every ``Decimal`` amount goes through ``numbers``: -0 is written as 0 and named, and a
    subnormal amount is refused, naming its cell (``cell_numbers``).
    """
    for row in values:
        sheet.append(row)
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, Decimal):
                cell.value = numbers.cell(f'{sheet.title}!{cell.coordinate}', cell.value)
        for cell in sheet[sheet.max_row][1:]:
            if isinstance(cell.value, str) and literal:
                cell.data_type = 's'
            if cell.data_type in ('n', 'f'):
                cell.number_format = MONEY


def _inputs(sheet: Worksheet, model: MfsFundingManifest, digest: str, numbers: CellNumbers) -> None:
    """Show the accepted assumptions and separate owner records."""
    home, pool = model.household, model.brokerage
    _rows(sheet, [
        ('Fictional input record',), ('Source SHA-256', digest), ('Tax year', home.tax_year),
        ('State tax policy', f'{home.jurisdiction} / {home.state_policy_version}'),
        ('Brokerage pool', pool.pool_id), ('Brokerage classification / separate owner', pool.classification, pool.owner_id),
        ('Full-year US and CA residence / CA domicile', 'Confirmed'), ('Married and cohabiting all year', 'Confirmed'),
        ('Brokerage holding period', 'Long-term only'), ('Opening brokerage value', pool.value),
        ('Opening federal brokerage basis', pool.adjusted_basis.federal),
        ('Opening California brokerage basis', pool.adjusted_basis.california),
        ('Household spending', model.spending), ('Maximum draw', model.max_draw),
        ('Qualifying health coverage', 'Full year for both'), ('Marketplace credit or advance', 'None'),
        ('Health premiums in household spending', 'Included'), ('Input schema', MANIFEST_SCHEMA),
        ('Owner facts', *(owner.taxpayer_id for owner in model.owners)),
        ('Age', *(owner.age for owner in model.owners)),
        ('Federal filing status', *(owner.federal_status for owner in model.owners)),
        ('California filing status', *(owner.california_status for owner in model.owners)),
        ('Deduction', 'Standard', 'Standard'), ('Wage ownership', 'Community', 'Community'),
        ('Actual covered wages', *(owner.actual_covered_wages for owner in model.owners)),
        ('Opening federal capital loss', *(owner.opening_losses.federal for owner in model.owners)),
        ('Opening California capital loss', *(owner.opening_losses.california for owner in model.owners)),
        ('Opening loss ownership', 'Verified', 'Verified'),
        ('NIIT provenance of federal opening loss',
         *('Confirmed' if owner.opening_losses.federal else 'No opening loss' for owner in model.owners)),
    ], numbers, literal=True)
    sheet.merge_cells('B2:D2')
    for address in ('B3', 'B20', 'C20'):
        sheet[address].number_format = '0'


def _returns(sheet: Worksheet, selected: MfsCashTrial, numbers: CellNumbers) -> None:
    """Expose the selected per-owner Python tax components and worksheet totals."""
    owner_audit = []
    for column, obligation in zip('BC', selected.obligations, strict=True):
        value = cast(Mfs2026Return, obligation)
        base, inputs = value.allocation, f"'MFS Inputs'!{column}"
        owner_audit.append((
            f'={inputs}19', f'={inputs}25', base.income_tax_wages, base.brokerage_proceeds,
            base.basis_released.federal, base.basis_released.california, f'={column}7-{column}8', f'={column}7-{column}9',
            value.federal_agi, value.california_agi, value.federal_ordinary, value.federal_preferential,
            value.federal_tentative_amt, value.federal_amt, value.niit, f'=SUM({column}14:{column}15,{column}17:{column}18)',
            value.california_income_tax, value.social_security, value.medicare, value.additional_medicare,
            value.california_sdi, f'=SUM({column}21:{column}24)', f'=SUM({column}19:{column}20,{column}25)',
            f'=MAX(0,{inputs}26-{column}10-{LOSS_LIMIT})', f'=MAX(0,{inputs}27-{column}11-{LOSS_LIMIT})',
        ))
    labels = ('Owner', 'Actual covered wages', 'Allocated income-tax wages', 'Sale proceeds', 'Federal basis released',
              'California basis released', 'Federal gain realized', 'California gain realized', 'Federal AGI',
              'California AGI', 'Federal ordinary tax', 'Federal tax on long-term gains', 'Tentative federal AMT',
              'Federal AMT due', 'Net investment income tax', 'Federal income tax', 'California income tax',
              'Social Security', 'Medicare', 'Additional Medicare Tax', 'California SDI', 'Employee payroll and SDI',
              'Total obligations', 'Closing federal capital loss', 'Closing California capital loss')
    _rows(sheet, [('Two separate returns',), ('Selected household draw', "='MFS Diagnostic'!B7"), ()], numbers)
    _rows(sheet, zip(labels, *owner_audit, strict=True), numbers)
    for row in sheet.iter_rows(min_row=14, max_row=26, min_col=2, max_col=3):
        for cell in row:
            cell.number_format = MARGIN


def _funding(sheet: Worksheet, selected: MfsCashTrial, numbers: CellNumbers) -> None:
    """Reconcile gross cash and priced obligations for the selected draw."""
    inputs, returns = "'MFS Inputs'!", "'MFS Returns'!"
    _rows(sheet, [
        ('2026 California MFS funding',), ('Diagnostic schema', SCHEMA),
        ('Read-only fictional snapshot', 'Build a new workbook to change inputs.'), (),
        ('Funding decision', 'Covered' if selected.cash_covered else 'Shortfall at draw limit'),
        ('Gross wages', f'=SUM({returns}B5:C5)'), ('Selected brokerage draw', selected.brokerage_draw),
        ('Household spending', f'={inputs}B13'), ('Federal income tax', f'=SUM({returns}B19:C19)'),
        ('California income tax', f'=SUM({returns}B20:C20)'), ('Employee payroll and SDI', f'=SUM({returns}B25:C25)'),
        ('Total obligations', '=SUM(B9:B11)'), ('Cash margin', '=B6+B7-B8-B12'), ('Funding shortfall', '=MAX(0,-B13)'),
        ('Closing brokerage value', f'={inputs}B10-B7'),
        ('Closing federal brokerage basis', f'={inputs}B11-SUM({returns}B8:C8)'),
        ('Closing California brokerage basis', f'={inputs}B12-SUM({returns}B9:C9)'), ('Draw limit', f'={inputs}B14'),
        ('Tax amounts are before return-form rounding.',),
    ], numbers)
    sheet.merge_cells('B3:D3')
    for row in range(9, 15):
        sheet[f'B{row}'].number_format = MARGIN


def _audit(sheet: Worksheet, selected: MfsCashTrial, previous: MfsCashTrial | None,
           numbers: CellNumbers) -> None:
    """Compare live sheet sums with the exact Python quote and draw witness."""
    funding, returns = "'MFS Diagnostic'!", "'MFS Returns'!"
    a, b = selected.obligations
    checks = (
        ('Gross wages', f'={funding}B6', selected.gross_wages),
        ('Allocated income-tax wages', f'=SUM({returns}B6:C6)', selected.gross_wages),
        ('Allocated brokerage proceeds', f'=SUM({returns}B7:C7)', selected.brokerage_draw),
        ('Federal tax for first owner', f'={returns}B19', a.federal_income_tax),
        ('Federal tax for second owner', f'={returns}C19', b.federal_income_tax),
        ('Total obligations', f'={funding}B12', selected.tax_and_payroll), ('Cash margin', f'={funding}B13', selected.cash_margin),
        ('Closing brokerage value', f'={funding}B15', selected.closing_value),
        ('Closing federal basis', f'={funding}B16', selected.closing_basis.federal),
        ('Closing California basis', f'={funding}B17', selected.closing_basis.california),
        ('Closing federal loss for first owner', f'={returns}B27', a.closing_losses.federal),
        ('Closing federal loss for second owner', f'={returns}C27', b.closing_losses.federal),
        ('Closing California loss for first owner', f'={returns}B28', a.closing_losses.california),
        ('Closing California loss for second owner', f'={returns}C28', b.closing_losses.california),
    )
    _rows(sheet, [('Reconcile the decision',), ('Check', 'Worksheet', 'Python quote', 'Result')], numbers)
    _rows(sheet, [(*item, f'=IF(ABS(B{row}-C{row})<=MAX(0.000001,ABS(C{row})*1E-14),"Matches","Review")')
                  for row, item in enumerate(checks, 3)], numbers)
    _rows(sheet, [(), ('Draw test',), ('Smaller draw tested', previous.brokerage_draw if previous else 'None'),
                  ('Margin at smaller draw', previous.cash_margin if previous else None), (
        'Draw decision check',
        f'=IF(IF({funding}B5="Covered",AND(C9>=0,OR({funding}B7=0,AND(ISNUMBER(B20),B20<0,B19={funding}B7-1))),'
        f'AND(C9<0,{funding}B7={funding}B18)),"Pass","Review")',
    )], numbers)
    for address in ('B9', 'C9', 'B20'):
        sheet[address].number_format = MARGIN


def write_mfs_workbook(source: bytes, destination: Path) -> CellNumbers:
    """Price one fictional manifest, write a new protected XLSX snapshot and return its cell-rule count.

    A subnormal amount is refused, naming its cell, before the workbook is saved.
    """
    if destination.suffix.lower() != '.xlsx':
        raise ValueError('Use a new .xlsx output path.')
    model = parse_manifest(source)
    args = model.household, model.owners, model.brokerage
    with localcontext(Context(prec=28, rounding=ROUND_HALF_EVEN)):
        selected = fund_mfs_2026(*args, model.spending, max_draw=model.max_draw)
        previous = (evaluate_mfs_trial(*args, selected.brokerage_draw - 1, model.spending, price_mfs_2026_return)
                    if selected.cash_covered and selected.brokerage_draw else None)
        book = Workbook()
        book.remove(book.active)
        funding, inputs, returns, audit = (book.create_sheet(name) for name in SHEETS)
        book.properties.creator = 'Retirement Planner'
        book.calculation.calcMode = 'auto'
        book.security.lockStructure = True
        book.defined_names.add(DefinedName('_MFS_DIAGNOSTIC_V1', attr_text="'MFS Diagnostic'!$B$2"))
        numbers = CellNumbers()
        _inputs(inputs, model, sha256(source).hexdigest(), numbers)
        _returns(returns, selected, numbers)
        _funding(funding, selected, numbers)
        _audit(audit, selected, previous, numbers)
    for sheet, headers in ((funding, (1, 5)), (inputs, (1, 19)), (returns, (1, 4)), (audit, (1, 2, 18))):
        sheet.protection.sheet = True
        sheet.sheet_view.showGridLines = False
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_setup.orientation = 'landscape'
        sheet.page_setup.fitToWidth = 1
        sheet.page_setup.fitToHeight = 1
        for column, width in zip('ABCD', (45, 29, 26, 14), strict=True):
            sheet.column_dimensions[column].width = width
        for row in headers:
            sheet.row_dimensions[row].height = 22
            for cell in sheet[row][:4]:
                cell.fill = PatternFill('solid', fgColor='243747')
                cell.font = Font(bold=True, color='FFFFFF')
    with TemporaryDirectory(dir=destination.parent) as folder:
        temporary = Path(folder) / 'diagnostic.xlsx'
        book.save(temporary)
        link(temporary, destination)
    return numbers


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('output', type=Path)
    options = parser.parse_args()
    try:
        numbers = write_mfs_workbook(read_manifest(options.manifest), options.output)
    except OSError:
        sys.exit('Use a readable fictional manifest and a new output path.')
    except (ManifestError, UnsupportedMfsCase) as error:
        sys.exit(f'{error.reason}: {error}')
    except ValueError as error:
        sys.exit(str(error))
    print(numbers.report(), flush=True)
