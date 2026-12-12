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
    '7d4a0456c2f33c9ec689f359e784fec6bffa4f1a8b350fe832c11183a9b493cf': ReleaseWorkbookReceipt(
        'c3097c4498dafae9217d4fe961d93a480d678068b43e70f7810002024f4d457d', False, state_catalog_preflight=True,
    ),
}


def approved_workbook_receipt(path: str | Path) -> ReleaseWorkbookReceipt:
    """Select the receipt from the package hash rather than editable schema markers."""
    digest = sha256(Path(path).read_bytes()).hexdigest()
    receipt = APPROVED_WORKBOOKS.get(digest)
    if receipt is None:
        raise ValueError('The release workbook differs from the approved synthetic artifact.')
    return receipt
