from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub import config
from infrahub.core.registry import registry
from infrahub.core.schema.manager import SchemaManager
from infrahub.exceptions import InitializationError
from infrahub.execution_priority import bind_execution_priority
from infrahub.license.models import LicenseStatus, LicenseValidity
from infrahub.license.service import LicenseStatusReader, license_allows_start
from infrahub.permissions.change_check.community import ChangeCheckCommunity
from infrahub.workers.dependencies import (
    build_change_check,
    build_client,
    build_license_service,
    clear_singletons,
    get_change_check,
    get_license_service,
)
from infrahub.workflows.constants import WorkflowPriority
from tests.helpers.dependency_override import override_dependency
from tests.helpers.log import infrahub_log_payloads

if TYPE_CHECKING:
    from collections.abc import Generator

    from fast_depends import Provider

    from infrahub.database import InfrahubDatabase
    from infrahub.license.service import LicenseService

BUILD_FAILURE_EVENT = "The license service could not be built; reporting the license state as unknown"


@dataclass
class ClientPriorityCase:
    name: str
    priority: WorkflowPriority | None
    environment_priority: str | None
    expected_header: str | None


CLIENT_PRIORITY_CASES = [
    ClientPriorityCase(
        name="low_priority_run", priority=WorkflowPriority.LOW, environment_priority=None, expected_header="low"
    ),
    ClientPriorityCase(
        name="high_priority_run", priority=WorkflowPriority.HIGH, environment_priority=None, expected_header="high"
    ),
    ClientPriorityCase(
        name="outside_of_a_request_or_workflow", priority=None, environment_priority=None, expected_header=None
    ),
    ClientPriorityCase(
        name="run_priority_replaces_the_environment_default",
        priority=WorkflowPriority.HIGH,
        environment_priority="low",
        expected_header="high",
    ),
    ClientPriorityCase(
        name="environment_default_outside_of_a_request_or_workflow",
        priority=None,
        environment_priority="low",
        expected_header="low",
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in CLIENT_PRIORITY_CASES])
def test_client_sends_the_priority_of_the_run_that_built_it(
    case: ClientPriorityCase, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The client copies the schemas held by the registry, which a unit test does not load.
    monkeypatch.setattr(registry, "_schema", SchemaManager())
    if case.environment_priority is None:
        monkeypatch.delenv("INFRAHUB_PRIORITY", raising=False)
    else:
        monkeypatch.setenv("INFRAHUB_PRIORITY", case.environment_priority)

    with bind_execution_priority(case.priority):
        client = build_client()

    assert client.headers.get("X-Priority") == case.expected_header


@pytest.mark.parametrize("internal_address", [pytest.param(None, id="unset"), pytest.param("", id="empty")])
def test_client_requires_the_internal_address(internal_address: str | None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config.SETTINGS.main, "internal_address", internal_address)

    with pytest.raises(InitializationError):
        build_client()


def test_process_has_one_community_change_check(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("infrahub.workers.dependencies._singletons", {})

    change_check = build_change_check()

    assert type(change_check) is ChangeCheckCommunity
    assert build_change_check() is change_check


def test_change_check_lookup_gives_the_one_check_that_the_default_builder_builds(
    monkeypatch: pytest.MonkeyPatch, dependency_provider: Provider
) -> None:
    monkeypatch.setattr("infrahub.workers.dependencies._singletons", {})

    # A process that replaces the change check overrides its builder, so the lookup is pointed back at the default one.
    with override_dependency(build_change_check, build_change_check, dependency_provider=dependency_provider):
        change_check = get_change_check()

        assert type(change_check) is ChangeCheckCommunity
        assert get_change_check() is change_check


def test_change_check_comes_from_the_override_of_its_builder(
    monkeypatch: pytest.MonkeyPatch, dependency_provider: Provider
) -> None:
    monkeypatch.setattr("infrahub.workers.dependencies._singletons", {})
    replacement = ChangeCheckCommunity()

    with override_dependency(build_change_check, lambda: replacement, dependency_provider=dependency_provider):
        overridden = get_change_check()

    assert overridden is replacement
    assert get_change_check() is not replacement


@pytest.fixture
def no_cached_singletons() -> Generator[None]:
    """Start and end without cached singletons, so the stand-in cached here cannot reach a later test."""
    clear_singletons()
    yield
    clear_singletons()


async def test_get_license_service_stands_in_once_for_a_service_that_cannot_be_built(
    no_cached_singletons: None,
    dependency_provider: Provider,
    unconnected_db: InfrahubDatabase,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The stand-in lets every process start and reports unknown, and a broken builder costs one traceback."""
    builds: list[None] = []

    def build() -> LicenseService:
        builds.append(None)
        raise RuntimeError("license service construction failed")

    with (
        override_dependency(original=build_license_service, override=build, dependency_provider=dependency_provider),
        caplog.at_level("INFO", logger="infrahub"),
    ):
        services = [get_license_service(), get_license_service()]
        allowed = [license_allows_start(service=service) for service in services]
        statuses = [await LicenseStatusReader(service=service).read(db=unconnected_db) for service in services]

    assert len(builds) == 1
    assert allowed == [True, True]
    assert statuses == [LicenseStatus(status=LicenseValidity.UNKNOWN)] * 2
    assert [(payload["level"], payload["event"], payload["exc_info"]) for payload in infrahub_log_payloads(caplog)] == [
        ("error", BUILD_FAILURE_EVENT, True)
    ]
