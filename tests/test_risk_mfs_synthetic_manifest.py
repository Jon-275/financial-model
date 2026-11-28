"""Exercise the fictional one-year MFS interface without opening a workbook."""

from decimal import Context, localcontext
from hashlib import sha256
import json
from os import environ
from pathlib import Path
from subprocess import run
from sys import executable
from tempfile import TemporaryDirectory
import unittest

from mfs_synthetic_manifest import MAX_MANIFEST_BYTES, ManifestError, parse_manifest, run_manifest
from risk_engine.mfs_allocation import UnsupportedMfsCase


ROOT = Path(__file__).resolve().parents[1]


def fictional_manifest() -> dict:
    """Use the verified adjacent-dollar example with coded owner and account IDs."""
    return json.loads((ROOT / 'tests/fixtures/mfs_funding_2026.json').read_text(encoding='utf-8'))


def encode(manifest: dict) -> bytes:
    """Produce a disposable UTF-8 input snapshot."""
    return json.dumps(manifest).encode('utf-8')


class SyntheticManifestTest(unittest.TestCase):
    def test_known_funding_and_shortfall_keep_exact_decimal_values(self) -> None:
        """Serialize both sides of the independently verified draw boundary."""
        manifest = fictional_manifest()
        successful = run_manifest(encode(manifest))
        self.assertEqual(successful['schema'], 'mfs-funding-result-v1')
        self.assertIs(successful['fictional'], True)
        self.assertEqual(successful['brokerage_draw'], '25001')
        self.assertEqual(successful['tax_and_payroll'], '75010.9428')
        self.assertEqual(successful['source_sha256'], sha256(encode(manifest)).hexdigest())
        self.assertEqual(successful['cash_margin'], '0.0572')
        self.assertIs(successful['cash_covered'], True)
        self.assertEqual([item['taxpayer_id'] for item in successful['returns']], ['A', 'B'])
        self.assertEqual([item['actual_covered_wages'] for item in successful['returns']], ['175000', '65000'])
        self.assertEqual([item['income_tax_wages'] for item in successful['returns']], ['120000', '120000'])
        self.assertEqual(successful['policy']['state_policy_version'], 'ca-individual-v1')

        manifest['max_draw'] = 25_000
        shortfall = run_manifest(encode(manifest))
        self.assertEqual(shortfall['brokerage_draw'], '25000')
        self.assertEqual(shortfall['cash_margin'], '-0.718')
        self.assertIs(shortfall['cash_covered'], False)

    def test_scope_and_exact_structure_are_required(self) -> None:
        """Reject misspelled, missing, duplicate and nonliteral typed facts."""
        fixtures = (
            ('unknown_field', lambda value: value.update(retirement_years=1)),
            ('unknown_field', lambda value: value['owners'][0].update(undocumented='private value')),
            ('missing_field', lambda value: value['brokerage'].pop('owner_id')),
            ('field_type', lambda value: value['household'].update(tax_year=2026.0)),
            ('field_type', lambda value: value['owners'][0].update(age=True)),
            ('field_type', lambda value: value['owners'][0].update(verified_loss_owner=1)),
            ('field_type', lambda value: value['household'].update(marketplace_credit_or_advance=0)),
            ('field_type', lambda value: value['owners'][1].update(federal_opening_losses_from_niit_covered_activity=None)),
            ('field_type', lambda value: value.update(spending=189990)),
            ('field_type', lambda value: value.update(max_draw=True)),
            ('field_value', lambda value: value.update(spending='NaN')),
            ('field_value', lambda value: value.update(spending='123.456')),
            ('field_value', lambda value: value['owners'][0].update(taxpayer_id='=A1')),
            ('field_value', lambda value: value['brokerage'].update(pool_id='a code with spaces')),
            ('field_value', lambda value: value['owners'].append(value['owners'][0])),
            ('unsupported_schema', lambda value: value.update(schema='mfs-funding-manifest-v2')),
            ('fictional_required', lambda value: value.update(fictional=1)),
            ('fictional_required', lambda value: value.update(fictional=False)),
        )
        for expected, alteration in fixtures:
            with self.subTest(reason=expected):
                manifest = fictional_manifest()
                alteration(manifest)
                with self.assertRaises(ManifestError) as fault:
                    parse_manifest(encode(manifest))
                self.assertEqual(fault.exception.reason, expected)
                self.assertNotIn('private value', str(fault.exception))
        for data, expected in (
            (b'{"fictional": true, "fictional": false}', 'duplicate_field'),
            (b'{"owners": [{"age": 40, "age": 41}]}', 'duplicate_field'),
            (b'{"max_draw": NaN}', 'invalid_json'),
            (b'{', 'invalid_json'),
            (b'\xff', 'invalid_json'),
        ):
            with self.subTest(data=data):
                with self.assertRaises(ManifestError) as fault:
                    parse_manifest(data)
                self.assertEqual(fault.exception.reason, expected)

    def test_separate_brokerage_stays_with_its_explicit_owner(self) -> None:
        """A separate account affects only its own taxpayer's proceeds and basis."""
        manifest = fictional_manifest()
        manifest['brokerage'].update(classification='separate', owner_id='B')
        manifest['max_draw'] = 30_000
        result = run_manifest(encode(manifest))
        first, second = result['returns']
        self.assertEqual(first['brokerage_proceeds'], '0')
        self.assertEqual(first['basis_released'], {'federal': '0', 'california': '0'})
        self.assertEqual(second['brokerage_proceeds'], result['brokerage_draw'])
        self.assertNotEqual(result['brokerage_draw'], '0')

    def test_scope_requires_health_and_niit_loss_facts_before_pricing(self) -> None:
        """Block liabilities the bounded oracle excludes and require supported NIIT loss provenance."""
        for expected, alteration in (
            ('health_coverage', lambda value: value['household'].update(full_year_qualifying_health_coverage=False)),
            ('marketplace_credit', lambda value: value['household'].update(marketplace_credit_or_advance=True)),
            ('health_spending', lambda value: value['household'].update(spending_includes_health_premiums=False)),
            ('niit_loss_source', lambda value: value['owners'][0].update(
                federal_opening_losses_from_niit_covered_activity=False,
            )),
            ('missing_field', lambda value: value['owners'][1].pop('federal_opening_losses_from_niit_covered_activity')),
        ):
            with self.subTest(reason=expected):
                manifest = fictional_manifest()
                alteration(manifest)
                with self.assertRaises(ManifestError) as fault:
                    parse_manifest(encode(manifest))
                self.assertEqual(fault.exception.reason, expected)

    def test_unsupported_oracle_inputs_never_fall_back_to_another_policy(self) -> None:
        """Keep named domain failures from the separate-return funding oracle."""
        for expected, alteration in (
            ('tax_year', lambda value: value['household'].update(tax_year=2027)),
            ('state_policy', lambda value: value['household'].update(state_policy_version='obsolete')),
            ('state_policy', lambda value: value['household'].update(jurisdiction='NV')),
            ('filing_election', lambda value: value['owners'][0].update(federal_status='Single')),
            ('loss_ownership', lambda value: value['owners'][0].update(verified_loss_owner=False)),
            ('tax_items', lambda value: value['household'].update(unsupported_items=['Pension'])),
            ('brokerage_owner', lambda value: value['brokerage'].update(classification='separate')),
            ('brokerage_owner', lambda value: value['brokerage'].update(classification='separate', owner_id='C')),
            ('income_range', lambda value: value.update(max_draw=100000)),
            ('draw_limit', lambda value: value.update(max_draw=100001)),
        ):
            with self.subTest(reason=expected):
                manifest = fictional_manifest()
                alteration(manifest)
                with self.assertRaises(UnsupportedMfsCase) as fault:
                    run_manifest(encode(manifest))
                self.assertEqual(fault.exception.reason, expected)

    def test_serialization_is_independent_of_caller_decimal_context(self) -> None:
        """A caller's decimal precision cannot change an adjacent-dollar result."""
        data = encode(fictional_manifest())
        expected = run_manifest(data)
        with localcontext(Context(prec=8)):
            self.assertEqual(run_manifest(data), expected)

    def test_cli_writes_only_stdout_and_preserves_the_source(self) -> None:
        """Return JSON without writing files, and keep error stdout empty."""
        with TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / 'fictional.json'
            original = encode(fictional_manifest())
            path.write_bytes(original)
            timestamp = path.stat().st_mtime_ns
            command = [executable, '-P', '-S', str(ROOT / 'tools/mfs_synthetic_manifest.py'), str(path)]
            environment = dict(environ)
            environment.pop('PYTHONPATH', None)
            result = run(command, check=True, capture_output=True, text=True, cwd=root, env=environment)
            self.assertEqual(json.loads(result.stdout), run_manifest(original))
            self.assertEqual(result.stderr, '')
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(path.stat().st_mtime_ns, timestamp)
            self.assertEqual(list(root.iterdir()), [path])

            invalid = b'{"unsafe key with personal text": 1}'
            path.write_bytes(invalid)
            result = run(command, capture_output=True, text=True, cwd=root, env=environment)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, '')
            self.assertIn('unknown_field', result.stderr)
            self.assertNotIn('personal text', result.stderr)
            self.assertEqual(path.read_bytes(), invalid)

            path.write_bytes(b' ' * (MAX_MANIFEST_BYTES + 1))
            result = run(command, capture_output=True, text=True, cwd=root, env=environment)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, '')
            self.assertIn('input_size', result.stderr)


if __name__ == '__main__':
    unittest.main()
