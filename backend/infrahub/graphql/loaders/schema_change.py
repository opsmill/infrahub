"""DataLoaders for the operations, impacts, steps, and migration and validation records with their causes of one request."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from aiodataloader import DataLoader

from infrahub.core.schema_change.factory import (
    build_schema_change_history_reader,
    build_schema_change_impact_repository,
)
from infrahub.core.schema_change.history_reader import (
    SchemaChangeMigrationPage,
    SchemaChangeStepPage,
    SchemaChangeStepWithApplicationPage,
    SchemaChangeValidationPage,
    SchemaOperationKey,
    SchemaOperationMigrationPage,
    SchemaOperationPage,
    StoredFailingNodes,
)

if TYPE_CHECKING:
    from infrahub.core.models import SchemaItemCause
    from infrahub.core.schema_change.failing_node_filter import (
        FailingNodeKey,
        FailingNodesOfViewer,
        FailingNodeViewFilter,
    )
    from infrahub.core.schema_change.models import SchemaChange, SchemaChangeImpact
    from infrahub.database import InfrahubDatabase


class DatabaseSessionOpener(Protocol):
    def __call__(self, read_only: bool = ...) -> InfrahubDatabase: ...


@dataclass(frozen=True)
class PageParams:
    limit: int
    offset: int


@dataclass(frozen=True)
class ValidationPageParams:
    limit: int
    offset: int
    constraint_name: str | None
    """When set, the page and the count hold only the validation records of this constraint."""


class SchemaChangeOperationsDataLoader(DataLoader[str, SchemaOperationPage]):
    """Load one page of the operations of each schema change ID, with one query for all the IDs of a batch."""

    def __init__(self, open_session: DatabaseSessionOpener, params: PageParams, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.open_session = open_session
        self.params = params

    async def batch_load_fn(self, keys: list[str]) -> list[SchemaOperationPage]:
        async with self.open_session(read_only=True) as db:
            pages = await build_schema_change_history_reader(db=db).list_operations(
                schema_change_ids=keys, limit=self.params.limit, offset=self.params.offset
            )
        return [pages.get(key, SchemaOperationPage(count=0, operations=[])) for key in keys]


class SchemaChangeStepsWithApplicationDataLoader(DataLoader[str, SchemaChangeStepWithApplicationPage]):
    """Load one page of the steps of each schema change ID with their applications, with one query for all the IDs of a batch."""

    def __init__(self, open_session: DatabaseSessionOpener, params: PageParams, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.open_session = open_session
        self.params = params

    async def batch_load_fn(self, keys: list[str]) -> list[SchemaChangeStepWithApplicationPage]:
        async with self.open_session(read_only=True) as db:
            pages = await build_schema_change_history_reader(db=db).list_schema_change_steps(
                schema_change_ids=keys, limit=self.params.limit, offset=self.params.offset
            )
        return [pages.get(key, SchemaChangeStepWithApplicationPage(count=0, steps=[])) for key in keys]


class SchemaChangeStepsDataLoader(DataLoader[str, SchemaChangeStepPage]):
    """Load one page of the steps of each application ID, with one query for all the IDs of a batch."""

    def __init__(self, open_session: DatabaseSessionOpener, params: PageParams, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.open_session = open_session
        self.params = params

    async def batch_load_fn(self, keys: list[str]) -> list[SchemaChangeStepPage]:
        async with self.open_session(read_only=True) as db:
            pages = await build_schema_change_history_reader(db=db).list_steps(
                parent_ids=keys, limit=self.params.limit, offset=self.params.offset
            )
        return [pages.get(key, SchemaChangeStepPage(count=0, steps=[])) for key in keys]


class SchemaChangeImpactsDataLoader(DataLoader[str, "SchemaChangeImpact | None"]):
    """Load the impact of each schema change ID, with one query for all the IDs of a batch."""

    def __init__(self, open_session: DatabaseSessionOpener, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.open_session = open_session

    async def batch_load_fn(self, keys: list[str]) -> list[SchemaChangeImpact | None]:
        async with self.open_session(read_only=True) as db:
            impacts = await build_schema_change_impact_repository(db=db).get_schema_change_impacts(
                schema_change_ids=keys
            )
        return [impacts.get(key) for key in keys]


class SchemaChangeImpactStepsDataLoader(DataLoader[str, SchemaChangeStepPage]):
    """Load one page of the steps of each impact ID, with one query for all the IDs of a batch."""

    def __init__(self, open_session: DatabaseSessionOpener, params: PageParams, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.open_session = open_session
        self.params = params

    async def batch_load_fn(self, keys: list[str]) -> list[SchemaChangeStepPage]:
        async with self.open_session(read_only=True) as db:
            pages = await build_schema_change_history_reader(db=db).list_impact_steps(
                impact_ids=keys, limit=self.params.limit, offset=self.params.offset
            )
        return [pages.get(key, SchemaChangeStepPage(count=0, steps=[])) for key in keys]


class SchemaChangeStepSchemaChangesDataLoader(DataLoader[str, "SchemaChange | None"]):
    """Load the schema change that each step ID is linked to, with one query for all the IDs of a batch."""

    def __init__(self, open_session: DatabaseSessionOpener, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.open_session = open_session

    async def batch_load_fn(self, keys: list[str]) -> list[SchemaChange | None]:
        async with self.open_session(read_only=True) as db:
            schema_changes = await build_schema_change_history_reader(db=db).list_step_schema_changes(step_ids=keys)
        return [schema_changes.get(key) for key in keys]


class SchemaChangeMigrationsDataLoader(DataLoader[str, SchemaChangeMigrationPage]):
    """Load one page of the migration records of each step ID, with one query for all the IDs of a batch."""

    def __init__(self, open_session: DatabaseSessionOpener, params: PageParams, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.open_session = open_session
        self.params = params

    async def batch_load_fn(self, keys: list[str]) -> list[SchemaChangeMigrationPage]:
        async with self.open_session(read_only=True) as db:
            pages = await build_schema_change_history_reader(db=db).list_migrations(
                step_ids=keys, limit=self.params.limit, offset=self.params.offset
            )
        return [pages.get(key, SchemaChangeMigrationPage(count=0, migrations=[])) for key in keys]


class SchemaChangeStepValidationsDataLoader(DataLoader[str, SchemaChangeValidationPage]):
    """Load one page of the validation records of each step ID, with one query for all the IDs of a batch."""

    def __init__(
        self, open_session: DatabaseSessionOpener, params: ValidationPageParams, *args: Any, **kwargs: Any
    ) -> None:
        super().__init__(*args, **kwargs)
        self.open_session = open_session
        self.params = params

    async def batch_load_fn(self, keys: list[str]) -> list[SchemaChangeValidationPage]:
        async with self.open_session(read_only=True) as db:
            pages = await build_schema_change_history_reader(db=db).list_validations(
                step_ids=keys,
                limit=self.params.limit,
                offset=self.params.offset,
                constraint_name=self.params.constraint_name,
            )
        return [pages.get(key, SchemaChangeValidationPage(count=0, validations=[])) for key in keys]


class SchemaChangeFinalValidationsDataLoader(DataLoader[str, SchemaChangeValidationPage]):
    """Load one page of the validation records that hang from each application ID, with one query for all the IDs of a batch."""

    def __init__(self, open_session: DatabaseSessionOpener, params: PageParams, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.open_session = open_session
        self.params = params

    async def batch_load_fn(self, keys: list[str]) -> list[SchemaChangeValidationPage]:
        async with self.open_session(read_only=True) as db:
            pages = await build_schema_change_history_reader(db=db).list_parent_validations(
                parent_ids=keys, limit=self.params.limit, offset=self.params.offset
            )
        return [pages.get(key, SchemaChangeValidationPage(count=0, validations=[])) for key in keys]


class SchemaChangeFailingNodesDataLoader(DataLoader["FailingNodeKey", "FailingNodesOfViewer"]):
    """Load what the viewer may read of the failing nodes of each validation in its scope.

    One query reads the stored nodes of all the validations of a batch, and the filter runs once for all the scopes.
    """

    def __init__(
        self, open_session: DatabaseSessionOpener, view_filter: FailingNodeViewFilter, *args: Any, **kwargs: Any
    ) -> None:
        super().__init__(*args, **kwargs)
        self.open_session = open_session
        self.view_filter = view_filter

    async def batch_load_fn(self, keys: list[FailingNodeKey]) -> list[FailingNodesOfViewer]:
        async with self.open_session(read_only=True) as db:
            stored = await build_schema_change_history_reader(db=db).get_failing_nodes(
                validation_ids=list(dict.fromkeys(key.validation_id for key in keys))
            )
        no_failing_node = StoredFailingNodes(total=0, node_ids=(), details=())
        of_viewer = await self.view_filter.filter(
            stored={key: stored.get(key.validation_id, no_failing_node) for key in keys}
        )
        return [of_viewer[key] for key in keys]


class SchemaOperationMigrationsDataLoader(DataLoader[SchemaOperationKey, SchemaOperationMigrationPage]):
    """Load one page of the migration records that each operation caused, with one query for all the keys of a batch."""

    def __init__(self, open_session: DatabaseSessionOpener, params: PageParams, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.open_session = open_session
        self.params = params

    async def batch_load_fn(self, keys: list[SchemaOperationKey]) -> list[SchemaOperationMigrationPage]:
        async with self.open_session(read_only=True) as db:
            pages = await build_schema_change_history_reader(db=db).list_operation_migrations(
                operations=keys, limit=self.params.limit, offset=self.params.offset
            )
        return [pages.get(key, SchemaOperationMigrationPage(count=0, links=[])) for key in keys]


class SchemaChangeMigrationCausesDataLoader(DataLoader[str, "tuple[SchemaItemCause, ...]"]):
    """Load the causes of each migration record ID, with one query for all the IDs of a batch."""

    def __init__(self, open_session: DatabaseSessionOpener, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.open_session = open_session

    async def batch_load_fn(self, keys: list[str]) -> list[tuple[SchemaItemCause, ...]]:
        async with self.open_session(read_only=True) as db:
            causes = await build_schema_change_history_reader(db=db).list_migration_causes(migration_ids=keys)
        return [causes.get(key, ()) for key in keys]


class SchemaChangeValidationCausesDataLoader(DataLoader[str, "tuple[SchemaItemCause, ...]"]):
    """Load the causes of each validation record ID, with one query for all the IDs of a batch."""

    def __init__(self, open_session: DatabaseSessionOpener, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.open_session = open_session

    async def batch_load_fn(self, keys: list[str]) -> list[tuple[SchemaItemCause, ...]]:
        async with self.open_session(read_only=True) as db:
            causes = await build_schema_change_history_reader(db=db).list_validation_causes(validation_ids=keys)
        return [causes.get(key, ()) for key in keys]


class SchemaChangeLoaders:
    """The loaders of one schema change history request, shared by every schema change of its page.

    Each loader opens a read-only session of its own, because graphql-core resolves the nested fields of
    the page concurrently. A request has one loader per field and page, so that the records of every
    parent on the page that asks for the same page come from one query.
    """

    def __init__(self, open_session: DatabaseSessionOpener) -> None:
        self.open_session = open_session
        self._operations: dict[PageParams, SchemaChangeOperationsDataLoader] = {}
        self._schema_change_steps: dict[PageParams, SchemaChangeStepsWithApplicationDataLoader] = {}
        self._steps: dict[PageParams, SchemaChangeStepsDataLoader] = {}
        self._impacts = SchemaChangeImpactsDataLoader(open_session=open_session)
        self._impact_steps: dict[PageParams, SchemaChangeImpactStepsDataLoader] = {}
        self._step_schema_changes = SchemaChangeStepSchemaChangesDataLoader(open_session=open_session)
        self._migrations: dict[PageParams, SchemaChangeMigrationsDataLoader] = {}
        self._operation_migrations: dict[PageParams, SchemaOperationMigrationsDataLoader] = {}
        self._validations: dict[ValidationPageParams, SchemaChangeStepValidationsDataLoader] = {}
        self._final_validations: dict[PageParams, SchemaChangeFinalValidationsDataLoader] = {}
        self._migration_causes = SchemaChangeMigrationCausesDataLoader(open_session=open_session)
        self._validation_causes = SchemaChangeValidationCausesDataLoader(open_session=open_session)
        self._failing_nodes: SchemaChangeFailingNodesDataLoader | None = None

    def operations(self, *, limit: int, offset: int) -> SchemaChangeOperationsDataLoader:
        params = PageParams(limit=limit, offset=offset)
        if params not in self._operations:
            self._operations[params] = SchemaChangeOperationsDataLoader(open_session=self.open_session, params=params)
        return self._operations[params]

    def schema_change_steps(self, *, limit: int, offset: int) -> SchemaChangeStepsWithApplicationDataLoader:
        params = PageParams(limit=limit, offset=offset)
        if params not in self._schema_change_steps:
            self._schema_change_steps[params] = SchemaChangeStepsWithApplicationDataLoader(
                open_session=self.open_session, params=params
            )
        return self._schema_change_steps[params]

    def steps(self, *, limit: int, offset: int) -> SchemaChangeStepsDataLoader:
        params = PageParams(limit=limit, offset=offset)
        if params not in self._steps:
            self._steps[params] = SchemaChangeStepsDataLoader(open_session=self.open_session, params=params)
        return self._steps[params]

    def impacts(self) -> SchemaChangeImpactsDataLoader:
        return self._impacts

    def impact_steps(self, *, limit: int, offset: int) -> SchemaChangeImpactStepsDataLoader:
        params = PageParams(limit=limit, offset=offset)
        if params not in self._impact_steps:
            self._impact_steps[params] = SchemaChangeImpactStepsDataLoader(
                open_session=self.open_session, params=params
            )
        return self._impact_steps[params]

    def step_schema_changes(self) -> SchemaChangeStepSchemaChangesDataLoader:
        return self._step_schema_changes

    def migrations(self, *, limit: int, offset: int) -> SchemaChangeMigrationsDataLoader:
        params = PageParams(limit=limit, offset=offset)
        if params not in self._migrations:
            self._migrations[params] = SchemaChangeMigrationsDataLoader(open_session=self.open_session, params=params)
        return self._migrations[params]

    def operation_migrations(self, *, limit: int, offset: int) -> SchemaOperationMigrationsDataLoader:
        params = PageParams(limit=limit, offset=offset)
        if params not in self._operation_migrations:
            self._operation_migrations[params] = SchemaOperationMigrationsDataLoader(
                open_session=self.open_session, params=params
            )
        return self._operation_migrations[params]

    def validations(
        self, *, limit: int, offset: int, constraint_name: str | None = None
    ) -> SchemaChangeStepValidationsDataLoader:
        params = ValidationPageParams(limit=limit, offset=offset, constraint_name=constraint_name)
        if params not in self._validations:
            self._validations[params] = SchemaChangeStepValidationsDataLoader(
                open_session=self.open_session, params=params
            )
        return self._validations[params]

    def final_validations(self, *, limit: int, offset: int) -> SchemaChangeFinalValidationsDataLoader:
        params = PageParams(limit=limit, offset=offset)
        if params not in self._final_validations:
            self._final_validations[params] = SchemaChangeFinalValidationsDataLoader(
                open_session=self.open_session, params=params
            )
        return self._final_validations[params]

    def migration_causes(self) -> SchemaChangeMigrationCausesDataLoader:
        return self._migration_causes

    def validation_causes(self) -> SchemaChangeValidationCausesDataLoader:
        return self._validation_causes

    def failing_nodes(self, *, view_filter: FailingNodeViewFilter) -> SchemaChangeFailingNodesDataLoader:
        """Return the loader of the failing nodes of the request, which keeps the filter of its first call."""
        if self._failing_nodes is None:
            self._failing_nodes = SchemaChangeFailingNodesDataLoader(
                open_session=self.open_session, view_filter=view_filter
            )
        return self._failing_nodes
