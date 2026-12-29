"""Tests for the testcontainers session ID set by tests.helpers.testcontainers_session."""

from __future__ import annotations

import os
import socket
import time
from typing import TYPE_CHECKING
from uuid import UUID

import pytest
from testcontainers.core import container, docker_client, labels

from tests.helpers.testcontainers_session import build_session_id, install_unique_session_id

if TYPE_CHECKING:
    from types import ModuleType


@pytest.mark.parametrize(
    ("module", "function"),
    [
        pytest.param(socket, "gethostname", id="hostname"),
        pytest.param(os, "getpid", id="process_id"),
        pytest.param(time, "time_ns", id="time"),
    ],
)
def test_session_ids_differ_when_only_one_part_differs_and_the_random_bytes_repeat(
    monkeypatch: pytest.MonkeyPatch, module: ModuleType, function: str
) -> None:
    monkeypatch.setattr(os, "urandom", lambda size: b"\x00" * size)
    monkeypatch.setattr(socket, "gethostname", lambda: "1")
    monkeypatch.setattr(os, "getpid", lambda: 1)
    monkeypatch.setattr(time, "time_ns", lambda: 1)
    first = build_session_id()

    monkeypatch.setattr(module, function, lambda: 2)
    second = build_session_id()

    assert first != second


def test_the_test_session_does_not_use_the_random_default_session_id() -> None:
    assert UUID(container.SESSION_ID).version == 5


def test_ryuk_and_the_containers_it_removes_share_the_installed_session_id(monkeypatch: pytest.MonkeyPatch) -> None:
    for module in (labels, container, docker_client):
        monkeypatch.setattr(module, "SESSION_ID", "initial")

    install_unique_session_id()

    session_id = container.SESSION_ID
    assert session_id != "initial"
    assert session_id == docker_client.SESSION_ID
    assert labels.create_labels("neo4j", None)[labels.LABEL_SESSION_ID] == session_id
