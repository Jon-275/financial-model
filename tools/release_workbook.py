"""Pin the approved fictional workbooks, saved risk receipts and runner modes."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import re


RETIREMENT_INSTALL_MARKER = 'retirement-risk-six-state-retirement-writer-v1'
RETIREMENT_RECOVERY_MARKER = 'retirement-risk-six-state-retirement-writer-v2'
RETIREMENT_EXAMPLES = frozenset(
    f'{state}-{filing}' for state in ('ca', 'fl', 'tx', 'ks', 'or', 'mo') for filing in ('single', 'joint')
)


def require_retirement_release_identity(source: str | None, example: str | None) -> None:
    """Require a named qualified case and the exact source used to install its runner."""
    if not isinstance(source, str) or not re.fullmatch(r'[0-9a-f]{64}', source):
        raise ValueError('Use the exact six-state retirement source SHA-256.')
    if not isinstance(example, str) or example not in RETIREMENT_EXAMPLES:
        raise ValueError('Select a qualified six-state release example.')


@dataclass(frozen=True, slots=True)
class ReleaseWorkbookReceipt:
    """Bind an approved workbook's saved results to its reviewed runner mode."""

    risk_sha256: str
    state_policy_preflight: bool
    multi_state_preflight: bool = False
    state_filing_preflight: bool = False
    state_catalog_preflight: bool = False
    retirement_source_sha256: str | None = None
    retirement_example: str | None = None

    def __post_init__(self) -> None:
        """Allow only one state-specific runner per exact release."""
        retirement = self.retirement_source_sha256 is not None or self.retirement_example is not None
        if sum((self.state_policy_preflight, self.multi_state_preflight, self.state_filing_preflight,
                self.state_catalog_preflight, retirement)) > 1:
            raise ValueError('Select only one workbook runner for this release.')
        if retirement:
            require_retirement_release_identity(self.retirement_source_sha256, self.retirement_example)
            if not isinstance(self.risk_sha256, str) or not re.fullmatch(r'[0-9a-f]{64}', self.risk_sha256):
                raise ValueError('Use the exact saved six-state financial results SHA-256.')


APPROVED_WORKBOOKS = {
    'e474699f1b745fc4a56700aeaa5984b5e5e2001101abe2c8e82ef8fbe71fdd00': ReleaseWorkbookReceipt(
        'cd706207c47df32d9375e8ed44cbda8ea7ce69585cf494db7e4100ff849e86a7', False,
        retirement_source_sha256='4b1c4579381d6557fa387ad83dd72641f50c88f1c8ca24d6e4b45bff778376e5', retirement_example='tx-single',
    ),
    '5fd56b2259bac7afe740b1b8cf789aebd919e45d3443f588a1e6261d5db24d45': ReleaseWorkbookReceipt(
        'f021badb93e9187aa75c34539e1534e56e6f70869bfa219457f4672def5ed214', False,
    ),
    '6585e196fd7fbd007068852e6bfbbe8a7edf8d8d55b4e693abe5fe1490bf59d2': ReleaseWorkbookReceipt(
        '2608c01993ece31428b068096143bf954f9bb4923f7d773ab7666d08207d6bec', True,
    ),
    'ea55c1c59b7e5bfb89510078af0802f29838fb4cabf44a03dacb936cc5c0208d': ReleaseWorkbookReceipt(
        '5369fd7e38df28d080d044f8be557985d2c1c64ff04beba8a3a36c907e1a1c83', False, multi_state_preflight=True,
    ),
    'f6d4d57d35a1a5c2ce8c4f125b589b11720194d96b962dea3ae947e3da016664': ReleaseWorkbookReceipt(
        '52d54e8387e9763458162863c92d9593668a197633df36f4d9ef841c0748074d', False, state_filing_preflight=True,
    ),
    '8607700f2d45a42551abcd093f69008b7b659dcb5ce807dd8a3ba83ca292740b': ReleaseWorkbookReceipt(
        '2a0a824a4d11dee893ac537de026717ab0002d0e292b75392a6ed3408ae6cdf4', False, state_catalog_preflight=True,
    ),
    '83652a129df9b12712c59ad5e855ab6b73fbd7711c0bbe52d46fee3aa54dd5ea': ReleaseWorkbookReceipt(
        'd6989951e9fc00f9c7f8c674a765f3666471048066446beb14340ba6c23045bf', False, state_filing_preflight=True,
    ),
    'c0100be51634584e5a0709da123d432b65784a54c40a528eae096840af0eded2': ReleaseWorkbookReceipt(
        'fde7e6234e5c0d6782501f74553cbd1e17aeeefeb4bbe834dbeefc4786ef1a64', False, state_catalog_preflight=True,
    ),
}


def approved_workbook_receipt(path: str | Path) -> ReleaseWorkbookReceipt:
    """Select the receipt from the package hash rather than editable schema markers."""
    digest = sha256(Path(path).read_bytes()).hexdigest()
    receipt = APPROVED_WORKBOOKS.get(digest)
    if receipt is None:
        raise ValueError('The release workbook differs from the approved synthetic artifact.')
    return receipt
