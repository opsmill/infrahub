import asyncio
import inspect
from collections.abc import Callable
from types import FunctionType, MethodType
from typing import Any

import pytest
from opentelemetry import trace
from pytest_codspeed import BenchmarkFixture

tracer = trace.get_tracer(__name__)


def _span_name(func: Callable[..., Any]) -> str:
    if isinstance(func, (FunctionType, MethodType)):
        return func.__qualname__
    return type(func).__qualname__


@pytest.fixture
async def exec_async() -> Callable[..., Any]:
    def _wrapper(func: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        if inspect.iscoroutinefunction(func):

            def _() -> Any:
                return asyncio.get_event_loop().run_until_complete(func(*args, **kwargs))

            return _()

        return func(*args, **kwargs)

    return _wrapper


@pytest.fixture
async def aio_benchmark(benchmark: BenchmarkFixture) -> Callable[..., Any]:
    def _wrapper(func: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        span_name = _span_name(func)

        def _call() -> Any:
            # One parent span per call gives the CodSpeed telemetry run the duration of the whole call, such as one GraphQL query.
            with tracer.start_as_current_span(span_name):
                if inspect.iscoroutinefunction(func):
                    return asyncio.get_event_loop().run_until_complete(func(*args, **kwargs))
                return func(*args, **kwargs)

        return benchmark(_call)

    return _wrapper
