"""Author the named Missouri trial dependency from the gated retirement workbook."""

from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from os import link
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

import input_order
from author_model import author
from formula_sources import literal_comparisons
from missouri_age65_binding import BINDING_VERSION, read_shared_age65_layout
from missouri_market_trials import MissouriMarketTrials, _require_request_digest
from missouri_reusable_trial import NAMED, NAMED_SELECTOR, author_missouri_reusable_trial1
from missouri_mount_parts import (
    AGE65_BINDING, CALCULATIONS, CASES, SEARCHES, _cells, _literal, _mount_parts, _no_macros, _prepared_route, _write,
)
from missouri_trial1_proof import CONTEXT
from native_risk import _validation
from package_model import pack, paths, read, shared_strings, x
from lxml import etree as E


def _age65_sources(base: ZipFile, donor: ZipFile, source_digest: str) -> tuple[int, str]:
    """Require the exact independently authorized five-year cash donor."""
    _no_macros(base)
    _no_macros(donor)
    common, source = paths(base), paths(donor)
    files = {'[Content_Types].xml', '_rels/.rels', 'xl/workbook.xml', 'xl/_rels/workbook.xml.rels', *source.values()}
    expected_tabs = (*CASES[:2], *CALCULATIONS[:2], 'Prepared Evidence', SEARCHES[1], AGE65_BINDING) + tuple(
        tab for year in range(2029, 2032) for tab in (
            f'Missouri {year}', f'MO {year} Calculation', f'MO {year} Draw Search', f'Missouri {year} Evidence',
        )
    )
    if (tuple(source) != expected_tabs or len(donor.namelist()) != len(files)
            or set(donor.namelist()) != files or set(source) & common.keys()):
        raise ValueError('Use the original five-year age-65 donor package.')
    strings = shared_strings(base)
    binding = _cells(read(donor, source[AGE65_BINDING]))
    evidence = _cells(read(donor, source['Prepared Evidence']))
    if any(_literal(cells.get(address), []) != source_digest for cells, address in ((binding, 'B2'), (evidence, 'B6'))):
        raise ValueError('Use the exact staged shared source named by the age-65 donor.')
    requirements = {'B8': 2027, 'B9': 2028, 'B10': BINDING_VERSION}
    if any(_literal(binding.get(cell), []) != expected for cell, expected in requirements.items()):
        raise ValueError('The age-65 binding must name the 2027 and 2028 cash years.')
    for year in range(2029, 2032):
        dated = _cells(read(donor, source[f'Missouri {year} Evidence']))
        expected = {'B2': source_digest, 'B4': year, 'B5': f'private-shared-missouri-age65-{year}-v1'}
        if any(_literal(dated.get(cell), []) != value for cell, value in expected.items()):
            raise ValueError(f'The continuation requires the matching {year} evidence and shared source.')
    scenario, filing = _literal(binding['B4'], []), _literal(binding['B5'], [])
    if scenario not in (1, 2, 3) or filing not in ('Single', 'Joint'):
        raise ValueError('Use a prepared age-65 Single or Joint scenario.')
    col = 'DEF'[int(scenario) - 1]
    editor = _cells(read(base, common[input_order.SHEET]))
    expected = {'B4': scenario, 'B130': 2026, f'{col}136': 'MO', f'{col}137': filing}
    if any(_literal(editor.get(input_order.ENTRIES[entry]), strings) != value for entry, value in expected.items()):
        raise ValueError('The staged shared Plan Inputs year, state, filing or scenario has changed.')
    budget = input_order.ENTRIES[f'{col}37'] if filing == 'Joint' else 'Fixed'
    if _literal(binding.get('B6'), []) != budget:
        raise ValueError('The age-65 donor names the wrong spending entry.')
    return int(scenario), filing


def _transplant_age65(
    donor: ZipFile, scenario: int, filing: str,
) -> dict[str, E._Element]:
    """Gate both age-65 cash sheets on the selected literal state, scenario and profile."""
    sheets = {name: read(donor, path) for name, path in paths(donor).items()}
    if any(cell.get('s') is not None or cell.get('t') == 's'
           for sheet in sheets.values() for cell in sheet.iter(x('c'))):
        raise ValueError('The age-65 worksheets must use inline, unstyled source cells.')
    active = _prepared_route(scenario, filing)
    refused = 'Choose the reviewed Missouri scenario and filing profile'
    status = '"Open Missouri 2027 to review the 2027–2031 cash results"'
    for name in reversed(CASES):
        result = f"'{name}'!B22"
        status = f'IF({result}="Ready",{status},{result})'
    _write(sheets[AGE65_BINDING], 'D2', f'=IF(EXACT(Inputs!$B$136,"MO"),IF({active},{status},"{refused}"),"")')
    for name in CALCULATIONS:
        cells = _cells(sheets[name])
        formula = cells['B2'].findtext(x('f'))
        _write(sheets[name], 'B2', f'=IFERROR(IF({active},({formula}),"{refused}"),"Check the reviewed Plan Inputs")')
    return sheets


def _wrap(sheet: E._Element, address: str, active: str) -> None:
    """Keep the exact common worksheet formula outside Missouri."""
    fallback = _cells(sheet)[address].findtext(x('f'))
    if not fallback:
        raise ValueError(f'The common market worksheet needs its validated {address} formula.')
    _write(sheet, address, f'=IF(EXACT(Inputs!$B$136,"MO"),{active},{fallback})')


def _market_context(
    source: ZipFile, fixed_source: str, aged_digest: str, scenario: int, profile: str, limit: int, budget: str,
) -> dict[str, object]:
    """Bind all physical selector and market inputs for one dated proof."""
    tabs, strings = paths(source), shared_strings(source)
    controls = []
    if budget != 'Fixed':
        inputs = _cells(read(source, tabs[input_order.SHEET]))
        budget_value = _literal(inputs[budget], strings)
        if not isinstance(budget_value, Decimal):
            raise ValueError('Authorize a literal living budget for the selected Missouri case.')
        controls.append((f"'{input_order.SHEET}'!{budget}", budget_value))
    for sheet, columns, rows in (
        ('Risk_Settings', 'B', (*range(5, 10), *range(14, 27), 29, *range(33, 37))),
        ('Asset_Allocation', 'BCDEF', (*range(6, 11), *range(16, 21), *range(26, 49))),
    ):
        cells = _cells(read(source, tabs[sheet]))
        for row in rows:
            for col in columns:
                address = f'{col}{row}'
                cell = cells.get(address)
                if cell is not None and cell.find(x('f')) is None:
                    value = _literal(cell, strings)
                    if value is not None:
                        controls.append((f"'{sheet}'!{address}", value))
    context: dict[str, object] = {
        'A1': 'Prepared Missouri market inputs', 'A2': 'Approved source SHA-256', 'B2': fixed_source,
        'A3': 'Approved aged donor SHA-256', 'B3': aged_digest,
        'A4': 'Version', 'B4': NAMED, 'A6': 'Scenario', 'B6': scenario, 'A7': 'Filing profile', 'B7': profile,
        'A8': 'Largest fixed trial', 'B8': limit, 'H2': 'Physical input', 'I2': 'Matches',
    }
    for row, (ref, value) in enumerate(controls, 3):
        kind, exact = literal_comparisons(ref, value)
        equal = f'AND({kind},{exact})'
        context.update({f'H{row}': ref, f'I{row}': f'=IFERROR(AND(NOT(_xlfn.ISFORMULA({ref})),{equal}),FALSE())'})
    base_ready = ','.join(f"'{year}'!B22=\"Ready\"" for year in CASES)
    code = NAMED_SELECTOR
    seed, variation, inflation = settings = tuple(f'Risk_Settings!$B${row}' for row in (30, 31, 32))
    literal = ','.join(f'ISNUMBER({ref}),NOT(_xlfn.ISFORMULA({ref}))' for ref in settings)
    context['B5'] = (f"=IFERROR(AND({_prepared_route(scenario, profile)},'{AGE65_BINDING}'!B3,{base_ready},"
                     f'ISNUMBER({code}),NOT(_xlfn.ISFORMULA({code})),{code}=INT({code}),{code}>=1,{code}<={limit},'
                     f'Inputs!$B$130+Inputs!$B$53-Inputs!$B$8=2031,I3:I{2+len(controls)},'
                     f'{literal},{seed}=INT({seed}),{seed}>=0,{seed}<=4294967295,'
                     f'{variation}>=0,{variation}<=1,OR({inflation}=0,{inflation}=1)),FALSE())')
    return context


def author_reusable_missouri_named_source(
    source: Path, aged: Path, request: MissouriMarketTrials, output: Path,
) -> None:
    """Recompile fiscal evidence and mount it on the exact current gated source."""
    if output.suffix != '.xlsx' or output.exists():
        raise ValueError('Use a new macro-free named Missouri workbook.')
    _require_request_digest(request)
    case = request._fixed._case
    nominal, aged_bytes = source.read_bytes(), aged.read_bytes()
    digest, aged_digest = sha256(nominal).hexdigest(), sha256(aged_bytes).hexdigest()
    if (digest, aged_digest) != (case.identity.source_sha256, request._fixed.aged_sha256):
        raise ValueError('Use the identical dated source and donor from the approved Missouri request.')
    with TemporaryDirectory(dir=output.parent) as directory:
        work = Path(directory)
        proof, context, staged = (work / f'{name}.xlsx' for name in ('proof', 'context', 'candidate'))
        source_copy, aged_copy = work / f'approved-source{source.suffix}', work / f'approved-donor{aged.suffix}'
        source_copy.write_bytes(nominal)
        aged_copy.write_bytes(aged_bytes)
        read_shared_age65_layout(source_copy, retirement=True)
        author_missouri_reusable_trial1(case, source_copy, aged_copy, proof, named=True)
        with ZipFile(BytesIO(nominal)) as base, ZipFile(BytesIO(aged_bytes)) as donor, ZipFile(proof) as sampled:
            scenario, profile = _age65_sources(base, donor, digest)
            binding = _cells(read(donor, paths(donor)[AGE65_BINDING]))
            budget = _literal(binding.get('B6'), shared_strings(donor))
            if not isinstance(budget, str):
                raise ValueError('The dated Missouri donor budget source is missing.')
            data = _market_context(base, digest, aged_digest, scenario, profile, request._fixed._market.available, budget)
            author({'order': [CONTEXT], 'cells': {CONTEXT: data}}, context)
            sheets = _transplant_age65(donor, scenario, profile)
            sheets.update({name: read(sampled, part) for name, part in paths(sampled).items()})
            with ZipFile(context) as facts:
                sheets[CONTEXT] = read(facts, paths(facts)[CONTEXT])
            changed = _mount_parts(base, sheets)
            tabs = paths(base)
            market = read(base, tabs['Market_Paths'])
            allowed = f"'{CONTEXT}'!B5"
            guard = _validation()
            if guard.count('Inputs!B70<2') != 1:
                raise ValueError('The common market admission no longer matches the reviewed short-horizon guard.')
            _wrap(market, 'D3', f'IF({allowed},6,0)')
            validation = guard[1:].replace('Inputs!B70<2', 'FALSE()')
            _wrap(market, 'J3', f'IF({allowed},({validation}),"Select an approved Missouri trial")')
            changed[tabs['Market_Paths']] = pack(market)
            risk = read(base, tabs['Risk_Data'])
            _write(risk, 'Z2', NAMED)
            changed[tabs['Risk_Data']] = pack(risk)
            with ZipFile(staged, 'x', ZIP_DEFLATED) as target:
                for item in base.infolist():
                    part = changed.pop(item.filename) if item.filename in changed else base.read(item.filename)
                    target.writestr(item, part)
                for name, part in changed.items():
                    target.writestr(name, part)
        link(staged, output)
