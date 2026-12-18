from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.constants import InfrahubKind
from infrahub.core.initialization import initialize_registry
from infrahub.core.node.resource_manager.number_pool import CoreNumberPool
from infrahub.core.schema import NodeSchema, SchemaRoot
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.services import InfrahubServices
from tests.adapters.event import MemoryInfrahubEvent
from tests.helpers.graphql import graphql
from tests.helpers.number_pool import add_pool_range, pool_used_numbers
from tests.helpers.schema import TICKET, load_schema

if TYPE_CHECKING:
    from infrahub.auth.session import AccountSession
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

POOL_START = 100
POOL_END = 199


def ticket_with_hfid() -> NodeSchema:
    """A ticket found by an HFID that does not read the pooled number."""
    schema = deepcopy(TICKET)
    schema.name = "HfidTicket"
    schema.human_friendly_id = ["title__value"]
    return schema


def ticket_with_default_filter() -> NodeSchema:
    """A ticket with no unique attribute, so no HFID is derived and only the default filter finds it."""
    schema = deepcopy(TICKET)
    schema.name = "FilterTicket"
    schema.human_friendly_id = None
    schema.default_filter = "title__value"
    schema.get_attribute(name="ticket_id").unique = False
    return schema


@dataclass
class FromPoolUpsertTestCase:
    name: str
    schema: NodeSchema


FROM_POOL_UPSERT_TEST_CASES: list[FromPoolUpsertTestCase] = [
    FromPoolUpsertTestCase(name="kind_with_hfid", schema=ticket_with_hfid()),
    FromPoolUpsertTestCase(name="kind_with_default_filter_and_no_hfid", schema=ticket_with_default_filter()),
]


def upsert_mutation(kind: str) -> str:
    """The upsert a new SDK node object sends with upsert allowed: no `hfid`, and the pooled number without a value."""
    return """
    mutation UpsertTicket($title: String!, $pool_id: String!) {
        KINDUpsert(data: {title: {value: $title}, ticket_id: {from_pool: {id: $pool_id}}}) {
            ok
            action
            affected_nodes { id kind action display_label hfid }
            object { id ticket_id { value } }
        }
    }
    """.replace("KIND", kind)


async def run_upsert(
    db: InfrahubDatabase, branch: Branch, account_session: AccountSession, kind: str, variables: dict[str, Any]
) -> dict[str, Any]:
    service = await InfrahubServices.new(event=MemoryInfrahubEvent())
    gql_params = await prepare_graphql_params(db=db, branch=branch, service=service, account_session=account_session)
    result = await graphql(
        schema=gql_params.schema,
        source=upsert_mutation(kind=kind),
        context_value=gql_params.context,
        root_value=None,
        variable_values=variables,
    )
    assert result.errors is None
    assert result.data
    assert gql_params.context.background
    await gql_params.context.background()
    return result.data[f"{kind}Upsert"]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in FROM_POOL_UPSERT_TEST_CASES])
async def test_from_pool_upsert_sent_twice_reports_unchanged_and_draws_no_new_number(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: None,
    session_first_account: AccountSession,
    test_case: FromPoolUpsertTestCase,
) -> None:
    await load_schema(db=db, schema=SchemaRoot(nodes=[test_case.schema]))
    await initialize_registry(db=db)
    pool = await CoreNumberPool.init(db=db, schema=InfrahubKind.NUMBERPOOL)
    await pool.new(
        db=db,
        name=f"pool-{test_case.name}",
        node=test_case.schema.kind,
        node_attribute="ticket_id",
        start_range=POOL_START,
        end_range=POOL_END,
    )
    await pool.save(db=db)
    await add_pool_range(db=db, pool=pool, start=POOL_START, end=POOL_END)
    variables = {"title": "ticket", "pool_id": pool.get_id()}

    first = await run_upsert(
        db=db,
        branch=default_branch,
        account_session=session_first_account,
        kind=test_case.schema.kind,
        variables=variables,
    )
    used_after_first = await pool_used_numbers(db=db, pool=pool, branch=default_branch)
    second = await run_upsert(
        db=db,
        branch=default_branch,
        account_session=session_first_account,
        kind=test_case.schema.kind,
        variables=variables,
    )
    used_after_second = await pool_used_numbers(db=db, pool=pool, branch=default_branch)

    assert first["action"] == "CREATED"
    assert second["action"] == "UNCHANGED"
    assert second["affected_nodes"] == []
    assert first["object"]["ticket_id"]["value"] == POOL_START
    assert second["object"] == first["object"]
    assert used_after_first == [POOL_START]
    assert used_after_second == [POOL_START]
