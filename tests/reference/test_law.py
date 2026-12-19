"""The law fixtures load, count each status, agree with the verification record and cannot claim more than they hold."""
from __future__ import annotations

import copy
import json
import unittest
from decimal import Decimal
from typing import Any

from law import (LAW_FILE, QUALIFIED, STATUSES, VERIFICATION_FILE, evidence_problems, load, load_verification, parse, parse_verification,
                 prose_rows, recorded_hashes, section_differences)

RETRIEVED = '2026-12-15'
INDIRECT = ('fed.gain.rates', 'payroll.social_security_rate.employee', 'payroll.medicare_rate.employee', 'or.standard_deduction.mfj',
            'or.exemption_credit', 'or.federal_tax_subtraction.first_step_per_filer')
OTHER_BASIS = ('or.lro.standard_deduction.mfj', 'or.lro.exemption_credit')
# Fixtures whose section text corrects or extends the section of their evidence row; the section is the one field not compared.
SECTIONS = ['fed.gain.floors.single', 'fed.gain.floors.mfj', 'fed.gain.rates', 'ss.benefit.inclusion_rates']
# Group of each quantity the work relies on without a fixture; None is a quantity outside the seven groups.
NOT_YET_FIXTURED = [5, 7, 7, 7, 2, None, None]
ADDED_ROWS = {29: 'or.standard_deduction.mfj', 30: 'or.exemption_credit', 31: 'ss.benefit.base_amount.single',
              32: 'ss.benefit.adjusted_base_amount.single', 33: 'ss.benefit.adjusted_base_amount.mfj', 34: 'ss.benefit.inclusion_rates'}
V0_ROWS = {35, 36, 37, 38}


class LawFixtureTest(unittest.TestCase):
    def document(self) -> dict[str, Any]:
        """Return a fresh copy of the committed law document for a test to damage."""
        return copy.deepcopy(json.loads(LAW_FILE.read_text(encoding='utf-8')))

    def entry(self, document: dict[str, Any], name: str) -> dict[str, Any]:
        """Return one fixture entry of a document by id."""
        return next(item for item in document['fixtures'] if item['id'] == name)

    def test_counts_by_status_are_printed_and_each_status_is_counted(self) -> None:
        law = load()
        counts = law.counts()
        print(f'\nlaw fixtures by status: {counts}; not yet fixtured: {len(law.not_yet_fixtured)}')
        for name in (*INDIRECT, *OTHER_BASIS):
            print(f'  {law.fixtures[name].status}: {name}: {law.fixtures[name].qualification}')
        for item in law.not_yet_fixtured:
            print(f'  not yet fixtured (fixture {item["fixture"]}): {item["quantity"]}: {item["reason"]} Relied on by: {item["relied_on_by"]}')
        self.assertEqual(tuple(counts), STATUSES)
        self.assertEqual(counts, {'repo_asserted': 0, 'verified': 23, 'confirmed_indirectly': 6, 'verified_other_basis': 2})
        self.assertEqual(sum(counts.values()), len(law.fixtures))
        by_status = {status: tuple(name for name, fixture in law.fixtures.items() if fixture.status == status) for status in QUALIFIED}
        self.assertEqual(by_status, {'confirmed_indirectly': INDIRECT, 'verified_other_basis': OTHER_BASIS})
        self.assertEqual({fixture.group for fixture in law.fixtures.values()}, set(range(1, 8)))
        self.assertEqual([item['fixture'] for item in law.not_yet_fixtured], NOT_YET_FIXTURED)
        self.assertTrue(all(str(item['reason']).strip() and str(item['relied_on_by']).strip() and item['seen_at'] for item in law.not_yet_fixtured))
        named = ' '.join(str(item['quantity']) for item in law.not_yet_fixtured)
        for figure in ('2,900', '2,910', '6,000', '83.70', '15.40', '112,000', '141,000', '4,500', '9,000', '678', '10,618'):
            with self.subTest(figure=figure):
                self.assertIn(figure, named)
        relied = ' '.join(str(item['relied_on_by']) for item in law.not_yet_fixtured)
        for phrase in ('1,189.20', '3,980', 'edge/senior', 'control/medicare', 'age/excess', 'other/health', 'E4 and E5', 'H3 and E8'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, relied)

    def test_a_malformed_not_yet_fixtured_entry_is_rejected(self) -> None:
        def damaged(**change: Any) -> dict[str, Any]:
            """Return the document with fields of its first not_yet_fixtured entry changed."""
            document = self.document()
            document['not_yet_fixtured'][0].update(change)
            return document
        parse(damaged(fixture=None))
        for change in ({'fixture': 8}, {'fixture': '5'}, {'fixture': True}, {'reason': ' '}, {'relied_on_by': ''}, {'quantity': None}, {'seen_at': []},
                       {'seen_at': 'tools/published_tax.py:8'}, {'seen_at': ['']}, {'extra': 'planted'}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                parse(damaged(**change))
        for field in ('fixture', 'quantity', 'reason', 'relied_on_by', 'seen_at'):
            document = self.document()
            del document['not_yet_fixtured'][0][field]
            with self.subTest(missing=field), self.assertRaises(ValueError):
                parse(document)
        document = self.document()
        document['not_yet_fixtured'] = {'fixture': 5}
        with self.assertRaises(ValueError):
            parse(document)

    def test_every_fixture_has_a_source_a_hash_and_the_retrieval_date(self) -> None:
        for name, fixture in load().fixtures.items():
            with self.subTest(fixture=name):
                self.assertTrue(all(fixture.source[key] for key in ('agency', 'document', 'section', 'url')), fixture.source)
                self.assertTrue(str(fixture.source['url']).startswith('https://'))
                self.assertRegex(fixture.sha256 or '', r'^[0-9a-f]{64}$')
                self.assertEqual(fixture.retrieved, RETRIEVED)
                self.assertIsNotNone(fixture.quote)

    def test_every_hash_and_verified_value_matches_the_verification_record(self) -> None:
        law, record = load(), load_verification()
        self.assertEqual(len(record['rows']), 38)
        self.assertEqual(evidence_problems(law, record), [])
        compared = list(law.fixtures)
        prose, sections = prose_rows(law, record), section_differences(law, record)
        hashes = {fixture.sha256 for fixture in law.fixtures.values()} | {
            item['sha256'] for fixture in law.fixtures.values() for item in fixture.corroboration}
        print(f'\nfixture hashes checked against the record: {len(hashes)} distinct, all recorded; values compared: '
              f'{len(compared) - len(prose)} of {len(compared)}, whatever the status; values not compared because the record gives prose: '
              f'{len(prose)} {prose}; sections not compared (the one field left out), of which these differ from the row: '
              f'{len(sections)} {sections}')
        self.assertEqual(prose, [])
        self.assertEqual(sections, SECTIONS)
        self.assertEqual((len(hashes), len(compared) - len(prose)), (16, 31))
        self.assertTrue(hashes <= recorded_hashes(record)[0])

    def test_a_wrong_hash_value_row_or_date_is_caught(self) -> None:
        record = load_verification()

        def problems(name: str, **change: Any) -> list[str]:
            """Return the evidence problems after changing fields of one committed fixture."""
            document = self.document()
            self.entry(document, name).update(change)
            return evidence_problems(parse(document), record)
        self.assertEqual(problems('fed.standard_deduction.mfj', sha256='ab' * 32),
                         ['fed.standard_deduction.mfj: sha256 is not recorded on evidence row 5'])
        # The Oregon estimate file is in the record, but not on the federal row.
        self.assertEqual(problems('fed.standard_deduction.mfj', sha256=load().fixtures['or.chart.rates'].sha256),
                         ['fed.standard_deduction.mfj: sha256 is not recorded on evidence row 5'])
        # A fixture confirmed indirectly is held to its own row as well: hash, value and row.
        self.assertEqual(problems('or.exemption_credit', sha256='ab' * 32), ['or.exemption_credit: sha256 is not recorded on evidence row 30'])
        self.assertEqual(problems('or.exemption_credit', value='263'), ['or.exemption_credit: value differs from the value read on evidence row 30'])
        self.assertEqual(problems('or.standard_deduction.mfj', value='5820'),
                         ['or.standard_deduction.mfj: value differs from the value read on evidence row 29'])
        for name, row in (('ss.benefit.base_amount.single', 31), ('ss.benefit.adjusted_base_amount.single', 32),
                          ('ss.benefit.adjusted_base_amount.mfj', 33)):
            self.assertEqual(problems(name, value='1'), [f'{name}: value differs from the value read on evidence row {row}'])
        self.assertEqual(problems('ss.benefit.inclusion_rates', value=['0.50', '0.80']),
                         ['ss.benefit.inclusion_rates: value differs from the value read on evidence row 34'])
        self.assertEqual(problems('fed.standard_deduction.mfj', value='33201'),
                         ['fed.standard_deduction.mfj: value differs from the value read on evidence row 5'])
        self.assertEqual(problems('or.lro.exemption_credit', value='260'),
                         ['or.lro.exemption_credit: value differs from the value read on evidence row 21'])
        self.assertEqual(problems('rmd.uniform_lifetime.divisors.age72_to_80', value=['27.4', '26.5']),
                         ['rmd.uniform_lifetime.divisors.age72_to_80: value differs from the value read on evidence row 27'])
        self.assertEqual(problems('ss.wage_base', evidence_row=39), ['ss.wage_base: evidence row 39 is not in the record'])
        self.assertEqual(problems('ss.wage_base', retrieved='2026-12-14'), ['ss.wage_base: retrieved 2026-12-14 differs from the record 2026-12-15'])
        self.assertEqual(problems('ss.wage_base', corroboration=[{'document': 'Planted', 'url': 'https://example.invalid', 'sha256': 'cd' * 32}]),
                         ['ss.wage_base: corroboration hash cdcdcdcdcdcd is not in the record'])

    def test_an_evidence_row_about_another_fixture_or_source_is_caught(self) -> None:
        record = load_verification()

        def problems(name: str, **change: Any) -> list[str]:
            """Return the evidence problems after changing fields of one committed fixture."""
            document = self.document()
            self.entry(document, name).update(change)
            return evidence_problems(parse(document), record)
        # Row 5 is the joint deduction: same document, link, hash and year, so only the row's subject, quote and value give it away.
        self.assertEqual(problems('fed.standard_deduction.single', evidence_row=5), [
            'fed.standard_deduction.single: evidence row 5 is about fed.standard_deduction.mfj, not this fixture',
            'fed.standard_deduction.single: quote differs from evidence row 5',
            'fed.standard_deduction.single: value differs from the value read on evidence row 5'])
        # The Department of Revenue fixture may not cite the row that read the Legislative Revenue Office figure.
        self.assertEqual(problems('or.exemption_credit', evidence_row=21)[0],
                         'or.exemption_credit: evidence row 21 is about or.lro.exemption_credit, not this fixture')
        self.assertEqual(problems('or.exemption_credit', evidence_row=1)[0],
                         'or.exemption_credit: evidence row 1 is about fed.ordinary.floors.single, not this fixture')
        source = self.entry(self.document(), 'fed.standard_deduction.mfj')['source']
        self.assertEqual(problems('fed.standard_deduction.mfj', source={**source, 'url': 'https://example.invalid/rp.pdf'}),
                         ['fed.standard_deduction.mfj: url differs from evidence row 5'])
        self.assertEqual(problems('fed.standard_deduction.mfj', source={**source, 'document': 'Another document'}),
                         ['fed.standard_deduction.mfj: document differs from evidence row 5'])
        self.assertEqual(problems('fed.standard_deduction.mfj', year=2026), ['fed.standard_deduction.mfj: year differs from evidence row 5'])
        self.assertEqual(problems('fed.standard_deduction.mfj', quote='Joint Returns $33,200'),
                         ['fed.standard_deduction.mfj: quote differs from evidence row 5'])
        # A row without an id supports only the fixtures it names.
        unnamed = copy.deepcopy(record)
        del unnamed['rows'][26]['supports']
        self.assertEqual(evidence_problems(load(), unnamed), [
            'rmd.uniform_lifetime.divisors.age72_to_80: evidence row 27 is about not_yet_fixtured: RMD Uniform Lifetime divisors ages 72-80, '
            'not this fixture'])
        self.assertEqual({row['row']: row['supports'] for row in record['rows'] if 'supports' in row},
                         {27: ['rmd.uniform_lifetime.divisors.age72_to_80']})

    def test_the_record_names_its_rows_truthfully_and_says_how_it_differs_from_the_check_output(self) -> None:
        record, law = load_verification(), load()
        rows = {row['row']: row for row in record['rows']}
        self.assertEqual({number: row['id'] for number, row in rows.items() if 'origin' in row and row['id']}, ADDED_ROWS)
        # Rows 35 to 38: the documents of step V0 of unit OR-2, read for the chart rounding rule; no fixture is made from them.
        self.assertEqual({number for number, row in rows.items() if 'origin' in row and not row['id']}, V0_ROWS)
        for number in V0_ROWS:
            self.assertRegex(rows[number]['sha256'], r'^[0-9a-f]{64}$')
            self.assertIn('test_oregon_dor_chart', rows[number]['origin'])
        self.assertTrue(all('Added after the check' in rows[number]['origin'] for number in ADDED_ROWS))
        self.assertEqual({number: law.fixtures[name].evidence_row for number, name in ADDED_ROWS.items()}, {number: number for number in ADDED_ROWS})
        # The Legislative Revenue Office rows carry the ids of the fixtures that hold 5,820 and 263, never the ids that now hold 5,800 and 260.
        self.assertEqual([(rows[number]['id'], rows[number]['source_value']) for number in (19, 21, 29, 30)], [
            ('or.lro.standard_deduction.mfj', '5820'), ('or.lro.exemption_credit', '263'),
            ('or.standard_deduction.mfj', '5800'), ('or.exemption_credit', '260')])
        for row in record['rows']:
            if row['id'] in law.fixtures and isinstance(row['source_value'], str):
                with self.subTest(row=row['row']):
                    self.assertEqual(Decimal(row['source_value']), law.value(row['id']))
        for number in (29, 30):
            self.assertIn('OR-ESTIMATE 2026', rows[number]['document'])
            self.assertIn('p.3', rows[number]['section'])
            self.assertIn('estimated', rows[number]['verdict'])
        for number in (31, 32, 33, 34):
            self.assertIn('Publication 915 (2026)', rows[number]['document'])
            self.assertEqual(rows[number]['year'], 2026)
        notice = record['notice']
        for phrase in ('Rows 1 to 28 come from the check\'s result file', 'local path of each saved file is left out', 'reworded',
                       'rows 7, 25 and 27 are shortened', 'or.lro.standard_deduction.mfj', 'supports list',
                       'Rows 29 to 34 are not from the result file', 'Rows 35 to 38 record the documents read in step V0'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, notice)

    def test_the_record_keeps_the_quote_limit_its_numbering_and_impersonal_wording(self) -> None:
        def damaged(place: int, **change: Any) -> dict[str, Any]:
            """Return the committed record with fields of one row changed."""
            record = json.loads(VERIFICATION_FILE.read_text(encoding='utf-8'))
            record['rows'][place - 1].update(change)
            return record
        parse_verification(damaged(7, quote=' '.join(['word'] * 14)))
        notes = damaged(10)['rows'][9]['notes']
        for name, record in (
                ('long quote', damaged(7, quote=' '.join(['word'] * 15))), ('empty quote', damaged(7, quote=' ')),
                ('renumbered', damaged(3, **{'row': 4})), ('numbered from zero', damaged(1, **{'row': 0})),
                ('local path', damaged(10, notes=notes.replace('saved file sha256', 'saved as dl/usc-26-1.htm sha256'))),
                ('absolute path', damaged(10, notes='Saved under /tmp/check/usc-26-1.htm.')),
                ('first person', damaged(28, source_value='none published that I could locate')),
                ('first person plural', damaged(28, notes='A forms index that we did not query.')),
                ('extra field', damaged(1, local_file='rp-26-35.pdf')), ('supports text', damaged(27, supports='rmd')),
                ('blank origin', damaged(29, origin=' '))):
            with self.subTest(change=name), self.assertRaises(ValueError):
                parse_verification(record)
        record = damaged(1)
        del record['rows'][4]
        with self.assertRaises(ValueError):
            parse_verification(record)
        del record['rows'][0]['bytes']
        with self.assertRaises(ValueError):
            parse_verification(record)
        self.assertTrue(all(len(row['quote'].split()) < 15 for row in load_verification()['rows'] if row['quote']))

    def test_repo_asserted_fixture_cannot_carry_a_hash_date_quote_or_evidence_row(self) -> None:
        document = self.document()
        first = document['fixtures'][0]
        first.update(status='repo_asserted', retrieved=None, sha256=None, quote=None, evidence_row=None)
        self.assertEqual(parse(document).counts()['repo_asserted'], 1)
        for field, value in (('sha256', '0' * 64), ('retrieved', RETRIEVED), ('quote', 'Not over'), ('evidence_row', 1),
                             ('corroboration', [{'document': 'Planted', 'url': 'https://example.invalid', 'sha256': 'cd' * 32}])):
            damaged = copy.deepcopy(document)
            damaged['fixtures'][0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                parse(damaged)
        first['asserted_at'] = None
        with self.assertRaises(ValueError):
            parse(document)

    def test_checked_statuses_need_hash_date_row_section_url_and_a_stated_qualification(self) -> None:
        for field, value in (('sha256', None), ('sha256', 'not-a-hash'), ('retrieved', None), ('retrieved', '15 Dec 2026'), ('evidence_row', None),
                             ('evidence_row', '5'), ('evidence_row', 0), ('evidence_row', -1)):
            document = self.document()
            document['fixtures'][0][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                parse(document)
        for field in ('url', 'section', 'document'):
            document = self.document()
            document['fixtures'][0]['source'][field] = None
            with self.subTest(field=field), self.assertRaises(ValueError):
                parse(document)
        for name in (*INDIRECT, *OTHER_BASIS):
            document = self.document()
            del self.entry(document, name)['qualification']
            with self.subTest(fixture=name), self.assertRaises(ValueError):
                parse(document)
        document = self.document()
        document['fixtures'][0]['status'] = 'confirmed_indirectly'
        with self.assertRaises(ValueError):
            parse(document)
        document['fixtures'][0]['qualification'] = 'Read in a later edition.'
        self.assertEqual(parse(document).counts()['confirmed_indirectly'], 7)

    def test_malformed_entries_are_rejected(self) -> None:
        def damage(change: str) -> dict[str, Any]:
            """Return the document with one named defect planted in its first fixture."""
            document = self.document()
            first = document['fixtures'][0]
            if change == 'float value':
                first['value'] = [0, 12800.0]
            elif change == 'no place':
                first['asserted_at'] = 'tools/published_tax.py'
            elif change == 'place without a citation':
                first['source']['cited_at'] = None
            elif change == 'unknown status':
                first['status'] = 'checked'
            elif change == 'extra field':
                first['confidence'] = 'high'
            elif change == 'reviewer field':
                first['reviewer'] = 'A. Reviewer'
            elif change == 'bad group':
                first['fixture'] = 8
            elif change == 'long quote':
                first['quote'] = ' '.join(['word'] * 15)
            elif change == 'empty quote':
                first['quote'] = ' '
            elif change == 'blank qualification':
                first['qualification'] = ' '
            elif change == 'corroboration without a hash':
                first['corroboration'] = [{'document': 'Planted', 'url': 'https://example.invalid', 'sha256': None}]
            elif change == 'old schema':
                document['schema'] = 1
            else:
                document['fixtures'].append(copy.deepcopy(first))
            return document
        for change in ('float value', 'no place', 'place without a citation', 'unknown status', 'extra field', 'reviewer field', 'bad group',
                       'long quote', 'empty quote', 'blank qualification', 'corroboration without a hash', 'old schema', 'duplicate id'):
            with self.subTest(change=change), self.assertRaises(ValueError):
                parse(damage(change))
        document = self.document()
        document['fixtures'][0]['quote'] = ' '.join(['word'] * 14)
        parse(document)

    def test_corrections_and_qualifications_from_the_check_stay_visible(self) -> None:
        entries = {entry['id']: entry for entry in self.document()['fixtures']}
        expected = {
            'fed.gain.floors.single': ('source.section', 'Sec. 3.03'), 'fed.gain.floors.mfj': ('note', 'section 3.03 only'),
            'fed.gain.rates': ('qualification', '26 U.S.C. 1(h)(1)(D)'),
            'ss.wage_base': ('qualification', 'refused the request (HTTP 403)'),
            'payroll.social_security_rate.employee': ('qualification', 'IRS Topic 751, not on a 2027 document'),
            'payroll.medicare_rate.employee': ('source.document', '26 U.S.C. 3101'),
            'rmd.uniform_lifetime.divisor.age75': ('source.document', 'Publication 590-B (2025)'),
            'or.chart.base_tax.mfj': ('source.document', 'OR-ESTIMATE 2026'),
            'or.standard_deduction.mfj': ('qualification', 'estimated indexed figure'),
            'or.exemption_credit': ('qualification', '2026 figure used for 2027'),
            'or.lro.standard_deduction.mfj': ('qualification', 'Not the basis in force'),
            'or.lro.exemption_credit': ('note', 'p. A12 does not state it'),
            'or.federal_tax_subtraction.first_step_per_filer': ('qualification', 'Inferred from an unindexed statute'),
            'ss.benefit.base_amount.single': ('qualification', '2026 figure used for 2027'),
            'ss.benefit.base_amount.mfj': ('note', '2026 figure used for 2027'),
        }
        for name, (field, phrase) in expected.items():
            with self.subTest(fixture=name):
                held = entries[name]['source'][field.partition('.')[2]] if field.startswith('source.') else entries[name][field]
                self.assertIn(phrase, held)
        for name, entry in entries.items():
            with self.subTest(fixture=name):
                self.assertNotIn('Published', json.dumps(entry))
                self.assertNotIn('3.11', entry['source']['section'])
                if name.startswith('fed.gain.'):
                    self.assertNotIn('dividend', entry['quantity'].lower())
                    self.assertIn('do not name qualified dividends', entry['note'])
                if name.startswith('or.') and entry['year'] is not None:
                    self.assertEqual(entry['year'], 2026)
                    self.assertTrue('2026' in entry['source']['document'] or name.endswith('first_step_per_filer'), entry['source']['document'])
                if name.startswith('or.chart.'):
                    self.assertEqual(entry['year'], 2026)
                    self.assertIn('uses it for 2027', entry['note'])

    def test_oregon_basis_is_the_department_of_revenue_and_the_other_figures_are_named(self) -> None:
        law = load()
        self.assertEqual((law.value('or.standard_deduction.mfj'), law.value('or.exemption_credit')), (Decimal(5800), Decimal(260)))
        self.assertEqual((law.value('or.lro.standard_deduction.mfj'), law.value('or.lro.exemption_credit')), (Decimal(5820), Decimal(263)))
        for name in ('or.standard_deduction.mfj', 'or.exemption_credit'):
            self.assertEqual(law.fixtures[name].source['agency'], 'Oregon Department of Revenue')
            self.assertIn('Owner decision of 2026-12-15', law.fixtures[name].qualification)

    def test_new_fixtures_hold_the_values_the_record_found(self) -> None:
        law = load()
        self.assertEqual(law.values('rmd.uniform_lifetime.divisors.age72_to_80'),
                         tuple(Decimal(text) for text in ('27.4', '26.5', '25.5', '24.6', '23.7', '22.9', '22.0', '21.1', '20.2')))
        self.assertEqual(law.values('rmd.uniform_lifetime.divisors.age72_to_80')[3], law.value('rmd.uniform_lifetime.divisor.age75'))
        self.assertEqual([law.value(f'ss.benefit.{name}') for name in ('base_amount.single', 'base_amount.mfj', 'adjusted_base_amount.single',
                                                                      'adjusted_base_amount.mfj')], [25_000, 32_000, 34_000, 44_000])
        self.assertEqual(law.values('ss.benefit.inclusion_rates'), (Decimal('0.50'), Decimal('0.85')))

    def test_social_security_amounts_rest_on_the_2026_publication_with_the_statute_as_corroboration(self) -> None:
        law = load()
        pages = {'base_amount.single': 'p.3', 'base_amount.mfj': 'p.3', 'adjusted_base_amount.single': 'p.6', 'adjusted_base_amount.mfj': 'p.6',
                 'inclusion_rates': 'p.6'}
        for name, page in pages.items():
            fixture = law.fixtures[f'ss.benefit.{name}']
            with self.subTest(fixture=name):
                self.assertEqual((fixture.year, fixture.status, fixture.source['agency']), (2026, 'verified', 'IRS'))
                self.assertIn('Publication 915 (2026)', str(fixture.source['document']))
                self.assertIn(page, str(fixture.source['section']))
                self.assertEqual([item['document'] for item in fixture.corroboration], ['26 U.S.C. 86, U.S. Code 2024 edition (govinfo)'])
        self.assertEqual(len({law.fixtures[f'ss.benefit.{name}'].sha256 for name in pages}), 1)

    def test_scalar_and_list_access_are_kept_apart(self) -> None:
        law = load()
        with self.assertRaises(ValueError):
            law.value('fed.ordinary.rates')
        with self.assertRaises(ValueError):
            law.values('ss.wage_base')


if __name__ == '__main__':
    unittest.main()
