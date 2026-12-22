"""One Docker stack that several test classes use, one class after another."""

from __future__ import annotations

import warnings
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from subprocess import CalledProcessError  # noqa: S404
from typing import TYPE_CHECKING

import pytest
from infrahub_sdk.testing.docker import TestInfrahubDockerClient
from infrahub_testcontainers.container import PROJECT_ENV_VARIABLES, InfrahubDockerCompose

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

LOGGED_SERVICES = ("infrahub-server", "task-worker")


def create_compose(directory: Path, deployment_type: str | None) -> InfrahubDockerCompose:
    # Docker creates a missing mount directory as root, and the tests could not write to it.
    for name in ("INFRAHUB_TESTING_LOCAL_REMOTE_GIT_DIRECTORY", "INFRAHUB_TESTING_LOCAL_DB_BACKUP_DIRECTORY"):
        (directory / PROJECT_ENV_VARIABLES[name]).mkdir()
    return InfrahubDockerCompose.init(directory=directory, version="local", deployment_type=deployment_type)


class SharedStack:
    """Starts the stack for the first class that asks for it and hands the same one to the next classes."""

    def __init__(self, create_compose: Callable[[], InfrahubDockerCompose]) -> None:
        self._create_compose = create_compose
        self._compose: InfrahubDockerCompose | None = None
        self._class_started_at = datetime.now(tz=UTC)

    def acquire(self) -> InfrahubDockerCompose:
        """Return the running stack, or a new one when there is none or one of its containers is down.

        Raises:
            RuntimeError: When the containers of a new stack do not start, with their logs.

        """
        self._class_started_at = datetime.now(tz=UTC)
        if self._compose and (problem := self._find_problem(compose=self._compose)):
            warnings.warn(f"Replacing the shared stack: {problem}", stacklevel=2)
            self.discard()
        if self._compose:
            return self._compose

        compose = self._compose = self._create_compose()
        started = False
        try:
            compose.start()
            started = True
        except CalledProcessError as exc:
            stdout, stderr = compose.get_logs()
            raise RuntimeError(f"Failed to start the shared stack:\nStdout:\n{stdout}\nStderr:\n{stderr}") from exc
        finally:
            if not started:
                self.discard()
        return compose

    @contextmanager
    def lend(
        self, compose: InfrahubDockerCompose, class_name: str, count_failed_tests: Callable[[], int]
    ) -> Iterator[dict[str, int]]:
        """Give one class the ports of the stack, and stop the stack afterwards unless all its tests passed."""
        failed_before = count_failed_tests()
        all_passed = False
        try:
            yield compose.get_services_port()
            all_passed = count_failed_tests() == failed_before
            if not all_passed:
                logs = compose._run_command(
                    cmd=[
                        *compose.compose_command_property,
                        "logs",
                        "--since",
                        self._class_started_at.isoformat(),
                        *LOGGED_SERVICES,
                    ]
                )
                warnings.warn(
                    f"Container logs since the start of {class_name}:\n"
                    f"Stdout:\n{logs.stdout.decode()}\nStderr:\n{logs.stderr.decode()}",
                    stacklevel=2,
                )
        finally:
            if not all_passed:
                self.discard()

    def discard(self) -> None:
        """Stop the stack, so that the next class starts on a new one."""
        compose, self._compose = self._compose, None
        if compose:
            compose.stop()

    @staticmethod
    def _find_problem(compose: InfrahubDockerCompose) -> str | None:
        containers = compose.get_containers(include_all=True)
        if not containers:
            return "it has no containers"
        down = [
            f"{container.Name} is {container.State} {container.Health or ''}".strip()
            for container in containers
            if container.State != "running" or container.Health not in {None, "", "healthy"}
        ]
        return ", ".join(down) or None


class TestInfrahubSharedStack(TestInfrahubDockerClient):
    """Base of the test classes that share one stack, in any order.

    A class can use it when all of these hold:

    - no other class on the shared stack uses the names of its schema kinds, branches, repositories and groups
    - its assertions read only what it created, never a count or a list of the whole instance
    - it leaves no active trigger rule, webhook or computed attribute that reacts to the data of other classes
    - it does not stop, restart or reconfigure a service

    A class can wait until the instance runs no task, with a limit that also covers the last tasks of the class before.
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
        with shared_stack.lend(
            compose=infrahub_compose,
            class_name=request.node.name,
            count_failed_tests=lambda: request.session.testsfailed,
        ) as ports:
            yield ports
