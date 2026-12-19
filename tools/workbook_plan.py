"""Bind a generated workbook plan to its template and authored handoff."""

from dataclasses import dataclass
from hashlib import file_digest, sha256
import json
from pathlib import Path
import re
from typing import Any

from cell_numbers import CellNumbers


SCHEMA = 'retirement-workbook-plan-v1'
_REQUIRED_MAPS = ('cells', 'styles', 'shared')


def plan_digest(path: Path) -> str:
    """Read a build input's SHA-256 without copying its contents into memory."""
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


@dataclass(frozen=True, slots=True)
class WorkbookPlan:
    """Carry the compiled cells and an exact inter-stage receipt."""

    values: dict[str, Any]
    template_sha256: str | None
    author_receipt: bytes | None

    def require_template(self, template: Path) -> None:
        """Stop before packaging if the template differs from the compiled source."""
        if self.template_sha256 is not None and plan_digest(template) != self.template_sha256:
            raise ValueError('This plan was compiled from a different workbook template.')

    def require_author_receipt(self, receipt: bytes) -> None:
        """Stop before packaging if the authored package came from another plan."""
        if self.author_receipt is not None and receipt != self.author_receipt:
            raise ValueError('This authored package used a different workbook plan.')


def _validate(values: dict[str, Any]) -> str:
    """Validate the versioned workbook layout required by the author and packager."""
    if values.get('schema') != SCHEMA:
        raise ValueError('Unsupported workbook plan schema.')
    template = values.get('template_sha256')
    if type(template) is not str or re.fullmatch(r'[a-f0-9]{64}', template) is None:
        raise ValueError('The workbook plan needs the template SHA-256.')
    order = values.get('order')
    if (type(order) is not list or not order
            or any(type(name) is not str or not name for name in order)
            or len({name.casefold() for name in order}) != len(order)):
        raise ValueError('The workbook plan needs a unique ordered sheet list.')
    expected_sheets = set(order)
    for section in _REQUIRED_MAPS:
        by_sheet = values.get(section)
        if not isinstance(by_sheet, dict):
            raise ValueError(f'Workbook plan {section} must contain a sheet map.')
        unexpected = sorted(set(by_sheet) - expected_sheets)
        if unexpected:
            raise ValueError(f'Workbook plan {section} refers to unordered sheets: {", ".join(unexpected)}.')
        if any(not isinstance(sheet, dict) for sheet in by_sheet.values()):
            raise ValueError(f'Workbook plan {section} must contain a map for each sheet.')
    return template


def read_plan(path: Path) -> WorkbookPlan:
    """Read a versioned build plan or a historical unversioned plan."""
    payload = path.read_bytes()
    values = json.loads(payload)
    if type(values) is not dict:
        raise ValueError('The workbook plan must be an object.')
    if 'schema' not in values:
        return WorkbookPlan(values, None, None)
    template = _validate(values)
    receipt = f'{SCHEMA}:{sha256(payload).hexdigest()}'.encode('ascii')
    return WorkbookPlan(values, template, receipt)


def write_plan(path: Path, values: dict[str, Any], template_sha256: str) -> CellNumbers:
    """Emit the template fingerprint and compiler schema with the authored cells.

    Every numeric constant follows the cell rules (``cell_numbers``): -0 is written as 0 and
    named in the returned ``CellNumbers``; a subnormal constant is refused, naming its cell,
    before the plan is written.
    """
    numbers = CellNumbers()
    cells = {sheet: {address: numbers.cell(f'{sheet}!{address}', value) if isinstance(value, float) else value
                     for address, value in by_address.items()}
             for sheet, by_address in values.get('cells', {}).items()}
    payload = {**values, 'cells': cells, 'schema': SCHEMA, 'template_sha256': template_sha256}
    _validate(payload)
    path.write_text(json.dumps(payload, separators=(',', ':'), allow_nan=False), encoding='utf-8')
    return numbers
