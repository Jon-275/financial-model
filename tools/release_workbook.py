"""Pin the approved fictional workbooks, saved risk receipts and runner modes."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path


@dataclass(frozen=True, slots=True)
class ReleaseWorkbookReceipt:
    """Bind an approved workbook's saved results to its reviewed runner mode."""

    risk_sha256: str
    state_policy_preflight: bool


APPROVED_WORKBOOKS = {
    '5fd56b2259bac7afe740b1b8cf789aebd919e45d3443f588a1e6261d5db24d45': ReleaseWorkbookReceipt(
        'f021badb93e9187aa75c34539e1534e56e6f70869bfa219457f4672def5ed214', False,
    ),
    '6585e196fd7fbd007068852e6bfbbe8a7edf8d8d55b4e693abe5fe1490bf59d2': ReleaseWorkbookReceipt(
        '2608c01993ece31428b068096143bf954f9bb4923f7d773ab7666d08207d6bec', True,
    ),
}


def approved_workbook_receipt(path: str | Path) -> ReleaseWorkbookReceipt:
    """Select the receipt from the package hash rather than editable schema markers."""
    digest = sha256(Path(path).read_bytes()).hexdigest()
    receipt = APPROVED_WORKBOOKS.get(digest)
    if receipt is None:
        raise ValueError('The release workbook differs from the approved synthetic artifact.')
    return receipt
