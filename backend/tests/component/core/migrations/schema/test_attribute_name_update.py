import uuid
from dataclasses import dataclass
from typing import Any

import pytest

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import SYSTEM_USER_ID, MetadataOptions, SchemaPathType
from infrahub.core.initialization import (
    create_branch,
)
from infrahub.core.manager import NodeManager
from infrahub.core.metadata.model import MetadataQueryOptions
from infrahub.core.migrations.schema.attribute_name_update import (
    AttributeNameUpdateMigration,
    AttributeNameUpdateMigrationQuery01,
)
from infrahub.core.migrations.schema.models import SchemaApplyMigrationData, SchemaMigrationPathResponseData
from infrahub.core.migrations.schema.node_scope import MigrationScopeSelector
from infrahub.core.migrations.schema.tasks import TaskSchemaPathMigrator
from infrahub.core.migrations.shared import MigrationInput
from infrahub.core.models import SchemaUpdateMigrationInfo
from infrahub.core.node import Node
from infrahub.core.path import SchemaPath
from infrahub.core.query.rollback import RollbackScope
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.definitions.core.template import core_object_template
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.timestamp import Timestamp
from infrahub.core.utils import count_nodes, count_relationships
from infrahub.database import InfrahubDatabase
from infrahub.database.validation import verify_graph
from tests.component.core.migrations.schema.metadata_helpers import (
    EdgeFingerprint,
    VertexMetadata,
    branch_edge_fingerprint,
    branch_metadata_fingerprint,
    get_attribute_vertex_metadata,
    get_node_vertex_metadata,
)
from tests.db_snapshot import DbSnapshotter
from tests.helpers.edge_timestamps import assert_edge_timestamps


@pytest.fixture
async def car_person_schema(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema_unregistered: SchemaRoot
) -> SchemaBranch:
    registry.schema.register_schema(schema=SchemaRoot(generics=[core_object_template]), branch=default_branch.name)
    for node in car_person_schema_unregistered.nodes:
        node.generate_template = True
    return registry.schema.register_schema(schema=car_person_schema_unregistered, branch=default_branch.name)


async def test_query_default_branch(
    db: InfrahubDatabase, default_branch: Branch, car_accord_main: Node, car_camry_main: Node, car_profile1_main: Node
) -> None:
    schema = registry.schema.get_schema_branch(name=default_branch.name)
    prev_car_schema = schema.get(name="TestCar")
    prev_attr = prev_car_schema.get_attribute(name="color")
    prev_attr.id = str(uuid.uuid4())
    candidate_schema = schema.duplicate()
    new_car_schema = candidate_schema.get(name="TestCar")
    new_attr = new_car_schema.get_attribute(name="color")
    new_attr.name = "new-color"
    new_attr.id = prev_attr.id

    count_attr_node = await count_nodes(db=db, label="Attribute")
    count_rels = await count_relationships(db=db)

    migration = AttributeNameUpdateMigration(
        previous_node_schema=prev_car_schema,
        new_node_schema=new_car_schema,
        schema_path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestCar", field_name="new-color"),
    )
    query = await AttributeNameUpdateMigrationQuery01.init(db=db, branch=default_branch, migration=migration)
    await query.execute(db=db)

    assert query.get_nbr_migrations_executed() == 3

    # We expect 9 more relationships because there are 3 attributes with 3 relationships each
    assert await count_relationships(db=db) == count_rels + 9
    assert await count_nodes(db=db, label="Attribute") == count_attr_node + 3

    # Re-execute the query once to ensure that it won't change anything
    query = await AttributeNameUpdateMigrationQuery01.init(db=db, branch=default_branch, migration=migration)
    await query.execute(db=db)
    assert query.get_nbr_migrations_executed() == 0

    assert await count_nodes(db=db, label="Attribute") == count_attr_node + 3
    assert await count_relationships(db=db) == count_rels + 9


async def test_query_branch1(
    db: InfrahubDatabase, default_branch: Branch, car_accord_main: Node, car_camry_main: Node, car_profile1_main: Node
) -> None:
    branch1 = await create_branch(db=db, branch_name="branch1", isolated=True)

    schema = registry.schema.get_schema_branch(name=branch1.name)
    prev_car_schema = schema.get(name="TestCar")
    prev_attr = prev_car_schema.get_attribute(name="color")
    prev_attr.id = str(uuid.uuid4())
    candidate_schema = schema.duplicate()
    new_car_schema = candidate_schema.get(name="TestCar")
    new_attr = new_car_schema.get_attribute(name="color")
    new_attr.name = "new-color"
    new_attr.id = prev_attr.id

    count_attr_node = await count_nodes(db=db, label="Attribute")
    count_rels = await count_relationships(db=db)

    migration = AttributeNameUpdateMigration(
        previous_node_schema=prev_car_schema,
        new_node_schema=new_car_schema,
        schema_path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestCar", field_name="new-color"),
    )
    query = await AttributeNameUpdateMigrationQuery01.init(db=db, branch=branch1, migration=migration)

    await query.execute(db=db)
    assert query.get_nbr_migrations_executed() == 3

    # We expect 18 more relationships because there are 3 attributes with 6 relationships each
    assert await count_relationships(db=db) == count_rels + 18
    assert await count_nodes(db=db, label="Attribute") == count_attr_node + 3

    # Re-execute the query once to ensure that it won't change anything
    query = await AttributeNameUpdateMigrationQuery01.init(db=db, branch=branch1, migration=migration)
    await query.execute(db=db)
    assert query.get_nbr_migrations_executed() == 0

    assert await count_nodes(db=db, label="Attribute") == count_attr_node + 3
    assert await count_relationships(db=db) == count_rels + 18


async def _get_has_attribute_edges(
    db: InfrahubDatabase, node_uuid: str, attr_name: str, branch_name: str
) -> list[tuple[str, bool]]:
    """Return (status, is_closed) for every HAS_ATTRIBUTE edge to ``attr_name`` written on ``branch_name``."""
    records = await db.execute_query(
        query=(
            "MATCH (n:Node {uuid: $node_uuid})-[r:HAS_ATTRIBUTE]->(:Attribute {name: $attr_name}) "
            "WHERE r.branch = $branch_name "
            "RETURN r.status AS status, r.to IS NOT NULL AS is_closed ORDER BY status"
        ),
        params={"node_uuid": node_uuid, "attr_name": attr_name, "branch_name": branch_name},
    )
    return [(record.get("status"), record.get("is_closed")) for record in records]


async def test_query_branch1_node_created_on_branch(
    db: InfrahubDatabase, default_branch: Branch, car_person_schema: SchemaBranch, person_john_main: Node
) -> None:
    """A rename must close the old-name edge it owns, instead of shadowing it with a deleted edge.

    A node created on the branch holds its HAS_ATTRIBUTE edge on that same branch, so the rename can end
    it directly. Leaving it open and adding a deleted edge beside it puts two conflicting edges for one
    attribute on one branch.
    """
    branch1 = await create_branch(db=db, branch_name="branch1", isolated=True)

    car = await Node.init(db=db, schema="TestCar", branch=branch1)
    await car.new(db=db, name="branch-car", nbr_seats=4, is_electric=False, owner=person_john_main.id)
    await car.save(db=db)

    schema = registry.schema.get_schema_branch(name=branch1.name)
    prev_car_schema = schema.get(name="TestCar")
    prev_attr = prev_car_schema.get_attribute(name="color")
    prev_attr.id = str(uuid.uuid4())
    candidate_schema = schema.duplicate()
    new_car_schema = candidate_schema.get(name="TestCar")
    new_attr = new_car_schema.get_attribute(name="color")
    new_attr.name = "new-color"
    new_attr.id = prev_attr.id

    migration = AttributeNameUpdateMigration(
        previous_node_schema=prev_car_schema,
        new_node_schema=new_car_schema,
        schema_path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestCar", field_name="new-color"),
    )
    query = await AttributeNameUpdateMigrationQuery01.init(db=db, branch=branch1, migration=migration)
    await query.execute(db=db)

    assert await _get_has_attribute_edges(db=db, node_uuid=car.id, attr_name="color", branch_name=branch1.name) == [
        ("active", True)
    ]
    assert await _get_has_attribute_edges(db=db, node_uuid=car.id, attr_name="new-color", branch_name=branch1.name) == [
        ("active", False)
    ]
    await verify_graph(db=db)

    count_attr_node_after = await count_nodes(db=db, label="Attribute")
    count_rels_after = await count_relationships(db=db)

    # Re-execute the query once to ensure that it won't change anything
    query = await AttributeNameUpdateMigrationQuery01.init(db=db, branch=branch1, migration=migration)
    await query.execute(db=db)
    assert query.get_nbr_migrations_executed() == 0

    assert await count_nodes(db=db, label="Attribute") == count_attr_node_after
    assert await count_relationships(db=db) == count_rels_after
    assert await _get_has_attribute_edges(db=db, node_uuid=car.id, attr_name="color", branch_name=branch1.name) == [
        ("active", True)
    ]
    assert await _get_has_attribute_edges(db=db, node_uuid=car.id, attr_name="new-color", branch_name=branch1.name) == [
        ("active", False)
    ]
    await verify_graph(db=db)


async def test_migration(
    db: InfrahubDatabase, default_branch: Branch, car_accord_main: Node, car_camry_main: Node, car_profile1_main: Node
) -> None:
    # Create TemplateTestPerson nodes to use as owners for TemplateTestCar
    template_person1 = await Node.init(db=db, schema="TemplateTestPerson", branch=default_branch)
    await template_person1.new(db=db, template_name="Template Person 1")
    await template_person1.save(db=db)
    template_person2 = await Node.init(db=db, schema="TemplateTestPerson", branch=default_branch)
    await template_person2.new(db=db, template_name="Template Person 2")
    await template_person2.save(db=db)

    # Create 2 TemplateTestCar nodes so migration also covers templates
    template1 = await Node.init(db=db, schema="TemplateTestCar", branch=default_branch)
    await template1.new(db=db, template_name="Template Accord", color="#111111", owner=template_person1)
    await template1.save(db=db)
    template2 = await Node.init(db=db, schema="TemplateTestCar", branch=default_branch)
    await template2.new(db=db, template_name="Template Camry", color="#222222", owner=template_person2)
    await template2.save(db=db)

    schema = registry.schema.get_schema_branch(name=default_branch.name)
    prev_car_schema = schema.get(name="TestCar")
    prev_attr = prev_car_schema.get_attribute(name="color")
    prev_attr.id = str(uuid.uuid4())
    candidate_schema = schema.duplicate()
    new_car_schema = candidate_schema.get(name="TestCar")
    new_attr = new_car_schema.get_attribute(name="color")
    new_attr.name = "new-color"
    new_attr.id = prev_attr.id

    # 1. Snapshot before migration
    snapshotter = DbSnapshotter(db)
    before_snapshot = await snapshotter.snapshot()

    # 2. Count nodes and relationships before migration
    count_attr_node = await count_nodes(db=db, label="Attribute")
    count_rels = await count_relationships(db=db)

    # 3. Create explicit timestamp
    at = Timestamp()
    at_str = at.to_string()

    # 4. Execute migration
    migration = AttributeNameUpdateMigration(
        previous_node_schema=prev_car_schema,
        new_node_schema=new_car_schema,
        schema_path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestCar", field_name="new-color"),
    )
    execution_result = await migration.execute(migration_input=MigrationInput(db=db, at=at), branch=default_branch)
    assert not execution_result.errors
    # 2 TestCar + 1 ProfileTestCar + 2 TemplateTestCar = 5 migrations
    assert execution_result.nbr_migrations_executed == 5

    # 5. Validate nodes and relationships after migration
    # 5 new Attribute nodes (one per renamed attribute), 5 x 3 = 15 new relationships
    assert await count_nodes(db=db, label="Attribute") == count_attr_node + 5
    assert await count_relationships(db=db) == count_rels + 15

    # 6. Validate edge timestamps
    after_snapshot = await snapshotter.snapshot()
    assert_edge_timestamps(before_snapshot, after_snapshot, at_str)


@dataclass
class _AttributeRename:
    """State captured around a single ``color`` -> ``new_color`` rename migration on one branch."""

    branch: Branch
    node_id: str
    migration_time: Timestamp
    user_id: str
    node_before: VertexMetadata
    pre_migration_fingerprint: list[EdgeFingerprint]
    pre_migration_metadata: list[tuple]


async def _run_attribute_rename_migration(db: InfrahubDatabase, branch: Branch, node_uuid: str) -> _AttributeRename:
    """Run the ``color`` -> ``new_color`` rename migration on ``branch`` and capture the surrounding state.

    Captures the pre-migration Node vertex metadata and branch edge fingerprint so callers can assert the
    snapshot (default/global branch) and a rollback's restore. The renamed attribute vertex does not exist
    before the migration, so only the pre-existing Node is snapshotted here.
    """
    node_before = await get_node_vertex_metadata(db=db, node_uuid=node_uuid)
    pre_migration_fingerprint = await branch_edge_fingerprint(db=db, branch_name=branch.name)
    pre_migration_metadata = await branch_metadata_fingerprint(db=db, branch_name=branch.name)

    user_id = "migration_user"
    migration_time = Timestamp()

    schema = registry.schema.get_schema_branch(name=branch.name)
    prev_car_schema = schema.get(name="TestCar")
    prev_attr = prev_car_schema.get_attribute(name="color")
    prev_attr.id = str(uuid.uuid4())
    candidate_schema = schema.duplicate()
    new_car_schema = candidate_schema.get(name="TestCar")
    new_attr = new_car_schema.get_attribute(name="color")
    new_attr.name = "new_color"
    new_attr.id = prev_attr.id

    migration = AttributeNameUpdateMigration(
        previous_node_schema=prev_car_schema,
        new_node_schema=new_car_schema,
        schema_path=SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestCar", field_name="new_color"),
    )
    execution_result = await migration.execute(
        migration_input=MigrationInput(db=db, at=migration_time, user_id=user_id), branch=branch
    )
    assert not execution_result.errors

    # Reflect the rename in the in-place branch schema so the ORM can resolve the ``new_color`` field.
    car_schema = schema.get(name="TestCar", duplicate=False)
    car_schema.get_attribute(name="color").name = "new_color"

    return _AttributeRename(
        branch=branch,
        node_id=node_uuid,
        migration_time=migration_time,
        user_id=user_id,
        node_before=node_before,
        pre_migration_fingerprint=pre_migration_fingerprint,
        pre_migration_metadata=pre_migration_metadata,
    )


async def _assert_migration_metadata(db: InfrahubDatabase, context: _AttributeRename) -> None:
    """Assert the rename's metadata effect, which differs by branch.

    On every branch the change is reflected through the edges (the new HAS_ATTRIBUTE edge and the ORM's
    edge-derived timestamps). Vertex-level metadata is maintained only on the default/global branch, so
    only there does the rename bump ``updated_at``/``by`` on the Node and set it on the freshly-created
    ``new_color`` Attribute; on a user branch the shared Node vertex is left untouched.
    """
    updated_car = await NodeManager.get_one(
        db=db,
        branch=context.branch,
        id=context.node_id,
        include_metadata=MetadataQueryOptions(
            node_level=MetadataOptions.USER_TIMESTAMPS, attribute_level=MetadataOptions.USER_TIMESTAMPS
        ),
        fields={"new_color": True},
    )
    assert updated_car._get_created_at() < context.migration_time
    assert updated_car._get_created_by() == SYSTEM_USER_ID
    assert updated_car._get_updated_at() == context.migration_time
    assert updated_car._get_updated_by() == context.user_id

    new_color_attr = updated_car.get_attribute("new_color")
    assert new_color_attr._get_created_at() == context.migration_time
    assert new_color_attr._get_created_by() == context.user_id
    assert new_color_attr._get_updated_at() == context.migration_time
    assert new_color_attr._get_updated_by() == context.user_id

    node_after = await get_node_vertex_metadata(db=db, node_uuid=context.node_id)
    if context.branch.is_default or context.branch.is_global:
        # The bump snapshots the pre-migration Node values so a merge-failure rollback can restore them.
        assert node_after.updated_at == context.migration_time.to_string()
        assert node_after.updated_by == context.user_id
        assert node_after.previous_updated_at == context.node_before.updated_at
        assert node_after.previous_updated_by == context.node_before.updated_by
        # The renamed Attribute vertex is created by this migration, so its metadata is set to the
        # migration timestamp but there is no prior value to snapshot into previous_*.
        new_color_after = await get_attribute_vertex_metadata(
            db=db, node_uuid=context.node_id, attribute_name="new_color", edge_from=context.migration_time.to_string()
        )
        assert new_color_after.updated_at == context.migration_time.to_string()
        assert new_color_after.updated_by == context.user_id
        assert new_color_after.previous_updated_at is None
    else:
        # A user-branch migration leaves the shared Node vertex untouched and records no snapshot.
        assert node_after == context.node_before
        assert node_after.previous_updated_at is None


class TestAttributeNameUpdateMetadata:
    """On the default branch, renaming an attribute snapshots Node metadata and a rollback restores it.

    A class-scoped fixture runs the migration once; the metadata and rollback tests share it and run in
    order (the rollback test reverts the state the metadata test observed).
    """

    @pytest.fixture(scope="class")
    async def rename(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        car_person_schema_scope_class: SchemaBranch,
    ) -> _AttributeRename:
        person = await Node.init(db=db, schema="TestPerson", branch=default_branch_scope_class)
        await person.new(db=db, name="John", height=180)
        await person.save(db=db)
        car = await Node.init(db=db, schema="TestCar", branch=default_branch_scope_class)
        await car.new(db=db, name="accord", color="#123456", owner=person.id)
        await car.save(db=db)

        return await _run_attribute_rename_migration(db=db, branch=default_branch_scope_class, node_uuid=car.id)

    async def test_migration_metadata(self, db: InfrahubDatabase, rename: _AttributeRename) -> None:
        """The rename bumps updated_at/by on the Node, snapshots its prior values, and sets the new vertex."""
        await _assert_migration_metadata(db=db, context=rename)

    async def test_migration_rollback(self, db: InfrahubDatabase, rename: _AttributeRename) -> None:
        """A range rollback undoes the migration: the branch edges and Node metadata are restored, idempotently."""

        async def _run_rollback() -> None:
            await GraphRollbacker(db=db).rollback(
                target_branch=rename.branch,
                ats=[rename.migration_time],
                scope=RollbackScope.SINCE_TIMESTAMP,
            )

        await _run_rollback()
        await verify_graph(db=db)

        # The branch edges are restored exactly to their pre-migration state.
        assert await branch_edge_fingerprint(db=db, branch_name=rename.branch.name) == rename.pre_migration_fingerprint
        assert await branch_metadata_fingerprint(db=db, branch_name=rename.branch.name) == rename.pre_migration_metadata

        # The Node metadata is restored to its pre-migration values and the snapshot is cleared. The
        # freshly-created new_color Attribute vertex is deleted by the rollback rather than restored.
        node_after = await get_node_vertex_metadata(db=db, node_uuid=rename.node_id)
        assert node_after.updated_at == rename.node_before.updated_at
        assert node_after.updated_by == rename.node_before.updated_by
        assert node_after.previous_updated_at is None
        assert node_after.previous_updated_by is None

        # Running the rollback again is a no-op: nothing remains in the window to revert.
        await _run_rollback()
        await verify_graph(db=db)
        assert await branch_edge_fingerprint(db=db, branch_name=rename.branch.name) == rename.pre_migration_fingerprint
        assert await branch_metadata_fingerprint(db=db, branch_name=rename.branch.name) == rename.pre_migration_metadata
        node_again = await get_node_vertex_metadata(db=db, node_uuid=rename.node_id)
        assert node_again == node_after


async def test_migration_metadata_non_default_branch(
    db: InfrahubDatabase, default_branch: Branch, car_accord_main: Node
) -> None:
    """On a user branch the rename is reflected through edges but records no Node vertex-metadata snapshot."""
    branch = await create_branch(branch_name="branch-attr-rename", db=db)
    context = await _run_attribute_rename_migration(db=db, branch=branch, node_uuid=car_accord_main.id)
    await _assert_migration_metadata(db=db, context=context)


COLOUR_PATH = SchemaPath(path_type=SchemaPathType.ATTRIBUTE, schema_kind="TestCar", field_name="colour")


def _build_colour_rename(schema: SchemaBranch) -> tuple[SchemaBranch, SchemaBranch]:
    """Return `schema` with an ID on the `color` attribute of `TestCar`, and a processed candidate that renames it `colour`."""
    previous = schema.duplicate()
    generic = previous.get(name="TestCar")
    generic.get_attribute(name="color").id = str(uuid.uuid4())
    previous.set(name="TestCar", schema=generic)

    candidate = previous.duplicate()
    new_car = candidate.get(name="TestCar")
    new_car.get_attribute(name="color").name = "colour"
    new_car.display_label = "{{ name__value }} {{ colour__value }}"
    candidate.set(name="TestCar", schema=new_car)
    gaz_car = candidate.get(name="TestGazCar")
    gaz_car.display_label = "{{ name__value }} {{ colour__value }}"
    candidate.set(name="TestGazCar", schema=gaz_car)
    candidate.process()
    # A load reads its schema back from the database, which drops the inherited fields that processing marked absent
    candidate.process()
    return previous, candidate


def _build_colour_rename_migration(schema: SchemaBranch) -> AttributeNameUpdateMigration:
    """Return the migration of the `color` to `colour` rename, with the overriding kinds a load decides for it."""
    previous, candidate = _build_colour_rename(schema=schema)
    return AttributeNameUpdateMigration.from_schemas(
        schema_path=COLOUR_PATH, previous_schema=previous, new_schema=candidate
    )


async def _rename_colour_on(db: InfrahubDatabase, branch: Branch) -> SchemaMigrationPathResponseData:
    """Load the `color` to `colour` rename on `branch` in production order: register the schema, then migrate."""
    previous, candidate = _build_colour_rename(schema=registry.schema.get_schema_branch(name=branch.name))
    registry.schema.set_schema_branch(name=branch.name, schema=candidate)
    branch.update_schema_hash()
    await branch.save(db=db)
    migration = SchemaUpdateMigrationInfo(path=COLOUR_PATH, migration_name="attribute.name.update")
    return await TaskSchemaPathMigrator(database=db, scope_selector=MigrationScopeSelector()).migrate(
        migration=migration,
        data=SchemaApplyMigrationData(
            branch=branch, previous_schema=previous, new_schema=candidate, migrations=[migration], at=Timestamp()
        ),
        node_ids=None,
    )


async def _node_counts(db: InfrahubDatabase, query: AttributeNameUpdateMigrationQuery01) -> dict[str, int]:
    return {kind_count.kind: kind_count.node_count for kind_count in await query.count_changes(db=db)}


async def _get_labels(db: InfrahubDatabase, node_id: str) -> set[str]:
    records = await db.execute_query(
        query="MATCH (n:Node {uuid: $node_id}) RETURN labels(n) AS labels", params={"node_id": node_id}
    )
    return set(records[0].get("labels"))


@dataclass(frozen=True)
class _CarsWithAnOverride:
    gaz_car_id: str
    electric_car_id: str
    gaz_profile_id: str
    electric_profile_id: str
    gaz_template_id: str
    electric_template_id: str
    branch1: Branch

    @property
    def node_ids(self) -> list[str]:
        return [
            self.gaz_car_id,
            self.electric_car_id,
            self.gaz_profile_id,
            self.electric_profile_id,
            self.gaz_template_id,
            self.electric_template_id,
        ]


class TestRenameOfAGenericAttribute:
    """Renaming `color` to `colour` on the generic `TestCar`, which `TestElectricCar` overrides and `TestGazCar` inherits.

    The schema and data are loaded once for the class, and the tests run in this order:
    1. the tests that read the data before any migration;
    2. the test on the rename run on `branch1`;
    3. the tests on the rename run on the default branch, last, because it changes the default branch's schema.
    """

    @pytest.fixture(scope="class")
    async def seeded(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        car_person_schema_generics_unregistered_scope_class: dict[str, Any],
    ) -> _CarsWithAnOverride:
        registry.schema.register_schema(
            schema=SchemaRoot(generics=[core_object_template]), branch=default_branch_scope_class.name
        )
        for node_schema_dict in car_person_schema_generics_unregistered_scope_class["nodes"]:
            node_schema_dict["generate_template"] = True
            if node_schema_dict["name"] == "ElectricCar":
                node_schema_dict["attributes"].append(
                    {"name": "color", "kind": "Text", "default_value": "#555555", "max_length": 8}
                )
        registry.schema.register_schema(
            schema=SchemaRoot(**car_person_schema_generics_unregistered_scope_class),
            branch=default_branch_scope_class.name,
        )

        person = await Node.init(db=db, schema="TestPerson", branch=default_branch_scope_class)
        await person.new(db=db, name="John", height=180)
        await person.save(db=db)
        template_person = await Node.init(db=db, schema="TemplateTestPerson", branch=default_branch_scope_class)
        await template_person.new(db=db, template_name="Template John")
        await template_person.save(db=db)

        gaz_car = await Node.init(db=db, schema="TestGazCar", branch=default_branch_scope_class)
        await gaz_car.new(db=db, name="nolt", nbr_seats=4, mpg=25, owner=person, color="#111111")
        await gaz_car.save(db=db)
        electric_car = await Node.init(db=db, schema="TestElectricCar", branch=default_branch_scope_class)
        await electric_car.new(db=db, name="volt", nbr_seats=3, nbr_engine=4, owner=person, color="#aaabbbc")
        await electric_car.save(db=db)

        gaz_profile = await Node.init(db=db, schema="ProfileTestGazCar", branch=default_branch_scope_class)
        await gaz_profile.new(db=db, profile_name="gaz-profile", color="#222222")
        await gaz_profile.save(db=db)
        electric_profile = await Node.init(db=db, schema="ProfileTestElectricCar", branch=default_branch_scope_class)
        await electric_profile.new(db=db, profile_name="electric-profile", color="#333333")
        await electric_profile.save(db=db)

        gaz_template = await Node.init(db=db, schema="TemplateTestGazCar", branch=default_branch_scope_class)
        await gaz_template.new(db=db, template_name="Template Nolt", color="#444444", owner=template_person)
        await gaz_template.save(db=db)
        electric_template = await Node.init(db=db, schema="TemplateTestElectricCar", branch=default_branch_scope_class)
        await electric_template.new(db=db, template_name="Template Volt", color="#666666", owner=template_person)
        await electric_template.save(db=db)

        branch1 = await create_branch(db=db, branch_name="branch1")

        return _CarsWithAnOverride(
            gaz_car_id=gaz_car.id,
            electric_car_id=electric_car.id,
            gaz_profile_id=gaz_profile.id,
            electric_profile_id=electric_profile.id,
            gaz_template_id=gaz_template.id,
            electric_template_id=electric_template.id,
            branch1=branch1,
        )

    @pytest.fixture(scope="class")
    async def renamed_on_branch(
        self, db: InfrahubDatabase, seeded: _CarsWithAnOverride
    ) -> SchemaMigrationPathResponseData:
        return await _rename_colour_on(db=db, branch=seeded.branch1)

    @pytest.fixture(scope="class")
    async def renamed_on_default(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, seeded: _CarsWithAnOverride
    ) -> SchemaMigrationPathResponseData:
        return await _rename_colour_on(db=db, branch=default_branch_scope_class)

    async def _assert_values(self, db: InfrahubDatabase, branch: Branch, expected: dict[str, tuple[str, str]]) -> None:
        values = {}
        for node_id, (attribute_name, _) in expected.items():
            node = await NodeManager.get_one(db=db, id=node_id, branch=branch, raise_on_error=True)
            values[node_id] = (attribute_name, node.get_attribute(attribute_name).value)
        assert values == expected

    async def test_the_overriding_template_carries_the_generic_template_label_and_the_inheriting_profile_does_not(
        self, db: InfrahubDatabase, seeded: _CarsWithAnOverride
    ) -> None:
        generic_labels = {"TemplateTestCar", "ProfileTestCar"}

        assert await _get_labels(db=db, node_id=seeded.electric_template_id) & generic_labels == {"TemplateTestCar"}
        assert await _get_labels(db=db, node_id=seeded.gaz_profile_id) & generic_labels == set()

    async def test_a_scoped_count_selects_the_inheriting_kinds_and_skips_the_overriding_kind(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, seeded: _CarsWithAnOverride
    ) -> None:
        migration = _build_colour_rename_migration(
            schema=registry.schema.get_schema_branch(name=default_branch_scope_class.name)
        )
        query = await AttributeNameUpdateMigrationQuery01.init(
            db=db, branch=default_branch_scope_class, migration=migration, node_ids=seeded.node_ids
        )

        assert await _node_counts(db=db, query=query) == {
            "TestGazCar": 1,
            "ProfileTestGazCar": 1,
            "TemplateTestGazCar": 1,
        }

    async def test_a_scoped_count_follows_the_overriding_kinds_given_to_the_migration_and_not_the_registry(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, seeded: _CarsWithAnOverride
    ) -> None:
        migration = _build_colour_rename_migration(
            schema=registry.schema.get_schema_branch(name=default_branch_scope_class.name)
        )
        query = await AttributeNameUpdateMigrationQuery01.init(
            db=db,
            branch=default_branch_scope_class,
            migration=migration.model_copy(update={"kinds_overriding_attribute": frozenset()}),
            node_ids=seeded.node_ids,
        )

        assert await _node_counts(db=db, query=query) == {
            "TestGazCar": 1,
            "ProfileTestGazCar": 1,
            "TemplateTestGazCar": 1,
            "TestElectricCar": 1,
            "ProfileTestElectricCar": 1,
            "TemplateTestElectricCar": 1,
        }

    async def test_a_rename_on_a_user_branch_leaves_the_default_branch_unchanged(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        seeded: _CarsWithAnOverride,
        renamed_on_branch: SchemaMigrationPathResponseData,
    ) -> None:
        assert not renamed_on_branch.errors
        assert renamed_on_branch.nbr_migrations_executed == 3
        await self._assert_values(
            db=db,
            branch=seeded.branch1,
            expected={
                seeded.gaz_car_id: ("colour", "#111111"),
                seeded.gaz_profile_id: ("colour", "#222222"),
                seeded.gaz_template_id: ("colour", "#444444"),
                seeded.electric_car_id: ("color", "#aaabbbc"),
                seeded.electric_profile_id: ("color", "#333333"),
                seeded.electric_template_id: ("color", "#666666"),
            },
        )
        await self._assert_values(
            db=db,
            branch=default_branch_scope_class,
            expected={
                seeded.gaz_car_id: ("color", "#111111"),
                seeded.gaz_profile_id: ("color", "#222222"),
                seeded.gaz_template_id: ("color", "#444444"),
                seeded.electric_car_id: ("color", "#aaabbbc"),
                seeded.electric_profile_id: ("color", "#333333"),
                seeded.electric_template_id: ("color", "#666666"),
            },
        )

    async def test_a_rename_on_the_default_branch_renames_inheriting_profiles_and_skips_overriding_kinds(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        seeded: _CarsWithAnOverride,
        renamed_on_default: SchemaMigrationPathResponseData,
    ) -> None:
        assert not renamed_on_default.errors
        assert renamed_on_default.nbr_migrations_executed == 3
        gaz = await NodeManager.get_one(db=db, id=seeded.gaz_car_id, branch=default_branch_scope_class)
        assert gaz.colour.value == "#111111"
        electric = await NodeManager.get_one(db=db, id=seeded.electric_car_id, branch=default_branch_scope_class)
        assert electric.color.value == "#aaabbbc"
        gaz_profile = await NodeManager.get_one(db=db, id=seeded.gaz_profile_id, branch=default_branch_scope_class)
        assert gaz_profile.colour.value == "#222222"
        electric_profile = await NodeManager.get_one(
            db=db, id=seeded.electric_profile_id, branch=default_branch_scope_class
        )
        assert electric_profile.color.value == "#333333"
        gaz_template = await NodeManager.get_one(db=db, id=seeded.gaz_template_id, branch=default_branch_scope_class)
        assert gaz_template.colour.value == "#444444"
        electric_template = await NodeManager.get_one(
            db=db, id=seeded.electric_template_id, branch=default_branch_scope_class
        )
        assert electric_template.color.value == "#666666"
        await verify_graph(db=db)

    async def test_a_second_run_changes_nothing(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        renamed_on_default: SchemaMigrationPathResponseData,
    ) -> None:
        schema = registry.schema.get_schema_branch(name=default_branch_scope_class.name)
        previous = schema.duplicate()
        previous_car = previous.get(name="TestCar")
        previous_car.get_attribute(name="colour").name = "color"
        previous.set(name="TestCar", schema=previous_car)
        migration = AttributeNameUpdateMigration.from_schemas(
            schema_path=COLOUR_PATH, previous_schema=previous, new_schema=schema
        )
        query = await AttributeNameUpdateMigrationQuery01.init(
            db=db, branch=default_branch_scope_class, migration=migration
        )
        await query.execute(db=db)

        assert query.get_nbr_migrations_executed() == 0
