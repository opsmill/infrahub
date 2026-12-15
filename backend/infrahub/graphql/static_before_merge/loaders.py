"""Loaders that serve schema change records from memory, through the resolvers of the stored records."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from aiodataloader import DataLoader

from infrahub.core.schema_change.failing_node_filter import FailingNodesOfViewer
from infrahub.core.schema_change.history_reader import (
    SchemaChangeMigrationPage,
    SchemaChangeStepPage,
    SchemaChangeValidationPage,
)
from infrahub.graphql.loaders.schema_change import SchemaChangeLoaders

if TYPE_CHECKING:
    from collections.abc import Hashable, Mapping, Sequence

    from infrahub.core.models import SchemaItemCause
    from infrahub.core.schema_change.failing_node_filter import FailingNodeKey, FailingNodeViewFilter
    from infrahub.core.schema_change.models import SchemaChange
    from infrahub.database import InfrahubDatabase
    from infrahub.graphql.static_before_merge.records import StaticSchemaChangeRecords

NO_FAILING_NODE = FailingNodesOfViewer(total=0, nodes=(), hidden_count=0)


class StaticDataLoader[K: Hashable, V](DataLoader[K, V]):
    """Return the value held for each key, or the default for a key that holds none."""

    def __init__(self, values: Mapping[K, V], default: V, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.values = values
        self.default = default

    async def batch_load_fn(self, keys: list[K]) -> list[V]:
        return [self.values.get(key, self.default) for key in keys]


class StaticFailingNodesDataLoader(DataLoader["FailingNodeKey", FailingNodesOfViewer]):
    """Return the failing nodes held for the validation of each key, whatever its scope and the viewer."""

    def __init__(self, by_validation: Mapping[str, FailingNodesOfViewer], *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.by_validation = by_validation

    async def batch_load_fn(self, keys: list[FailingNodeKey]) -> list[FailingNodesOfViewer]:
        return [self.by_validation.get(key.validation_id, NO_FAILING_NODE) for key in keys]


def _refuse_session(read_only: bool = True) -> InfrahubDatabase:  # noqa: ARG001
    raise RuntimeError("The static before-merge result reads no database")


def _slice[T](records: Sequence[T], limit: int, offset: int) -> list[T]:
    return list(records[offset : offset + limit])


class StaticSchemaChangeLoaders(SchemaChangeLoaders):
    """The loaders of a request that reads records held in memory; an accessor it does not override reads nothing."""

    def __init__(self, records: StaticSchemaChangeRecords) -> None:
        super().__init__(open_session=_refuse_session)
        self.records = records

    def _step_pages(self, limit: int, offset: int) -> StaticDataLoader[str, SchemaChangeStepPage]:
        return StaticDataLoader(
            values={
                parent_id: SchemaChangeStepPage(count=len(steps), steps=_slice(steps, limit, offset))
                for parent_id, steps in self.records.steps.items()
            },
            default=SchemaChangeStepPage(count=0, steps=[]),
        )

    def steps(self, *, limit: int, offset: int) -> DataLoader[str, SchemaChangeStepPage]:
        return self._step_pages(limit=limit, offset=offset)

    def impact_steps(self, *, limit: int, offset: int) -> DataLoader[str, SchemaChangeStepPage]:
        return self._step_pages(limit=limit, offset=offset)

    def step_schema_changes(self) -> DataLoader[str, SchemaChange | None]:
        return StaticDataLoader[str, "SchemaChange | None"](values=self.records.schema_changes, default=None)

    def step_target_versions(self) -> DataLoader[str, int | None]:
        return StaticDataLoader[str, "int | None"](values=self.records.target_versions, default=None)

    def migrations(self, *, limit: int, offset: int) -> DataLoader[str, SchemaChangeMigrationPage]:
        return StaticDataLoader(
            values={
                step_id: SchemaChangeMigrationPage(count=len(migrations), migrations=_slice(migrations, limit, offset))
                for step_id, migrations in self.records.migrations.items()
            },
            default=SchemaChangeMigrationPage(count=0, migrations=[]),
        )

    def _validation_pages(
        self, limit: int, offset: int, constraint_name: str | None
    ) -> StaticDataLoader[str, SchemaChangeValidationPage]:
        pages = {}
        for parent_id, validations in self.records.validations.items():
            kept = [
                validation
                for validation in validations
                if constraint_name is None or validation.constraint_name == constraint_name
            ]
            pages[parent_id] = SchemaChangeValidationPage(count=len(kept), validations=_slice(kept, limit, offset))
        return StaticDataLoader(values=pages, default=SchemaChangeValidationPage(count=0, validations=[]))

    def validations(
        self, *, limit: int, offset: int, constraint_name: str | None = None
    ) -> DataLoader[str, SchemaChangeValidationPage]:
        return self._validation_pages(limit=limit, offset=offset, constraint_name=constraint_name)

    def final_validations(self, *, limit: int, offset: int) -> DataLoader[str, SchemaChangeValidationPage]:
        return self._validation_pages(limit=limit, offset=offset, constraint_name=None)

    def migration_causes(self) -> DataLoader[str, tuple[SchemaItemCause, ...]]:
        return StaticDataLoader(values=self.records.migration_causes, default=())

    def validation_causes(self) -> DataLoader[str, tuple[SchemaItemCause, ...]]:
        return StaticDataLoader(values=self.records.validation_causes, default=())

    def failing_nodes(
        self,
        *,
        view_filter: FailingNodeViewFilter,  # noqa: ARG002
    ) -> DataLoader[FailingNodeKey, FailingNodesOfViewer]:
        return StaticFailingNodesDataLoader(by_validation=self.records.failing_nodes)
