"""A process builds the schema that the staged schema change of a branch would produce.

It builds the schema again only when the schema hash of the branch or of the default branch, or the staged schema change,
changed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import pytest

from infrahub.core.branch import Branch
from infrahub.core.schema import SchemaRoot, internal_schema
from infrahub.core.schema_change.applier import SchemaChangeApplier
from infrahub.core.schema_change.enums import (
    SchemaChangeInvalidOperationReason,
    SchemaOperationNodeType,
    SchemaOperationSection,
    SchemaOperationType,
)
from infrahub.core.schema_change.models import StagedOperationProblem
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.schema_change.repository import StagedSchemaVersion
from infrahub.core.schema_change.schema_processor import SavedSchemaProcessor
from infrahub.core.schema_change.staging.apply_gate import StagedApplyGate
from infrahub.core.schema_change.staging.apply_state import StagedApplyState
from infrahub.core.schema_change.staging.branch_schema_reader import BranchSchemaState
from infrahub.core.schema_change.staging.operation_checker import StagedOperationChecker
from infrahub.core.schema_change.staging.staged_schema import StagedSchemaProvider
from infrahub.core.schema_change.staging.staged_schema_cache import (
    StagedSchemaCache,
    StagedSchemaEntry,
    StagedSchemaRefusal,
)
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import (
    BranchNotFoundError,
    StagedSchemaChangeApplyUnfinishedError,
    StagedSchemaChangeInvalidError,
    StagedSchemaChangeNotFoundError,
)
from tests.constants import TestKind
from tests.unit.core.schema_change.helpers import (
    build_base_schema_root,
    build_core_generics_schema_root,
    build_processed_schema,
)
from tests.unit.core.schema_change.staging.helpers import (
    READ_SCHEMA,
    FixedApplyStateReader,
    FixedBranchSchemaReader,
    FixedStagedSchemaChangeReader,
    FixedStagedSchemaVersionReader,
    SequencedStagedSchemaChangeReader,
    SequencedStagedSchemaVersionReader,
    SteppingClock,
    build_staged,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.protocols import StagedSchemaChangeReader, StagedSchemaVersionReader

DEFAULT_BRANCH_NAME = "main"
BRANCH_NAME = "device-serials"
BRANCH_SCHEMA_HASH = "8f2b6d0c41a9e7355be1c0d47a96f213"
DEFAULT_BRANCH_SCHEMA_HASH = "1c7e9a03d5b84f62a0e3b9d81f47c256"
CHANGED_DEFAULT_BRANCH_SCHEMA_HASH = "b5d1e07c9a3f42c68e0d7a19f3c2b864"
CHANGED_BRANCH_SCHEMA_HASH = "e4a7c2913b6d48f0a5c1d8e27f9b3061"
SCHEMA_CHANGE_ID = "18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d"
REPLACEMENT_SCHEMA_CHANGE_ID = "2a6c9e14-3333-4b7d-8f20-5c1e3a7b9d42"
APPLY_STARTED_AT = Timestamp("2026-03-03T10:00:00.000000Z")
APPLY_RUNNING = (
    f"An apply of the schema change staged on branch '{BRANCH_NAME}' is running. Wait until the apply task ends, "
    "then retry."
)
NOT_FOUND = (
    f"No schema change is staged on branch '{BRANCH_NAME}'. Stage schema files on the branch with POST "
    "/api/schema/stage, or read the schema without staged=true."
)
NEXT_STEP = "Stage the file again against the current schema of the branch, or discard the staged schema change."


def add_device_attribute(name: str) -> SchemaOperation:
    return SchemaOperation(
        operation_type=SchemaOperationType.ELEMENT_ADD,
        kind=TestKind.DEVICE,
        section=SchemaOperationSection.ATTRIBUTES,
        element_name=name,
        value={"name": name, "kind": "Text", "optional": True},
    )


ADD_SERIAL = add_device_attribute(name="serial")
ADD_ASSET_TAG = add_device_attribute(name="asset_tag")
REMOVE_MISSING = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_REMOVE,
    kind=TestKind.DEVICE,
    section=SchemaOperationSection.ATTRIBUTES,
    element_name="missing",
)
ADD_RACK = SchemaOperation(
    operation_type=SchemaOperationType.ELEMENT_ADD,
    kind=TestKind.DEVICE,
    section=SchemaOperationSection.RELATIONSHIPS,
    element_name="rack",
    value={"name": "rack", "peer": "TestingRack", "cardinality": "one", "optional": True},
)
LABELLED_KIND = "TestingLabelled"
WIDGET_KIND = "TestingWidget"
REMOVE_LABELLED = SchemaOperation(
    operation_type=SchemaOperationType.NODE_REMOVE, kind=LABELLED_KIND, node_type=SchemaOperationNodeType.GENERIC
)
REMOVE_WIDGET = SchemaOperation(
    operation_type=SchemaOperationType.NODE_REMOVE, kind=WIDGET_KIND, node_type=SchemaOperationNodeType.NODE
)


def device_attribute_names(schema: SchemaBranch) -> list[str]:
    return sorted(attribute.name for attribute in schema.get(name=TestKind.DEVICE, duplicate=False).attributes)


@dataclass
class StagedBranch:
    """A provider of the staged schema of the branch, with the doubles that it reads and its cache."""

    provider: StagedSchemaProvider
    branch: Branch
    branch_schema: SchemaBranch
    versions: FixedStagedSchemaVersionReader
    schema_changes: FixedStagedSchemaChangeReader
    cache: StagedSchemaCache
    journal: list[str]
    """The reads of the schema reader, in their order."""

    def stage(self, schema_change_id: str, operations: Sequence[SchemaOperation]) -> None:
        """Make the operations the staged schema change of the branch, as the database would hold it."""
        self.schema_changes.staged[BRANCH_NAME] = build_staged(schema_change_id=schema_change_id, operations=operations)
        self.versions.versions[BRANCH_NAME] = replace(
            self.versions.versions[BRANCH_NAME], schema_change_id=schema_change_id
        )


@pytest.fixture
def staged_branch(equivalence_base_schema: SchemaBranch) -> StagedBranch:
    """A branch with no staged schema change, whose schema and that of the default branch are the base schema."""
    return build_staged_branch(schema=equivalence_base_schema)


@pytest.fixture(scope="module")
def labelled_widget_schema() -> SchemaBranch:
    """The base schema with a stored generic that a stored node inherits from and that no relationship names."""
    return build_processed_schema(
        [
            SchemaRoot(**internal_schema),
            build_core_generics_schema_root(),
            build_base_schema_root(),
            SchemaRoot(
                generics=[
                    {
                        "name": "Labelled",
                        "namespace": "Testing",
                        "attributes": [{"name": "note", "kind": "Text", "optional": True}],
                    }
                ],
                nodes=[
                    {
                        "name": "Widget",
                        "namespace": "Testing",
                        "inherit_from": [LABELLED_KIND],
                        "attributes": [{"name": "name", "kind": "Text", "unique": True}],
                    }
                ],
            ),
        ]
    )


def build_provider(
    *,
    schema: SchemaBranch,
    versions: StagedSchemaVersionReader,
    schema_changes: StagedSchemaChangeReader,
    cache: StagedSchemaCache,
    journal: list[str],
) -> StagedSchemaProvider:
    """Return a provider whose branch and default branch both hold `schema`, with the hashes of this module."""
    return StagedSchemaProvider(
        versions=versions,
        gate=build_running_apply_gate(schema_changes=schema_changes),
        schema_reader=FixedBranchSchemaReader(
            states={
                BRANCH_NAME: BranchSchemaState(
                    branch=Branch(name=BRANCH_NAME, is_default=False), schema=schema, schema_hash=BRANCH_SCHEMA_HASH
                ),
                DEFAULT_BRANCH_NAME: BranchSchemaState(
                    branch=Branch(name=DEFAULT_BRANCH_NAME, is_default=True),
                    schema=schema,
                    schema_hash=DEFAULT_BRANCH_SCHEMA_HASH,
                ),
            },
            journal=journal,
        ),
        operation_checker=StagedOperationChecker(applier=SchemaChangeApplier(processor=SavedSchemaProcessor())),
        cache=cache,
        default_branch_name=DEFAULT_BRANCH_NAME,
    )


def build_running_apply_gate(schema_changes: StagedSchemaChangeReader) -> StagedApplyGate:
    """Return a gate for which a staged schema change that records an apply is one whose apply runs."""
    return StagedApplyGate(
        schema_changes=schema_changes,
        apply_state_reader=FixedApplyStateReader(state=StagedApplyState.RUNNING),
        clock=SteppingClock(start=APPLY_STARTED_AT, step_seconds=0),
    )


def build_staged_branch(schema: SchemaBranch) -> StagedBranch:
    """Return a provider of the staged schema of a branch with no staged schema change, whose schema and that of the default branch are `schema`."""
    versions = FixedStagedSchemaVersionReader(
        versions={
            BRANCH_NAME: StagedSchemaVersion(
                schema_hash=BRANCH_SCHEMA_HASH,
                default_branch_schema_hash=DEFAULT_BRANCH_SCHEMA_HASH,
                schema_change_id=None,
            )
        }
    )
    schema_changes = FixedStagedSchemaChangeReader(staged={})
    cache = StagedSchemaCache()
    journal: list[str] = []
    return StagedBranch(
        provider=build_provider(
            schema=schema, versions=versions, schema_changes=schema_changes, cache=cache, journal=journal
        ),
        branch=Branch(name=BRANCH_NAME, is_default=False),
        branch_schema=schema,
        versions=versions,
        schema_changes=schema_changes,
        cache=cache,
        journal=journal,
    )


def version_of(schema_change_id: str | None) -> StagedSchemaVersion:
    return StagedSchemaVersion(
        schema_hash=BRANCH_SCHEMA_HASH,
        default_branch_schema_hash=DEFAULT_BRANCH_SCHEMA_HASH,
        schema_change_id=schema_change_id,
    )


async def test_branch_without_a_staged_schema_change_is_refused(staged_branch: StagedBranch) -> None:
    with pytest.raises(StagedSchemaChangeNotFoundError, match=f"^{re.escape(NOT_FOUND)}$"):
        await staged_branch.provider.get(branch=staged_branch.branch)

    assert staged_branch.cache.get(branch=BRANCH_NAME) is None
    assert staged_branch.versions.default_branches == [DEFAULT_BRANCH_NAME]


async def test_staged_schema_is_stored_with_the_hashes_and_the_staged_schema_change_it_was_built_from(
    staged_branch: StagedBranch,
) -> None:
    staged_branch.stage(schema_change_id=SCHEMA_CHANGE_ID, operations=[ADD_SERIAL])

    staged_schema = await staged_branch.provider.get(branch=staged_branch.branch)

    assert device_attribute_names(staged_schema) == sorted(
        [*device_attribute_names(staged_branch.branch_schema), "serial"]
    )
    assert staged_branch.cache.get(branch=BRANCH_NAME) == StagedSchemaEntry(
        schema_hash=BRANCH_SCHEMA_HASH,
        default_branch_schema_hash=DEFAULT_BRANCH_SCHEMA_HASH,
        schema_change_id=SCHEMA_CHANGE_ID,
        schema=staged_schema,
    )


async def test_staged_schema_keeps_in_its_node_cache_only_the_node_schemas_of_its_kinds(
    staged_branch: StagedBranch,
) -> None:
    staged_branch.stage(schema_change_id=SCHEMA_CHANGE_ID, operations=[ADD_SERIAL])
    device_hash_before = staged_branch.branch_schema.nodes[TestKind.DEVICE]

    staged_schema = await staged_branch.provider.get(branch=staged_branch.branch)

    used_hashes = {
        *staged_schema.nodes.values(),
        *staged_schema.generics.values(),
        *staged_schema.profiles.values(),
        *staged_schema.templates.values(),
    }
    assert set(staged_schema._cache) == used_hashes
    assert device_hash_before not in used_hashes
    assert device_hash_before in staged_branch.branch_schema._cache
    assert sorted(staged_schema.all_names) == sorted(staged_branch.branch_schema.all_names)


async def test_second_read_with_the_same_hashes_and_staged_schema_change_returns_the_cached_schema(
    staged_branch: StagedBranch,
) -> None:
    staged_branch.stage(schema_change_id=SCHEMA_CHANGE_ID, operations=[ADD_SERIAL])
    first = await staged_branch.provider.get(branch=staged_branch.branch)

    second = await staged_branch.provider.get(branch=staged_branch.branch)

    assert second is first


async def test_replaced_staged_schema_change_builds_the_schema_again(staged_branch: StagedBranch) -> None:
    staged_branch.stage(schema_change_id=SCHEMA_CHANGE_ID, operations=[ADD_SERIAL])
    before = await staged_branch.provider.get(branch=staged_branch.branch)
    staged_branch.stage(schema_change_id=REPLACEMENT_SCHEMA_CHANGE_ID, operations=[ADD_ASSET_TAG])

    staged_schema = await staged_branch.provider.get(branch=staged_branch.branch)

    assert staged_schema is not before
    assert device_attribute_names(staged_schema) == sorted(
        [*device_attribute_names(staged_branch.branch_schema), "asset_tag"]
    )
    entry = staged_branch.cache.get(branch=BRANCH_NAME)
    assert entry is not None
    assert (entry.schema, entry.schema_change_id) == (staged_schema, REPLACEMENT_SCHEMA_CHANGE_ID)


async def test_changed_schema_of_the_default_branch_builds_the_schema_again(staged_branch: StagedBranch) -> None:
    staged_branch.stage(schema_change_id=SCHEMA_CHANGE_ID, operations=[ADD_SERIAL])
    before = await staged_branch.provider.get(branch=staged_branch.branch)
    staged_branch.versions.versions[BRANCH_NAME] = replace(
        staged_branch.versions.versions[BRANCH_NAME], default_branch_schema_hash=CHANGED_DEFAULT_BRANCH_SCHEMA_HASH
    )
    reader = staged_branch.provider.schema_reader
    assert isinstance(reader, FixedBranchSchemaReader)
    reader.states[DEFAULT_BRANCH_NAME] = replace(
        reader.states[DEFAULT_BRANCH_NAME], schema_hash=CHANGED_DEFAULT_BRANCH_SCHEMA_HASH
    )

    staged_schema = await staged_branch.provider.get(branch=staged_branch.branch)

    assert staged_schema is not before
    entry = staged_branch.cache.get(branch=BRANCH_NAME)
    assert entry is not None
    assert (entry.schema, entry.default_branch_schema_hash) == (staged_schema, CHANGED_DEFAULT_BRANCH_SCHEMA_HASH)


async def test_changed_schema_of_the_branch_builds_the_schema_again(staged_branch: StagedBranch) -> None:
    staged_branch.stage(schema_change_id=SCHEMA_CHANGE_ID, operations=[ADD_SERIAL])
    before = await staged_branch.provider.get(branch=staged_branch.branch)
    staged_branch.versions.versions[BRANCH_NAME] = replace(
        staged_branch.versions.versions[BRANCH_NAME], schema_hash=CHANGED_BRANCH_SCHEMA_HASH
    )
    reader = staged_branch.provider.schema_reader
    assert isinstance(reader, FixedBranchSchemaReader)
    reader.states[BRANCH_NAME] = replace(reader.states[BRANCH_NAME], schema_hash=CHANGED_BRANCH_SCHEMA_HASH)

    staged_schema = await staged_branch.provider.get(branch=staged_branch.branch)

    assert staged_schema is not before
    entry = staged_branch.cache.get(branch=BRANCH_NAME)
    assert entry is not None
    assert (entry.schema, entry.schema_hash) == (staged_schema, CHANGED_BRANCH_SCHEMA_HASH)


async def test_staged_schema_change_that_is_no_longer_staged_is_refused_and_drops_the_entry(
    staged_branch: StagedBranch,
) -> None:
    staged_branch.stage(schema_change_id=SCHEMA_CHANGE_ID, operations=[ADD_SERIAL])
    await staged_branch.provider.get(branch=staged_branch.branch)
    staged_branch.versions.versions[BRANCH_NAME] = version_of(schema_change_id=None)

    with pytest.raises(StagedSchemaChangeNotFoundError, match=f"^{re.escape(NOT_FOUND)}$"):
        await staged_branch.provider.get(branch=staged_branch.branch)

    assert staged_branch.cache.get(branch=BRANCH_NAME) is None


async def test_branch_that_the_database_no_longer_holds_is_refused_and_drops_the_entry(
    staged_branch: StagedBranch,
) -> None:
    staged_branch.stage(schema_change_id=SCHEMA_CHANGE_ID, operations=[ADD_SERIAL])
    await staged_branch.provider.get(branch=staged_branch.branch)
    del staged_branch.versions.versions[BRANCH_NAME]

    with pytest.raises(BranchNotFoundError, match=rf"^Branch: {BRANCH_NAME} not found\.$"):
        await staged_branch.provider.get(branch=staged_branch.branch)

    assert staged_branch.cache.get(branch=BRANCH_NAME) is None


async def test_branch_deleted_before_its_schema_is_read_is_refused_and_drops_the_entry(
    staged_branch: StagedBranch,
) -> None:
    staged_branch.stage(schema_change_id=SCHEMA_CHANGE_ID, operations=[ADD_SERIAL])
    await staged_branch.provider.get(branch=staged_branch.branch)
    staged_branch.versions.versions[BRANCH_NAME] = replace(
        staged_branch.versions.versions[BRANCH_NAME], schema_hash="changed-schema-hash"
    )
    provider = StagedSchemaProvider(
        versions=staged_branch.versions,
        gate=build_running_apply_gate(schema_changes=staged_branch.schema_changes),
        schema_reader=FixedBranchSchemaReader(
            states={}, journal=staged_branch.journal, error=BranchNotFoundError(identifier=BRANCH_NAME)
        ),
        operation_checker=StagedOperationChecker(applier=SchemaChangeApplier(processor=SavedSchemaProcessor())),
        cache=staged_branch.cache,
        default_branch_name=DEFAULT_BRANCH_NAME,
    )

    with pytest.raises(BranchNotFoundError, match=rf"^Branch: {BRANCH_NAME} not found\.$"):
        await provider.get(branch=staged_branch.branch)

    assert staged_branch.cache.get(branch=BRANCH_NAME) is None


async def test_staged_schema_change_whose_apply_saved_the_schema_of_the_branch_is_refused_while_the_apply_runs(
    staged_branch: StagedBranch,
) -> None:
    staged_branch.stage(schema_change_id=SCHEMA_CHANGE_ID, operations=[ADD_SERIAL])
    await staged_branch.provider.get(branch=staged_branch.branch)
    staged_branch.schema_changes.staged[BRANCH_NAME] = build_staged(
        schema_change_id=SCHEMA_CHANGE_ID, operations=[ADD_SERIAL], running_apply_started_at=APPLY_STARTED_AT
    )
    staged_branch.versions.versions[BRANCH_NAME] = replace(
        staged_branch.versions.versions[BRANCH_NAME], schema_hash=CHANGED_BRANCH_SCHEMA_HASH
    )

    with pytest.raises(StagedSchemaChangeApplyUnfinishedError, match=f"^{re.escape(APPLY_RUNNING)}$"):
        await staged_branch.provider.get(branch=staged_branch.branch)


async def test_staged_schema_change_that_ends_between_the_two_reads_is_refused_and_drops_the_entry(
    staged_branch: StagedBranch,
) -> None:
    staged_branch.stage(schema_change_id=SCHEMA_CHANGE_ID, operations=[ADD_SERIAL])
    await staged_branch.provider.get(branch=staged_branch.branch)
    staged_branch.versions.versions[BRANCH_NAME] = version_of(schema_change_id=REPLACEMENT_SCHEMA_CHANGE_ID)
    del staged_branch.schema_changes.staged[BRANCH_NAME]

    with pytest.raises(StagedSchemaChangeNotFoundError, match=f"^{re.escape(NOT_FOUND)}$"):
        await staged_branch.provider.get(branch=staged_branch.branch)

    assert staged_branch.cache.get(branch=BRANCH_NAME) is None
    assert staged_branch.journal == [READ_SCHEMA, READ_SCHEMA]


async def test_staged_schema_of_the_default_branch_reads_its_schema_once(equivalence_base_schema: SchemaBranch) -> None:
    cache = StagedSchemaCache()
    journal: list[str] = []
    provider = build_provider(
        schema=equivalence_base_schema,
        versions=FixedStagedSchemaVersionReader(
            versions={
                DEFAULT_BRANCH_NAME: StagedSchemaVersion(
                    schema_hash=DEFAULT_BRANCH_SCHEMA_HASH,
                    default_branch_schema_hash=DEFAULT_BRANCH_SCHEMA_HASH,
                    schema_change_id=SCHEMA_CHANGE_ID,
                )
            }
        ),
        schema_changes=FixedStagedSchemaChangeReader(
            staged={DEFAULT_BRANCH_NAME: build_staged(schema_change_id=SCHEMA_CHANGE_ID, operations=[ADD_SERIAL])}
        ),
        cache=cache,
        journal=journal,
    )

    staged_schema = await provider.get(branch=Branch(name=DEFAULT_BRANCH_NAME, is_default=True))

    assert device_attribute_names(staged_schema) == sorted([*device_attribute_names(equivalence_base_schema), "serial"])
    assert journal == [READ_SCHEMA]
    assert cache.get(branch=DEFAULT_BRANCH_NAME) == StagedSchemaEntry(
        schema_hash=DEFAULT_BRANCH_SCHEMA_HASH,
        default_branch_schema_hash=DEFAULT_BRANCH_SCHEMA_HASH,
        schema_change_id=SCHEMA_CHANGE_ID,
        schema=staged_schema,
    )


async def test_refused_staged_schema_change_that_is_no_longer_staged_is_refused_as_not_found(
    equivalence_base_schema: SchemaBranch,
) -> None:
    cache = StagedSchemaCache()
    provider = build_provider(
        schema=equivalence_base_schema,
        versions=SequencedStagedSchemaVersionReader(
            sequence=[version_of(schema_change_id=SCHEMA_CHANGE_ID), version_of(schema_change_id=None)]
        ),
        schema_changes=FixedStagedSchemaChangeReader(
            staged={BRANCH_NAME: build_staged(schema_change_id=SCHEMA_CHANGE_ID, operations=[REMOVE_MISSING])}
        ),
        cache=cache,
        journal=[],
    )

    with pytest.raises(StagedSchemaChangeNotFoundError, match=f"^{re.escape(NOT_FOUND)}$"):
        await provider.get(branch=Branch(name=BRANCH_NAME, is_default=False))

    assert cache.get(branch=BRANCH_NAME) is None


async def test_refused_staged_schema_change_that_a_staging_replaced_builds_the_replacement(
    equivalence_base_schema: SchemaBranch,
) -> None:
    cache = StagedSchemaCache()
    provider = build_provider(
        schema=equivalence_base_schema,
        versions=SequencedStagedSchemaVersionReader(
            sequence=[
                version_of(schema_change_id=SCHEMA_CHANGE_ID),
                version_of(schema_change_id=REPLACEMENT_SCHEMA_CHANGE_ID),
            ]
        ),
        schema_changes=SequencedStagedSchemaChangeReader(
            sequence=[
                build_staged(schema_change_id=SCHEMA_CHANGE_ID, operations=[REMOVE_MISSING]),
                build_staged(schema_change_id=REPLACEMENT_SCHEMA_CHANGE_ID, operations=[ADD_SERIAL]),
            ]
        ),
        cache=cache,
        journal=[],
    )

    staged_schema = await provider.get(branch=Branch(name=BRANCH_NAME, is_default=False))

    assert device_attribute_names(staged_schema) == sorted([*device_attribute_names(equivalence_base_schema), "serial"])
    entry = cache.get(branch=BRANCH_NAME)
    assert entry is not None
    assert (entry.schema, entry.schema_change_id) == (staged_schema, REPLACEMENT_SCHEMA_CHANGE_ID)


async def test_refused_staged_schema_change_whose_apply_started_during_the_build_is_refused_and_not_stored(
    equivalence_base_schema: SchemaBranch,
) -> None:
    cache = StagedSchemaCache()
    provider = build_provider(
        schema=equivalence_base_schema,
        versions=FixedStagedSchemaVersionReader(versions={BRANCH_NAME: version_of(schema_change_id=SCHEMA_CHANGE_ID)}),
        schema_changes=SequencedStagedSchemaChangeReader(
            sequence=[
                build_staged(schema_change_id=SCHEMA_CHANGE_ID, operations=[REMOVE_MISSING]),
                build_staged(
                    schema_change_id=SCHEMA_CHANGE_ID,
                    operations=[REMOVE_MISSING],
                    running_apply_started_at=APPLY_STARTED_AT,
                ),
            ]
        ),
        cache=cache,
        journal=[],
    )

    with pytest.raises(StagedSchemaChangeApplyUnfinishedError, match=f"^{re.escape(APPLY_RUNNING)}$"):
        await provider.get(branch=Branch(name=BRANCH_NAME, is_default=False))

    assert cache.get(branch=BRANCH_NAME) is None


async def test_removed_stored_kinds_are_left_out_of_the_staged_schema(labelled_widget_schema: SchemaBranch) -> None:
    staged_branch = build_staged_branch(schema=labelled_widget_schema)
    staged_branch.stage(schema_change_id=SCHEMA_CHANGE_ID, operations=[REMOVE_WIDGET, REMOVE_LABELLED])

    staged_schema = await staged_branch.provider.get(branch=staged_branch.branch)

    assert sorted(set(labelled_widget_schema.all_names) - set(staged_schema.all_names)) == [
        "ProfileTestingLabelled",
        "ProfileTestingWidget",
        LABELLED_KIND,
        WIDGET_KIND,
    ]
    assert sorted(set(staged_schema.all_names) - set(labelled_widget_schema.all_names)) == []


async def test_operation_that_no_longer_fits_is_refused_with_the_operation_and_stores_the_refusal(
    staged_branch: StagedBranch,
) -> None:
    staged_branch.stage(schema_change_id=SCHEMA_CHANGE_ID, operations=[ADD_SERIAL])
    await staged_branch.provider.get(branch=staged_branch.branch)
    staged_branch.stage(schema_change_id=REPLACEMENT_SCHEMA_CHANGE_ID, operations=[ADD_ASSET_TAG, REMOVE_MISSING])

    with pytest.raises(StagedSchemaChangeInvalidError) as raised:
        await staged_branch.provider.get(branch=staged_branch.branch)

    assert raised.value.message == (
        f"The operation at position 1 of the schema change staged on branch '{BRANCH_NAME}' no longer fits the "
        f"schema of the branch (element_removed). {NEXT_STEP}"
    )
    assert raised.value.invalid_operations == (
        StagedOperationProblem(
            position=1, reason=SchemaChangeInvalidOperationReason.ELEMENT_REMOVED, current_value=None
        ),
    )
    assert raised.value.schema_error is None
    assert staged_branch.cache.get(branch=BRANCH_NAME) == StagedSchemaRefusal(
        schema_hash=BRANCH_SCHEMA_HASH,
        default_branch_schema_hash=DEFAULT_BRANCH_SCHEMA_HASH,
        schema_change_id=REPLACEMENT_SCHEMA_CHANGE_ID,
        invalid_operations=raised.value.invalid_operations,
        schema_error=None,
    )


async def test_second_read_of_a_refused_staged_schema_change_raises_the_cached_refusal(
    staged_branch: StagedBranch,
) -> None:
    staged_branch.stage(schema_change_id=SCHEMA_CHANGE_ID, operations=[ADD_ASSET_TAG, REMOVE_MISSING])
    with pytest.raises(StagedSchemaChangeInvalidError) as first:
        await staged_branch.provider.get(branch=staged_branch.branch)
    reads_after_first = list(staged_branch.journal)

    with pytest.raises(StagedSchemaChangeInvalidError) as second:
        await staged_branch.provider.get(branch=staged_branch.branch)

    assert second.value is not first.value
    assert (second.value.message, second.value.invalid_operations) == (
        first.value.message,
        first.value.invalid_operations,
    )
    assert staged_branch.journal == reads_after_first == [READ_SCHEMA, READ_SCHEMA]


@dataclass(frozen=True)
class SchemaErrorCase:
    name: str
    is_labelled_widget_schema: bool
    """Whether the branch holds the schema with the generic that no relationship names, instead of the base schema."""

    operations: tuple[SchemaOperation, ...]
    schema_error: str


SCHEMA_ERROR_CASES = [
    SchemaErrorCase(
        name="relationship_to_a_kind_the_schema_does_not_have",
        is_labelled_widget_schema=False,
        operations=(ADD_RACK,),
        schema_error="Unable to find the schema 'TestingRack' in the registry",
    ),
    SchemaErrorCase(
        name="removal_of_a_stored_generic_that_a_stored_node_inherits_from",
        is_labelled_widget_schema=True,
        operations=(REMOVE_LABELLED,),
        schema_error=f"TestingWidget Unable to find the generic {LABELLED_KIND}",
    ),
]


@pytest.mark.parametrize("case", SCHEMA_ERROR_CASES, ids=lambda case: case.name)
async def test_operations_that_produce_a_schema_that_is_not_valid_are_refused_with_the_error_and_store_the_refusal(
    equivalence_base_schema: SchemaBranch, labelled_widget_schema: SchemaBranch, case: SchemaErrorCase
) -> None:
    staged_branch = build_staged_branch(
        schema=labelled_widget_schema if case.is_labelled_widget_schema else equivalence_base_schema
    )
    staged_branch.stage(schema_change_id=SCHEMA_CHANGE_ID, operations=[ADD_SERIAL])
    await staged_branch.provider.get(branch=staged_branch.branch)
    staged_branch.stage(schema_change_id=REPLACEMENT_SCHEMA_CHANGE_ID, operations=case.operations)

    with pytest.raises(StagedSchemaChangeInvalidError) as raised:
        await staged_branch.provider.get(branch=staged_branch.branch)

    assert raised.value.message == (
        f"The schema change staged on branch '{BRANCH_NAME}' would produce a schema that is not valid: "
        f"{case.schema_error}. {NEXT_STEP}"
    )
    assert (raised.value.invalid_operations, raised.value.schema_error) == ((), case.schema_error)
    assert staged_branch.cache.get(branch=BRANCH_NAME) == StagedSchemaRefusal(
        schema_hash=BRANCH_SCHEMA_HASH,
        default_branch_schema_hash=DEFAULT_BRANCH_SCHEMA_HASH,
        schema_change_id=REPLACEMENT_SCHEMA_CHANGE_ID,
        invalid_operations=(),
        schema_error=case.schema_error,
    )
