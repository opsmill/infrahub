from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core import registry
from infrahub.core.initialization import create_branch
from infrahub.core.merge.stored_schema_reader import DatabaseStoredSchemaReader
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.schema.storage.branches import RegistrySchemaBranches
from infrahub.schema.storage.loader import StoredSchemaLoader
from tests.helpers.schema import load_schema
from tests.helpers.template_fingerprint import FINGERPRINT_SCHEMA, OWNER, schema_variant

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

STORED_LABEL = "{{ code__value }}"
BRANCH_LABEL = "{{ name__value }} on branch"
ALTERED_BRANCH = "loader-altered"


def stored_schema_loader(db: InfrahubDatabase) -> StoredSchemaLoader:
    return StoredSchemaLoader(
        db=db,
        registry=registry,
        schema_reader=DatabaseStoredSchemaReader(db=db, schema_manager=registry.schema),
        schema_branches=RegistrySchemaBranches(registry=registry),
    )


def owner_label(branch: str) -> str | None:
    return registry.schema.get_schema_branch(name=branch).get(name=OWNER, duplicate=False).display_label


async def test_loader_replaces_a_default_branch_schema_older_than_the_stored_one(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    await load_schema(db=db, schema=FINGERPRINT_SCHEMA, update_db=True)
    older_schema = registry.schema.get_schema_branch(name=default_branch.name).duplicate()
    older_branch = registry.branch[default_branch.name].model_copy(deep=True)
    await load_schema(db=db, schema=schema_variant(owner_display_label=STORED_LABEL), update_db=True)
    # Another process stored the newer schema after this one loaded the older one.
    registry.schema.set_schema_branch(name=default_branch.name, schema=older_schema)
    registry.branch[default_branch.name] = older_branch
    assert owner_label(default_branch.name) == "{{ name__value }}"

    schema_branches = await stored_schema_loader(db=db).load()

    assert list(schema_branches) == [default_branch.name]
    assert owner_label(default_branch.name) == STORED_LABEL


async def test_loader_loads_the_schema_of_a_branch_the_process_never_loaded(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    await load_schema(db=db, schema=FINGERPRINT_SCHEMA, update_db=True)
    await create_branch(branch_name=ALTERED_BRANCH, db=db)
    await load_schema(
        db=db, schema=schema_variant(owner_display_label=BRANCH_LABEL), branch_name=ALTERED_BRANCH, update_db=True
    )
    registry.schema.set_schema_branch(name=ALTERED_BRANCH, schema=SchemaBranch(cache={}, name=ALTERED_BRANCH))
    assert not registry.schema.get_schema_branch(name=ALTERED_BRANCH).has(name=OWNER)

    schema_branches = await stored_schema_loader(db=db).load()

    assert list(schema_branches) == [default_branch.name, ALTERED_BRANCH]
    assert schema_branches[ALTERED_BRANCH] is registry.schema.get_schema_branch(name=ALTERED_BRANCH)
    assert owner_label(ALTERED_BRANCH) == BRANCH_LABEL
    assert owner_label(default_branch.name) != BRANCH_LABEL
