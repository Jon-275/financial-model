"""Restore the archived six-state matrix spec with operator-supplied paths."""

from argparse import ArgumentParser
from hashlib import sha256
from json import dumps, loads
from pathlib import Path
from string import Template
from typing import Any

from six_state_release_matrix import validate_spec


ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / 'docs/development/six-state-mac-release-spec.json'
PATHS = {
    'python': 'Python executable for the common and Oregon comparisons',
    'audit_worktree': 'Checkout with the archived matrix audit code',
    'neighbor_comparator': 'Archived California, Florida, Texas and Kansas comparison script',
    'oregon_reference': 'Checkout with the archived Oregon reference calculations',
    'missouri_sources': 'Archive directory holding the Missouri comparison script and workbooks',
    'missouri_python': 'Python executable used by the Missouri comparison',
}


def portable_spec() -> dict[str, Any]:
    """Read the fictional inputs and verifier command template."""
    return loads(TEMPLATE.read_text(encoding='utf-8'))


def materialize(template: dict[str, Any], paths: dict[str, str], *,
                candidate_sha256: str | None = None) -> bytes:
    """Restore command paths and optionally use another reviewed candidate."""
    spec = dict(template)
    if candidate_sha256 is not None:
        spec['candidate_sha256'] = candidate_sha256
    spec['cases'] = {
        name: {**case, 'verify': [Template(arg).substitute(paths) for arg in case['verify']]}
        for name, case in template['cases'].items()
    }
    # The shared spec validator checks the candidate SHA-256 before any output is encoded.
    validate_spec(spec)
    return (dumps(spec, indent=2) + '\n').encode('utf-8')


def main() -> None:
    """Write a fresh spec and optionally require its archived fingerprint."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--candidate-sha256', help='Use a different reviewed workbook with the same fictional inputs.')
    for name, description in PATHS.items():
        parser.add_argument('--' + name.replace('_', '-'), required=True, help=description)
    parser.add_argument('--expected-sha256', help='Require the original archive fingerprint.')
    args = parser.parse_args()
    try:
        payload = materialize(portable_spec(), {name: getattr(args, name) for name in PATHS},
                              candidate_sha256=args.candidate_sha256)
    except ValueError as error:
        parser.error(str(error))
    fingerprint = sha256(payload).hexdigest()
    if args.expected_sha256 and fingerprint != args.expected_sha256:
        parser.error(f'The restored spec SHA-256 is {fingerprint}. Check the original path spellings.')
    with args.output.open('xb') as output:
        output.write(payload)
    print(f'{fingerprint}  {args.output}')


if __name__ == '__main__':
    main()
