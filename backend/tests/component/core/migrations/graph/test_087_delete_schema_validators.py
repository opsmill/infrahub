from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub import config
from infrahub.core.constants import GLOBAL_BRANCH_NAME, BranchSupportType, InfrahubKind, ValidatorConclusion
from infrahub.core.manager import NodeManager
from infrahub.core.migrations.graph import get_migration_by_number
from infrahub.core.migrations.graph.m087_delete_schema_validators import (
    DeleteSchemaValidatorFieldsQuery,
    MarkSchemaValidatorChecksQuery,
)
from infrahub.core.migrations.shared import MigrationInput
from infrahub.core.registry import registry
from infrahub.core.schema import AttributeSchema, NodeSchema, SchemaRoot
from infrahub.database.validation import verify_graph
from tests.db_snapshot import DbSnapshotter
from tests.node_creation import create_and_save

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase


@pytest.mark.parametrize("interrupted", [False, True], ids=["uninterrupted", "resume-after-link-deletion"])
async def test_delete_schema_validators_and_checks(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    monkeypatch: pytest.MonkeyPatch,
    interrupted: bool,
) -> None:
    change = await create_and_save(
        db=db, schema=InfrahubKind.PROPOSEDCHANGE, name="example", source_branch="example", destination_branch="main"
    )
    data_validator = await create_and_save(
        db=db, schema=InfrahubKind.DATAVALIDATOR, proposed_change=change, conclusion=ValidatorConclusion.FAILURE.value
    )
    await create_and_save(
        db=db, schema=InfrahubKind.DATACHECK, origin="diff", kind="Device", conflicts=[], validator=data_validator
    )
    reassigned = await create_and_save(
        db=db, schema=InfrahubKind.STANDARDCHECK, origin="diff", kind="Device", validator=data_validator
    )
    shared = await create_and_save(
        db=db, schema=InfrahubKind.STANDARDCHECK, origin="diff", kind="Device", validator=data_validator
    )
    orphan = await create_and_save(
        db=db, schema=InfrahubKind.STANDARDCHECK, origin="diff", kind="Device", validator=data_validator
    )
    await db.execute_query(
        query="""
        MATCH (:CoreStandardCheck {uuid: $orphan})-[:IS_RELATED]-(link:Relationship {name: "validator__check"})
        DETACH DELETE link
        """,
        params={"orphan": orphan.id},
    )
    snapshotter = DbSnapshotter(db=db)
    # Both pairs use the same values so the entire surviving graph, including shared values, must match.
    expected = await snapshotter.snapshot()

    legacy = register_core_models_schema.duplicate_with_own_cache(name=default_branch.name)
    legacy.load_schema(
        schema=SchemaRoot(
            nodes=[
                NodeSchema(
                    name="SchemaValidator",
                    namespace="Core",
                    inherit_from=[InfrahubKind.VALIDATOR],
                    branch=BranchSupportType.AGNOSTIC,
                    generate_profile=False,
                ),
                NodeSchema(
                    name="SchemaCheck",
                    namespace="Core",
                    inherit_from=[InfrahubKind.CHECK],
                    branch=BranchSupportType.AGNOSTIC,
                    generate_profile=False,
                    attributes=[
                        AttributeSchema(name="conflicts", kind="JSON"),
                        AttributeSchema(name="enriched_conflict_id", kind="Text", optional=True),
                    ],
                ),
            ]
        )
    )
    legacy.process()
    registry.schema.set_schema_branch(name=default_branch.name, schema=legacy)
    try:
        validator = await create_and_save(
            db=db,
            schema="CoreSchemaValidator",
            proposed_change=change,
            conclusion=ValidatorConclusion.FAILURE.value,
        )
        old_check = await create_and_save(
            db=db, schema="CoreSchemaCheck", origin="diff", kind="Device", conflicts=[], validator=validator
        )
        await NodeManager.delete(db=db, branch=default_branch, nodes=[old_check])
        await create_and_save(
            db=db, schema="CoreSchemaCheck", origin="diff", kind="Device", conflicts=[], validator=validator
        )
        owned = await create_and_save(
            db=db, schema=InfrahubKind.STANDARDCHECK, origin="diff", kind="Device", validator=validator
        )
        # A legacy graph can have a second current validator despite the cardinality-one relationship.
        await db.execute_query(
            query="""
            UNWIND [{id: $reassigned, validator: $retired, current: false},
                    {id: $orphan, validator: $retired, current: false},
                    {id: $owned, validator: $surviving, current: false},
                    {id: $shared, validator: $retired, current: true}] AS pair
            MATCH (validator:CoreValidator {uuid: pair.validator})
            MATCH (check:CoreStandardCheck {uuid: pair.id})
            CREATE (link:Relationship {name: "validator__check"})
            WITH validator, check, link, pair
            UNWIND CASE WHEN pair.current THEN [{status: "active", end: null}]
                        ELSE [{status: "active", end: "2026-02-01T00:00:00Z"}, {status: "deleted", end: null}]
                   END AS edge
            CREATE (validator)-[v:IS_RELATED]->(link)<-[c:IS_RELATED]-(check)
            SET v = {branch: $global_branch, status: edge.status, to: edge.end}, c = properties(v)
            """,
            params={
                "global_branch": GLOBAL_BRANCH_NAME,
                "retired": validator.id,
                "surviving": data_validator.id,
                "orphan": orphan.id,
                "owned": owned.id,
                "reassigned": reassigned.id,
                "shared": shared.id,
            },
        )
    finally:
        registry.schema.set_schema_branch(name=default_branch.name, schema=register_core_models_schema)

    monkeypatch.setattr(config.SETTINGS.database, "query_size_limit", 1)
    migration = get_migration_by_number(87)
    assert (await migration.validate_migration(db=db)).errors == ["3 schema validator or check nodes remain."]
    if interrupted:
        await MarkSchemaValidatorChecksQuery(batch_size=1).execute(db=db)
        marked = await db.execute_query("MATCH (check:SchemaValidatorCheckPendingDeletion) RETURN check.uuid AS id")
        assert [row["id"] for row in marked] == [owned.id]
        await DeleteSchemaValidatorFieldsQuery(batch_size=1).execute(db=db)
        assert (await migration.validate_migration(db=db)).errors == ["4 schema validator or check nodes remain."]
    result = await migration.execute(migration_input=MigrationInput(db=db))
    assert result.errors == []
    assert (await migration.validate_migration(db=db)).errors == []
    assert await snapshotter.snapshot() == expected
    await verify_graph(db=db)

    second = await migration.execute(migration_input=MigrationInput(db=db))
    assert second.errors == []
    assert await snapshotter.snapshot() == expected
