from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest

from infrahub import config
from infrahub.constants.database import DatabaseType
from infrahub.core.node.lock_utils import get_pool_lock_names
from infrahub.exceptions import ValidationError

if TYPE_CHECKING:
    from infrahub.core.node import Node


def _node_drawing_from_pool(pool_id: str | None, through_relationship: bool = False) -> SimpleNamespace:
    from_pool = {"id": pool_id} if pool_id else None
    if through_relationship:
        relationship = SimpleNamespace(_relationships=[SimpleNamespace(from_pool=from_pool)])
        return SimpleNamespace(
            get_schema=lambda: SimpleNamespace(attribute_names=[]),
            _relationships=["prefix"],
            get_relationship=lambda _name: relationship,
        )
    return SimpleNamespace(
        get_schema=lambda: SimpleNamespace(attribute_names=["vlan_id"]),
        vlan_id=SimpleNamespace(from_pool=from_pool),
        _relationships=[],
    )


def test_node_without_a_pool_takes_no_pool_lock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config.SETTINGS.database, "db_type", DatabaseType.MEMGRAPH)

    assert get_pool_lock_names(node=cast("Node", _node_drawing_from_pool(None))) == set()


def test_node_drawing_from_a_pool_takes_a_pool_lock_on_neo4j(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config.SETTINGS.database, "db_type", DatabaseType.NEO4J)

    assert len(get_pool_lock_names(node=cast("Node", _node_drawing_from_pool("pool-1")))) == 1


def test_node_drawing_from_a_number_pool_is_allowed_on_memgraph(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config.SETTINGS.database, "db_type", DatabaseType.MEMGRAPH)

    assert len(get_pool_lock_names(node=cast("Node", _node_drawing_from_pool("pool-1")))) == 1


def test_node_drawing_from_an_ip_pool_is_refused_on_memgraph(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config.SETTINGS.database, "db_type", DatabaseType.MEMGRAPH)

    with pytest.raises(ValidationError, match="not supported on Memgraph"):
        get_pool_lock_names(node=cast("Node", _node_drawing_from_pool("pool-1", through_relationship=True)))
