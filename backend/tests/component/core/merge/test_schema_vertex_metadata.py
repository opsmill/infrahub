"""The copy of the metadata of the schema vertices, and what a rollback restores on them after a schema save.

The tests of the first class share one default branch, on which the metadata is copied inside a transaction, a schema
change is saved and then rolled back; the same change is then saved and rolled back on another branch, with no copy.
The second class copies the metadata of a new default branch in batches.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.initialization import create_branch
from infrahub.core.merge.schema_vertex_metadata import SchemaVertexMetadataCopyQuery, SchemaVertexMetadataRepository
from infrahub.core.node import Node
from infrahub.core.query.rollback import RollbackScope
from infrahub.core.registry import registry
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema.constants import INTERNAL_SCHEMA_NODE_KINDS
from infrahub.core.schema_change.enums import SchemaOperationSection, SchemaOperationType
from infrahub.core.schema_change.factory import build_schema_candidate_builder
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from tests.helpers.query_plan import explain_plan_operators
from tests.helpers.schema import CAR_SCHEMA, save_schema
from tests.helpers.schema_load import build_direct_coordinator

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

CAR_KIND = "TestingCar"
PERSON_KIND = "TestingPerson"
TAG_KIND = "TestingTag"
SAVE_USER_ID = "8c1f6b2e-3d47-4a09-9e15-7b2a4c6d8f01"
SMALL_BATCH_SIZE = 4
"""Smaller than the number of schema vertices, and not one of its divisors, so the last batch is a partial one."""

RELABEL_COLOR = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_PROPERTY,
    kind=CAR_KIND,
    section=SchemaOperationSection.ATTRIBUTES,
    element_name="color",
    property_name="label",
    value="Paint",
)
ADD_NBR_DOORS = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_ADD,
    kind=CAR_KIND,
    section=SchemaOperationSection.ATTRIBUTES,
    element_name="nbr_doors",
    value={"name": "nbr_doors", "kind": "Number", "optional": True},
)
REMOVE_TAG = SchemaOperation(operation_type=SchemaOperationType.NODE_REMOVE, kind=TAG_KIND)


@dataclass(frozen=True)
class VertexMetadata:
    updated_at: str | None
    updated_by: str | None
    previous_updated_at: str | None
    previous_updated_by: str | None

    @property
    def current(self) -> tuple[str | None, str | None]:
        return (self.updated_at, self.updated_by)

    @property
    def previous(self) -> tuple[str | None, str | None]:
        return (self.previous_updated_at, self.previous_updated_by)


def _optional_text(value: object) -> str | None:
    return None if value is None else str(value)


async def _read_metadata(db: InfrahubDatabase, query: str, name: str) -> dict[str, VertexMetadata]:
    """Return the metadata of each vertex that the query returns as `vertex`, by the database ID of the vertex."""
    results = await db.execute_query(
        query=query
        + """
        RETURN DISTINCT elementId(vertex) AS vertex_id, vertex.updated_at AS updated_at, vertex.updated_by AS updated_by,
            vertex.previous_updated_at AS previous_updated_at, vertex.previous_updated_by AS previous_updated_by
        """,
        name=name,
    )
    metadata = {
        str(result.get("vertex_id")): VertexMetadata(
            updated_at=_optional_text(result.get("updated_at")),
            updated_by=_optional_text(result.get("updated_by")),
            previous_updated_at=_optional_text(result.get("previous_updated_at")),
            previous_updated_by=_optional_text(result.get("previous_updated_by")),
        )
        for result in results
    }
    assert len(metadata) == len(results)
    return metadata


async def _schema_vertex_metadata(db: InfrahubDatabase) -> dict[str, VertexMetadata]:
    """Return the metadata of each vertex of a schema kind, and of each of their attribute and relationship vertices."""
    kind_vertices = await _read_metadata(
        db=db,
        query="""
        MATCH (vertex:Node)
        WHERE any(label IN labels(vertex) WHERE label IN ["SchemaNode", "SchemaGeneric", "SchemaAttribute", "SchemaRelationship"])
        """,
        name="test_schema_kind_vertex_metadata",
    )
    field_vertices = await _read_metadata(
        db=db,
        query="""
        MATCH (owner:Node)-[:HAS_ATTRIBUTE|IS_RELATED]-(vertex)
        WHERE any(label IN labels(owner) WHERE label IN ["SchemaNode", "SchemaGeneric", "SchemaAttribute", "SchemaRelationship"])
            AND (vertex:Attribute OR vertex:Relationship)
        """,
        name="test_schema_field_vertex_metadata",
    )
    assert kind_vertices
    assert field_vertices
    return {**kind_vertices, **field_vertices}


async def _data_vertex_metadata(db: InfrahubDatabase) -> dict[str, VertexMetadata]:
    """Return the metadata of each person vertex and of its attribute vertices."""
    return await _read_metadata(
        db=db,
        query="""
        MATCH (person:TestingPerson)
        OPTIONAL MATCH (person)-[:HAS_ATTRIBUTE]->(attribute:Attribute)
        UNWIND [person, attribute] AS vertex
        WITH vertex
        WHERE vertex IS NOT NULL
        """,
        name="test_data_vertex_metadata",
    )


async def _vertex_id(db: InfrahubDatabase, uuid: str) -> str:
    results = await db.execute_query(
        query="MATCH (vertex:Node {uuid: $uuid}) RETURN elementId(vertex) AS vertex_id",
        params={"uuid": uuid},
        name="test_schema_vertex_id",
    )
    (result,) = results
    return str(result.get("vertex_id"))


@dataclass(frozen=True)
class RolledBackSave:
    save_at: Timestamp
    color_attribute_vertex_id: str
    """The vertex of the `color` attribute of the car kind, whose label the save changes."""

    tag_vertex_id: str
    """The vertex of the tag kind, which the save removes."""

    before_copy: dict[str, VertexMetadata]
    after_copy: dict[str, VertexMetadata]
    after_save: dict[str, VertexMetadata]
    after_rollback: dict[str, VertexMetadata]
    data_after_copy: dict[str, VertexMetadata]


class TestSchemaVertexMetadataCopy:
    @pytest.fixture(scope="class")
    async def rolled_back_save(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> RolledBackSave:
        default_branch = default_branch_scope_class
        await save_schema(db=db, schema=CAR_SCHEMA)
        person = await Node.init(db=db, schema=PERSON_KIND, branch=default_branch)
        await person.new(db=db, name="John", height=180)
        await person.save(db=db)
        # A save changes the registry schema in place, so the schema to restore is a copy.
        origin_schema = registry.schema.get_schema_branch(name=default_branch.name).duplicate()
        car_schema = origin_schema.get(name=CAR_KIND, duplicate=False)
        color_attribute_vertex_id = await _vertex_id(db=db, uuid=car_schema.get_attribute(name="color").get_id())
        tag_vertex_id = await _vertex_id(db=db, uuid=origin_schema.get(name=TAG_KIND, duplicate=False).get_id())
        before_copy = await _schema_vertex_metadata(db=db)

        async with db.start_transaction() as transaction:
            await SchemaVertexMetadataRepository(db=transaction).copy_previous_metadata()
        after_copy = await _schema_vertex_metadata(db=db)
        data_after_copy = await _data_vertex_metadata(db=db)

        candidate = build_schema_candidate_builder().from_operations(
            branch_schema=origin_schema,
            operations=[RELABEL_COLOR, ADD_NBR_DOORS, REMOVE_TAG],
            default_branch_schema=origin_schema,
        )
        assert candidate.validation.errors == []
        save_at = Timestamp()
        coordinator = build_direct_coordinator(db=db)
        await coordinator.execute(
            branch=default_branch,
            origin_schema=origin_schema,
            rollback_schema=origin_schema,
            candidate_schema=candidate.schema,
            at=save_at,
            diff=candidate.validation.diff,
            limit=candidate.validation.diff.all,
            user_id=SAVE_USER_ID,
            manage_rollback=False,
            step_id=None,
        )
        after_save = await _schema_vertex_metadata(db=db)

        await GraphRollbacker(db=db).rollback(
            target_branch=default_branch, ats=[save_at], scope=RollbackScope.SINCE_TIMESTAMP
        )
        registry.schema.set_schema_branch(name=default_branch.name, schema=origin_schema)
        after_rollback = await _schema_vertex_metadata(db=db)

        return RolledBackSave(
            save_at=save_at,
            color_attribute_vertex_id=color_attribute_vertex_id,
            tag_vertex_id=tag_vertex_id,
            before_copy=before_copy,
            after_copy=after_copy,
            after_save=after_save,
            after_rollback=after_rollback,
            data_after_copy=data_after_copy,
        )

    async def test_copy_keeps_the_metadata_of_every_schema_vertex_and_of_its_attribute_and_relationship_vertices(
        self, rolled_back_save: RolledBackSave
    ) -> None:
        before_copy = rolled_back_save.before_copy
        after_copy = rolled_back_save.after_copy

        assert all(metadata.updated_at is not None for metadata in before_copy.values())
        assert all(metadata.updated_by is not None for metadata in before_copy.values())
        assert {vertex_id: metadata.previous for vertex_id, metadata in after_copy.items()} == {
            vertex_id: metadata.current for vertex_id, metadata in before_copy.items()
        }
        assert {vertex_id: metadata.current for vertex_id, metadata in after_copy.items()} == {
            vertex_id: metadata.current for vertex_id, metadata in before_copy.items()
        }

    async def test_copy_changes_no_vertex_of_a_data_node(self, rolled_back_save: RolledBackSave) -> None:
        data_after_copy = rolled_back_save.data_after_copy

        assert len(data_after_copy) > 1
        assert all(metadata.updated_at is not None for metadata in data_after_copy.values())
        assert [metadata.previous for metadata in data_after_copy.values()] == [(None, None)] * len(data_after_copy)

    async def test_save_stamps_the_schema_vertices_that_it_changes(self, rolled_back_save: RolledBackSave) -> None:
        save_stamp = (rolled_back_save.save_at.to_string(), SAVE_USER_ID)
        after_save = rolled_back_save.after_save

        assert after_save[rolled_back_save.color_attribute_vertex_id].current == save_stamp
        assert after_save[rolled_back_save.tag_vertex_id].current == save_stamp

    async def test_rollback_at_the_timestamp_of_the_save_restores_the_metadata_from_before_the_save(
        self, rolled_back_save: RolledBackSave
    ) -> None:
        before_copy = rolled_back_save.before_copy
        after_rollback = rolled_back_save.after_rollback

        assert {vertex_id: metadata.current for vertex_id, metadata in after_rollback.items()} == {
            vertex_id: metadata.current for vertex_id, metadata in before_copy.items()
        }

    async def test_graph_is_valid_after_the_rollback(
        self, db: InfrahubDatabase, rolled_back_save: RolledBackSave
    ) -> None:
        await verify_graph(db=db)

    async def test_save_and_rollback_on_another_branch_keep_the_metadata_of_every_schema_vertex_without_a_copy(
        self, db: InfrahubDatabase, rolled_back_save: RolledBackSave
    ) -> None:
        branch = await create_branch(branch_name="schema-save", db=db)
        origin_schema = registry.schema.get_schema_branch(name=branch.name).duplicate()
        candidate = build_schema_candidate_builder().from_operations(
            branch_schema=origin_schema,
            operations=[RELABEL_COLOR, ADD_NBR_DOORS, REMOVE_TAG],
            default_branch_schema=origin_schema,
        )
        assert candidate.validation.errors == []
        before_save = await _schema_vertex_metadata(db=db)
        save_at = Timestamp()

        await build_direct_coordinator(db=db).execute(
            branch=branch,
            origin_schema=origin_schema,
            rollback_schema=origin_schema,
            candidate_schema=candidate.schema,
            at=save_at,
            diff=candidate.validation.diff,
            limit=candidate.validation.diff.all,
            user_id=SAVE_USER_ID,
            manage_rollback=False,
            step_id=None,
        )

        saved_schema = registry.schema.get_schema_branch(name=branch.name)
        saved_car = saved_schema.get_node(name=CAR_KIND, duplicate=False)
        assert saved_car.get_attribute(name="color").label == "Paint"
        assert "nbr_doors" in saved_car.attribute_names
        assert not saved_schema.has(name=TAG_KIND)
        after_save = await _schema_vertex_metadata(db=db)
        created_vertex_ids = after_save.keys() - before_save.keys()
        assert created_vertex_ids
        assert {after_save[vertex_id].current for vertex_id in created_vertex_ids} == {(None, None)}
        assert {vertex_id: after_save[vertex_id] for vertex_id in before_save} == before_save

        await GraphRollbacker(db=db).rollback(target_branch=branch, ats=[save_at], scope=RollbackScope.AT_TIMESTAMP)

        assert await _schema_vertex_metadata(db=db) == before_save
        await verify_graph(db=db)

    @pytest.mark.parametrize("in_transaction", [False, True], ids=["in_batches", "inside_a_transaction"])
    async def test_copy_starts_from_the_vertices_of_the_schema_kinds_and_scans_no_other_node(
        self, db: InfrahubDatabase, rolled_back_save: RolledBackSave, in_transaction: bool
    ) -> None:
        query = SchemaVertexMetadataCopyQuery(batch_size=SMALL_BATCH_SIZE, in_transaction=in_transaction)

        operators = await explain_plan_operators(db=db, query=query)

        scans = [operator.split(": ", maxsplit=1) for operator in operators if "Scan" in operator.split(":")[0]]
        assert len(scans) > 0
        assert ["ByLabel" in operator_type for operator_type, _ in scans] == [True] * len(scans)
        scanned_labels = {label for _, details in scans for label in details.removeprefix("schema_vertex:").split("|")}
        assert scanned_labels == set(INTERNAL_SCHEMA_NODE_KINDS)


class TestSchemaVertexMetadataCopyInBatches:
    async def test_copy_in_several_batches_keeps_the_metadata_of_every_schema_vertex(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> None:
        await save_schema(db=db, schema=CAR_SCHEMA)
        before_copy = await _schema_vertex_metadata(db=db)
        nbr_schema_vertices = len(
            await _read_metadata(
                db=db,
                query="MATCH (vertex:SchemaNode|SchemaGeneric|SchemaAttribute|SchemaRelationship)",
                name="test_schema_kind_vertices",
            )
        )

        query = SchemaVertexMetadataCopyQuery(batch_size=SMALL_BATCH_SIZE, in_transaction=False)
        await query.execute(db=db)

        copied = await _schema_vertex_metadata(db=db)
        assert nbr_schema_vertices > SMALL_BATCH_SIZE
        assert nbr_schema_vertices % SMALL_BATCH_SIZE != 0
        assert [metadata.previous for metadata in before_copy.values()] == [(None, None)] * len(before_copy)
        assert {vertex_id: metadata.previous for vertex_id, metadata in copied.items()} == {
            vertex_id: metadata.current for vertex_id, metadata in before_copy.items()
        }
