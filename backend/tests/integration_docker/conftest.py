from __future__ import annotations

import os
import warnings
from pathlib import Path
from subprocess import CalledProcessError  # noqa: S404
from typing import TYPE_CHECKING

import pytest
from infrahub_testcontainers.container import PROJECT_ENV_VARIABLES, InfrahubDockerCompose
from infrahub_testcontainers.otel_collector import OTEL_COLLECTOR

from tests.integration_docker.shared_stack import TestInfrahubSharedStack

if TYPE_CHECKING:
    from collections.abc import Iterator

CURRENT_DIRECTORY = Path(__file__).parent.resolve()

# CI splits this suite across parallel shard jobs selected with `-m shard_<name>`.
# Every test file declares its shard with a module-level `pytestmark`; the shards
# are balanced by measured per-class runtimes, so pick the lighter one for a new
# file (or rebalance) rather than defaulting to a fixed shard.
# The classes that extend `TestInfrahubSharedStack` are the exception: it sets one
# shard for all of them, because each shard starts its own stack.
# Keep this set in sync with the backend-docker-integration `shard:` matrix in
# .github/workflows/ci.yml — a marker without a matrix entry never runs in CI.
_SHARD_MARKERS = {"shard_a", "shard_b"}


def pytest_configure(config: pytest.Config) -> None:
    for marker in sorted(_SHARD_MARKERS):
        config.addinivalue_line("markers", f"{marker}: CI shard for backend/tests/integration_docker")


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Guard the shard partition: every test needs exactly one shard marker.

    Registered tryfirst so it runs BEFORE the `-m` filter deselects anything —
    every shard job therefore validates the FULL collection, and a new test
    file without a shard marker fails CI instead of silently never running.

    Raises:
        UsageError: If a test file declares no shard marker or several.

    """
    offenders: dict[str, str] = {}
    for item in items:
        if not Path(str(item.path)).is_relative_to(CURRENT_DIRECTORY):
            continue
        found = _SHARD_MARKERS.intersection(marker.name for marker in item.iter_markers())
        if len(found) != 1:
            reason = "has no shard marker" if not found else f"has multiple shard markers {sorted(found)}"
            offenders[str(item.path)] = reason
    if offenders:
        details = "\n".join(f"  {path}: {reason}" for path, reason in sorted(offenders.items()))
        raise pytest.UsageError(
            "Every integration_docker test file must declare exactly one CI shard via a\n"
            "module-level `pytestmark = pytest.mark.shard_<name>`, or none when its class\n"
            f"extends `TestInfrahubSharedStack`, which sets the shard:\n{details}"
        )

    # The shared stack runs until the session ends, so without xdist its classes go last to never run beside another one.
    items.sort(key=uses_shared_stack)


def uses_shared_stack(item: pytest.Item) -> bool:
    return isinstance(item, pytest.Function) and item.cls is not None and issubclass(item.cls, TestInfrahubSharedStack)


@pytest.fixture(scope="session")
def shared_compose(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[InfrahubDockerCompose]:
    """Start one stack for every class that shares it, and stop it when the session ends.

    Raises:
        RuntimeError: When the containers do not start, with their logs.

    """
    directory = tmp_path_factory.mktemp("shared_stack")
    # Docker creates a missing mount directory as root, and the tests could not write to it.
    for name in ("INFRAHUB_TESTING_LOCAL_REMOTE_GIT_DIRECTORY", "INFRAHUB_TESTING_LOCAL_DB_BACKUP_DIRECTORY"):
        (directory / PROJECT_ENV_VARIABLES[name]).mkdir()

    compose = InfrahubDockerCompose.init(
        directory=directory,
        version="local",
        deployment_type=request.config.getoption(name="infrahub_deployment_type", default=None),
        otel_collector=request.config.stash.get(OTEL_COLLECTOR, None),
    )
    failed_before = request.session.testsfailed
    try:
        try:
            compose.start()
        except CalledProcessError as exc:
            stdout, stderr = compose.get_logs()
            raise RuntimeError(f"Failed to start the shared stack:\nStdout:\n{stdout}\nStderr:\n{stderr}") from exc

        yield compose

        if request.session.testsfailed > failed_before:
            stdout, stderr = compose.get_logs("infrahub-server", "task-worker")
            warnings.warn(f"Container logs of the shared stack:\nStdout:\n{stdout}\nStderr:\n{stderr}", stacklevel=2)
    finally:
        compose.stop()


@pytest.fixture(scope="session", autouse=True)
def disable_git_commit_signing(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Commit unsigned in the throwaway git repositories these tests build.

    Repository setup commits with dulwich, which honors the host's ``commit.gpgsign``
    setting and imports the optional ``gpg`` bindings to sign. Those bindings are
    absent on many developer machines (and CI never signs), so signing would fail the
    repository setup with ``ModuleNotFoundError: No module named 'gpg'``. Point git's
    configuration at a minimal identity with signing disabled for the test session.
    """
    config = tmp_path_factory.mktemp("git") / "config"
    config.write_text(
        "[user]\n\tname = Infrahub Test\n\temail = test@infrahub.local\n[commit]\n\tgpgsign = false\n",
        encoding="utf-8",
    )

    overrides = {"GIT_CONFIG_GLOBAL": str(config), "GIT_CONFIG_SYSTEM": os.devnull}
    previous = {key: os.environ.get(key) for key in overrides}
    os.environ.update(overrides)
    try:
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
