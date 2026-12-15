"""Load and check the law fixtures in law.json. Standard library only.

A fixture with status "repo_asserted" repeats a value this repository already states,
with the place it is stated; nobody has compared it with the primary document. Only a
"verified" fixture may carry a retrieval date, a file hash and a reviewer, and it must
carry all three.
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
STATUSES = ('repo_asserted', 'verified')
_KEYS = {'id', 'fixture', 'quantity', 'year', 'value', 'source', 'retrieved', 'sha256', 'reviewer', 'status', 'asserted_at'}
_OPTIONAL = {'note', 'stated'}
_SOURCE_KEYS = {'agency', 'document', 'section', 'url', 'cited_at'}
_PLACE = re.compile(r'[\w./-]+:\d+(-\d+)?')
_HASH = re.compile(r'[0-9a-f]{64}')


@dataclass(frozen=True)
class Fixture:
    """One recorded quantity: its values, where the repository states it and its review status."""
    id: str
    group: int
    quantity: str
    year: int | None
    values: tuple[Decimal, ...]
    is_list: bool
    source: dict[str, str | None]
    status: str
    asserted_at: str
    stated: tuple[Decimal, ...]


@dataclass(frozen=True)
class Law:
    """All fixtures by id, plus the quantities left out because the repository does not state them with a citation."""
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


def _fixture(entry: dict[str, Any]) -> Fixture:
    """Check one entry and return it; any missing, extra or inconsistent field raises ValueError."""
    where = str(entry.get('id'))
    if not _KEYS <= set(entry) <= _KEYS | _OPTIONAL:
        raise ValueError(f'{where}: fields must be {sorted(_KEYS)} plus optional {sorted(_OPTIONAL)}')
    source = entry['source']
    if not isinstance(source, dict) or set(source) != _SOURCE_KEYS or not all(source[key] for key in ('agency', 'document', 'cited_at')):
        raise ValueError(f'{where}: source needs agency, document, section, url and cited_at')
    if type(entry['fixture']) is not int or entry['fixture'] not in range(1, 8) or not entry['quantity'] or not (entry['year'] is None or type(entry['year']) is int):
        raise ValueError(f'{where}: fixture must be 1 to 7, with a quantity and a whole year or null')
    if not _PLACE.fullmatch(str(entry['asserted_at'])):
        raise ValueError(f'{where}: asserted_at must be file:line or file:line-line')
    review = (entry['retrieved'], entry['sha256'], entry['reviewer'])
    if entry['status'] == 'repo_asserted':
        if review != (None, None, None):
            raise ValueError(f'{where}: a repo_asserted fixture must have null retrieved, sha256 and reviewer')
    elif entry['status'] == 'verified':
        if not (all(type(item) is str and item for item in review) and _HASH.fullmatch(str(entry['sha256'])) and source['url']):
            raise ValueError(f'{where}: a verified fixture needs a retrieval date, a sha256, a reviewer and a URL')
        date.fromisoformat(str(entry['retrieved']))
    else:
        raise ValueError(f'{where}: status must be one of {STATUSES}')
    raw = entry['value']
    is_list = isinstance(raw, list)
    values = tuple(_number(item, where) for item in (raw if is_list else [raw]))
    if not values:
        raise ValueError(f'{where}: value is empty')
    stated = tuple(_number(item, where) for item in entry.get('stated', ())) or values
    return Fixture(where, entry['fixture'], entry['quantity'], entry['year'], values, is_list,
                   dict(source), entry['status'], entry['asserted_at'], stated)


def parse(document: dict[str, Any]) -> Law:
    """Check a whole law document and return it; duplicate ids and unknown top-level fields raise ValueError."""
    if set(document) != {'schema', 'notice', 'fixtures', 'not_yet_fixtured'} or document['schema'] != 1:
        raise ValueError('law document must hold schema 1, notice, fixtures and not_yet_fixtured')
    fixtures: dict[str, Fixture] = {}
    for entry in document['fixtures']:
        fixture = _fixture(entry)
        if fixture.id in fixtures:
            raise ValueError(f'{fixture.id}: duplicate fixture id')
        fixtures[fixture.id] = fixture
    missing = tuple(document['not_yet_fixtured'])
    if any(set(item) != {'fixture', 'quantity', 'reason', 'seen_at'} for item in missing):
        raise ValueError('each not_yet_fixtured entry needs fixture, quantity, reason and seen_at')
    return Law(fixtures, missing)


def load(path: Path = LAW_FILE) -> Law:
    """Read and check a law file."""
    return parse(json.loads(path.read_text(encoding='utf-8')))
