from __future__ import annotations

import statistics
import time
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.core.constants import PermissionAction
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.graphql.mutations.main import run_change_check
from infrahub.permissions.change_check.community import ChangeCheckCommunity
from infrahub.workers.dependencies import build_change_check
from tests.helpers.dependency_override import override_dependency
from tests.helpers.graphql import graphql
from tests.helpers.test_app import TestInfrahubAppBase
from tests.query_benchmark.ownership.conftest import INTERFACE_KIND, NB_INTERFACES_PER_DEVICE

if TYPE_CHECKING:
    from collections.abc import Callable

    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.protocols import CoreAccount
    from infrahub.database import InfrahubDatabase
    from infrahub.permissions.change_check.collector import ChangeSetCollector
    from infrahub.permissions.change_check.models import ChangeSet, Refusal
    from infrahub.permissions.manager import PermissionManager
    from tests.query_benchmark.ownership.conftest import ReferenceDataSet

NB_DIRECT_CALLS = 1000

INTERFACE_CREATE = """
mutation ($name: String!, $device: String!) {
    BenchInterfaceCreate(data: { name: { value: $name }, device: { peer: { id: $device } } }) { ok object { id } }
}
"""

INTERFACE_UPDATE = """
mutation ($id: String!, $description: String!) {
    BenchInterfaceUpdate(data: { id: $id, description: { value: $description } }) { ok }
}
"""

INTERFACE_DELETE = """
mutation ($id: String!) {
    BenchInterfaceDelete(data: { id: $id }) { ok }
}
"""

OPERATIONS = ("create", "update", "delete")


class CountingChangeCheck(ChangeCheckCommunity):
    """The change check of Infrahub Community, with the number of change sets that it got."""

    def __init__(self) -> None:
        self.nb_checks = 0

    async def check(
        self, db: InfrahubDatabase, branch: Branch, permissions: PermissionManager, change_set: ChangeSet
    ) -> list[Refusal]:
        self.nb_checks += 1
        return await super().check(db=db, branch=branch, permissions=permissions, change_set=change_set)


async def time_change_check_alone(
    db: InfrahubDatabase, branch: Branch, session: AccountSession, device_id: str, change_check: CountingChangeCheck
) -> dict[str, float]:
    """Return the median time, in microseconds, of the change check of each mutation, without the mutation.

    The time covers what a mutation runs for the change check: the build of the change set, the lookup of the
    change check of the process, and the check.
    """
    device = await NodeManager.get_one(db=db, branch=branch, id=device_id, raise_on_error=True)
    interface = await Node.init(db=db, schema=INTERFACE_KIND, branch=branch)
    await interface.new(db=db, name="measured-alone", device=device)
    await interface.save(db=db)
    created = interface.node_changelog
    interface.get_attribute("description").value = "measured alone"
    await interface.save(db=db)
    updated = interface.node_changelog
    kinds_by_id = {interface.get_id(): interface.get_kind()}
    collects: dict[str, Callable[[ChangeSetCollector], ChangeSet]] = {
        "create": lambda collector: collector.node_change(
            changelog=created, fields={"name", "device"}, action=PermissionAction.CREATE
        ),
        "update": lambda collector: collector.node_change(
            changelog=updated, fields={"id", "description"}, action=PermissionAction.UPDATE
        ),
        "delete": lambda collector: collector.delete(kinds_by_id=kinds_by_id, requested_ids=set(kinds_by_id)),
    }
    permissions = (await prepare_graphql_params(db=db, branch=branch, account_session=session)).context.permissions
    nb_checks_before = change_check.nb_checks

    medians: dict[str, float] = {}
    for operation, collect in collects.items():
        durations: list[float] = []
        for _ in range(NB_DIRECT_CALLS):
            start = time.perf_counter()
            await run_change_check(db=db, branch=branch, permissions=permissions, collect=collect)
            durations.append(time.perf_counter() - start)
        medians[operation] = statistics.median(durations) * 1_000_000
    assert change_check.nb_checks - nb_checks_before == NB_DIRECT_CALLS * len(collects)
    await interface.delete(db=db)
    return medians


async def interface_life(
    db: InfrahubDatabase, branch: Branch, session: AccountSession | None, device_id: str, name: str
) -> dict[str, float]:
    """Create, update and delete one interface. Return the time of each mutation, in seconds."""
    durations: dict[str, float] = {}
    interface_id = ""
    for operation in OPERATIONS:
        source, variables = {
            "create": (INTERFACE_CREATE, {"name": name, "device": device_id}),
            "update": (INTERFACE_UPDATE, {"id": interface_id, "description": f"description of {name}"}),
            "delete": (INTERFACE_DELETE, {"id": interface_id}),
        }[operation]
        gql_params = await prepare_graphql_params(db=db, branch=branch, account_session=session)
        start = time.perf_counter()
        result = await graphql(
            schema=gql_params.schema, source=source, context_value=gql_params.context, variable_values=variables
        )
        durations[operation] = time.perf_counter() - start
        assert result.errors is None
        assert result.data
        payload: dict[str, Any] = result.data[f"{INTERFACE_KIND}{operation.capitalize()}"]
        assert payload["ok"] is True
        if operation == "create":
            interface_id = payload["object"]["id"]
    return durations


@pytest.fixture(scope="class")
def admin_session(admin_account: CoreAccount) -> AccountSession:
    return AccountSession(authenticated=True, auth_type=AuthType.API, account_id=admin_account.id)


@pytest.mark.timeout(36000)
class TestChangeCheckOverhead(TestInfrahubAppBase):
    """Compare the mutations of one interface with the change check of Infrahub Community and without a change check.

    A request with an account session runs the change check. A request without an account session builds no change
    set and runs no change check. Both run in this process, without the HTTP layer.
    """

    nb_runs = 20

    async def test_mutation_time_with_and_without_the_change_check(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        reference_data_set: ReferenceDataSet,
        admin_session: AccountSession,
        dependency_provider: Provider,
    ) -> None:
        device_id = reference_data_set.device_ids[0]
        durations: dict[tuple[str, bool], list[float]] = {
            (operation, checked): [] for operation in OPERATIONS for checked in (True, False)
        }
        change_check = CountingChangeCheck()

        with override_dependency(build_change_check, lambda: change_check, dependency_provider=dependency_provider):
            # The first call of each path warms the caches of the database and of the GraphQL schema, so it is left out.
            for session in (admin_session, None):
                await interface_life(db, default_branch, session, device_id, f"warm-up-{session is not None}")
            nb_checks_before = change_check.nb_checks

            for run in range(self.nb_runs):
                # The path that runs first changes at each run, so that the order favours no path.
                for checked in (True, False) if run % 2 else (False, True):
                    measures = await interface_life(
                        db, default_branch, admin_session if checked else None, device_id, f"timed-{checked}-{run}"
                    )
                    for operation, duration in measures.items():
                        durations[operation, checked].append(duration)
            # Only the runs with a session call the change check, once for each mutation.
            assert change_check.nb_checks - nb_checks_before == len(OPERATIONS) * self.nb_runs

            alone = await time_change_check_alone(
                db=db, branch=default_branch, session=admin_session, device_id=device_id, change_check=change_check
            )

        print(
            f"\n{len(reference_data_set.device_ids)} devices, {reference_data_set.nb_interfaces} interfaces,"
            f" median of {self.nb_runs} runs for a mutation and of {NB_DIRECT_CALLS} calls for the change check alone"
        )
        print(
            "| Mutation of one interface | Without a session | With a session | Difference"
            " | Change check alone | Share of the mutation |"
        )
        for operation in OPERATIONS:
            without = statistics.median(durations[operation, False]) * 1000
            with_check = statistics.median(durations[operation, True]) * 1000
            print(
                f"| {operation} | {without:.2f} ms | {with_check:.2f} ms |"
                f" {(with_check - without) / without * 100:+.1f}% | {alone[operation]:.1f} microseconds |"
                f" {alone[operation] / (without * 1000) * 100:.2f}% |"
            )
        nb_interfaces = await NodeManager.count(
            db=db, branch=default_branch, schema=INTERFACE_KIND, filters={"device__ids": [device_id]}
        )
        assert nb_interfaces == NB_INTERFACES_PER_DEVICE
