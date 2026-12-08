from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.core.registry import registry
from infrahub.core.schema.manager import SchemaManager
from infrahub.execution_priority import bind_execution_priority
from infrahub.license.models import LicenseStatus, LicenseValidity
from infrahub.license.service import (
    LicenseServiceCommunity,
    LicenseServiceUnavailable,
    license_allows_start,
    read_license_status,
)
from infrahub.workers import dependencies
from infrahub.workers.dependencies import build_client, build_license_service, get_license_service
from infrahub.workflows.constants import WorkflowPriority
from tests.helpers.dependency_override import override_dependency
from tests.helpers.log import infrahub_log_payloads

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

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


@pytest.fixture
def empty_singletons() -> Generator[None]:
    """Start from an empty singleton cache and put the previous entries back, so a cached stand-in cannot leak."""
    saved = dict(dependencies._singletons)
    dependencies._singletons.clear()
    yield
    dependencies._singletons.clear()
    dependencies._singletons.update(saved)


@pytest.fixture
def failing_builds() -> tuple[list[None], Callable[[], LicenseService]]:
    builds: list[None] = []

    def build() -> LicenseService:
        builds.append(None)
        raise RuntimeError("license service construction failed")

    return builds, build


def test_get_license_service_returns_the_community_service_by_default(empty_singletons: None) -> None:
    service = get_license_service()

    assert isinstance(service, LicenseServiceCommunity)
    assert get_license_service() is service


def test_get_license_service_stands_in_once_for_a_service_that_cannot_be_built(
    empty_singletons: None,
    failing_builds: tuple[list[None], Callable[[], LicenseService]],
    dependency_provider: Provider,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The failed build is logged once and not retried, so a broken builder costs one traceback, not one per read."""
    builds, build = failing_builds

    with (
        override_dependency(original=build_license_service, override=build, dependency_provider=dependency_provider),
        caplog.at_level("INFO", logger="infrahub"),
    ):
        first = get_license_service()
        second = get_license_service()

    assert isinstance(first, LicenseServiceUnavailable)
    assert second is first
    assert len(builds) == 1
    assert [(payload["level"], payload["event"], payload["exc_info"]) for payload in infrahub_log_payloads(caplog)] == [
        ("error", BUILD_FAILURE_EVENT, True)
    ]


async def test_stand_in_for_a_service_that_cannot_be_built_allows_start_and_reports_unknown(
    empty_singletons: None,
    failing_builds: tuple[list[None], Callable[[], LicenseService]],
    dependency_provider: Provider,
    unconnected_db: InfrahubDatabase,
) -> None:
    _, build = failing_builds

    with override_dependency(original=build_license_service, override=build, dependency_provider=dependency_provider):
        service = get_license_service()

    assert license_allows_start(service=service) is True
    assert await read_license_status(service=service, db=unconnected_db) == LicenseStatus(
        status=LicenseValidity.UNKNOWN
    )


def test_get_license_service_stands_in_for_an_async_builder(
    empty_singletons: None, dependency_provider: Provider, caplog: pytest.LogCaptureFixture
) -> None:
    """The service is resolved without awaiting, so an override must be a plain function."""

    async def build_asynchronously() -> LicenseService:
        return LicenseServiceCommunity()

    with (
        override_dependency(
            original=build_license_service, override=build_asynchronously, dependency_provider=dependency_provider
        ),
        caplog.at_level("INFO", logger="infrahub"),
    ):
        service = get_license_service()

    assert isinstance(service, LicenseServiceUnavailable)
    assert [(payload["level"], payload["event"], payload["exc_info"]) for payload in infrahub_log_payloads(caplog)] == [
        ("error", BUILD_FAILURE_EVENT, True)
    ]
