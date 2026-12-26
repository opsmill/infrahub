from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from infrahub.core.constants import SCHEMA_UPDATE_NODE_ATTRIBUTE_ADD
from infrahub.core.migrations import MIGRATION_MAP
from infrahub.core.migrations.shared import MigrationResult

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Sequence

    from infrahub.core.branch import Branch
    from infrahub.core.migrations.query import MigrationBaseQuery
    from infrahub.core.migrations.shared import MigrationInput, SchemaMigration


@dataclass(frozen=True)
class MigrationFailure:
    """The error that a migration reports on one kind, before or after it writes the nodes."""

    kind: str
    error: str
    after_writes: bool = False
    migration_name: str = SCHEMA_UPDATE_NODE_ATTRIBUTE_ADD
    field_name: str | None = None
    """The attribute or the relationship on which the migration fails, or none when it fails on each one of the kind."""


def migration_that_fails(migration_class: type[SchemaMigration], failure: MigrationFailure) -> type[SchemaMigration]:
    """Return a migration that does what `migration_class` does, and reports the error of the failure on its kind and field."""

    class MigrationThatFails(migration_class):  # ty: ignore[unsupported-base]
        async def execute(
            self,
            migration_input: MigrationInput,
            branch: Branch,
            queries: Sequence[type[MigrationBaseQuery]] | None = None,
        ) -> MigrationResult:
            if self.schema_path.schema_kind != failure.kind or (
                failure.field_name is not None and self.schema_path.field_name != failure.field_name
            ):
                return await super().execute(migration_input=migration_input, branch=branch, queries=queries)
            if failure.after_writes:
                await super().execute(migration_input=migration_input, branch=branch, queries=queries)
            return MigrationResult(errors=[failure.error])

    return MigrationThatFails


@contextmanager
def replaced_migration(
    *, migration_name: str, replace: Callable[[type[SchemaMigration]], type[SchemaMigration]]
) -> Generator[None]:
    """Replace one migration, in this process, with the one that `replace` builds from it."""
    original = MIGRATION_MAP[migration_name]
    assert original is not None
    MIGRATION_MAP[migration_name] = replace(original)
    try:
        yield
    finally:
        MIGRATION_MAP[migration_name] = original


@contextmanager
def failing_migration(*, failure: MigrationFailure) -> Generator[None]:
    """Replace one migration, in this process, with one that fails as the failure describes."""
    with replaced_migration(
        migration_name=failure.migration_name, replace=partial(migration_that_fails, failure=failure)
    ):
        yield
