"""Pin the approved fictional workbooks, saved risk receipts and runner modes."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path


@dataclass(frozen=True, slots=True)
class ReleaseWorkbookReceipt:
    """Bind an approved workbook's saved results to its reviewed runner mode."""

    risk_sha256: str
    state_policy_preflight: bool
    multi_state_preflight: bool = False
    state_filing_preflight: bool = False
    state_catalog_preflight: bool = False

    def __post_init__(self) -> None:
        """Allow only one state-specific runner per exact release."""
        if sum((self.state_policy_preflight, self.multi_state_preflight, self.state_filing_preflight,
                self.state_catalog_preflight)) > 1:
            raise ValueError('Select only one workbook runner for this release.')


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
