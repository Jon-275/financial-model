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
    '30e9d1b490779f52a3e2f15db93c497707dc2dd555e1ab1eff7c79e2f140a805': ReleaseWorkbookReceipt(
        '5ca29cec63e044d3a7d3cae1ce08f0bd39159163210d5ea09b5c89228f141fc4', False, state_catalog_preflight=True,
    ),
}


def approved_workbook_receipt(path: str | Path) -> ReleaseWorkbookReceipt:
    """Select the receipt from the package hash rather than editable schema markers."""
    digest = sha256(Path(path).read_bytes()).hexdigest()
    receipt = APPROVED_WORKBOOKS.get(digest)
    if receipt is None:
        raise ValueError('The release workbook differs from the approved synthetic artifact.')
    return receipt
