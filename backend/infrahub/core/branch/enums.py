from infrahub.utils import InfrahubStringEnum


class BranchStatus(InfrahubStringEnum):
    OPEN = "OPEN"
    NEED_REBASE = "NEED_REBASE"
    NEED_UPGRADE_REBASE = "NEED_UPGRADE_REBASE"
    DELETING = "DELETING"
    MERGING = "MERGING"
    MERGE_FAILED = "MERGE_FAILED"
    MERGED = "MERGED"


TERMINAL_BRANCH_STATUSES: tuple[BranchStatus, ...] = (BranchStatus.MERGED, BranchStatus.DELETING)

STATUSES_THAT_ACCEPT_A_REBASE: tuple[BranchStatus, ...] = (
    BranchStatus.OPEN,
    BranchStatus.NEED_REBASE,
    BranchStatus.NEED_UPGRADE_REBASE,
)
