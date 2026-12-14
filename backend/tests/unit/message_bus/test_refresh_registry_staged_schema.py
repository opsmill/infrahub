from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.schema_change.staging.staged_schema_cache import (
    StagedSchemaCache,
    StagedSchemaEntry,
)
from infrahub.core.schema_change.staging.staged_schema_cache_registry import get_staged_schema_cache
from infrahub.message_bus import Meta
from infrahub.message_bus.messages import RefreshRegistryStagedSchema
from infrahub.message_bus.operations import execute_message
from infrahub.worker import WORKER_IDENTITY
from tests.adapters.message_bus import BusRecorder

if TYPE_CHECKING:
    from collections.abc import Iterator

ROUTING_KEY = "refresh.registry.staged_schema"
BRANCH_NAME = "staged-devices"
OTHER_BRANCH_NAME = "staged-tags"
OTHER_WORKER_IDENTITY = "another-worker"


def build_entry(branch_name: str) -> StagedSchemaEntry:
    return StagedSchemaEntry(
        schema_hash="hash-1",
        default_branch_schema_hash="default-hash-1",
        schema_change_id="change-1",
        schema=SchemaBranch(cache={}, name=branch_name),
    )


@pytest.fixture
def staged_schemas() -> Iterator[StagedSchemaCache]:
    """The staged schema cache of this process, holding an entry for two branches, which are cleared afterwards."""
    cache = get_staged_schema_cache()
    for branch_name in (BRANCH_NAME, OTHER_BRANCH_NAME):
        cache.store(branch=branch_name, entry=build_entry(branch_name=branch_name))
    try:
        yield cache
    finally:
        for branch_name in (BRANCH_NAME, OTHER_BRANCH_NAME):
            cache.clear(branch=branch_name)


async def receive(message: RefreshRegistryStagedSchema) -> None:
    await execute_message(routing_key=ROUTING_KEY, message_body=message.body, message_bus=BusRecorder())


async def test_message_of_another_process_clears_the_staged_schema_of_its_branch_only(
    staged_schemas: StagedSchemaCache,
) -> None:
    other_entry = staged_schemas.get(branch=OTHER_BRANCH_NAME)

    await receive(RefreshRegistryStagedSchema(branch=BRANCH_NAME, meta=Meta(initiator_id=OTHER_WORKER_IDENTITY)))

    assert staged_schemas.get(branch=BRANCH_NAME) is None
    assert staged_schemas.get(branch=OTHER_BRANCH_NAME) is other_entry


async def test_message_of_this_process_keeps_the_staged_schema_of_its_branch(
    staged_schemas: StagedSchemaCache,
) -> None:
    entry = staged_schemas.get(branch=BRANCH_NAME)

    await receive(RefreshRegistryStagedSchema(branch=BRANCH_NAME, meta=Meta(initiator_id=WORKER_IDENTITY)))

    assert entry is not None
    assert staged_schemas.get(branch=BRANCH_NAME) is entry
