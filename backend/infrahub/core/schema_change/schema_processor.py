from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from infrahub.core.schema.derivation import SchemaDerivation
    from infrahub.core.schema.schema_branch import SchemaBranch


class SchemaBranchProcessor:
    """Runs every step of schema processing, validation included, on the schema it is given."""

    def process(self, *, schema: SchemaBranch, default_branch_schema: SchemaBranch) -> list[SchemaDerivation]:
        return schema.process(default_branch_schema=default_branch_schema)
