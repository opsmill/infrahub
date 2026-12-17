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
    PageSelection,
    SchemaChangeMigrationPage,
    SchemaChangeStepPage,
    SchemaChangeStepWithApplicationPage,
    SchemaChangeValidationPage,
    SchemaOperationKey,
    SchemaOperationMigrationPage,
    SchemaOperationPage,
)

if TYPE_CHECKING:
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
    selection: PageSelection


@dataclass(frozen=True)
class ValidationPageParams(PageParams):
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
                schema_change_ids=keys,
                selection=self.params.selection,
                limit=self.params.limit,
                offset=self.params.offset,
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
                schema_change_ids=keys,
                selection=self.params.selection,
                limit=self.params.limit,
                offset=self.params.offset,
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
                parent_ids=keys, selection=self.params.selection, limit=self.params.limit, offset=self.params.offset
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


class SchemaChangeImpactStepsDataLoader(DataLoader[str, SchemaChangeStepPage | None]):
    """Load one page of the steps of each impact ID, with one query for all the IDs of a batch."""

    def __init__(self, open_session: DatabaseSessionOpener, params: PageParams, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.open_session = open_session
        self.params = params

    async def batch_load_fn(self, keys: list[str]) -> list[SchemaChangeStepPage | None]:
        async with self.open_session(read_only=True) as db:
            pages = await build_schema_change_history_reader(db=db).list_impact_steps(
                impact_ids=keys, selection=self.params.selection, limit=self.params.limit, offset=self.params.offset
            )
        return [pages.get(key) for key in keys]


class SchemaChangeStepSchemaChangesDataLoader(DataLoader[str, "SchemaChange | None"]):
    """Load the schema change that each step ID is linked to, with one query for all the IDs of a batch."""

    def __init__(self, open_session: DatabaseSessionOpener, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.open_session = open_session

    async def batch_load_fn(self, keys: list[str]) -> list[SchemaChange | None]:
        async with self.open_session(read_only=True) as db:
            schema_changes = await build_schema_change_history_reader(db=db).list_step_schema_changes(step_ids=keys)
        return [schema_changes.get(key) for key in keys]


class SchemaChangeMigrationsDataLoader(DataLoader[str, SchemaChangeMigrationPage | None]):
    """Load one page of the migration records of each step ID, with one query for all the IDs of a batch."""

    def __init__(self, open_session: DatabaseSessionOpener, params: PageParams, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.open_session = open_session
        self.params = params

    async def batch_load_fn(self, keys: list[str]) -> list[SchemaChangeMigrationPage | None]:
        async with self.open_session(read_only=True) as db:
            pages = await build_schema_change_history_reader(db=db).list_migrations(
                step_ids=keys, selection=self.params.selection, limit=self.params.limit, offset=self.params.offset
            )
        return [pages.get(key) for key in keys]


class SchemaChangeStepValidationsDataLoader(DataLoader[str, SchemaChangeValidationPage | None]):
    """Load one page of the validation records of each step ID, with one query for all the IDs of a batch."""

    def __init__(
        self, open_session: DatabaseSessionOpener, params: ValidationPageParams, *args: Any, **kwargs: Any
    ) -> None:
        super().__init__(*args, **kwargs)
        self.open_session = open_session
        self.params = params

    async def batch_load_fn(self, keys: list[str]) -> list[SchemaChangeValidationPage | None]:
        async with self.open_session(read_only=True) as db:
            pages = await build_schema_change_history_reader(db=db).list_validations(
                step_ids=keys,
                selection=self.params.selection,
                limit=self.params.limit,
                offset=self.params.offset,
                constraint_name=self.params.constraint_name,
            )
        return [pages.get(key) for key in keys]


class SchemaChangeFinalValidationsDataLoader(DataLoader[str, SchemaChangeValidationPage]):
    """Load one page of the validation records that hang from each application ID, with one query for all the IDs of a batch."""

    def __init__(self, open_session: DatabaseSessionOpener, params: PageParams, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.open_session = open_session
        self.params = params

    async def batch_load_fn(self, keys: list[str]) -> list[SchemaChangeValidationPage]:
        async with self.open_session(read_only=True) as db:
            pages = await build_schema_change_history_reader(db=db).list_parent_validations(
                parent_ids=keys, selection=self.params.selection, limit=self.params.limit, offset=self.params.offset
            )
        return [pages.get(key, SchemaChangeValidationPage(count=0, validations=[])) for key in keys]


class SchemaChangeDataValidationsDataLoader(DataLoader[str, SchemaChangeValidationPage | None]):
    """Load one page of the data validations for each impact, with one query for all the IDs of a batch."""

    def __init__(self, open_session: DatabaseSessionOpener, params: PageParams, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.open_session = open_session
        self.params = params

    async def batch_load_fn(self, keys: list[str]) -> list[SchemaChangeValidationPage | None]:
        async with self.open_session(read_only=True) as db:
            pages = await build_schema_change_history_reader(db=db).list_impact_validations(
                impact_ids=keys, selection=self.params.selection, limit=self.params.limit, offset=self.params.offset
            )
        return [pages.get(key) for key in keys]


class SchemaChangeFailingNodeTotalsDataLoader(DataLoader[str, int | None]):
    def __init__(self, *, open_session: DatabaseSessionOpener) -> None:
        super().__init__()
        self.open_session = open_session

    async def batch_load_fn(self, keys: list[str]) -> list[int | None]:
        async with self.open_session(read_only=True) as db:
            totals = await build_schema_change_history_reader(db=db).get_failing_node_totals(validation_ids=keys)
        return [totals.get(key) for key in keys]


class SchemaChangeFailingNodesDataLoader(DataLoader["FailingNodeKey", "FailingNodesOfViewer | None"]):
    """Load what the viewer may read of the failing nodes of each validation in its scope.

    One query reads the stored nodes of all the validations of a batch, and the filter runs once for all the scopes.
    """

    def __init__(
        self, open_session: DatabaseSessionOpener, view_filter: FailingNodeViewFilter, *args: Any, **kwargs: Any
    ) -> None:
        super().__init__(*args, **kwargs)
        self.open_session = open_session
        self.view_filter = view_filter

    async def batch_load_fn(self, keys: list[FailingNodeKey]) -> list[FailingNodesOfViewer | None]:
        async with self.open_session(read_only=True) as db:
            stored = await build_schema_change_history_reader(db=db).get_failing_nodes(
                validation_ids=list(dict.fromkeys(key.validation_id for key in keys))
            )
        of_viewer = await self.view_filter.filter(
            stored={key: stored[key.validation_id] for key in keys if key.validation_id in stored}
        )
        return [of_viewer.get(key) for key in keys]


class SchemaOperationMigrationsDataLoader(DataLoader[SchemaOperationKey, SchemaOperationMigrationPage]):
    """Load one page of the migration records that each operation caused, with one query for all the keys of a batch."""

    def __init__(self, open_session: DatabaseSessionOpener, params: PageParams, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.open_session = open_session
        self.params = params

    async def batch_load_fn(self, keys: list[SchemaOperationKey]) -> list[SchemaOperationMigrationPage]:
        async with self.open_session(read_only=True) as db:
            pages = await build_schema_change_history_reader(db=db).list_operation_migrations(
                operations=keys, selection=self.params.selection, limit=self.params.limit, offset=self.params.offset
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
        self._impacts = SchemaChangeImpactsDataLoader(open_session=open_session)
        self._impact_steps: dict[PageParams, SchemaChangeImpactStepsDataLoader] = {}
        self._step_schema_changes = SchemaChangeStepSchemaChangesDataLoader(open_session=open_session)
        self._migrations: dict[PageParams, SchemaChangeMigrationsDataLoader] = {}
        self._operation_migrations: dict[PageParams, SchemaOperationMigrationsDataLoader] = {}
        self._validations: dict[ValidationPageParams, SchemaChangeStepValidationsDataLoader] = {}
        self._final_validations: dict[PageParams, SchemaChangeFinalValidationsDataLoader] = {}
        self._data_validations: dict[PageParams, SchemaChangeDataValidationsDataLoader] = {}
        self.failing_node_totals = SchemaChangeFailingNodeTotalsDataLoader(open_session=open_session)
        self._failing_nodes: SchemaChangeFailingNodesDataLoader | None = None

    def operations(self, *, limit: int, offset: int, selection: PageSelection) -> SchemaChangeOperationsDataLoader:
        params = PageParams(selection=selection, limit=limit, offset=offset)
        if params not in self._operations:
            self._operations[params] = SchemaChangeOperationsDataLoader(open_session=self.open_session, params=params)
        return self._operations[params]

    def schema_change_steps(
        self, *, limit: int, offset: int, selection: PageSelection
    ) -> SchemaChangeStepsWithApplicationDataLoader:
        params = PageParams(selection=selection, limit=limit, offset=offset)
        if params not in self._schema_change_steps:
            self._schema_change_steps[params] = SchemaChangeStepsWithApplicationDataLoader(
                open_session=self.open_session, params=params
            )
        return self._schema_change_steps[params]

    def steps(self, *, limit: int, offset: int, selection: PageSelection) -> DataLoader[str, SchemaChangeStepPage]:
        params = PageParams(selection=selection, limit=limit, offset=offset)
        if params not in self._steps:
            self._steps[params] = SchemaChangeStepsDataLoader(open_session=self.open_session, params=params)
        return self._steps[params]

    def impacts(self) -> SchemaChangeImpactsDataLoader:
        return self._impacts

    def impact_steps(
        self, *, limit: int, offset: int, selection: PageSelection
    ) -> DataLoader[str, SchemaChangeStepPage | None]:
        params = PageParams(selection=selection, limit=limit, offset=offset)
        if params not in self._impact_steps:
            self._impact_steps[params] = SchemaChangeImpactStepsDataLoader(
                open_session=self.open_session, params=params
            )
        return self._impact_steps[params]

    def step_schema_changes(self) -> DataLoader[str, SchemaChange | None]:
        return self._step_schema_changes

    def migrations(
        self, *, limit: int, offset: int, selection: PageSelection
    ) -> DataLoader[str, SchemaChangeMigrationPage | None]:
        params = PageParams(selection=selection, limit=limit, offset=offset)
        if params not in self._migrations:
            self._migrations[params] = SchemaChangeMigrationsDataLoader(open_session=self.open_session, params=params)
        return self._migrations[params]

    def operation_migrations(
        self, *, limit: int, offset: int, selection: PageSelection
    ) -> SchemaOperationMigrationsDataLoader:
        params = PageParams(selection=selection, limit=limit, offset=offset)
        if params not in self._operation_migrations:
            self._operation_migrations[params] = SchemaOperationMigrationsDataLoader(
                open_session=self.open_session, params=params
            )
        return self._operation_migrations[params]

    def validations(
        self, *, limit: int, offset: int, selection: PageSelection, constraint_name: str | None = None
    ) -> DataLoader[str, SchemaChangeValidationPage | None]:
        params = ValidationPageParams(selection=selection, limit=limit, offset=offset, constraint_name=constraint_name)
        if params not in self._validations:
            self._validations[params] = SchemaChangeStepValidationsDataLoader(
                open_session=self.open_session, params=params
            )
        return self._validations[params]

    def final_validations(
        self, *, limit: int, offset: int, selection: PageSelection
    ) -> DataLoader[str, SchemaChangeValidationPage]:
        params = PageParams(selection=selection, limit=limit, offset=offset)
        if params not in self._final_validations:
            self._final_validations[params] = SchemaChangeFinalValidationsDataLoader(
                open_session=self.open_session, params=params
            )
        return self._final_validations[params]

    def data_validations(
        self, *, limit: int, offset: int, selection: PageSelection
    ) -> DataLoader[str, SchemaChangeValidationPage | None]:
        params = PageParams(selection=selection, limit=limit, offset=offset)
        if params not in self._data_validations:
            self._data_validations[params] = SchemaChangeDataValidationsDataLoader(
                open_session=self.open_session, params=params
            )
        return self._data_validations[params]

    def failing_nodes(
        self, *, view_filter: FailingNodeViewFilter
    ) -> DataLoader[FailingNodeKey, FailingNodesOfViewer | None]:
        """Return the loader of the failing nodes of the request, which keeps the filter of its first call."""
        if self._failing_nodes is None:
            self._failing_nodes = SchemaChangeFailingNodesDataLoader(
                open_session=self.open_session, view_filter=view_filter
            )
        return self._failing_nodes
