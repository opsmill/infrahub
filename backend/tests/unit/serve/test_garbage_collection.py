from __future__ import annotations

import gc
import weakref
from typing import TYPE_CHECKING

import pytest
from graphql import build_schema

from infrahub.serve.garbage_collection import LongLivedObjectFreezer

if TYPE_CHECKING:
    from collections.abc import Iterator


class Revision:
    def __init__(self) -> None:
        self.value = 0

    def read(self) -> int:
        return self.value


@pytest.fixture(autouse=True)
def restore_garbage_collection() -> Iterator[None]:
    yield
    gc.unfreeze()


def test_objects_are_excluded_once_per_revision() -> None:
    revision = Revision()
    freezer = LongLivedObjectFreezer(read_revision=revision.read)

    assert freezer.refresh()
    assert gc.get_freeze_count() > 0
    assert not freezer.refresh()

    revision.value += 1
    assert freezer.refresh()


def test_types_of_a_replaced_schema_are_released_at_the_next_revision() -> None:
    revision = Revision()
    freezer = LongLivedObjectFreezer(read_revision=revision.read)
    # The type refers to itself, so only the garbage collector can free it.
    schema = build_schema("type Query { self: Query }")
    released = weakref.ref(schema.type_map["Query"])
    freezer.refresh()

    del schema
    gc.collect()
    # The collector no longer visits the type, so it cannot find out that nothing uses it.
    assert released() is not None

    revision.value += 1
    freezer.refresh()
    assert released() is None
