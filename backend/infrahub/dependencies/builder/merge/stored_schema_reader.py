from infrahub.core import registry
from infrahub.core.merge.stored_schema_reader import DatabaseStoredSchemaReader
from infrahub.dependencies.interface import DependencyBuilder, DependencyBuilderContext


class StoredSchemaReaderDependency(DependencyBuilder[DatabaseStoredSchemaReader]):
    @classmethod
    def build(cls, context: DependencyBuilderContext) -> DatabaseStoredSchemaReader:
        return DatabaseStoredSchemaReader(db=context.db, schema_manager=registry.schema)
