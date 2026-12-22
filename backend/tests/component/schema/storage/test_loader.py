from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core import registry
from infrahub.core.initialization import create_branch
from infrahub.core.merge.stored_schema_reader import DatabaseStoredSchemaReader
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.schema.storage.branches import RegistrySchemaBranches
from infrahub.schema.storage.loader import StoredSchemaLoader
from infrahub.schema.storage.refresher import RegistryBranchRefresher
from tests.helpers.schema import save_schema
from tests.helpers.template_fingerprint import FINGERPRINT_SCHEMA, OWNER, schema_variant

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

STORED_LABEL = "{{ code__value }}"
BRANCH_LABEL = "{{ name__value }} on branch"
ALTERED_BRANCH = "loader-altered"


def owner_label(branch: str) -> str | None:
    return registry.schema.get_schema_branch(name=branch).get(name=OWNER, duplicate=False).display_label


async def test_loader_loads_the_stored_schemas_that_the_process_holds_older_or_not_at_all(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    await save_schema(db=db, schema=FINGERPRINT_SCHEMA)
    await create_branch(branch_name=ALTERED_BRANCH, db=db)
    await save_schema(db=db, schema=schema_variant(owner_display_label=BRANCH_LABEL), branch_name=ALTERED_BRANCH)
    older_schema = registry.schema.get_schema_branch(name=default_branch.name).duplicate()
    older_branch = registry.branch[default_branch.name].model_copy(deep=True)
    await save_schema(db=db, schema=schema_variant(owner_display_label=STORED_LABEL))
    # Another process stored the newer default branch schema after this one loaded the older one, and this process
    # never loaded the schema of the altered branch.
    registry.schema.set_schema_branch(name=default_branch.name, schema=older_schema)
    registry.branch[default_branch.name] = older_branch
    registry.schema.set_schema_branch(name=ALTERED_BRANCH, schema=SchemaBranch(cache={}, name=ALTERED_BRANCH))

    schema_branches = await StoredSchemaLoader(
        registry=registry,
        refresher=RegistryBranchRefresher(db=db),
        schema_reader=DatabaseStoredSchemaReader(db=db, schema_manager=registry.schema),
        schema_branches=RegistrySchemaBranches(registry=registry),
    ).load()

    assert list(schema_branches) == [default_branch.name, ALTERED_BRANCH]
    assert owner_label(default_branch.name) == STORED_LABEL
    assert owner_label(ALTERED_BRANCH) == BRANCH_LABEL
