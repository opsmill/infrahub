from __future__ import annotations

from typing import Callable

import pytest
from prefect import Flow

from infrahub.message_bus.messages import MESSAGE_MAP
from infrahub.message_bus.operations import COMMAND_MAP


def test_message_command_overlap() -> None:
    """Verify that a command is defined for each message.

    Excludes events that don't need to be associated with a command.
    """
    messages = sorted([key for key in MESSAGE_MAP if not key.startswith("event.")])
    commands = sorted([key for key in COMMAND_MAP if not key.startswith("event.")])

    assert messages == commands


operations_without_flows = [
    "event.node.mutated",
    "refresh.registry.branches",
    "refresh.registry.rebased_branch",
    "refresh.registry.staged_schema",
    "refresh.settings.response_delay",
    "refresh.settings.trace_sample_ratio",
    "trigger.webhook.actions",
    "git.file.get",
    "git.commit_log.get",
]


@pytest.mark.parametrize(
    "operation",
    [pytest.param(function, id=key) for key, function in COMMAND_MAP.items() if key not in operations_without_flows],
)
def test_operations_decorated(operation: Callable[..., object]) -> None:
    operation_name = getattr(operation, "__name__", str(operation))
    if callable(operation) and hasattr(operation, "__name__") and "Flow" not in type(operation).__name__:
        pytest.fail(f"{operation_name} is not decorated with @flow")
    else:
        assert isinstance(operation, Flow), f"{operation_name} is not a valid Prefect flow"
