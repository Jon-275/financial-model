"""The law fixtures load, say plainly that none is verified, and cannot claim more than they hold."""
from __future__ import annotations

import copy
import json
import unittest
from typing import Any

from law import LAW_FILE, load, parse


class LawFixtureTest(unittest.TestCase):
    def document(self) -> dict[str, Any]:
        """Return a fresh copy of the committed law document for a test to damage."""
        return copy.deepcopy(json.loads(LAW_FILE.read_text(encoding='utf-8')))

    def test_counts_by_status_are_printed_and_none_is_verified(self) -> None:
        law = load()
        counts = law.counts()
        print(f'\nlaw fixtures by status: {counts}; not yet fixtured: {len(law.not_yet_fixtured)}')
        for item in law.not_yet_fixtured:
            print(f'  not yet fixtured (fixture {item["fixture"]}): {item["quantity"]}')
        self.assertEqual(counts, {'repo_asserted': 24, 'verified': 0})
        self.assertEqual({fixture.group for fixture in law.fixtures.values()}, set(range(1, 8)))
        self.assertEqual(len(law.not_yet_fixtured), 4)

    def test_repo_asserted_fixture_cannot_carry_a_hash_date_or_reviewer(self) -> None:
        for field, value in (('sha256', '0' * 64), ('retrieved', '2026-12-15'), ('reviewer', 'A. Reviewer')):
            document = self.document()
            document['fixtures'][0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                parse(document)

    def test_verified_needs_hash_date_reviewer_and_url(self) -> None:
        document = self.document()
        document['fixtures'][0]['status'] = 'verified'
        with self.assertRaises(ValueError):
            parse(document)
        document['fixtures'][0].update(sha256='ab' * 32, retrieved='2026-12-15', reviewer='A. Reviewer')
        self.assertEqual(parse(document).counts()['verified'], 1)
        document['fixtures'][0]['sha256'] = 'not-a-hash'
        with self.assertRaises(ValueError):
            parse(document)

    def test_malformed_entries_are_rejected(self) -> None:
        def damage(change: str) -> dict[str, Any]:
            """Return the document with one named defect planted in its first fixture."""
            document = self.document()
            first = document['fixtures'][0]
            if change == 'float value':
                first['value'] = [0, 12800.0]
            elif change == 'no place':
                first['asserted_at'] = 'tools/published_tax.py'
            elif change == 'unknown status':
                first['status'] = 'checked'
            elif change == 'extra field':
                first['confidence'] = 'high'
            elif change == 'no citation':
                first['source']['cited_at'] = None
            elif change == 'bad group':
                first['fixture'] = 8
            else:
                document['fixtures'].append(copy.deepcopy(first))
            return document
        for change in ('float value', 'no place', 'unknown status', 'extra field', 'no citation', 'bad group', 'duplicate id'):
            with self.subTest(change=change), self.assertRaises(ValueError):
                parse(damage(change))

    def test_wording_claims_no_more_than_the_cited_lines_say(self) -> None:
        entries = {entry['id']: entry for entry in self.document()['fixtures']}
        for name in ('payroll.social_security_rate.employee', 'payroll.medicare_rate.employee'):
            source = entries[name]['source']
            self.assertIsNone(source['url'], name)
            self.assertTrue(source['document'].startswith('Not tied to a document by the repository'), name)
            self.assertNotIn('IRS', source['agency'], name)
        for name, entry in entries.items():
            with self.subTest(fixture=name):
                self.assertNotIn('Published', json.dumps(entry))
                if name.startswith('fed.gain.'):
                    self.assertNotIn('dividend', entry['quantity'].lower())
                    self.assertIn('do not name qualified dividends', entry['note'])
                if name.startswith('or.chart.'):
                    self.assertIsNone(entry['year'])
                    self.assertIn('name no year and no document', entry['note'])

    def test_scalar_and_list_access_are_kept_apart(self) -> None:
        law = load()
        with self.assertRaises(ValueError):
            law.value('fed.ordinary.rates')
        with self.assertRaises(ValueError):
            law.values('ss.wage_base')


if __name__ == '__main__':
    unittest.main()
