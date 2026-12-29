from __future__ import annotations

import os
import subprocess  # noqa: S404
import uuid
import warnings
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from prefect.client.orchestration import PrefectClient

if TYPE_CHECKING:
    from collections.abc import Generator

    from .otel_collector import OtelCollector

from infrahub_testcontainers import __version__ as infrahub_version

from .container import PROJECT_ENV_VARIABLES, InfrahubDockerCompose
from .otel_collector import OTEL_COLLECTOR


class TestInfrahubDocker:
    @pytest.fixture(scope="class")
    def infrahub_version(self) -> str:
        return os.getenv("INFRAHUB_TESTING_IMAGE_VER") or infrahub_version

    @staticmethod
    def execute_ctl_run(address: str, script: str) -> str:
        env = os.environ.copy()
        env["INFRAHUB_ADDRESS"] = address
        env["INFRAHUB_API_TOKEN"] = PROJECT_ENV_VARIABLES["INFRAHUB_TESTING_INITIAL_ADMIN_TOKEN"]
        env["INFRAHUB_MAX_CONCURRENT_EXECUTION"] = "1"
        result = subprocess.run(  # noqa: S602
            f"infrahubctl run {script}",
            shell=True,
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        return result.stdout

    @staticmethod
    def execute_command(
        command: str,
        address: str,
        concurrent_execution: int = 10,
        pagination_size: int = 50,
    ) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["INFRAHUB_ADDRESS"] = address
        env["INFRAHUB_API_TOKEN"] = PROJECT_ENV_VARIABLES["INFRAHUB_TESTING_INITIAL_ADMIN_TOKEN"]
        env["INFRAHUB_MAX_CONCURRENT_EXECUTION"] = f"{concurrent_execution}"
        env["INFRAHUB_PAGINATION_SIZE"] = f"{pagination_size}"
        return subprocess.run(  # noqa: S602
            command, shell=True, capture_output=True, text=True, env=env, check=False
        )

    @pytest.fixture(scope="class")
    def tmp_directory(self, tmpdir_factory: pytest.TempdirFactory) -> Path:
        name = f"{self.__class__.__name__.lower()}_{uuid.uuid4().hex}"
        return Path(str(tmpdir_factory.mktemp(name)))

    @pytest.fixture(scope="class")
    def remote_repos_dir(self, tmp_directory: Path) -> Path:
        directory = tmp_directory / PROJECT_ENV_VARIABLES["INFRAHUB_TESTING_LOCAL_REMOTE_GIT_DIRECTORY"]
        directory.mkdir(exist_ok=True)

        return directory

    @pytest.fixture(scope="class")
    def remote_backups_dir(self, tmp_directory: Path) -> Path:
        directory = tmp_directory / PROJECT_ENV_VARIABLES["INFRAHUB_TESTING_LOCAL_DB_BACKUP_DIRECTORY"]
        directory.mkdir(exist_ok=True)

        return directory

    @pytest.fixture(scope="class")
    def default_branch(self) -> str:
        return "main"

    @pytest.fixture(scope="session")
    def otel_collector(self, request: pytest.FixtureRequest) -> OtelCollector | None:
        """The OpenTelemetry Collector of the session, or None when the session did not turn it on.

        The session starts it before the first test (see otel_session.py), so that the spans of every
        test, fixtures included, have a destination.
        """
        return request.config.stash.get(OTEL_COLLECTOR, None)

    @pytest.fixture(scope="class")
    def deployment_type(self, request: pytest.FixtureRequest) -> str | None:
        return request.config.getoption(name="infrahub_deployment_type", default=None)

    @pytest.fixture(scope="class")
    def infrahub_compose(  # noqa: PLR0913, PLR0917 (the arguments are fixtures)
        self,
        tmp_directory: Path,
        remote_repos_dir: Path,  # initialize repository before running docker compose to fix permissions issues # noqa: ARG002
        remote_backups_dir: Path,  # noqa: ARG002
        infrahub_version: str,
        deployment_type: str | None,
        otel_collector: OtelCollector | None,
    ) -> InfrahubDockerCompose:
        return InfrahubDockerCompose.init(
            directory=tmp_directory,
            version=infrahub_version,
            deployment_type=deployment_type,
            otel_collector=otel_collector,
        )

    @pytest.fixture(scope="class")
    def infrahub_app(
        self, request: pytest.FixtureRequest, infrahub_compose: InfrahubDockerCompose
    ) -> Generator[dict[str, int], None, None]:
        tests_failed_before_class = request.session.testsfailed

        try:
            infrahub_compose.start()
        except Exception as exc:
            try:
                stdout, stderr = infrahub_compose.get_logs()
            finally:
                infrahub_compose.stop()
            raise Exception(f"Failed to start docker compose:\nStdout:\n{stdout}\nStderr:\n{stderr}") from exc

        try:
            yield infrahub_compose.get_services_port()

            tests_failed_during_class = request.session.testsfailed - tests_failed_before_class
            if tests_failed_during_class > 0:
                stdout, stderr = infrahub_compose.get_logs("infrahub-server", "task-worker")
                warnings.warn(
                    f"Container logs:\nStdout:\n{stdout}\nStderr:\n{stderr}",
                    stacklevel=2,
                )
        finally:
            infrahub_compose.stop()

    @pytest.fixture(scope="class")
    def infrahub_port(self, infrahub_app: dict[str, int]) -> int:
        return infrahub_app["server"]

    @pytest.fixture(scope="class")
    def task_manager_port(self, infrahub_app: dict[str, int]) -> int:
        return infrahub_app["task-manager"]

    @pytest.fixture(scope="class")
    def prefect_client(self, task_manager_port: int) -> PrefectClient:
        return PrefectClient(api=f"http://localhost:{task_manager_port}/api/")
