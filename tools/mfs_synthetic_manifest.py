"""Run the one-year California MFS funding oracle with an explicit fictional manifest."""

import argparse
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Context, Decimal, ROUND_HALF_EVEN, localcontext
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from typing import NoReturn, TypeVar

if __name__ == '__main__' and sys.flags.safe_path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from risk_engine.mfs_allocation import (
    BrokeragePool, FilingOwner, JurisdictionAmounts, MfsHousehold, ReturnObligation, UnsupportedMfsCase,
)
from risk_engine.mfs_tax import Mfs2026Return, fund_mfs_2026


MANIFEST_SCHEMA = 'mfs-funding-manifest-v1'
RESULT_SCHEMA = 'mfs-funding-result-v1'
MAX_MANIFEST_BYTES = 64 * 1024
_DECIMAL = re.compile(r'[0-9]{1,10}(?:\.[0-9]{1,2})?')
_CODE = re.compile(r'[A-Za-z][A-Za-z0-9_-]{0,23}')
T = TypeVar('T')


class ManifestError(ValueError):
    """Name an input-contract failure without exposing submitted values."""

    def __init__(self, reason: str, message: str) -> None:
        """Preserve the field validation category for local tooling."""
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class MfsFundingManifest:
    """Keep the complete opening facts separate from the funding result."""

    household: MfsHousehold
    owners: tuple[FilingOwner, FilingOwner]
    brokerage: BrokeragePool
    spending: Decimal
    max_draw: int


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Reject duplicate keys at any level before any value can replace another."""
    fields = {}
    for key, value in pairs:
        if key in fields:
            raise ManifestError('duplicate_field', 'JSON objects must not repeat a field.')
        fields[key] = value
    return fields


def _invalid_constant(_: str) -> NoReturn:
    """Reject the decoder's nonstandard NaN and infinity constants."""
    raise ManifestError('invalid_json', 'JSON must use finite values.')


def _fields(value: object, names: tuple[str, ...], path: str) -> dict[str, object]:
    """Require exactly the fields in this version of the object."""
    if not isinstance(value, dict):
        raise ManifestError('field_type', f'{path} must be an object.')
    if value.keys() - set(names):
        raise ManifestError('unknown_field', f'{path} contains an unsupported field.')
    if missing := set(names) - value.keys():
        raise ManifestError('missing_field', f'{path} is missing {", ".join(sorted(missing))}.')
    return value


def _value(value: object, kind: type[T], path: str) -> T:
    """Require a literal value of the requested JSON type."""
    if type(value) is not kind:
        raise ManifestError('field_type', f'{path} must be a JSON {kind.__name__}.')
    return value


def _amount(value: object, path: str) -> Decimal:
    """Read a nonnegative fixed-point string without a binary float conversion."""
    text = _value(value, str, path)
    if not _DECIMAL.fullmatch(text):
        raise ManifestError('field_value', f'{path} must be a nonnegative dollar string with at most two decimal places.')
    return Decimal(text)


def _code(value: object, path: str) -> str:
    """Use compact fictional identifiers that remain literal text in Excel."""
    text = _value(value, str, path)
    if not _CODE.fullmatch(text):
        raise ManifestError('field_value', f'{path} must be a short fictional code, such as A or taxable.')
    return text


def _jurisdictions(value: object, path: str) -> JurisdictionAmounts:
    """Read both explicitly stated amounts, including known zero balances."""
    amounts = _fields(value, ('federal', 'california'), path)
    return JurisdictionAmounts(_amount(amounts['federal'], f'{path}.federal'),
                               _amount(amounts['california'], f'{path}.california'))


def _household(value: object) -> MfsHousehold:
    """Read the tax year, state policy, household facts, and unsupported items."""
    path = 'household'
    facts = _fields(value, (
        'tax_year', 'jurisdiction', 'state_policy_version', 'full_year_residents_and_ca_domicile',
        'married_and_cohabiting_full_year', 'full_year_qualifying_health_coverage',
        'marketplace_credit_or_advance', 'spending_includes_health_premiums', 'unsupported_items',
    ), path)
    for name, required, reason, message in (
        ('full_year_qualifying_health_coverage', True, 'health_coverage',
         'Both taxpayers must have qualifying health coverage all year.'),
        ('marketplace_credit_or_advance', False, 'marketplace_credit',
         'This case excludes a Marketplace premium tax credit and advance payments.'),
        ('spending_includes_health_premiums', True, 'health_spending',
         'Household spending must include applicable health premiums.'),
    ):
        if _value(facts[name], bool, f'{path}.{name}') is not required:
            raise ManifestError(reason, message)
    items = _value(facts['unsupported_items'], list, f'{path}.unsupported_items')
    return MfsHousehold(
        tax_year=_value(facts['tax_year'], int, f'{path}.tax_year'),
        jurisdiction=_value(facts['jurisdiction'], str, f'{path}.jurisdiction'),
        state_policy_version=_value(facts['state_policy_version'], str, f'{path}.state_policy_version'),
        full_year_residents_and_ca_domicile=_value(
            facts['full_year_residents_and_ca_domicile'], bool, f'{path}.full_year_residents_and_ca_domicile',
        ),
        married_and_cohabiting_full_year=_value(
            facts['married_and_cohabiting_full_year'], bool, f'{path}.married_and_cohabiting_full_year',
        ),
        unsupported_items=tuple(_value(item, str, f'{path}.unsupported_items[{i}]') for i, item in enumerate(items)),
    )


def _owner(value: object, index: int) -> FilingOwner:
    """Read one taxpayer's literal tax election, wages, and loss ownership."""
    path = f'owners[{index}]'
    owner = _fields(value, (
        'taxpayer_id', 'age', 'federal_status', 'california_status', 'deductions', 'wages_classification',
        'actual_covered_wages', 'opening_losses', 'verified_loss_owner',
        'federal_opening_losses_from_niit_covered_activity',
    ), path)
    losses = _jurisdictions(owner['opening_losses'], f'{path}.opening_losses')
    niit_fact = 'federal_opening_losses_from_niit_covered_activity'
    from_niit_covered_activity = _value(owner[niit_fact], bool, f'{path}.{niit_fact}')
    if losses.federal and not from_niit_covered_activity:
        raise ManifestError('niit_loss_source', f'{path} must assign federal opening losses from NIIT-covered activity.')
    return FilingOwner(
        taxpayer_id=_code(owner['taxpayer_id'], f'{path}.taxpayer_id'),
        age=_value(owner['age'], int, f'{path}.age'),
        federal_status=_value(owner['federal_status'], str, f'{path}.federal_status'),
        california_status=_value(owner['california_status'], str, f'{path}.california_status'),
        deductions=_value(owner['deductions'], str, f'{path}.deductions'),
        wages_classification=_value(owner['wages_classification'], str, f'{path}.wages_classification'),
        actual_covered_wages=_amount(owner['actual_covered_wages'], f'{path}.actual_covered_wages'),
        opening_losses=losses,
        verified_loss_owner=_value(owner['verified_loss_owner'], bool, f'{path}.verified_loss_owner'),
    )


def _brokerage(value: object) -> BrokeragePool:
    """Read the single brokerage pool and its jurisdiction-specific basis."""
    path = 'brokerage'
    pool = _fields(value, ('pool_id', 'classification', 'owner_id', 'value', 'adjusted_basis', 'long_term_only'), path)
    owner_id = pool['owner_id']
    return BrokeragePool(
        pool_id=_code(pool['pool_id'], f'{path}.pool_id'),
        classification=_value(pool['classification'], str, f'{path}.classification'),
        owner_id=None if owner_id is None else _code(owner_id, f'{path}.owner_id'),
        value=_amount(pool['value'], f'{path}.value'),
        adjusted_basis=_jurisdictions(pool['adjusted_basis'], f'{path}.adjusted_basis'),
        long_term_only=_value(pool['long_term_only'], bool, f'{path}.long_term_only'),
    )


def parse_manifest(source: bytes) -> MfsFundingManifest:
    """Validate the explicit one-year manifest structure without pricing or writing it."""
    if len(source) > MAX_MANIFEST_BYTES:
        raise ManifestError('input_size', 'Use a fictional manifest of 64 KiB or less.')
    try:
        document = json.loads(source.decode('utf-8'), object_pairs_hook=_unique_fields, parse_constant=_invalid_constant)
    except ManifestError:
        raise
    except (ValueError, RecursionError):
        raise ManifestError('invalid_json', 'The manifest must be a valid UTF-8 JSON document.') from None
    top = _fields(document, ('schema', 'fictional', 'household', 'owners', 'brokerage', 'spending', 'max_draw'),
                  'manifest')
    if top['schema'] != MANIFEST_SCHEMA:
        raise ManifestError('unsupported_schema', f'Use the {MANIFEST_SCHEMA} schema.')
    if top['fictional'] is not True:
        raise ManifestError('fictional_required', 'Set fictional to true and use only fictional data and coded owners.')
    owners = _value(top['owners'], list, 'owners')
    if len(owners) != 2:
        raise ManifestError('field_value', 'Provide exactly two fictional taxpayers.')
    return MfsFundingManifest(
        _household(top['household']), (_owner(owners[0], 0), _owner(owners[1], 1)),
        _brokerage(top['brokerage']), _amount(top['spending'], 'spending'), _value(top['max_draw'], int, 'max_draw'),
    )


def read_manifest(path: Path) -> bytes:
    """Read only enough source bytes to accept or reject a manifest."""
    with path.open('rb') as source:
        data = source.read(MAX_MANIFEST_BYTES + 1)
    if len(data) > MAX_MANIFEST_BYTES:
        raise ManifestError('input_size', 'Use a fictional manifest of 64 KiB or less.')
    return data


def _decimal_text(value: Decimal) -> str:
    """Write an exact JSON string without exponent notation or scale-only zeros."""
    if value.is_zero():
        return '0'
    result = format(value, 'f')
    return result.rstrip('0').rstrip('.') if '.' in result else result


def _amounts(values: JurisdictionAmounts) -> dict[str, str]:
    """Serialize both jurisdiction values in the result contract."""
    return {'federal': _decimal_text(values.federal), 'california': _decimal_text(values.california)}


def _return_result(obligation: ReturnObligation) -> dict[str, object]:
    """Keep allocated income, liabilities, and closing carryovers with the right return."""
    if not isinstance(obligation, Mfs2026Return):
        raise TypeError('The funding oracle did not return the required 2026 separate-return breakdown.')
    allocation = obligation.allocation
    components = {
        name: _decimal_text(getattr(obligation, name)) for name in (
            'federal_agi', 'california_agi', 'federal_ordinary', 'federal_preferential', 'federal_regular',
            'federal_tentative_amt', 'federal_amt', 'niit', 'social_security', 'medicare',
            'additional_medicare', 'california_sdi', 'federal_income_tax', 'california_income_tax', 'employee_payroll',
        )
    }
    return {
        'taxpayer_id': allocation.taxpayer_id,
        'actual_covered_wages': _decimal_text(allocation.actual_covered_wages),
        'income_tax_wages': _decimal_text(allocation.income_tax_wages),
        'brokerage_proceeds': _decimal_text(allocation.brokerage_proceeds),
        'basis_released': _amounts(allocation.basis_released),
        'realized_gain': _amounts(allocation.realized_gain),
        'opening_losses': _amounts(allocation.opening_losses),
        'closing_losses': _amounts(obligation.closing_losses),
        'tax_and_payroll': _decimal_text(obligation.total),
        **components,
    }


def run_manifest(source: bytes) -> dict[str, object]:
    """Price the bounded MFS case and produce a versioned JSON-compatible result."""
    manifest = parse_manifest(source)
    household = manifest.household
    # Use the standard Decimal precision used by the reference funding tests.
    with localcontext(Context(prec=28, rounding=ROUND_HALF_EVEN)):
        result = fund_mfs_2026(household, manifest.owners, manifest.brokerage,
                              manifest.spending, max_draw=manifest.max_draw)
        return {
            'schema': RESULT_SCHEMA,
            'manifest_schema': MANIFEST_SCHEMA,
            'source_sha256': sha256(source).hexdigest(),
            'fictional': True,
            'policy': {
                'tax_year': household.tax_year,
                'jurisdiction': household.jurisdiction,
                'state_policy_version': household.state_policy_version,
            },
            'pool_id': result.pool_id,
            'max_draw': manifest.max_draw,
            'brokerage_draw': _decimal_text(result.brokerage_draw),
            'gross_wages': _decimal_text(result.gross_wages),
            'spending': _decimal_text(result.spending),
            'tax_and_payroll': _decimal_text(result.tax_and_payroll),
            'cash_margin': _decimal_text(result.cash_margin),
            'cash_covered': result.cash_covered,
            'closing_brokerage_value': _decimal_text(result.closing_value),
            'closing_brokerage_basis': _amounts(result.closing_basis),
            'returns': [_return_result(obligation) for obligation in result.obligations],
        }


def main(argv: Sequence[str] | None = None) -> int:
    """Read a fictional manifest once and write the result to standard output."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path, help='UTF-8 JSON with fictional inputs and coded owners')
    options = parser.parse_args(argv)
    try:
        output = run_manifest(read_manifest(options.manifest))
    except OSError:
        print('input_file: Could not read the fictional manifest.', file=sys.stderr)
        return 2
    except (ManifestError, UnsupportedMfsCase) as error:
        print(f'{error.reason}: {error}', file=sys.stderr)
        return 2
    print(json.dumps(output, allow_nan=False, sort_keys=True, separators=(',', ':')))
    return 0


if __name__ == '__main__':
    sys.exit(main())
