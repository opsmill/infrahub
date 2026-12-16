from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.branch.enums import BranchStatus
from infrahub.core.schema_change.application_runner import error_text
from infrahub.core.schema_change.repository import StagedSchemaChangeState
from infrahub.core.schema_change.staging.apply_state import (
    describe_stopped_apply,
    describe_stopped_apply_without_lock,
)
from infrahub.exceptions import BranchStatusError

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema_change.protocols import (
        BranchRegistrySchemaReader,
        BranchStateReader,
        BranchWriteChecker,
    )
    from infrahub.core.schema_change.staging.apply_gate import StagedApplyGate


@dataclass(frozen=True)
class AdmittedApply:
    """An apply that may start, with its branch and the staged schema change it applies, as read under the locks."""

    branch: Branch
    staged: StagedSchemaChangeState


@dataclass(frozen=True)
class RefusedApply:
    """An apply that may not start, and why."""

    text: str


class StagedApplyAdmission:
    """Decides whether the apply of the schema change staged on a branch may start."""

    def __init__(
        self,
        *,
        gate: StagedApplyGate,
        branch_reader: BranchStateReader,
        status_checker: BranchWriteChecker,
        schema_reader: BranchRegistrySchemaReader,
    ) -> None:
        self.gate = gate
        self.branch_reader = branch_reader
        self.status_checker = status_checker
        self.schema_reader = schema_reader

    async def check_before_locks(self, *, branch_name: str, schema_change_id: str) -> RefusedApply | None:
        """Return the refusal that an apply gets at once, before it waits for the locks; none does not admit the apply.

        Raises:
            BranchNotFoundError: When the database does not hold the branch.

        """
        reviewed = await self.gate.check_reviewed(branch_name=branch_name, schema_change_id=schema_change_id)
        if isinstance(reviewed, StagedSchemaChangeState):
            return None
        return RefusedApply(text=reviewed.message)

    async def admit(self, *, branch_name: str, schema_change_id: str) -> AdmittedApply | RefusedApply:
        """Admit the apply, or refuse it; the caller holds the impact, apply and global schema locks of the branch.

        The apply is refused when the stored branch is still applying or apply failed, when the status of the branch
        or a merge refuses a change, and when the reviewed schema change check refuses it. The registry of this worker
        is refreshed with the stored schema of the branch before the update replaces it.

        Raises:
            BranchNotFoundError: When the database does not hold the branch.

        """
        branch = await self.branch_reader.get_branch(name=branch_name)
        # The caller holds the apply lock, so a branch still applying was left by a worker that stopped.
        if branch.status == BranchStatus.APPLYING:
            return RefusedApply(text=describe_stopped_apply_without_lock(branch_name=branch_name))
        if branch.status == BranchStatus.APPLY_FAILED:
            return RefusedApply(text=describe_stopped_apply(branch_name=branch_name))
        try:
            await self.status_checker.check(branch)
        except BranchStatusError as exc:
            return RefusedApply(text=error_text(exc))
        await self.schema_reader.refresh_registry(branch_name=branch.name)

        reviewed = await self.gate.check_reviewed(branch_name=branch_name, schema_change_id=schema_change_id)
        if not isinstance(reviewed, StagedSchemaChangeState):
            return RefusedApply(text=reviewed.message)
        return AdmittedApply(branch=branch, staged=reviewed)
