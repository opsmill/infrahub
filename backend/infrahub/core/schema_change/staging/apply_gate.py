from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.schema_change.staging.apply_state import describe_unfinished_apply
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import StagedSchemaChangeApplyUnfinishedError

if TYPE_CHECKING:
    from infrahub.core.schema_change.protocols import ApplyStateReader, StagedSchemaChangeReader
    from infrahub.core.schema_change.repository import StagedSchemaChangeState


class StagedApplyGate:
    """Refuses a request on the staged schema change of a branch while an apply of it runs, and after one stopped with its worker."""

    def __init__(self, *, schema_changes: StagedSchemaChangeReader, apply_state_reader: ApplyStateReader) -> None:
        self.schema_changes = schema_changes
        self.apply_state_reader = apply_state_reader

    async def refuse_unfinished_apply(self, *, branch_name: str) -> StagedSchemaChangeState | None:
        """Return the schema change staged on a branch, once no apply of it runs or stopped.

        Returns:
            The staged schema change; none when the branch holds none.

        Raises:
            StagedSchemaChangeApplyUnfinishedError: When an apply of the staged schema change runs, or stopped with
                its worker; the message of a stopped apply names the command that recovers it.

        """
        staged = await self.schema_changes.get_staged_schema_change(branch=branch_name)
        if staged is None:
            return None
        state = await self.apply_state_reader.read(
            branch=branch_name, running_apply_started_at=staged.running_apply_started_at, now=Timestamp()
        )
        refusal = describe_unfinished_apply(branch_name=branch_name, state=state)
        if refusal is not None:
            raise StagedSchemaChangeApplyUnfinishedError(input_value=refusal)
        return staged
