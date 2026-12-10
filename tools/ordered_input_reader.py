"""Read the active literals at their visible positions in the ordered preview."""

from collections.abc import Iterator

from openpyxl.cell.read_only import EmptyCell, ReadOnlyCell
from openpyxl.utils.cell import get_column_letter
from openpyxl.workbook.workbook import Workbook
from openpyxl.worksheet._read_only import ReadOnlyWorksheet

import input_order

Cell = ReadOnlyCell | EmptyCell


class OrderedInputs:
    """Expose verified editor entries at their logical model addresses."""

    def __init__(self, model: ReadOnlyWorksheet, editor: ReadOnlyWorksheet) -> None:
        """Read the editor once and confirm the model uses every entry."""
        self.model = model
        self.entries: dict[str, Cell] = {}
        self.entries_layout: dict[str, str]
        first = input_order.EXPENSE_FIRST
        visible = self._cells(editor, rows=first + 7, columns=6)
        canonical = self._cells(model, rows=max(input_order.ROWS), columns=6)
        entries = self.entries_layout = self.layout(canonical)
        for source, target in entries.items():
            if canonical[source].value != input_order.relay(source, entries):
                raise ValueError(f'The calculation link to {target} has changed.')
            self.entries[source] = visible[target]

    @staticmethod
    def layout(canonical: dict[str, Cell]) -> dict[str, str]:
        """Use the current entries, or the earlier ones when the spouse credit start age is absent."""
        spouse = f'D{input_order.SPOUSE_MARKETPLACE_START_ROW}'
        if canonical[spouse].value == input_order.relay(spouse):
            return input_order.ENTRIES
        return input_order.EARLIER_ENTRIES

    @staticmethod
    def _cells(sheet: ReadOnlyWorksheet, *, rows: int, columns: int) -> dict[str, Cell]:
        """Index by row and column so blank input cells still have addresses."""
        return {
            f'{get_column_letter(column)}{row}': cell
            for row, values in enumerate(sheet.iter_rows(min_row=1, max_row=rows, max_col=columns), 1)
            for column, cell in enumerate(values, 1)
        }

    def __getitem__(self, address: str) -> Cell:
        """Read a literal from the editable sheet or the unchanged model cell."""
        if address in self.entries:
            return self.entries[address]
        return self.model[address]

    def iter_rows(self, *, min_row: int, max_row: int, max_col: int) -> Iterator[tuple[Cell, ...]]:
        """Walk canonical rows, substituting their corresponding editable entries."""
        for row, values in enumerate(
            self.model.iter_rows(min_row=min_row, max_row=max_row, max_col=max_col), min_row,
        ):
            yield tuple(
                self.entries.get(f'{get_column_letter(column)}{row}', cell)
                for column, cell in enumerate(values, 1)
            )


class OrderedInputWorkbook:
    """Provide the logical Inputs sheet to the independent scenario reader."""

    def __init__(self, workbook: Workbook, *, versions: tuple[str, ...] = (
        input_order.VERSION, input_order.NATIVE_VERSION,
    ), expected_layout: str | None = None) -> None:
        """Require the explicit layout marker before admitting a reordered preview."""
        self.workbook = workbook
        self.sheetnames = workbook.sheetnames
        model = workbook['Inputs']
        self.version = model[input_order.MARKER].value
        layouts = versions if expected_layout is None else (expected_layout,)
        if self.version not in layouts:
            raise ValueError('Missing the ordered input layout version.')
        self.inputs = OrderedInputs(model, workbook[input_order.SHEET])

    def __getitem__(self, sheet: str) -> ReadOnlyWorksheet | OrderedInputs:
        """Resolve canonical Inputs and delegate other workbook sheets."""
        return self.inputs if sheet == 'Inputs' else self.workbook[sheet]
