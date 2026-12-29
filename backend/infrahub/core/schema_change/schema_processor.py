from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from infrahub.core.schema.derivation import SchemaDerivation
    from infrahub.core.schema.schema_branch import SchemaBranch


class SchemaBranchProcessor:
    """Runs every step of schema processing, validation included, on the schema it is given."""

    def process(self, *, schema: SchemaBranch, default_branch_schema: SchemaBranch) -> list[SchemaDerivation]:
        return schema.process(default_branch_schema=default_branch_schema)


class SavedSchemaProcessor:
    """Runs every step of schema processing on the schema as saving it would leave it, without the kinds marked absent."""

    def process(self, *, schema: SchemaBranch, default_branch_schema: SchemaBranch) -> list[SchemaDerivation]:
        schema.process_nodes_state(include_stored=True)
        return schema.process(default_branch_schema=default_branch_schema)
