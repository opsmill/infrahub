from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub import config
from infrahub.core.constants import GLOBAL_BRANCH_NAME, InfrahubKind, ValidatorConclusion
from infrahub.core.manager import NodeManager
from infrahub.core.migrations.graph import get_migration_by_number
from infrahub.core.migrations.graph.m087_delete_schema_validators import (
    DeleteSchemaValidatorFieldsQuery,
    MarkSchemaValidatorChecksQuery,
)
from infrahub.core.migrations.shared import MigrationInput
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

    validator = await create_and_save(
        db=db,
        schema=InfrahubKind.SCHEMAVALIDATOR,
        proposed_change=change,
        conclusion=ValidatorConclusion.FAILURE.value,
    )
    old_check = await create_and_save(
        db=db, schema=InfrahubKind.SCHEMACHECK, origin="diff", kind="Device", conflicts=[], validator=validator
    )
    await NodeManager.delete(db=db, branch=default_branch, nodes=[old_check])
    await create_and_save(
        db=db, schema=InfrahubKind.SCHEMACHECK, origin="diff", kind="Device", conflicts=[], validator=validator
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


async def test_delete_schema_validators_and_checks_outside_the_global_branch(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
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
    snapshotter = DbSnapshotter(db=db)
    expected = await snapshotter.snapshot()

    validator = await create_and_save(
        db=db,
        schema=InfrahubKind.SCHEMAVALIDATOR,
        proposed_change=change,
        conclusion=ValidatorConclusion.FAILURE.value,
    )
    check = await create_and_save(
        db=db, schema=InfrahubKind.SCHEMACHECK, origin="diff", kind="Device", conflicts=[], validator=validator
    )
    await create_and_save(db=db, schema=InfrahubKind.STANDARDCHECK, origin="diff", kind="Device", validator=validator)
    # A legacy graph can hold a node that is no longer part of the root, or whose edges are on another branch.
    await db.execute_query(
        query="""
        MATCH (validator:CoreSchemaValidator {uuid: $validator})-[part:IS_PART_OF]->(:Root)
        DELETE part
        WITH validator
        MATCH (validator)-[edge:HAS_ATTRIBUTE|IS_RELATED]-(:Attribute|Relationship)
        SET edge.branch = $branch
        WITH DISTINCT 1 AS done
        MATCH (:CoreSchemaCheck {uuid: $check})-[part:IS_PART_OF]->(:Root)
        SET part.branch = $branch
        """,
        params={"validator": validator.id, "check": check.id, "branch": default_branch.name},
    )

    migration = get_migration_by_number(87)
    assert (await migration.validate_migration(db=db)).errors == ["2 schema validator or check nodes remain."]
    result = await migration.execute(migration_input=MigrationInput(db=db))
    assert result.errors == []
    assert (await migration.validate_migration(db=db)).errors == []
    assert await snapshotter.snapshot() == expected
    await verify_graph(db=db)
