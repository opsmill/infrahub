"""DataLoaders for the operations, the steps and the migration and validation records of the schema changes of one request."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from aiodataloader import DataLoader

from infrahub.core.schema_change.factory import build_schema_change_history_reader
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
    from infrahub.core.schema_change.models import SchemaChange
    from infrahub.database import InfrahubDatabase
    from infrahub.graphql.resolvers.schema_change import FailingNodeViewFilter, ViewableFailingNodes


class DatabaseSessionOpener(Protocol):
    def __call__(self, read_only: bool = ...) -> InfrahubDatabase: ...


@dataclass(frozen=True)
class PageParams:
    limit: int
    offset: int


@dataclass(frozen=True)
class FailingNodeScope:
    """Where the failing nodes of a validation are read, and where the viewer needs the view permission on their kind."""

    branch: str
    """The branch whose data the validation read."""

    permission_branches: tuple[str, ...]


@dataclass(frozen=True)
class LoadedFailingNodes:
    stored: StoredFailingNodes
    viewable: ViewableFailingNodes
    """What the viewer may read of the stored nodes, and of the nodes of the other validations of the same batch."""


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

    def __init__(self, open_session: DatabaseSessionOpener, params: PageParams, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.open_session = open_session
        self.params = params

    async def batch_load_fn(self, keys: list[str]) -> list[SchemaChangeValidationPage]:
        async with self.open_session(read_only=True) as db:
            pages = await build_schema_change_history_reader(db=db).list_validations(
                step_ids=keys, limit=self.params.limit, offset=self.params.offset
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


class SchemaChangeFailingNodesDataLoader(DataLoader[str, LoadedFailingNodes]):
    """Load the failing nodes of each validation ID with what the viewer may read of them.

    One query reads the stored nodes of all the IDs of a batch, and the filter runs once for all of them.
    """

    def __init__(
        self,
        open_session: DatabaseSessionOpener,
        scope: FailingNodeScope,
        view_filter: FailingNodeViewFilter,
        *args: Any,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.open_session = open_session
        self.scope = scope
        self.view_filter = view_filter

    async def batch_load_fn(self, keys: list[str]) -> list[LoadedFailingNodes]:
        async with self.open_session(read_only=True) as db:
            stored = await build_schema_change_history_reader(db=db).get_failing_nodes(validation_ids=keys)
        viewable = await self.view_filter.filter(
            node_ids=list(dict.fromkeys(node_id for nodes in stored.values() for node_id in nodes.node_ids)),
            branch=self.scope.branch,
            permission_branches=self.scope.permission_branches,
        )
        no_failing_node = StoredFailingNodes(total=0, node_ids=(), details=())
        return [LoadedFailingNodes(stored=stored.get(key, no_failing_node), viewable=viewable) for key in keys]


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
        self._step_schema_changes = SchemaChangeStepSchemaChangesDataLoader(open_session=open_session)
        self._migrations: dict[PageParams, SchemaChangeMigrationsDataLoader] = {}
        self._operation_migrations: dict[PageParams, SchemaOperationMigrationsDataLoader] = {}
        self._validations: dict[PageParams, SchemaChangeStepValidationsDataLoader] = {}
        self._final_validations: dict[PageParams, SchemaChangeFinalValidationsDataLoader] = {}
        self._failing_nodes: dict[FailingNodeScope, SchemaChangeFailingNodesDataLoader] = {}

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

    def validations(self, *, limit: int, offset: int) -> SchemaChangeStepValidationsDataLoader:
        params = PageParams(limit=limit, offset=offset)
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

    def failing_nodes(
        self, *, scope: FailingNodeScope, view_filter: FailingNodeViewFilter
    ) -> SchemaChangeFailingNodesDataLoader:
        """Return the loader of the failing nodes of a scope, which keeps the filter of its first call."""
        if scope not in self._failing_nodes:
            self._failing_nodes[scope] = SchemaChangeFailingNodesDataLoader(
                open_session=self.open_session, scope=scope, view_filter=view_filter
            )
        return self._failing_nodes[scope]
