from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants import InfrahubKind, RepositoryInternalStatus
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.git import InfrahubRepository
from tests.constants import TestKind
from tests.helpers.schema import CAR_SCHEMA, load_schema
from tests.helpers.test_app import TestInfrahubApp
from tests.helpers.trace import recorded_spans

if TYPE_CHECKING:
    from pathlib import Path

    from infrahub_sdk import InfrahubClient
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    from infrahub.database import InfrahubDatabase
    from tests.helpers.file_repo import FileRepo
    from tests.helpers.test_client import InfrahubTestClient


def _graphql_span_attributes(exporter: InMemorySpanExporter) -> list[dict[str, object]]:
    return [dict(span.attributes or {}) for span in exporter.get_finished_spans() if span.name == "execute_graphql"]


class TestTransforms(TestInfrahubApp):
    @pytest.fixture(scope="class")
    async def base_dataset(self, db: InfrahubDatabase, client: InfrahubClient) -> None:
        await load_schema(db, schema=CAR_SCHEMA)

        john = await Node.init(schema=TestKind.PERSON, db=db)
        await john.new(db=db, name="John", height=175, age=25)
        await john.save(db=db)

        people = await Node.init(schema=InfrahubKind.STANDARDGROUP, db=db)
        await people.new(db=db, name="people", members=[john])
        await people.save(db=db)

        query1 = """
        query PersonWithTheirCars($name: String!) {
            TestingPerson(name__value: $name) {
                edges {
                    node {
                        id
                        __typename
                        name {
                            value
                        }
                        age {
                            value
                        }
                        cars {
                            edges {
                                node {
                                    id
                                    __typename
                                    name {
                                        value
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
        """

        q1 = await Node.init(db=db, schema=InfrahubKind.GRAPHQLQUERY)
        await q1.new(db=db, name="query01", query=query1)
        await q1.save(db=db)

    @pytest.fixture(scope="class")
    async def repo(
        self,
        test_client: InfrahubTestClient,
        client: InfrahubClient,
        db: InfrahubDatabase,
        git_repo_car_dealership: FileRepo,
        git_repos_dir: Path,
    ) -> InfrahubRepository:
        # Create the repository in the Graph
        obj = await Node.init(schema=InfrahubKind.REPOSITORY, db=db)
        await obj.new(
            db=db,
            name=git_repo_car_dealership.name,
            description="test repository",
            # The node's location has to be the one the clone was made from. A later construction
            # resolves it from the node, and a mismatch makes the object re-point origin and fetch.
            location=git_repo_car_dealership.path,
            internal_status=RepositoryInternalStatus.ACTIVE.value,
        )
        await obj.save(db=db)

        # Initialize the repository on the file system
        return await InfrahubRepository.new(
            id=obj.id,
            name=git_repo_car_dealership.name,
            location=git_repo_car_dealership.path,
            client=client,
            infrahub_branch_name="main",
        )

    async def test_transform_jinja(
        self, db: InfrahubDatabase, client: InfrahubClient, repo: InfrahubRepository, base_dataset: None
    ) -> None:
        repositories = await NodeManager.query(db=db, schema=InfrahubKind.REPOSITORY)
        queries = await NodeManager.query(db=db, schema=InfrahubKind.GRAPHQLQUERY)

        t1 = await Node.init(db=db, schema=InfrahubKind.TRANSFORMJINJA2)
        await t1.new(
            db=db,
            name="test-rfile",
            query=str(queries[0].id),
            repository=str(repositories[0].id),
            template_path="templates/person_with_cars.j2",
        )
        await t1.save(db=db)

        with recorded_spans() as exporter:
            response = await client._get(url=f"{client.address}/api/transform/jinja2/test-rfile?name=John")
            graphql_spans = _graphql_span_attributes(exporter)

        assert response.text == "Name: John"
        assert {
            "type": "query",
            "branch": "main",
            "operation": "PersonWithTheirCars",
            "name": "query01",
            "query_id": queries[0].id,
        } in graphql_spans

    async def test_transform_python(
        self, db: InfrahubDatabase, client: InfrahubClient, repo: InfrahubRepository, base_dataset: None
    ) -> None:
        repositories = await NodeManager.query(db=db, schema=InfrahubKind.REPOSITORY)
        queries = await NodeManager.query(db=db, schema=InfrahubKind.GRAPHQLQUERY)

        t2 = await Node.init(db=db, schema=InfrahubKind.TRANSFORMPYTHON)
        await t2.new(
            db=db,
            name="test-python-transform",
            query=str(queries[0].id),
            repository=str(repositories[0].id),
            class_name="PersonWithCarsTransform",
            file_path="transforms/person_with_cars_transform.py",
        )
        await t2.save(db=db)

        with recorded_spans() as exporter:
            response = await client._get(url=f"{client.address}/api/transform/python/test-python-transform?name=John")
            graphql_spans = _graphql_span_attributes(exporter)

        assert response.json() == {"name": "John"}
        assert {
            "type": "query",
            "branch": "main",
            "operation": "PersonWithTheirCars",
            "name": "query01",
            "query_id": queries[0].id,
        } in graphql_spans

    async def test_convert_query_response_transform_python(
        self, db: InfrahubDatabase, client: InfrahubClient, repo: InfrahubRepository, base_dataset: None
    ) -> None:
        repositories = await NodeManager.query(db=db, schema=InfrahubKind.REPOSITORY)
        queries = await NodeManager.query(db=db, schema=InfrahubKind.GRAPHQLQUERY)

        t2 = await Node.init(db=db, schema=InfrahubKind.TRANSFORMPYTHON)
        await t2.new(
            db=db,
            name="test-convert-python-transform",
            query=str(queries[0].id),
            repository=str(repositories[0].id),
            class_name="ConvertedPersonWith",
            file_path="transforms/converted_person_with_cars.py",
            convert_query_response=True,
        )
        await t2.save(db=db)

        response = await client._get(
            url=f"{client.address}/api/transform/python/test-convert-python-transform?name=John"
        )
        assert response.json() == {"name": "John", "age": 25}
