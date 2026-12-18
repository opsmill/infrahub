from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.schema_change.application_runner import error_text
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STAGED_APPLY_REPLACED_ERROR
from infrahub.exceptions import BranchStatusError, StagedSchemaChangeNotFoundError

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema_change.protocols import (
        BranchRegistrySchemaReader,
        BranchStateReader,
        BranchWriteChecker,
    )
    from infrahub.core.schema_change.repository import StagedSchemaChangeState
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
        """Return the refusal that an apply gets at once, before it waits for the locks; none does not admit the apply."""
        reviewed = await self._read_reviewed(
            branch_name=branch_name, schema_change_id=schema_change_id, holds_apply_lock=False
        )
        return reviewed if isinstance(reviewed, RefusedApply) else None

    async def admit(self, *, branch_name: str, schema_change_id: str) -> AdmittedApply | RefusedApply:
        """Admit the apply, or refuse it; the caller holds the impact, apply and global schema locks of the branch.

        The apply is refused when the status of the branch or a merge refuses a change, and when the branch no longer
        stages the reviewed schema change or an apply of it did not end. The registry of this worker is refreshed with
        the stored schema of the branch before the update replaces it.

        Raises:
            BranchNotFoundError: When the database does not hold the branch.

        """
        branch = await self.branch_reader.get_branch(name=branch_name)
        try:
            await self.status_checker.check(branch)
        except BranchStatusError as exc:
            return RefusedApply(text=error_text(exc))
        await self.schema_reader.refresh_registry(branch_name=branch.name)

        reviewed = await self._read_reviewed(
            branch_name=branch_name, schema_change_id=schema_change_id, holds_apply_lock=True
        )
        if isinstance(reviewed, RefusedApply):
            return reviewed
        return AdmittedApply(branch=branch, staged=reviewed)

    async def _read_reviewed(
        self, branch_name: str, schema_change_id: str, holds_apply_lock: bool
    ) -> StagedSchemaChangeState | RefusedApply:
        """Return the schema change staged on the branch, or the refusal of a missing or replaced one or of an apply that did not end."""
        gated = await self.gate.read(branch_name=branch_name, holds_apply_lock=holds_apply_lock)
        if gated is None:
            return RefusedApply(text=StagedSchemaChangeNotFoundError(branch_name=branch_name).message)
        if gated.staged.schema_change.uuid != schema_change_id:
            return RefusedApply(text=SCHEMA_CHANGE_STAGED_APPLY_REPLACED_ERROR.format(branch=branch_name))
        if gated.refusal is not None:
            return RefusedApply(text=gated.refusal)
        return gated.staged
