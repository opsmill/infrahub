from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from subprocess import CalledProcessError, CompletedProcess  # noqa: S404

import pytest
from infrahub_testcontainers.container import InfrahubDockerCompose
from testcontainers.compose import ComposeContainer

from tests.integration_docker.shared_stack import SharedStack

SERVER_UP = ComposeContainer(Name="stack-server-1", State="running", Health="healthy")
WORKER_UP = ComposeContainer(Name="stack-worker-1", State="running", Health="")
WORKER_STOPPED = ComposeContainer(Name="stack-worker-1", State="exited", Health="")
SERVER_UNHEALTHY = ComposeContainer(Name="stack-server-1", State="running", Health="unhealthy")


@dataclass
class RecordingCompose(InfrahubDockerCompose):
    context: str = ""
    start_error: BaseException | None = None
    ports_error: Exception | None = None
    containers: list[ComposeContainer] = field(default_factory=lambda: [SERVER_UP, WORKER_UP])
    calls: list[str] = field(default_factory=list)
    commands: list[list[str]] = field(default_factory=list)
    started_at: datetime | None = None

    def start(self) -> None:
        self.calls.append("start")
        self.started_at = datetime.now(tz=UTC)
        if self.start_error:
            raise self.start_error

    def stop(self, down: bool = True) -> None:
        self.calls.append("stop")

    def get_containers(self, include_all: bool = False) -> list[ComposeContainer]:
        assert include_all, "a stopped container is only listed with include_all"
        return self.containers

    def get_logs(self, *services: str) -> tuple[str, str]:
        return "start output", "start error"

    def get_services_port(self) -> dict[str, int]:
        if self.ports_error:
            raise self.ports_error
        return {"server": 8000}

    def _run_command(self, cmd: str | list[str], context: str | None = None) -> CompletedProcess[bytes]:
        assert isinstance(cmd, list)
        self.calls.append("logs")
        self.commands.append(cmd[len(self.compose_command_property) :])
        return CompletedProcess(args=cmd, returncode=0, stdout=b"server output", stderr=b"")


class FailedTests:
    def __init__(self) -> None:
        self.count = 0

    def __call__(self) -> int:
        return self.count


def test_classes_that_pass_share_one_stack_until_it_is_discarded() -> None:
    first, second = RecordingCompose(), RecordingCompose()
    stack = SharedStack(create_compose=iter([first, second]).__next__)
    failed_tests = FailedTests()

    for name in ("TestOne", "TestTwo"):
        with stack.lend(compose=stack.acquire(), class_name=name, count_failed_tests=failed_tests) as ports:
            assert ports == {"server": 8000}
    stack.discard()

    assert (first.calls, second.calls) == (["start", "stop"], [])


def test_a_failed_test_reports_the_logs_of_its_class_and_gives_the_stack_up() -> None:
    first, second = RecordingCompose(), RecordingCompose()
    stack = SharedStack(create_compose=iter([first, second]).__next__)
    failed_tests = FailedTests()
    with stack.lend(compose=stack.acquire(), class_name="TestOne", count_failed_tests=failed_tests):
        pass
    first_class_ended_at = datetime.now(tz=UTC)

    with (
        pytest.warns(UserWarning, match=r"^Container logs since the start of TestTwo:\nStdout:\nserver output\n"),
        stack.lend(compose=stack.acquire(), class_name="TestTwo", count_failed_tests=failed_tests),
    ):
        failed_tests.count += 1

    assert stack.acquire() is second
    assert (first.calls, second.calls) == (["start", "logs", "stop"], ["start"])
    [[command, option, since, *services]] = first.commands
    assert (command, option, services) == ("logs", "--since", ["infrahub-server", "task-worker"])
    assert datetime.fromisoformat(since) >= first_class_ended_at


def test_the_logs_of_the_first_class_on_a_stack_include_the_start_of_the_stack() -> None:
    first = RecordingCompose()
    stack = SharedStack(create_compose=iter([first]).__next__)
    failed_tests = FailedTests()

    with (
        pytest.warns(UserWarning, match=r"^Container logs since the start of TestOne:"),
        stack.lend(compose=stack.acquire(), class_name="TestOne", count_failed_tests=failed_tests),
    ):
        failed_tests.count += 1

    [[_, _, since, *_]] = first.commands
    assert first.started_at
    assert datetime.fromisoformat(since) <= first.started_at


def test_a_failed_port_lookup_gives_the_stack_up() -> None:
    first, second = RecordingCompose(ports_error=RuntimeError("no published port")), RecordingCompose()
    stack = SharedStack(create_compose=iter([first, second]).__next__)

    with (
        pytest.raises(RuntimeError, match=r"^no published port$"),
        stack.lend(compose=stack.acquire(), class_name="TestOne", count_failed_tests=FailedTests()),
    ):
        pass

    assert stack.acquire() is second
    assert (first.calls, second.calls) == (["start", "stop"], ["start"])


@dataclass
class ReplacedStackTestCase:
    name: str
    containers: list[ComposeContainer]
    problem: str


REPLACED_STACK_TEST_CASES = [
    ReplacedStackTestCase(
        name="stopped_container", containers=[SERVER_UP, WORKER_STOPPED], problem="stack-worker-1 is exited"
    ),
    ReplacedStackTestCase(
        name="unhealthy_container",
        containers=[SERVER_UNHEALTHY, WORKER_UP],
        problem="stack-server-1 is running unhealthy",
    ),
    ReplacedStackTestCase(name="removed_stack", containers=[], problem="it has no containers"),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in REPLACED_STACK_TEST_CASES])
def test_a_stack_that_is_not_all_up_is_replaced(test_case: ReplacedStackTestCase) -> None:
    first, second = RecordingCompose(), RecordingCompose()
    stack = SharedStack(create_compose=iter([first, second]).__next__)
    assert stack.acquire() is first
    first.containers = test_case.containers

    with pytest.warns(UserWarning, match=f"^Replacing the shared stack: {test_case.problem}$"):
        assert stack.acquire() is second

    assert (first.calls, second.calls) == (["start", "stop"], ["start"])


def test_a_stack_that_does_not_start_is_stopped_and_reported_with_its_logs() -> None:
    first = RecordingCompose(start_error=CalledProcessError(returncode=1, cmd="docker compose up"))
    second = RecordingCompose()
    stack = SharedStack(create_compose=iter([first, second]).__next__)

    with pytest.raises(
        RuntimeError, match=r"^Failed to start the shared stack:\nStdout:\nstart output\nStderr:\nstart error$"
    ):
        stack.acquire()

    assert stack.acquire() is second
    assert (first.calls, second.calls) == (["start", "stop"], ["start"])


def test_a_stack_whose_start_exceeds_the_time_limit_of_the_test_is_stopped() -> None:
    first, second = RecordingCompose(start_error=pytest.fail.Exception("Timeout")), RecordingCompose()
    stack = SharedStack(create_compose=iter([first, second]).__next__)

    with pytest.raises(pytest.fail.Exception, match=r"^Timeout$"):
        stack.acquire()

    assert stack.acquire() is second
    assert (first.calls, second.calls) == (["start", "stop"], ["start"])
