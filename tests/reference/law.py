"""Load and check the law fixtures in law.json. Standard library only.

Each fixture has one status:

- "verified": the value was read in the cited official source for the fixture's year.
- "confirmed_indirectly": official sources support the value, but it was not read as a
  final figure for that year (an estimate, a statute applied to a later year, an
  inference). The fixture's qualification says which.
- "verified_other_basis": the value was read in the cited source, but the owner chose
  another publication's figure. It is kept only to reproduce v1.7.0.
- "repo_asserted": the value only repeats a line of this repository; nobody has compared
  it with a source, so it may carry no retrieval date, hash or evidence row.

Every checked status needs a document, section, URL, retrieval date, file hash and the
row of law_verification.json that records the check. That row must be about the fixture:
it carries the fixture's id or names it under "supports". No person signs a fixture: the
owner decided on 2026-12-15 that the documentation links confirm them.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

LAW_FILE = Path(__file__).with_name('law.json')
VERIFICATION_FILE = Path(__file__).with_name('law_verification.json')
STATUSES = ('repo_asserted', 'verified', 'confirmed_indirectly', 'verified_other_basis')
# Statuses that must say in a qualification why the value is not simply verified.
QUALIFIED = ('confirmed_indirectly', 'verified_other_basis')
QUOTE_WORDS = 15
_KEYS = {'id', 'fixture', 'quantity', 'year', 'value', 'source', 'retrieved', 'sha256', 'quote', 'evidence_row', 'status', 'asserted_at'}
_OPTIONAL = {'note', 'stated', 'qualification', 'corroboration'}
_SOURCE_KEYS = {'agency', 'document', 'section', 'url', 'cited_at'}
_PLACE = re.compile(r'[\w./-]+:\d+(-\d+)?')
_HASH = re.compile(r'[0-9a-f]{64}')
_MISSING_KEYS = {'fixture', 'quantity', 'reason', 'relied_on_by', 'seen_at'}
_ROW_KEYS = {'row', 'id', 'quantity', 'year', 'fixture_value', 'verdict', 'source_value', 'url', 'document', 'sha256', 'bytes', 'section',
             'quote', 'retrieved', 'notes'}
_ROW_OPTIONAL = {'corroborating_sources', 'supports', 'origin'}
# A path on the machine that ran the check, and first-person wording: neither belongs in the committed record.
_LOCAL_PATH = re.compile(r'(?<![\w/.%-])(?:dl/|/(?:tmp|private|Users|home|var)/)')
_FIRST_PERSON = re.compile(r"\b(?:I|me|my|we|our|us)\b")


@dataclass(frozen=True)
class Fixture:
    """One recorded quantity: its values, its source and hash, where the repository states it and its status."""
    id: str
    group: int
    quantity: str
    year: int | None
    values: tuple[Decimal, ...]
    is_list: bool
    source: dict[str, str | None]
    status: str
    asserted_at: str | None
    stated: tuple[Decimal, ...]
    retrieved: str | None = None
    sha256: str | None = None
    quote: str | None = None
    evidence_row: int | None = None
    qualification: str = ''
    corroboration: tuple[dict[str, str], ...] = ()


@dataclass(frozen=True)
class Law:
    """All fixtures by id, plus the quantities the work relies on that have no fixture, each with its reason."""
    fixtures: dict[str, Fixture]
    not_yet_fixtured: tuple[dict[str, object], ...]

    def value(self, fixture_id: str) -> Decimal:
        """Return the single value of a scalar fixture."""
        fixture = self.fixtures[fixture_id]
        if fixture.is_list:
            raise ValueError(f'{fixture_id} is a list; use values()')
        return fixture.values[0]

    def values(self, fixture_id: str) -> tuple[Decimal, ...]:
        """Return every value of a list fixture."""
        fixture = self.fixtures[fixture_id]
        if not fixture.is_list:
            raise ValueError(f'{fixture_id} is a single value; use value()')
        return fixture.values

    def counts(self) -> dict[str, int]:
        """Return the number of fixtures in each status, including statuses with none."""
        found = Counter(fixture.status for fixture in self.fixtures.values())
        return {status: found[status] for status in STATUSES}

    def changed(self, fixture_id: str, values: tuple[Decimal, ...]) -> Law:
        """Return a copy with one fixture's values replaced, for tests that plant a wrong value."""
        return Law({**self.fixtures, fixture_id: replace(self.fixtures[fixture_id], values=values)}, self.not_yet_fixtured)


def _number(text: object, where: str) -> Decimal:
    """Parse a value written as a JSON string; a JSON number is refused because it may pass through a float."""
    if type(text) is not str:
        raise ValueError(f'{where}: write values as strings, got {text!r}')
    value = Decimal(text)
    if not value.is_finite():
        raise ValueError(f'{where}: {text} is not finite')
    return value


def _short(quote: object) -> bool:
    """Say whether a quote is absent or a non-empty text under the word limit."""
    return quote is None or type(quote) is str and 0 < len(quote.split()) < QUOTE_WORDS


def _missing(item: object) -> dict[str, object]:
    """Check one not_yet_fixtured entry: its group or null, what it is, why it has no fixture, what rests on it and where it is seen."""
    if not isinstance(item, dict) or set(item) != _MISSING_KEYS:
        raise ValueError(f'each not_yet_fixtured entry needs {sorted(_MISSING_KEYS)}')
    group, seen = item['fixture'], item['seen_at']
    if not (group is None or type(group) is int and group in range(1, 8)):
        raise ValueError(f'not_yet_fixtured {item["quantity"]!r}: fixture must be 1 to 7, or null for a quantity outside the groups')
    if not all(type(item[key]) is str and item[key].strip() for key in ('quantity', 'reason', 'relied_on_by')):
        raise ValueError(f'not_yet_fixtured {item["quantity"]!r}: quantity, reason and relied_on_by must be text')
    if not (isinstance(seen, list) and seen and all(type(place) is str and place.strip() for place in seen)):
        raise ValueError(f'not_yet_fixtured {item["quantity"]!r}: seen_at must list at least one place')
    return dict(item)


def _fixture(entry: dict[str, Any]) -> Fixture:
    """Check one entry and return it; any missing, extra or inconsistent field raises ValueError."""
    where = str(entry.get('id'))
    if not _KEYS <= set(entry) <= _KEYS | _OPTIONAL:
        raise ValueError(f'{where}: fields must be {sorted(_KEYS)} plus optional {sorted(_OPTIONAL)}')
    source = entry['source']
    if not isinstance(source, dict) or set(source) != _SOURCE_KEYS or not all(source[key] for key in ('agency', 'document')):
        raise ValueError(f'{where}: source needs agency, document, section, url and cited_at')
    if type(entry['fixture']) is not int or entry['fixture'] not in range(1, 8) or not entry['quantity'] or not (entry['year'] is None or type(entry['year']) is int):
        raise ValueError(f'{where}: fixture must be 1 to 7, with a quantity and a whole year or null')
    status, placed = entry['status'], entry['asserted_at']
    if status not in STATUSES:
        raise ValueError(f'{where}: status must be one of {STATUSES}')
    if not (_PLACE.fullmatch(str(placed)) and source['cited_at'] or placed is None and status != 'repo_asserted'):
        raise ValueError(f'{where}: asserted_at must be file:line or file:line-line with a cited_at; only a checked fixture may have none')
    review = (entry['retrieved'], entry['sha256'], entry['quote'], entry['evidence_row'])
    qualification, quote = entry.get('qualification', ''), entry['quote']
    if type(qualification) is not str or 'qualification' in entry and not qualification.strip():
        raise ValueError(f'{where}: a qualification must be text')
    if status == 'repo_asserted':
        if review != (None, None, None, None) or entry.get('corroboration'):
            raise ValueError(f'{where}: a repo_asserted fixture must have null retrieved, sha256, quote and evidence_row')
    else:
        if not (type(entry['retrieved']) is str and _HASH.fullmatch(str(entry['sha256'])) and source['url'] and source['section']
                and type(entry['evidence_row']) is int and entry['evidence_row'] > 0):
            raise ValueError(f'{where}: a {status} fixture needs a retrieval date, a sha256, an evidence row, a section and a URL')
        date.fromisoformat(entry['retrieved'])
        if status in QUALIFIED and not qualification:
            raise ValueError(f'{where}: a {status} fixture must say in a qualification what was inferred or why it is kept')
    if not _short(quote):
        raise ValueError(f'{where}: a quote must be under {QUOTE_WORDS} words')
    corroboration = entry.get('corroboration', [])
    if not isinstance(corroboration, list) or any(
            not isinstance(item, dict) or set(item) != {'document', 'url', 'sha256'} or not item['document'] or not item['url']
            or not _HASH.fullmatch(str(item['sha256'])) for item in corroboration):
        raise ValueError(f'{where}: each corroboration needs a document, a url and a sha256')
    raw = entry['value']
    is_list = isinstance(raw, list)
    values = tuple(_number(item, where) for item in (raw if is_list else [raw]))
    if not values:
        raise ValueError(f'{where}: value is empty')
    stated = tuple(_number(item, where) for item in entry.get('stated', ())) or values
    return Fixture(where, entry['fixture'], entry['quantity'], entry['year'], values, is_list,
                   dict(source), status, placed, stated, entry['retrieved'], entry['sha256'], quote, entry['evidence_row'],
                   qualification, tuple(dict(item) for item in corroboration))


def parse(document: dict[str, Any]) -> Law:
    """Check a whole law document and return it; duplicate ids and unknown top-level fields raise ValueError."""
    if set(document) != {'schema', 'notice', 'fixtures', 'not_yet_fixtured'} or document['schema'] != 2:
        raise ValueError('law document must hold schema 2, notice, fixtures and not_yet_fixtured')
    fixtures: dict[str, Fixture] = {}
    for entry in document['fixtures']:
        fixture = _fixture(entry)
        if fixture.id in fixtures:
            raise ValueError(f'{fixture.id}: duplicate fixture id')
        fixtures[fixture.id] = fixture
    return Law(fixtures, tuple(_missing(item) for item in document['not_yet_fixtured']))


def load(path: Path = LAW_FILE) -> Law:
    """Read and check a law file."""
    return parse(json.loads(path.read_text(encoding='utf-8')))


def recorded_hashes(record: dict[str, Any]) -> dict[int, set[str]]:
    """Return, for each row of a verification record, every file hash the row records.

    A row records the hash of its main source, of each corroborating source, and of any
    further saved file its notes name. Row 0 holds every hash in the record.
    """
    found: dict[int, set[str]] = {0: set()}
    for row in record['rows']:
        hashes = {str(row['sha256'])} if row['sha256'] else set()
        hashes |= {str(item['sha256']) for item in row.get('corroborating_sources', ())}
        hashes |= set(re.findall(r'sha256 ([0-9a-f]{64})', row['notes'] or ''))
        found[row['row']] = hashes
        found[0] |= hashes
    return found


def _read_values(read: object) -> tuple[Decimal, ...] | None:
    """Return the numbers a verification row read in its source, or None when the row gives prose."""
    listed = list(read.values()) if isinstance(read, dict) else read if isinstance(read, list) else [read]
    try:
        return tuple(Decimal(str(item)) for item in listed)
    except ArithmeticError:
        return None


def evidence_problems(law: Law, record: dict[str, Any]) -> list[str]:
    """List every way the fixtures disagree with the verification record; an empty list means they agree.

    For every checked fixture, whatever its status: its evidence row must be about it (the
    row carries its id or names it under "supports"); its hash must be recorded on that row;
    its retrieval date and quote, and its URL, document and year where the row has them,
    must equal the row's; it must hold the value the row read in the source, where the row
    gives that value as numbers and not as prose. Each corroboration hash must be somewhere
    in the record. The section is not compared: some fixtures correct or extend the row's
    section, and section_differences names them.
    """
    hashes = recorded_hashes(record)
    rows = {row['row']: row for row in record['rows']}
    found: list[str] = []
    for fixture in law.fixtures.values():
        if fixture.status == 'repo_asserted':
            continue
        row = rows.get(fixture.evidence_row)
        if row is None:
            found.append(f'{fixture.id}: evidence row {fixture.evidence_row} is not in the record')
            continue
        number = row['row']
        if fixture.id != row['id'] and fixture.id not in row.get('supports', ()):
            found.append(f'{fixture.id}: evidence row {number} is about {row["id"] or row["quantity"]}, not this fixture')
        if fixture.sha256 not in hashes[number]:
            found.append(f'{fixture.id}: sha256 is not recorded on evidence row {number}')
        if fixture.retrieved != row['retrieved']:
            found.append(f'{fixture.id}: retrieved {fixture.retrieved} differs from the record {row["retrieved"]}')
        for field, held in (('url', fixture.source['url']), ('document', fixture.source['document']), ('year', fixture.year),
                            ('quote', fixture.quote)):
            if row[field] is not None and held != row[field]:
                found.append(f'{fixture.id}: {field} differs from evidence row {number}')
        found += [f'{fixture.id}: corroboration hash {item["sha256"][:12]} is not in the record'
                  for item in fixture.corroboration if item['sha256'] not in hashes[0]]
        read = _read_values(row['source_value'])
        if read is not None and read != fixture.values:
            found.append(f'{fixture.id}: value differs from the value read on evidence row {number}')
    return found


def prose_rows(law: Law, record: dict[str, Any]) -> list[str]:
    """Name each checked fixture whose evidence row gives the source value as prose, so its value is not compared."""
    rows = {row['row']: row for row in record['rows']}
    return [fixture.id for fixture in law.fixtures.values() if fixture.status != 'repo_asserted'
            and fixture.evidence_row in rows and _read_values(rows[fixture.evidence_row]['source_value']) is None]


def section_differences(law: Law, record: dict[str, Any]) -> list[str]:
    """Name each checked fixture whose section text differs from its evidence row's, which evidence_problems does not compare."""
    rows = {row['row']: row for row in record['rows']}
    return [fixture.id for fixture in law.fixtures.values() if fixture.status != 'repo_asserted'
            and fixture.evidence_row in rows and rows[fixture.evidence_row]['section'] != fixture.source['section']]


def parse_verification(record: dict[str, Any]) -> dict[str, Any]:
    """Check a verification record and return it.

    Rows are numbered from 1 with no gap, each has the fixed fields, a quote stays under
    the word limit that law.json keeps, a supports list names fixture ids, and no text
    holds a local file path or first-person wording.
    """
    if set(record) != {'schema', 'notice', 'rows'} or not isinstance(record['rows'], list):
        raise ValueError('verification record must hold schema, notice and rows')
    for place, row in enumerate(record['rows'], start=1):
        if not isinstance(row, dict) or not _ROW_KEYS <= set(row) <= _ROW_KEYS | _ROW_OPTIONAL:
            raise ValueError(f'verification row {place}: fields must be {sorted(_ROW_KEYS)} plus optional {sorted(_ROW_OPTIONAL)}')
        if row['row'] != place:
            raise ValueError(f'verification rows must be numbered from 1 in order; found {row["row"]!r} at place {place}')
        if not _short(row['quote']):
            raise ValueError(f'verification row {place}: a quote must be under {QUOTE_WORDS} words')
        supports = row.get('supports', [])
        if not isinstance(supports, list) or not all(type(name) is str and name for name in supports):
            raise ValueError(f'verification row {place}: supports must list fixture ids')
        if 'origin' in row and not (type(row['origin']) is str and row['origin'].strip()):
            raise ValueError(f'verification row {place}: an origin must be text')
    text = json.dumps(record, ensure_ascii=False)
    for pattern, what in ((_LOCAL_PATH, 'a local file path'), (_FIRST_PERSON, 'first-person wording')):
        match = pattern.search(text)
        if match:
            raise ValueError(f'verification record holds {what}: {text[max(0, match.start() - 30):match.end() + 30]!r}')
    return dict(record)


def load_verification(path: Path = VERIFICATION_FILE) -> dict[str, Any]:
    """Read and check the committed record of the check against official sources."""
    return parse_verification(json.loads(path.read_text(encoding='utf-8')))
