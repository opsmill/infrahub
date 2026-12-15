"""A reader of the stored schema that adds the kinds a test holds in memory only, and the block that gives it to every merge.

The component registry reads the return annotation of `build` as a class, so this module does not postpone the
evaluation of its annotations.
"""

from collections.abc import Generator
from contextlib import contextmanager

from infrahub.core.branch import Branch
from infrahub.core.merge.stored_schema_reader import DatabaseStoredSchemaReader
from infrahub.core.registry import registry
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from infrahub.dependencies.builder.merge.stored_schema_reader import StoredSchemaReaderDependency
from infrahub.dependencies.interface import DependencyBuilder, DependencyBuilderContext
from infrahub.dependencies.registry import get_component_registry


class StoredSchemaReaderWithMemoryKinds(DatabaseStoredSchemaReader):
    """Reads the stored schema, then adds each node and generic that the default branch holds in memory and the stored schema lacks.

    A kind registered in memory after the branch was created is added to the schema at the branch point too.
    """

    def __init__(self, db: InfrahubDatabase, schema_manager: SchemaManager, default_branch_name: str) -> None:
        super().__init__(db=db, schema_manager=schema_manager)
        self.default_branch_name = default_branch_name

    async def load_schema(self, *, branch: Branch, at: Timestamp | None = None) -> SchemaBranch:
        schema = await super().load_schema(branch=branch, at=at)
        memory_schema = self.schema_manager.get_schema_branch(name=self.default_branch_name)
        missing_kinds = [
            kind for kind in (*memory_schema.node_names, *memory_schema.generic_names) if not schema.has(name=kind)
        ]
        for kind in missing_kinds:
            schema.set(name=kind, schema=memory_schema.get(name=kind, duplicate=True))
        if missing_kinds:
            schema.process()
        return schema


class StoredSchemaReaderWithMemoryKindsDependency(DependencyBuilder[DatabaseStoredSchemaReader]):
    @classmethod
    def build(cls, context: DependencyBuilderContext) -> DatabaseStoredSchemaReader:
        return StoredSchemaReaderWithMemoryKinds(
            db=context.db, schema_manager=registry.schema, default_branch_name=registry.default_branch
        )


@contextmanager
def stored_schema_with_memory_kinds() -> Generator[None]:
    """Give every merge built inside the block the reader that adds the kinds in memory, and the production reader after it."""
    component_registry = get_component_registry()
    component_registry.track_dependency(StoredSchemaReaderWithMemoryKindsDependency)
    try:
        yield
    finally:
        component_registry.track_dependency(StoredSchemaReaderDependency)
