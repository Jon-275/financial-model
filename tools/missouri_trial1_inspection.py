"""Attach Missouri fixed-trial evidence to its approved, recalculated private calibration."""

import argparse
from hashlib import sha256
from io import BytesIO
from os import link
from pathlib import Path
from re import fullmatch
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree as E

from missouri_trial1_proof import CALIBRATION, CONTEXT, INSPECTION, LEDGER, RECEIPT
from package_model import CT, PKG, R, pack, paths, q, read, shared_strings, x
from workbook_layout import _update_sheet_titles


TRIAL_SHEETS = (RECEIPT, LEDGER, *(f'MO Trial {year} {kind}' for year in range(2027, 2032)
                                    for kind in ('Inputs', 'Calc')))
_BOOK, _RELS, _TYPES = 'xl/workbook.xml', 'xl/_rels/workbook.xml.rels', '[Content_Types].xml'
_APP = 'docProps/app.xml'


def _cell(sheet: E._Element, address: str) -> E._Element:
    """Find the one expected phase cell without changing the sheet."""
    matches = sheet.findall(f'.//{x("c")}[@r="{address}"]')
    if len(matches) != 1:
        raise ValueError(f'Missing or repeated inspection cell {address}.')
    return matches[0]


def _literal(cell: E._Element, strings: list[str]) -> str | None:
    """Read the source phase and identities as literals only."""
    if cell.find(x('f')) is not None:
        return None
    if cell.get('t') == 'inlineStr':
        return cell.findtext(f'{x("is")}/{x("t")}')
    raw = cell.findtext(x('v'))
    if cell.get('t') == 's':
        if raw is None or not raw.isascii() or not raw.isdecimal() or int(raw) >= len(strings):
            raise ValueError('The inspection phase uses an invalid shared string.')
        return strings[int(raw)]
    return raw


def _require_binding(sheet: E._Element, strings: list[str], source: str, aged: str, phase: str) -> None:
    """Require both exact source identities and the appropriate private phase."""
    if any(_literal(_cell(sheet, address), strings) != expected for address, expected in
           {'B2': source, 'B3': aged, 'B4': phase, 'B8': '1'}.items()):
        raise ValueError('Source or aged donor SHA-256, private phase or fixed selector does not match.')
    if _cell(sheet, 'B8').get('t') not in (None, 'n'):
        raise ValueError('The private inspection requires numeric fixed selector 1.')


def _promote(cell: E._Element) -> None:
    """Replace only the existing phase label, retaining its position and style."""
    for child in list(cell):
        cell.remove(child)
    cell.set('t', 'inlineStr')
    E.SubElement(E.SubElement(cell, x('is')), x('t')).text = INSPECTION


def _append_sheets(base: ZipFile, donor: ZipFile, incoming: dict[str, str]) -> dict[str, bytes]:
    """Append the proof without rewriting original worksheet formulas or relationships."""
    book, rels, types = (read(base, part) for part in (_BOOK, _RELS, _TYPES))
    sheets = book.find(x('sheets'))
    next_id = max(int(tab.get('sheetId')) for tab in sheets) + 1
    used_ids = {rel.get('Id') for rel in rels}
    known = set(base.namelist())
    changes = {}
    for offset, (name, source_part) in enumerate(incoming.items()):
        key = f'moFixedTrial1{offset}'
        relative = f'worksheets/moFixedTrial1{offset}.xml'
        part = f'xl/{relative}'
        if key in used_ids or part in known:
            raise ValueError('A fixed-trial worksheet part already exists in the calibration.')
        tab = E.SubElement(sheets, x('sheet'), name=name, sheetId=str(next_id + offset), attrib={q(R, 'id'): key})
        if name != LEDGER:
            tab.set('state', 'hidden')
        E.SubElement(rels, q(PKG, 'Relationship'), Id=key, Type=R + '/worksheet', Target=relative)
        E.SubElement(types, q(CT, 'Override'), PartName=f'/{part}',
                     ContentType='application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml')
        changes[part] = donor.read(source_part)
    calculation = book.find(x('calcPr'))
    if calculation is None:
        calculation = E.SubElement(book, x('calcPr'))
    calculation.set('calcMode', 'auto')
    calculation.set('fullCalcOnLoad', '1')
    if _APP in known:
        app = read(base, _APP)
        _update_sheet_titles(app, [tab.get('name') for tab in sheets])
        changes[_APP] = pack(app)
    changes.update({_BOOK: pack(book), _RELS: pack(rels), _TYPES: pack(types)})
    return changes


def mount_missouri_trial1_inspection(
    calibration: Path, trial: Path, output: Path, *, calibration_sha256: str, trial_sha256: str,
    source_sha256: str, aged_sha256: str,
) -> None:
    """Mount exact approved evidence in a new workbook without enabling the shared runner."""
    if output.suffix != '.xlsx' or output.exists():
        raise ValueError('Use a separate new macro-free .xlsx for the fixed-trial inspection.')
    if any(not fullmatch(r'[0-9a-f]{64}', digest) for digest in
           (calibration_sha256, trial_sha256, source_sha256, aged_sha256)):
        raise ValueError('Provide the four approved SHA-256 values.')
    calibrated_bytes, proof_bytes = calibration.read_bytes(), trial.read_bytes()
    if sha256(calibrated_bytes).hexdigest() != calibration_sha256 or sha256(proof_bytes).hexdigest() != trial_sha256:
        raise ValueError('Calibration or fixed trial evidence SHA-256 does not match.')
    with ZipFile(BytesIO(calibrated_bytes)) as base, ZipFile(BytesIO(proof_bytes)) as donor:
        existing, incoming = paths(base), paths(donor)
        known = set(base.namelist())
        expected = {_BOOK, _RELS, _TYPES, '_rels/.rels', *incoming.values()}
        if (tuple(incoming) != TRIAL_SHEETS or set(donor.namelist()) != expected
                or len(donor.namelist()) != len(expected) or b'macroEnabled' in donor.read(_TYPES)):
            raise ValueError('Use the original sealed fixed Missouri trial evidence package.')
        if any(cell.get('s') is not None or cell.get('t') == 's'
               for part in incoming.values() for cell in read(donor, part).iter(x('c'))):
            raise ValueError('The fixed trial evidence must contain inline, unstyled cells.')
        if (len(known) != len(base.namelist()) or b'macroEnabled' in base.read(_TYPES)
                or any(name.casefold().startswith(('xl/vba', 'xl/externallinks/')) for name in known)
                or 'xl/calcChain.xml' in known):
            raise ValueError('Use the approved macro-free Calc calibration without external workbooks or a stale chain.')
        if {name.casefold() for name in existing} & {name.casefold() for name in incoming}:
            raise ValueError('Fixed trial evidence is already present in the private calibration.')
        if not {CONTEXT, 'Risk_Data', 'Market_Paths'} <= existing.keys():
            raise ValueError('Use the original private calibration with its common Market_Paths worksheet.')
        context, risk = (read(base, existing[name]) for name in (CONTEXT, 'Risk_Data'))
        strings = shared_strings(base)
        _require_binding(context, strings, source_sha256, aged_sha256, CALIBRATION)
        _require_binding(read(donor, incoming[RECEIPT]), [], source_sha256, aged_sha256, INSPECTION)
        ready = _cell(context, 'B5')
        if (ready.find(x('f')) is None or ready.get('t') != 'b' or ready.findtext(x('v')) != '1'
                or _literal(_cell(risk, 'Z2'), strings) != CALIBRATION):
            raise ValueError('Use the approved recalculated calibration with a ready live context and generator-only marker.')
        for name, sheet, address in ((CONTEXT, context, 'B4'), ('Risk_Data', risk, 'Z2')):
            _promote(_cell(sheet, address))
        changes = _append_sheets(base, donor, incoming)
        changes.update({existing[CONTEXT]: pack(context), existing['Risk_Data']: pack(risk)})
        with TemporaryDirectory(dir=output.parent, prefix='.mo-trial1-') as directory:
            staged = Path(directory) / 'inspection.xlsx'
            with ZipFile(staged, 'x', ZIP_DEFLATED, compresslevel=5) as joined:
                for part in base.namelist():
                    joined.writestr(part, changes.pop(part) if part in changes else base.read(part))
                for part, payload in changes.items():
                    joined.writestr(part, payload)
            link(staged, output)


def main() -> None:
    """Run the private mount with explicit approved identities."""
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('calibration', 'trial', 'output'):
        parser.add_argument(name, type=Path)
    for name in ('calibration', 'trial', 'source', 'aged'):
        parser.add_argument(f'--{name}-sha256', required=True)
    mount_missouri_trial1_inspection(**vars(parser.parse_args()))


if __name__ == '__main__':
    main()
