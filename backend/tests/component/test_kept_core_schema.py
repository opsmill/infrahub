from infrahub.core import registry
from infrahub.core.constants import InfrahubKind
from infrahub.core.initialization import (
    create_default_branch,
    create_global_branch,
    create_no_owner_vertex,
    create_root_node,
)
from infrahub.core.node import Node
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from tests.helpers.kept_core_schema import KEPT_CORE_SCHEMA
from tests.helpers.schema import TICKET
from tests.helpers.schema_cache import install_processed_core_schema_branch


async def _store_core_schema(
    db: InfrahubDatabase, extra_schema: SchemaRoot | None = None, tag_description: str | None = None
) -> SchemaBranch:
    """Start from an empty database as a test does, store the core schema and return it as the database holds it."""
    registry.delete_all()
    await KEPT_CORE_SCHEMA.empty_database(db=db)
    await create_root_node(db=db)
    await create_no_owner_vertex(db=db)
    branch = await create_default_branch(db=db)
    await create_global_branch(db=db)
    registry.schema = SchemaManager()
    schema = install_processed_core_schema_branch(branch_name=branch.name)
    if extra_schema:
        registry.schema.register_schema(schema=extra_schema, branch=branch.name)
    if tag_description:
        tag_schema = schema.get_node(name=InfrahubKind.TAG)
        tag_schema.description = tag_description
        schema.set(name=InfrahubKind.TAG, schema=tag_schema)

    await registry.schema.load_schema_to_db(schema=schema, db=db, branch=branch, at=Timestamp())
    stored_schema = await registry.schema.load_schema_from_db(db=db, branch=branch)
    registry.schema.set_schema_branch(name=branch.name, schema=stored_schema)
    return stored_schema


async def test_kept_core_schema_has_no_trace_of_the_changes_of_an_earlier_test(db: InfrahubDatabase) -> None:
    first = await _store_core_schema(db=db)
    # The update below changes the schema objects of the registry in place.
    first_hash = first.get_hash()
    first_tag_id = first.get(name=InfrahubKind.TAG).id

    changed = first.duplicate()
    tag_schema = changed.get_node(name=InfrahubKind.TAG)
    tag_schema.description = "Changed by a test"
    tag_schema.attributes = [attribute for attribute in tag_schema.attributes if attribute.name != "description"]
    changed.set(name=InfrahubKind.TAG, schema=tag_schema)
    changed.process()
    await registry.schema.update_schema_branch(
        schema=changed, db=db, branch=registry.default_branch, diff=first.diff(other=changed), update_db=True
    )
    changed_schema = await registry.schema.load_schema_from_db(db=db, branch=registry.default_branch)
    assert changed_schema.get(name=InfrahubKind.TAG).description == "Changed by a test"
    tag = await Node.init(db=db, schema=InfrahubKind.TAG)
    await tag.new(db=db, name="blue")
    await tag.save(db=db)

    second = await _store_core_schema(db=db)

    assert second.get_hash() == first_hash
    # The same ID shows that the schema was kept and not stored again.
    assert second.get(name=InfrahubKind.TAG).id == first_tag_id
    assert await registry.manager.query(db=db, schema=InfrahubKind.TAG) == []


async def test_kind_of_one_test_is_stored_with_the_kept_core_schema_and_gone_in_the_next(db: InfrahubDatabase) -> None:
    with_ticket = await _store_core_schema(db=db, extra_schema=SchemaRoot(nodes=[TICKET]))
    core_only = await _store_core_schema(db=db)

    assert with_ticket.has(name=TICKET.kind)
    assert not core_only.has(name=TICKET.kind)
    assert core_only.get(name=InfrahubKind.TAG).id == with_ticket.get(name=InfrahubKind.TAG).id


async def test_first_store_keeps_the_changes_of_the_test_to_a_core_kind_and_stores_each_kind_once(
    db: InfrahubDatabase,
) -> None:
    await KEPT_CORE_SCHEMA.discard(db=db)

    first = await _store_core_schema(db=db, extra_schema=SchemaRoot(nodes=[TICKET]), tag_description="Changed")

    assert first.get(name=InfrahubKind.TAG).description == "Changed"
    kinds = await db.execute_query(
        query="""
        MATCH (:Root)<-[r:IS_PART_OF { status: "active" }]-(n:SchemaNode|SchemaGeneric)
        WHERE r.to IS NULL
        MATCH (n)-[:HAS_ATTRIBUTE]->(:Attribute { name: "namespace" })-[ns:HAS_VALUE WHERE ns.to IS NULL]->(namespace)
        MATCH (n)-[:HAS_ATTRIBUTE]->(:Attribute { name: "name" })-[nm:HAS_VALUE WHERE nm.to IS NULL]->(name)
        RETURN namespace.value + name.value AS kind, count(DISTINCT n) AS total
        """
    )
    assert {row["kind"]: row["total"] for row in kinds if row["total"] != 1} == {}
    assert len(kinds) == len(first.node_names) + len(first.generic_names_without_templates)

    second = await _store_core_schema(db=db)
    assert second.get(name=InfrahubKind.TAG).description != "Changed"
