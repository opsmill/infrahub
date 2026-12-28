from __future__ import annotations

from typing import TYPE_CHECKING, override

from infrahub.core.merge.steps_completion import LockedStepsCompletion
from infrahub.core.merge.stored_schema_reader import DatabaseStoredSchemaReader
from infrahub.core.schema_change.factory import build_rebase_application_repository, build_rebase_schema_change_updater
from infrahub.core.timestamp import Timestamp
from infrahub.database import retry_db_transaction

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.merge.schema_gate import MergeSchemaGateResult
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.database import InfrahubDatabase
    from infrahub.lock import InfrahubLockRegistry

REBASE_COMPLETION_FAILED_PART = "the write of the schema changes of the branch"


class RebaseCompletion(LockedStepsCompletion):
    """Brings the stored schema changes of a rebased branch in line with its plan, and sets its application to applied.

    Both are written in one transaction, so a failure leaves the stored schema changes as they were before the rebase.
    The database session must not be in a transaction, because the completion opens its own.
    """

    def __init__(
        self,
        db: InfrahubDatabase,
        lock_registry: InfrahubLockRegistry,
        schema_manager: SchemaManager,
        branch: Branch,
        default_branch: Branch,
    ) -> None:
        """Build the completion.

        Args:
            branch: The rebased branch. The completion reads the rebase time from its `branched_from`, which has moved
                when the completion runs.

        """
        super().__init__(lock_registry=lock_registry, failed_part=REBASE_COMPLETION_FAILED_PART)
        self.db = db
        self.schema_manager = schema_manager
        self.branch = branch
        self.default_branch = default_branch

    @override
    @retry_db_transaction(name="rebase_completion")
    async def _write(self, *, application_id: str, gate_result: MergeSchemaGateResult, user_id: str) -> bool:
        """Run the transaction of the completion, again as a whole after a transient error of the database."""
        async with self.db.start_transaction() as dbt:
            # The steps of a rebase write to the branch, so the default branch gets no copy of a schema change.
            is_applied = await build_rebase_application_repository(db=dbt).complete_merge_application(
                application_id=application_id,
                default_branch=self.default_branch.name,
                copies=[],
                parent_id=None,
                user_id=user_id,
            )
            if not is_applied:
                return False
            await build_rebase_schema_change_updater(
                db=dbt,
                default_branch_name=self.default_branch.name,
                schema_reader=DatabaseStoredSchemaReader(db=dbt, schema_manager=self.schema_manager),
            ).update_from_steps(
                branch=self.branch,
                default_branch=self.default_branch,
                rebase_at=Timestamp(self.branch.get_branched_from()),
                steps=gate_result.plan.plan.branch_on_default,
            )
        return True
