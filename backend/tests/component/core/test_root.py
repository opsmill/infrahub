from infrahub.core.initialization import get_root_node, reset_deployment_id
from infrahub.database import InfrahubDatabase

UNDECLARED_PROPERTY = "edition_marker"
UNDECLARED_VALUE = "2026-03-01T09:30:15.123456+00:00"


async def _set_undeclared_property(db: InfrahubDatabase) -> None:
    await db.execute_query(
        query=f"MATCH (root:Root) SET root.{UNDECLARED_PROPERTY} = $value",
        params={"value": UNDECLARED_VALUE},
        name="test_set_undeclared_root_property",
    )


async def _read_undeclared_property(db: InfrahubDatabase) -> str | None:
    results = await db.execute_query(
        query=f"MATCH (root:Root) RETURN root.{UNDECLARED_PROPERTY} AS value",
        name="test_read_undeclared_root_property",
    )
    return results[0]["value"]


async def test_root_save_keeps_a_property_the_model_does_not_declare(
    db: InfrahubDatabase, empty_database: None
) -> None:
    await _set_undeclared_property(db=db)

    root = await get_root_node(db=db)
    root.graph_version += 1
    await root.save(db=db)

    assert await _read_undeclared_property(db=db) == UNDECLARED_VALUE
    assert (await get_root_node(db=db)).graph_version == root.graph_version


async def test_saving_a_root_loaded_before_the_property_was_written_keeps_it(
    db: InfrahubDatabase, empty_database: None
) -> None:
    stale_root = await get_root_node(db=db)
    await _set_undeclared_property(db=db)

    stale_root.graph_version += 1
    await stale_root.save(db=db)

    assert await _read_undeclared_property(db=db) == UNDECLARED_VALUE


async def test_loading_a_root_skips_a_property_the_model_does_not_declare(
    db: InfrahubDatabase, empty_database: None
) -> None:
    await _set_undeclared_property(db=db)

    root = await get_root_node(db=db)

    assert UNDECLARED_PROPERTY not in root.model_dump()


async def test_reset_deployment_id_keeps_a_property_the_model_does_not_declare(
    db: InfrahubDatabase, empty_database: None
) -> None:
    await _set_undeclared_property(db=db)

    await reset_deployment_id(db=db)

    assert await _read_undeclared_property(db=db) == UNDECLARED_VALUE
