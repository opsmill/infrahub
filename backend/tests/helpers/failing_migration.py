from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.constants import SCHEMA_UPDATE_NODE_ATTRIBUTE_ADD
from infrahub.core.migrations import MIGRATION_MAP
from infrahub.core.migrations.schema.node_attribute_add import NodeAttributeAddMigration
from infrahub.core.migrations.shared import MigrationResult

if TYPE_CHECKING:
    from collections.abc import Generator, Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.migrations.query import MigrationBaseQuery
    from infrahub.core.migrations.shared import MigrationInput


@dataclass(frozen=True)
class AttributeAddFailure:
    """The error that the migration adding an attribute reports on one kind, before or after it writes the nodes."""

    kind: str
    error: str
    after_writes: bool = False


def attribute_add_migration_that_fails(failure: AttributeAddFailure) -> type[NodeAttributeAddMigration]:
    """Return a migration that adds an attribute as usual, and reports the error of the failure on its kind."""

    class AttributeAddMigrationThatFails(NodeAttributeAddMigration):
        async def execute(
            self,
            migration_input: MigrationInput,
            branch: Branch,
            queries: Sequence[type[MigrationBaseQuery]] | None = None,
        ) -> MigrationResult:
            if self.schema_path.schema_kind != failure.kind:
                return await super().execute(migration_input=migration_input, branch=branch, queries=queries)
            if failure.after_writes:
                await super().execute(migration_input=migration_input, branch=branch, queries=queries)
            return MigrationResult(errors=[failure.error])

    return AttributeAddMigrationThatFails


@contextmanager
def failing_attribute_add_migration(*, failure: AttributeAddFailure) -> Generator[None]:
    """Replace the migration that adds an attribute, in this process, with one that fails as the failure describes."""
    original = MIGRATION_MAP[SCHEMA_UPDATE_NODE_ATTRIBUTE_ADD]
    MIGRATION_MAP[SCHEMA_UPDATE_NODE_ATTRIBUTE_ADD] = attribute_add_migration_that_fails(failure)
    try:
        yield
    finally:
        MIGRATION_MAP[SCHEMA_UPDATE_NODE_ATTRIBUTE_ADD] = original
