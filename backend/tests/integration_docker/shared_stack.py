"""One Docker stack that several test classes use, one class after another."""

from __future__ import annotations

import warnings
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from infrahub_sdk.testing.docker import TestInfrahubDockerClient
from infrahub_testcontainers.container import PROJECT_ENV_VARIABLES, InfrahubDockerCompose

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

LOGGED_SERVICES = ("infrahub-server", "task-worker")


class SharedStack:
    """Starts the stack for the first class that asks for it and hands the same one to the next classes."""

    def __init__(self, create_directory: Callable[[], Path], deployment_type: str | None) -> None:
        self._create_directory = create_directory
        self._deployment_type = deployment_type
        self._compose: InfrahubDockerCompose | None = None

    def acquire(self) -> InfrahubDockerCompose:
        """Return the running stack, or a new one when there is none or one of its containers is down."""
        if self._compose and (down := self._containers_down(compose=self._compose)):
            warnings.warn(f"Replacing the shared stack, its containers are not all up: {down}", stacklevel=2)
            self.discard()
        if not self._compose:
            self._compose = self._start()
        return self._compose

    def discard(self) -> None:
        """Stop the stack, so that the next class starts on a new one."""
        compose, self._compose = self._compose, None
        if compose:
            compose.stop()

    def _start(self) -> InfrahubDockerCompose:
        directory = self._create_directory()
        # Docker creates a missing mount directory as root, and the tests could not write to it.
        for name in ("INFRAHUB_TESTING_LOCAL_REMOTE_GIT_DIRECTORY", "INFRAHUB_TESTING_LOCAL_DB_BACKUP_DIRECTORY"):
            (directory / PROJECT_ENV_VARIABLES[name]).mkdir()

        compose = InfrahubDockerCompose.init(
            directory=directory, version="local", deployment_type=self._deployment_type
        )
        try:
            compose.start()
        except Exception as exc:
            try:
                stdout, stderr = compose.get_logs()
            finally:
                compose.stop()
            raise RuntimeError(f"Failed to start the shared stack:\nStdout:\n{stdout}\nStderr:\n{stderr}") from exc
        return compose

    @staticmethod
    def _containers_down(compose: InfrahubDockerCompose) -> dict[str, str]:
        return {
            str(container.Name): f"{container.State} {container.Health or ''}".strip()
            for container in compose.get_containers(include_all=True)
            if container.State != "running" or container.Health not in {None, "", "healthy"}
        }


class TestInfrahubSharedStack(TestInfrahubDockerClient):
    """Base of the test classes that share one stack, in any order.

    A class can use it when all of these hold:

    - no other class on the shared stack uses the names of its schema kinds, branches, repositories and groups
    - its assertions read only what it created, never a count or a list of the whole instance
    - it leaves no active trigger rule, webhook or computed attribute that reacts to the data of other classes
    - it does not stop, restart or reconfigure a service

    A class that fails gives its stack up, so the next class never starts on what the failure left behind.
    """

    @pytest.fixture(scope="class")
    def infrahub_compose(self, shared_stack: SharedStack) -> InfrahubDockerCompose:
        return shared_stack.acquire()

    @pytest.fixture(scope="class")
    def tmp_directory(self, infrahub_compose: InfrahubDockerCompose) -> Path:
        return Path(infrahub_compose.context)

    @pytest.fixture(scope="class")
    def infrahub_app(
        self, request: pytest.FixtureRequest, infrahub_compose: InfrahubDockerCompose, shared_stack: SharedStack
    ) -> Iterator[dict[str, int]]:
        started_at = datetime.now(tz=UTC)
        tests_failed_before_class = request.session.testsfailed

        yield infrahub_compose.get_services_port()

        if request.session.testsfailed > tests_failed_before_class:
            try:
                logs = infrahub_compose._run_command(
                    cmd=[
                        *infrahub_compose.compose_command_property,
                        "logs",
                        "--since",
                        started_at.isoformat(),
                        *LOGGED_SERVICES,
                    ]
                )
                warnings.warn(
                    f"Container logs since the start of {request.node.name}:\n"
                    f"Stdout:\n{logs.stdout.decode()}\nStderr:\n{logs.stderr.decode()}",
                    stacklevel=2,
                )
            finally:
                shared_stack.discard()
