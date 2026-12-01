from neo4j.exceptions import Neo4jError
from prefect import task
from prefect.cache_policies import NONE

from infrahub.core import registry, utils
from infrahub.core.constants import InfrahubKind
from infrahub.core.graph.schema import GRAPH_SCHEMA
from infrahub.core.manager import NodeManager
from infrahub.core.query import QueryType
from infrahub.core.schema import NodeSchema
from infrahub.database import DatabaseType, InfrahubDatabase

from .models import TelemetryDatabaseData, TelemetryDatabaseServerData, TelemetryDatabaseSystemInfoData
from .queries import CountNodesByKindsQuery, CountNodesWithOutputQuery, NodesWithOutputCount
from .utils import safe_metric

# Counted as the nodes that exist on the default branch.
DEFINITION_KINDS = [
    InfrahubKind.ARTIFACTDEFINITION,
    InfrahubKind.CHECKDEFINITION,
    InfrahubKind.GENERATORDEFINITION,
]
# The relationship that links an artifact or a generator instance to the node it was produced for.
OUTPUT_TARGET_RELATIONSHIP = "object"
# The artifact attribute that is set once a generation has stored content.
ARTIFACT_CONTENT_ATTRIBUTE = "storage_id"
GRAPH_QUERY_TIMEOUT_SECONDS = 60.0


async def get_server_info(db: InfrahubDatabase) -> list[TelemetryDatabaseServerData]:
    data: list[TelemetryDatabaseServerData] = []

    try:
        results = await db.execute_query(query="SHOW SERVERS YIELD *", name="get_server_info", type=QueryType.READ)
    except Neo4jError:
        return []

    for result in results:
        data.append(
            TelemetryDatabaseServerData(
                name=result["name"],
                version=result["version"],
            )
        )

    return data


async def get_system_info(db: InfrahubDatabase) -> TelemetryDatabaseSystemInfoData:
    query = """
    CALL dbms.queryJmx("java.lang:type=OperatingSystem")
    YIELD attributes
    RETURN
        attributes.AvailableProcessors as processor_available,
        attributes.TotalMemorySize as memory_total,
        attributes.FreeMemorySize as memory_available
    """
    results = await db.execute_query(query=query, name="get_system_info", type=QueryType.READ)

    return TelemetryDatabaseSystemInfoData(
        memory_total=results[0]["memory_total"]["value"],
        memory_available=results[0]["memory_available"]["value"],
        processor_available=results[0]["processor_available"]["value"],
    )


async def count_corenode(db: InfrahubDatabase) -> int:
    """Count managed (CoreNode) nodes on the default branch."""
    return await NodeManager.count(db=db, schema=InfrahubKind.NODE)


async def count_user_nodes(db: InfrahubDatabase) -> int:
    """Count concrete nodes in user-editable namespaces, excluding group-generic kinds."""
    default_branch = registry.get_branch_from_registry()
    schema_branch = db.schema.get_schema_branch(name=default_branch.name)
    user_namespaces = [namespace.name for namespace in schema_branch.get_namespaces() if namespace.user_editable]
    schemas = [
        node_schema
        for node_schema in schema_branch.get_schemas_for_namespaces(namespaces=user_namespaces)
        if isinstance(node_schema, NodeSchema) and InfrahubKind.GENERICGROUP not in node_schema.inherit_from
    ]
    if not schemas:
        return 0
    query = await CountNodesByKindsQuery.init(db=db, branch=default_branch, schemas=schemas)
    await query.execute(db=db)
    return sum(item.count for item in query.get_data())


async def count_definitions(db: InfrahubDatabase) -> dict[str, int]:
    """Count the artifact, check and generator definitions that exist on the default branch, per kind."""
    default_branch = registry.get_branch_from_registry()
    schema_branch = db.schema.get_schema_branch(name=default_branch.name)
    schemas = [schema_branch.get_node(name=kind, duplicate=False) for kind in DEFINITION_KINDS]
    query = await CountNodesByKindsQuery.init(db=db, branch=default_branch, schemas=schemas)
    await query.execute(db=db, timeout_seconds=GRAPH_QUERY_TIMEOUT_SECONDS)
    counts = dict.fromkeys(DEFINITION_KINDS, 0)
    counts.update({item.kind: item.count for item in query.get_data()})
    return counts


async def count_artifact_targets(db: InfrahubDatabase) -> int:
    """Count the nodes on the default branch whose kind can have an artifact."""
    return await NodeManager.count(
        db=db, schema=InfrahubKind.ARTIFACTTARGET, timeout_seconds=GRAPH_QUERY_TIMEOUT_SECONDS
    )


async def count_nodes_with_output(
    db: InfrahubDatabase, output_kind: str, content_attribute: str | None = None
) -> NodesWithOutputCount:
    """Count the nodes on the default branch that have at least one node of ``output_kind``.

    Args:
        content_attribute: An attribute of the output kind. When given, also count the outputs where it has a
            value and the nodes that have at least one of them.

    """
    default_branch = registry.get_branch_from_registry()
    schema_branch = db.schema.get_schema_branch(name=default_branch.name)
    target_relationship = schema_branch.get_node(name=output_kind, duplicate=False).get_relationship(
        name=OUTPUT_TARGET_RELATIONSHIP
    )
    query = CountNodesWithOutputQuery(
        output_kind=output_kind,
        relationship_identifier=target_relationship.get_identifier(),
        content_attribute=content_attribute,
        branch=default_branch,
    )
    await query.execute(db=db, timeout_seconds=GRAPH_QUERY_TIMEOUT_SECONDS)
    return query.get_data()


@task(name="telemetry-gather-db", task_run_name="Gather Database Information", cache_policy=NONE)
async def gather_database_information(db: InfrahubDatabase) -> TelemetryDatabaseData:
    """Gather node/relationship counts and database server/system info."""
    async with db.start_session(read_only=True) as dbs:
        server_info = []
        system_info = None
        database_type = db.db_type.value

        if db.db_type == DatabaseType.NEO4J:
            server_info = await get_server_info(db=dbs)
            system_info = await get_system_info(db=dbs)

            # server_info is populated only on Neo4j Enterprise, so a non-empty result implies it.
            if len(server_info) == 0:
                database_type = f"{database_type}-community"
            else:
                database_type = f"{database_type}-enterprise"

        data = TelemetryDatabaseData(
            database_type=database_type,
            relationship_count={
                "total": await utils.count_relationships(db=dbs),
            },
            node_count={
                "total": await utils.count_nodes(db=dbs),
            },
            servers=server_info,
            system_info=system_info,
        )

        for name in GRAPH_SCHEMA["relationships"]:
            data.relationship_count[name] = await utils.count_relationships(db=dbs, label=name)

        for name in GRAPH_SCHEMA["nodes"]:
            data.node_count[name] = await utils.count_nodes(db=dbs, label=name)

        # Each count below degrades to None on its own through the shared metric helper.
        data.node_count["corenode"] = await safe_metric(count_corenode(db=dbs), metric="database.node_count.corenode")
        data.node_count["user"] = await safe_metric(count_user_nodes(db=dbs), metric="database.node_count.user")
        data.node_count["artifact_target"] = await safe_metric(
            count_artifact_targets(db=dbs), metric="database.node_count.artifact_target"
        )

        artifacts = await safe_metric(
            count_nodes_with_output(
                db=dbs, output_kind=InfrahubKind.ARTIFACT, content_attribute=ARTIFACT_CONTENT_ATTRIBUTE
            ),
            metric="database.node_count.with_artifact, with_generated_artifact and generated_artifact",
        )
        data.node_count["with_artifact"] = artifacts.nodes if artifacts is not None else None
        data.node_count["with_generated_artifact"] = artifacts.nodes_with_content if artifacts is not None else None
        data.node_count["generated_artifact"] = artifacts.outputs_with_content if artifacts is not None else None

        generator_instances = await safe_metric(
            count_nodes_with_output(db=dbs, output_kind=InfrahubKind.GENERATORINSTANCE),
            metric="database.node_count.with_generator_instance",
        )
        data.node_count["with_generator_instance"] = (
            generator_instances.nodes if generator_instances is not None else None
        )

        return data
