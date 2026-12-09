import os

import docker
import pytest
from neo4j import AsyncGraphDatabase
from testcontainers.core.container import DockerContainer

from infrahub.constants.database import DatabaseType
from infrahub.database import InfrahubDatabase
from tests.conftest import wait_for_memgraph_ready
from tests.helpers.constants import INFRAHUB_USE_TEST_CONTAINERS, PORT_MEMGRAPH


@pytest.mark.skipif(
    os.getenv("INFRAHUB_DB_TYPE") != "memgraph" or not INFRAHUB_USE_TEST_CONTAINERS,
    reason="Requires an isolated Memgraph test container",
)
async def test_memgraph_data_survives_container_recreation() -> None:
    image = os.getenv("MEMGRAPH_DOCKER_IMAGE", "memgraph/memgraph-mage:3.14.0")
    client = docker.from_env()
    volume = client.volumes.create()
    try:
        for writing in (True, False):
            with (
                DockerContainer(image=image, init=True)
                .with_exposed_ports(PORT_MEMGRAPH)
                .with_volume_mapping(host=volume.name, container="/var/lib/memgraph", mode="rw")
                .with_command(
                    "--storage-wal-enabled=true --storage-snapshot-interval-sec=300 --storage-snapshot-on-exit=true"
                )
            ) as container:
                port = container.get_exposed_port(PORT_MEMGRAPH)
                try:
                    wait_for_memgraph_ready(host="localhost", port=int(port))
                except TimeoutError as exc:
                    stdout, stderr = container.get_logs()
                    raise TimeoutError(f"Memgraph did not become ready: {stdout!r} {stderr!r}") from exc
                driver = AsyncGraphDatabase.driver(f"bolt://localhost:{port}")
                db = InfrahubDatabase(driver=driver, db_type=DatabaseType.MEMGRAPH)
                try:
                    await db.dialect.configure(db=db)
                    if writing:
                        await db.execute_query(
                            query="CREATE (:Root {uuid: $uuid, graph_version: $version})",
                            params={"uuid": "durability-test", "version": 1},
                        )
                        await db.execute_query(query="CREATE SNAPSHOT")
                    records = await db.execute_query(query="MATCH (root:Root) RETURN root.uuid AS uuid")
                    assert [record["uuid"] for record in records] == ["durability-test"]
                finally:
                    await db.close()
    finally:
        volume.remove()
        client.close()
