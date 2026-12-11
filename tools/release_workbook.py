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
    # The release: the plain six-state engine (model_plan --test-ordered-state-catalog-runtime) packaged
    # by build_model.sh with the state catalog runner, saving the fictional Single Texas 1,000-pair run.
    '8cefefcdbbf6842844e8f4d77728ba021509706a805b123f94579de2e8a22086': ReleaseWorkbookReceipt(
        '605c574a240555178cc6ce676b6b3f6264ce076b6e1f9ba31b597b4f536d91cd', False, state_catalog_preflight=True,
    ),
}


def approved_workbook_receipt(path: str | Path) -> ReleaseWorkbookReceipt:
    """Select the receipt from the package hash rather than editable schema markers."""
    digest = sha256(Path(path).read_bytes()).hexdigest()
    receipt = APPROVED_WORKBOOKS.get(digest)
    if receipt is None:
        raise ValueError('The release workbook differs from the approved synthetic artifact.')
    return receipt
