import asyncio
import inspect
from collections.abc import Callable
from types import FunctionType, MethodType
from typing import Any

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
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
        if inspect.iscoroutinefunction(func):

            def _() -> Any:
                return asyncio.get_event_loop().run_until_complete(func(*args, **kwargs))

        else:

            def _() -> Any:
                return func(*args, **kwargs)

        # Only the CodSpeed telemetry run sets an SDK tracer provider, so the runs that measure keep the same call.
        if not isinstance(trace.get_tracer_provider(), TracerProvider):
            return benchmark(_)

        span_name = _span_name(func)

        def _traced() -> Any:
            # Inside the measured call, so the span leaves out the garbage collection that pytest-codspeed runs before it.
            with tracer.start_as_current_span(span_name):
                return _()

        return benchmark(_traced)

    return _wrapper
