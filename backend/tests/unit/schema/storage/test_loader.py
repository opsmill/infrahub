from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.graph import GRAPH_VERSION
from infrahub.core.models import SchemaBranchHash
from infrahub.core.registry import Registry
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.schema.storage.branches import RegistrySchemaBranches
from infrahub.schema.storage.loader import StoredSchemaLoader

if TYPE_CHECKING:
    from infrahub.core.timestamp import Timestamp
    from tests.adapters.lock import LockTimeline

LOCAL_SCHEMA_LOCK = "local.schema"
DEFAULT_HASH = "default-hash"
OUTDATED = "outdated"
CURRENT = "current"
UNMIGRATED = "unmigrated"


def _registry() -> Registry:
    """A registry with an outdated, a current and an unmigrated branch next to the default branch."""
    registry = Registry()
    registry.default_branch = "main"
    registry.schema = SchemaManager()
    for name in ["main", OUTDATED, CURRENT]:
        registry.schema.set_schema_branch(name=name, schema=SchemaBranch(cache={}, name=name))
    stored_hash = {
        "main": DEFAULT_HASH,
        OUTDATED: "stored-hash",
        CURRENT: registry.schema.get_schema_branch(name=CURRENT).get_hash(),
        UNMIGRATED: "unmigrated-hash",
    }
    for name, schema_hash in stored_hash.items():
        registry.branch[name] = Branch(
            name=name,
            status=BranchStatus.OPEN,
            is_default=name == "main",
            sync_with_git=False,
            schema_hash=SchemaBranchHash(main=schema_hash),
            graph_version=GRAPH_VERSION - 1 if name == UNMIGRATED else GRAPH_VERSION,
        )
    return registry


class RecordingStore:
    """Refresher and stored schema reader that record each call and the locks held at that moment."""

    def __init__(self, registry: Registry, timeline: LockTimeline, cache_while_reading: bool) -> None:
        self.calls: list[tuple[str, frozenset[str]]] = []
        self.read_schemas: dict[str, SchemaBranch] = {}
        self.cached_schemas: dict[str, SchemaBranch] = {}
        self._registry = registry
        self._timeline = timeline
        self._cache_while_reading = cache_while_reading

    def _record(self, name: str) -> None:
        self.calls.append((name, frozenset(self._timeline.currently_held())))

    async def refresh(self) -> None:
        self._record("refresh")

    async def load_schema(self, *, branch: Branch, at: Timestamp | None = None) -> SchemaBranch:
        self._record(f"read {branch.name}")
        self.read_schemas[branch.name] = SchemaBranch(cache={}, name=branch.name)
        if self._cache_while_reading:
            self.cached_schemas[branch.name] = SchemaBranch(cache={}, name=branch.name)
            self._registry.branch[branch.name] = branch.model_copy()
            self._registry.schema.set_schema_branch(name=branch.name, schema=self.cached_schemas[branch.name])
        return self.read_schemas[branch.name]


def _loader(registry: Registry, store: RecordingStore) -> StoredSchemaLoader:
    return StoredSchemaLoader(
        registry=registry,
        refresher=store,
        schema_reader=store,
        schema_branches=RegistrySchemaBranches(registry=registry),
    )


async def test_load_refreshes_then_reads_only_the_outdated_branch_under_the_local_schema_lock(
    recording_lock_timeline: LockTimeline,
) -> None:
    registry = _registry()
    store = RecordingStore(registry=registry, timeline=recording_lock_timeline, cache_while_reading=False)

    schema_branches = await _loader(registry=registry, store=store).load()

    assert store.calls == [("refresh", frozenset()), (f"read {OUTDATED}", frozenset({LOCAL_SCHEMA_LOCK}))]
    assert registry.schema.get_schema_branch(name=OUTDATED) is store.read_schemas[OUTDATED]
    assert list(schema_branches) == ["main", OUTDATED, CURRENT]
    assert schema_branches[OUTDATED] is store.read_schemas[OUTDATED]
    assert recording_lock_timeline.currently_held() == set()


async def test_load_leaves_a_branch_waiting_for_its_upgrade_rebase_out_of_the_registry(
    recording_lock_timeline: LockTimeline,
) -> None:
    registry = _registry()
    store = RecordingStore(registry=registry, timeline=recording_lock_timeline, cache_while_reading=False)

    schema_branches = await _loader(registry=registry, store=store).load()

    assert f"read {UNMIGRATED}" not in [call for call, _ in store.calls]
    assert UNMIGRATED not in schema_branches
    assert UNMIGRATED not in registry.schema.get_branches()


async def test_load_keeps_a_branch_cached_while_its_stored_schema_is_read(
    recording_lock_timeline: LockTimeline,
) -> None:
    registry = _registry()
    store = RecordingStore(registry=registry, timeline=recording_lock_timeline, cache_while_reading=True)

    schema_branches = await _loader(registry=registry, store=store).load()

    assert registry.schema.get_schema_branch(name=OUTDATED) is store.cached_schemas[OUTDATED]
    assert schema_branches[OUTDATED] is store.cached_schemas[OUTDATED]
