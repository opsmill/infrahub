"""Base class of the test classes that run on one Docker stack."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from infrahub_sdk.testing.docker import TestInfrahubDockerClient

if TYPE_CHECKING:
    from infrahub_testcontainers.container import InfrahubDockerCompose


class TestInfrahubSharedStack(TestInfrahubDockerClient):
    """Base of the test classes that share one stack, in any order.

    A class can use it when all of these hold:

    - no other class on the shared stack uses the names of its schema kinds, branches, repositories and groups
    - its assertions read only what it created, never a count or a list of the whole instance
    - it leaves no active trigger rule, webhook or computed attribute that reacts to the data of other classes
    - it does not stop, restart or reconfigure a service

    A class can wait until the instance runs no task, with a limit that also covers the last tasks of the class before.
    The stack is not replaced after a failure, so the first class that fails can be the cause of later failures.
    """

    # Each CI shard starts its own stack, so the classes that share one run in the same shard.
    pytestmark = pytest.mark.shard_b

    @pytest.fixture(scope="class")
    def infrahub_compose(self, shared_compose: InfrahubDockerCompose) -> InfrahubDockerCompose:
        return shared_compose

    @pytest.fixture(scope="class")
    def tmp_directory(self, infrahub_compose: InfrahubDockerCompose) -> Path:
        return Path(infrahub_compose.context)

    @pytest.fixture(scope="class")
    def infrahub_app(self, infrahub_compose: InfrahubDockerCompose) -> dict[str, int]:
        return infrahub_compose.get_services_port()
