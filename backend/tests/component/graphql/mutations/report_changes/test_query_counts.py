from __future__ import annotations

from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.account import ObjectPermission
from infrahub.core.constants import InfrahubKind, PermissionAction, PermissionDecision, RelationshipDeleteBehavior
from infrahub.core.node import Node
from infrahub.core.registry import registry
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.services import InfrahubServices
from tests.adapters.event import MemoryInfrahubEvent
from tests.helpers.db_query_counter import CountingInfrahubDatabase
from tests.helpers.graphql import graphql
from tests.helpers.permissions import define_permissions

if TYPE_CHECKING:
    from infrahub.auth.session import AccountSession
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

REPORT_FIELDS = "affected_nodes { id kind action display_label hfid }"

PrepareData = Callable[["InfrahubDatabase", "Branch", str], Awaitable[dict[str, Any]]]
"""Creates a new data set named after the suffix and returns the variables of the mutation."""


@dataclass
class QueryCountTestCase:
    name: str
    mutation: str
    """The mutation, with `SELECTION` standing for the payload fields it selects."""
    prepare: PrepareData
    payload_has_action: bool = True

    def without_report_fields(self) -> str:
        return self.mutation.replace("SELECTION", "ok")

    def with_report_fields(self) -> str:
        selection = f"ok action {REPORT_FIELDS}" if self.payload_has_action else f"ok {REPORT_FIELDS}"
        return self.mutation.replace("SELECTION", selection)


async def run_counted_mutation(
    db: InfrahubDatabase, branch: Branch, account_session: AccountSession, source: str, variables: dict[str, Any]
) -> Counter[str]:
    """Run one mutation with events built and sent, and return the number of queries it ran, by query name."""
    counting_db = CountingInfrahubDatabase.from_db(db=db)
    service = await InfrahubServices.new(event=MemoryInfrahubEvent())
    gql_params = await prepare_graphql_params(
        db=counting_db, branch=branch, service=service, account_session=account_session
    )
    result = await graphql(
        schema=gql_params.schema,
        source=source,
        context_value=gql_params.context,
        root_value=None,
        variable_values=variables,
    )
    assert result.errors is None
    assert gql_params.context.background
    await gql_params.context.background()
    return Counter(counting_db.query_counts)


async def count_queries_without_report_fields(
    db: InfrahubDatabase, branch: Branch, account_session: AccountSession, test_case: QueryCountTestCase
) -> Counter[str]:
    """Warm up with one mutation of the same kind, then count the queries of the mutation without the report fields."""
    warm_up = await test_case.prepare(db, branch, "warm-up")
    await run_counted_mutation(
        db=db,
        branch=branch,
        account_session=account_session,
        source=test_case.without_report_fields(),
        variables=warm_up,
    )
    measured = await test_case.prepare(db, branch, "without")
    return await run_counted_mutation(
        db=db,
        branch=branch,
        account_session=account_session,
        source=test_case.without_report_fields(),
        variables=measured,
    )


async def assert_report_fields_add_no_query(
    db: InfrahubDatabase, branch: Branch, account_session: AccountSession, test_case: QueryCountTestCase
) -> None:
    without_counts = await count_queries_without_report_fields(
        db=db, branch=branch, account_session=account_session, test_case=test_case
    )
    reported = await test_case.prepare(db, branch, "with")
    with_counts = await run_counted_mutation(
        db=db,
        branch=branch,
        account_session=account_session,
        source=test_case.with_report_fields(),
        variables=reported,
    )

    assert sum(without_counts.values()) > 0
    assert with_counts == without_counts


async def create_person(db: InfrahubDatabase, branch: Branch, name: str, height: int | None = None) -> Node:
    person = await Node.init(db=db, schema="TestPerson", branch=branch)
    await person.new(db=db, name=name, height=height)
    await person.save(db=db)
    return person


async def create_group(db: InfrahubDatabase, branch: Branch, name: str, members: list[Node]) -> Node:
    group = await Node.init(db=db, schema=InfrahubKind.STANDARDGROUP, branch=branch)
    await group.new(db=db, name=name, members=members)
    await group.save(db=db)
    return group


async def prepare_create(db: InfrahubDatabase, branch: Branch, suffix: str) -> dict[str, Any]:
    return {"name": f"created-{suffix}"}


async def prepare_update(db: InfrahubDatabase, branch: Branch, suffix: str) -> dict[str, Any]:
    person = await create_person(db=db, branch=branch, name=f"updated-{suffix}", height=170)
    return {"id": person.get_id(), "height": 180}


async def prepare_upsert_as_create(db: InfrahubDatabase, branch: Branch, suffix: str) -> dict[str, Any]:
    return {"name": f"upsert-created-{suffix}", "height": 180}


async def prepare_upsert_as_update(db: InfrahubDatabase, branch: Branch, suffix: str) -> dict[str, Any]:
    person = await create_person(db=db, branch=branch, name=f"upsert-updated-{suffix}", height=170)
    return {"name": person.get_attribute(name="name").value, "height": 180}


async def prepare_upsert_unchanged(db: InfrahubDatabase, branch: Branch, suffix: str) -> dict[str, Any]:
    person = await create_person(db=db, branch=branch, name=f"upsert-unchanged-{suffix}", height=180)
    return {"name": person.get_attribute(name="name").value, "height": 180}


async def prepare_member_of_groups_add(db: InfrahubDatabase, branch: Branch, suffix: str) -> dict[str, Any]:
    person = await create_person(db=db, branch=branch, name=f"member-of-{suffix}")
    first = await create_group(db=db, branch=branch, name=f"member-of-first-{suffix}", members=[])
    second = await create_group(db=db, branch=branch, name=f"member-of-second-{suffix}", members=[])
    return {"id": person.get_id(), "groups": [{"id": first.get_id()}, {"id": second.get_id()}]}


async def prepare_driver_change(db: InfrahubDatabase, branch: Branch, suffix: str) -> dict[str, Any]:
    owner = await create_person(db=db, branch=branch, name=f"owner-{suffix}")
    old_driver = await create_person(db=db, branch=branch, name=f"old-driver-{suffix}")
    new_driver = await create_person(db=db, branch=branch, name=f"new-driver-{suffix}")
    car = await Node.init(db=db, schema="TestCar", branch=branch)
    await car.new(db=db, name=f"car-{suffix}", owner=owner, driver=old_driver)
    await car.save(db=db)
    return {"id": car.get_id(), "driver": new_driver.get_id()}


async def prepare_relationship_add(db: InfrahubDatabase, branch: Branch, suffix: str) -> dict[str, Any]:
    group = await create_group(db=db, branch=branch, name=f"add-{suffix}", members=[])
    first = await create_person(db=db, branch=branch, name=f"add-first-{suffix}")
    second = await create_person(db=db, branch=branch, name=f"add-second-{suffix}")
    return {"id": group.get_id(), "members": [{"id": first.get_id()}, {"id": second.get_id()}]}


async def prepare_relationship_remove(db: InfrahubDatabase, branch: Branch, suffix: str) -> dict[str, Any]:
    member = await create_person(db=db, branch=branch, name=f"remove-{suffix}")
    group = await create_group(db=db, branch=branch, name=f"remove-{suffix}", members=[member])
    return {"id": group.get_id(), "members": [{"id": member.get_id()}]}


async def prepare_delete_with_cascade(db: InfrahubDatabase, branch: Branch, suffix: str) -> dict[str, Any]:
    human = await Node.init(db=db, schema="TestHuman", branch=branch)
    await human.new(db=db, name=f"human-{suffix}", height=180)
    await human.save(db=db)
    dog = await Node.init(db=db, schema="TestDog", branch=branch)
    await dog.new(db=db, name=f"dog-{suffix}", breed="whocares", weight=50, owner=human)
    await dog.save(db=db)
    return {"id": human.get_id()}


PERSON_MUTATION_TEST_CASES: list[QueryCountTestCase] = [
    QueryCountTestCase(
        name="create",
        mutation="""
        mutation Create($name: String!) {
            TestPersonCreate(data: {name: {value: $name}}) { SELECTION }
        }
        """,
        prepare=prepare_create,
    ),
    QueryCountTestCase(
        name="update",
        mutation="""
        mutation Update($id: String!, $height: BigInt!) {
            TestPersonUpdate(data: {id: $id, height: {value: $height}}) { SELECTION }
        }
        """,
        prepare=prepare_update,
    ),
    QueryCountTestCase(
        name="upsert_as_create",
        mutation="""
        mutation Upsert($name: String!, $height: BigInt!) {
            TestPersonUpsert(data: {name: {value: $name}, height: {value: $height}}) { SELECTION }
        }
        """,
        prepare=prepare_upsert_as_create,
    ),
    QueryCountTestCase(
        name="upsert_as_update",
        mutation="""
        mutation Upsert($name: String!, $height: BigInt!) {
            TestPersonUpsert(data: {name: {value: $name}, height: {value: $height}}) { SELECTION }
        }
        """,
        prepare=prepare_upsert_as_update,
    ),
    QueryCountTestCase(
        name="upsert_unchanged",
        mutation="""
        mutation Upsert($name: String!, $height: BigInt!) {
            TestPersonUpsert(data: {name: {value: $name}, height: {value: $height}}) { SELECTION }
        }
        """,
        prepare=prepare_upsert_unchanged,
    ),
    QueryCountTestCase(
        name="update_of_a_peer_that_declares_the_relationship_back",
        mutation="""
        mutation Update($id: String!, $driver: String!) {
            TestCarUpdate(data: {id: $id, driver: {peer: {id: $driver}}}) { SELECTION }
        }
        """,
        prepare=prepare_driver_change,
    ),
    QueryCountTestCase(
        name="relationship_add_on_member_of_groups",
        mutation="""
        mutation Add($id: String!, $groups: [RelatedNodeInput]!) {
            RelationshipAdd(data: {id: $id, name: "member_of_groups", nodes: $groups}) { SELECTION }
        }
        """,
        prepare=prepare_member_of_groups_add,
    ),
    QueryCountTestCase(
        name="relationship_add",
        mutation="""
        mutation Add($id: String!, $members: [RelatedNodeInput]!) {
            RelationshipAdd(data: {id: $id, name: "members", nodes: $members}) { SELECTION }
        }
        """,
        prepare=prepare_relationship_add,
    ),
    QueryCountTestCase(
        name="relationship_remove",
        mutation="""
        mutation Remove($id: String!, $members: [RelatedNodeInput]!) {
            RelationshipRemove(data: {id: $id, name: "members", nodes: $members}) { SELECTION }
        }
        """,
        prepare=prepare_relationship_remove,
    ),
]

DELETE_WITH_CASCADE_TEST_CASE = QueryCountTestCase(
    name="delete_with_cascade",
    mutation="""
    mutation Delete($id: String!) {
        TestHumanDelete(data: {id: $id}) { SELECTION }
    }
    """,
    prepare=prepare_delete_with_cascade,
    payload_has_action=False,
)


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in PERSON_MUTATION_TEST_CASES])
async def test_report_fields_add_no_query(
    db: InfrahubDatabase,
    default_branch: Branch,
    car_person_schema: SchemaBranch,
    standard_group_schema: None,
    default_permission_backend: None,
    session_first_account: AccountSession,
    first_account: Node,
    test_case: QueryCountTestCase,
) -> None:
    await define_permissions(
        account=first_account,
        db=db,
        object_permissions=[
            ObjectPermission(
                namespace=namespace,
                name=name,
                action=PermissionAction.ANY.value,
                decision=PermissionDecision.ALLOW_ALL.value,
            )
            for namespace, name in (("Test", "Person"), ("Test", "Car"), ("Core", "StandardGroup"))
        ],
    )
    default_branch.update_schema_hash()

    await assert_report_fields_add_no_query(
        db=db, branch=default_branch, account_session=session_first_account, test_case=test_case
    )


async def test_report_fields_add_no_query_to_a_delete_with_cascade(
    db: InfrahubDatabase,
    default_branch: Branch,
    dependent_generics_schema: SchemaBranch,
    session_first_account: AccountSession,
) -> None:
    schema_branch = registry.schema.get_schema_branch(name=default_branch.name)
    for schema_kind in ("TestPerson", "TestHuman", "TestCylon"):
        schema = schema_branch.get(name=schema_kind, duplicate=False)
        schema.get_relationship("animals").on_delete = RelationshipDeleteBehavior.CASCADE
    default_branch.update_schema_hash()

    await assert_report_fields_add_no_query(
        db=db, branch=default_branch, account_session=session_first_account, test_case=DELETE_WITH_CASCADE_TEST_CASE
    )
