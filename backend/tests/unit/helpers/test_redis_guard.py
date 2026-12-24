import ast
import asyncio
import re
from pathlib import Path

import pytest
from redis.asyncio import Redis
from redis.asyncio.connection import ConnectionPool

from tests.helpers.redis_guard import REDIS_NOT_REQUESTED, redis_refused_unless_requested

REFUSAL = rf"^{re.escape(REDIS_NOT_REQUESTED)}$"
COMPONENT_CONFTEST = Path(__file__).parents[2] / "component" / "conftest.py"


def _is_the_check(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.withitem)
        and isinstance(node.context_expr, ast.Call)
        and isinstance(node.context_expr.func, ast.Name)
        and node.context_expr.func.id == redis_refused_unless_requested.__name__
    )


class TestWithoutRedis:
    async def test_the_first_command_fails(self, request: pytest.FixtureRequest) -> None:
        steps: list[str] = []

        async def read_the_cache() -> None:
            steps.append("before the command")
            await Redis().get("key")
            steps.append("after the command")

        with pytest.raises(pytest.fail.Exception, match=REFUSAL), redis_refused_unless_requested(request.node):
            await read_the_cache()

        assert steps == ["before the command"]

    async def test_a_pipeline_fails(self, request: pytest.FixtureRequest) -> None:
        with pytest.raises(pytest.fail.Exception, match=REFUSAL), redis_refused_unless_requested(request.node):
            await Redis().pipeline().set("key", "value").execute()

    async def test_a_command_whose_failure_is_handled_still_fails(self, request: pytest.FixtureRequest) -> None:
        with pytest.raises(pytest.fail.Exception, match=REFUSAL), redis_refused_unless_requested(request.node):
            await asyncio.gather(Redis().get("key"), return_exceptions=True)

    async def test_code_that_sends_no_command_passes(self, request: pytest.FixtureRequest) -> None:
        get_connection = ConnectionPool.get_connection

        with redis_refused_unless_requested(request.node):
            Redis()

        assert ConnectionPool.get_connection is get_connection

    async def test_another_failure_is_not_replaced(self, request: pytest.FixtureRequest) -> None:
        async def handle_the_refusal_then_fail() -> None:
            await asyncio.gather(Redis().get("key"), return_exceptions=True)
            raise ValueError("boom")

        with pytest.raises(ValueError, match=r"^boom$"), redis_refused_unless_requested(request.node):
            await handle_the_refusal_then_fail()


class TestWithRedis:
    @pytest.fixture
    def redis(self) -> None:
        """Stand in for the fixture that starts Redis, which this test does not need."""

    @pytest.mark.usefixtures("redis")
    async def test_connections_are_left_alone(self, request: pytest.FixtureRequest) -> None:
        get_connection = ConnectionPool.get_connection

        with redis_refused_unless_requested(request.node):
            assert ConnectionPool.get_connection is get_connection


def test_the_component_tests_apply_the_check_to_the_setup_and_the_test() -> None:
    functions = [node for node in ast.parse(COMPONENT_CONFTEST.read_text()).body if isinstance(node, ast.FunctionDef)]

    checked = {function.name for function in functions if any(map(_is_the_check, ast.walk(function)))}

    assert checked == {"pytest_runtest_setup", "pytest_runtest_call"}
