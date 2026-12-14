"""A process builds the schema that the staged schema change of a branch would produce again only when an input changed."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import pytest

from infrahub.core.branch import Branch
from infrahub.core.schema import SchemaRoot, internal_schema
from infrahub.core.schema_change.applier import SchemaChangeApplier
from infrahub.core.schema_change.enums import (
    SchemaChangeInvalidOperationReason,
    SchemaChangeSource,
    SchemaChangeStatus,
    SchemaOperationNodeType,
    SchemaOperationSection,
    SchemaOperationType,
)
from infrahub.core.schema_change.models import SchemaChange, StagedOperationProblem
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.schema_change.repository import StagedSchemaChangeState, StagedSchemaVersion
from infrahub.core.schema_change.schema_processor import SavedSchemaProcessor
from infrahub.core.schema_change.staging.branch_schema_reader import BranchSchemaState
from infrahub.core.schema_change.staging.operation_checker import StagedOperationChecker
from infrahub.core.schema_change.staging.staged_schema import StagedSchemaProvider
from infrahub.core.schema_change.staging.staged_schema_cache import StagedSchemaCache, StagedSchemaEntry
from infrahub.exceptions import StagedSchemaChangeInvalidError, StagedSchemaChangeNotFoundError
from tests.constants import TestKind
from tests.unit.core.schema_change.helpers import (
    build_base_schema_root,
    build_core_generics_schema_root,
    build_processed_schema,
)
from tests.unit.core.schema_change.staging.helpers import (
    FixedBranchReader,
    FixedBranchSchemaReader,
    FixedStagedSchemaChangeReader,
    FixedStagedSchemaVersionReader,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.schema.schema_branch import SchemaBranch

DEFAULT_BRANCH_NAME = "main"
BRANCH_NAME = "device-serials"
BRANCH_SCHEMA_HASH = "8f2b6d0c41a9e7355be1c0d47a96f213"
DEFAULT_BRANCH_SCHEMA_HASH = "1c7e9a03d5b84f62a0e3b9d81f47c256"
CHANGED_DEFAULT_BRANCH_SCHEMA_HASH = "b5d1e07c9a3f42c68e0d7a19f3c2b864"
SCHEMA_CHANGE_ID = "18a2cd60-2222-4a6b-9c3d-2e4f6a8b0c1d"
REPLACEMENT_SCHEMA_CHANGE_ID = "2a6c9e14-3333-4b7d-8f20-5c1e3a7b9d42"
STAGED_AT = "2026-03-02T09:00:00.000000Z"
USER_ID = "a1b2c3d4-0000-4000-8000-000000000001"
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
REMOVE_LABELLED = SchemaOperation(
    operation_type=SchemaOperationType.NODE_REMOVE, kind=LABELLED_KIND, node_type=SchemaOperationNodeType.GENERIC
)


def build_staged(schema_change_id: str, operations: Sequence[SchemaOperation]) -> StagedSchemaChangeState:
    return StagedSchemaChangeState(
        schema_change=SchemaChange(
            uuid=schema_change_id,
            branch=BRANCH_NAME,
            status=SchemaChangeStatus.STAGED,
            source=SchemaChangeSource.USER,
            summary="Add attributes to the device",
            format_version=1,
            created_at=STAGED_AT,
            created_by=USER_ID,
            updated_at=STAGED_AT,
            updated_by=USER_ID,
        ),
        operations=tuple(operations),
        running_apply_started_at=None,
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

    def stage(self, schema_change_id: str, operations: Sequence[SchemaOperation]) -> None:
        """Make the operations the staged schema change of the branch, as the database would hold it."""
        self.schema_changes.staged[BRANCH_NAME] = build_staged(schema_change_id=schema_change_id, operations=operations)
        self.versions.versions[BRANCH_NAME] = replace(
            self.versions.versions[BRANCH_NAME], schema_change_id=schema_change_id
        )

    def another_process(self) -> StagedBranch:
        """Return a provider of a second process, which reads the same database with a cache of its own."""
        cache = StagedSchemaCache()
        return replace(self, provider=build_provider(staged_branch=self, cache=cache), cache=cache)


def build_provider(staged_branch: StagedBranch, cache: StagedSchemaCache) -> StagedSchemaProvider:
    return StagedSchemaProvider(
        versions=staged_branch.versions,
        schema_changes=staged_branch.schema_changes,
        branch_reader=staged_branch.provider.branch_reader,
        schema_reader=staged_branch.provider.schema_reader,
        operation_checker=StagedOperationChecker(applier=SchemaChangeApplier(processor=SavedSchemaProcessor())),
        cache=cache,
        default_branch_name=DEFAULT_BRANCH_NAME,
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


def build_staged_branch(schema: SchemaBranch) -> StagedBranch:
    """Return a provider of the staged schema of a branch with no staged schema change, whose schema and that of the default branch are `schema`."""
    branch = Branch(name=BRANCH_NAME, is_default=False)
    default_branch = Branch(name=DEFAULT_BRANCH_NAME, is_default=True)
    journal: list[str] = []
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
    provider = StagedSchemaProvider(
        versions=versions,
        schema_changes=schema_changes,
        branch_reader=FixedBranchReader(branches=[branch, default_branch], journal=journal),
        schema_reader=FixedBranchSchemaReader(
            states={
                BRANCH_NAME: BranchSchemaState(schema=schema, schema_hash=BRANCH_SCHEMA_HASH),
                DEFAULT_BRANCH_NAME: BranchSchemaState(schema=schema, schema_hash=DEFAULT_BRANCH_SCHEMA_HASH),
            },
            journal=journal,
        ),
        operation_checker=StagedOperationChecker(applier=SchemaChangeApplier(processor=SavedSchemaProcessor())),
        cache=cache,
        default_branch_name=DEFAULT_BRANCH_NAME,
    )
    return StagedBranch(
        provider=provider,
        branch=branch,
        branch_schema=schema,
        versions=versions,
        schema_changes=schema_changes,
        cache=cache,
    )


async def test_branch_without_a_staged_schema_change_is_refused(staged_branch: StagedBranch) -> None:
    with pytest.raises(
        StagedSchemaChangeNotFoundError, match=rf"^No schema change is staged on branch '{BRANCH_NAME}'\.$"
    ):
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


async def test_two_processes_each_return_the_new_schema_after_a_replacement_through_the_other(
    staged_branch: StagedBranch,
) -> None:
    second = staged_branch.another_process()
    staged_branch.stage(schema_change_id=SCHEMA_CHANGE_ID, operations=[ADD_SERIAL])
    await staged_branch.provider.get(branch=staged_branch.branch)
    await second.provider.get(branch=staged_branch.branch)

    staged_branch.stage(schema_change_id=REPLACEMENT_SCHEMA_CHANGE_ID, operations=[ADD_ASSET_TAG])
    staged_branch.cache.clear(branch=BRANCH_NAME)
    assert device_attribute_names(await second.provider.get(branch=staged_branch.branch)) == sorted(
        [*device_attribute_names(staged_branch.branch_schema), "asset_tag"]
    )

    staged_branch.stage(schema_change_id=SCHEMA_CHANGE_ID, operations=[ADD_SERIAL])
    second.cache.clear(branch=BRANCH_NAME)
    assert device_attribute_names(await staged_branch.provider.get(branch=staged_branch.branch)) == sorted(
        [*device_attribute_names(staged_branch.branch_schema), "serial"]
    )


async def test_operation_that_no_longer_fits_is_refused_with_the_operation_and_keeps_the_earlier_entry(
    staged_branch: StagedBranch,
) -> None:
    staged_branch.stage(schema_change_id=SCHEMA_CHANGE_ID, operations=[ADD_SERIAL])
    await staged_branch.provider.get(branch=staged_branch.branch)
    earlier = staged_branch.cache.get(branch=BRANCH_NAME)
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
    assert earlier is not None
    assert staged_branch.cache.get(branch=BRANCH_NAME) is earlier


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
async def test_operations_that_produce_a_schema_that_is_not_valid_are_refused_with_the_error_and_keep_the_earlier_entry(
    equivalence_base_schema: SchemaBranch, labelled_widget_schema: SchemaBranch, case: SchemaErrorCase
) -> None:
    staged_branch = build_staged_branch(
        schema=labelled_widget_schema if case.is_labelled_widget_schema else equivalence_base_schema
    )
    staged_branch.stage(schema_change_id=SCHEMA_CHANGE_ID, operations=[ADD_SERIAL])
    await staged_branch.provider.get(branch=staged_branch.branch)
    earlier = staged_branch.cache.get(branch=BRANCH_NAME)
    staged_branch.stage(schema_change_id=REPLACEMENT_SCHEMA_CHANGE_ID, operations=case.operations)

    with pytest.raises(StagedSchemaChangeInvalidError) as raised:
        await staged_branch.provider.get(branch=staged_branch.branch)

    assert raised.value.message == (
        f"The schema change staged on branch '{BRANCH_NAME}' would produce a schema that is not valid: "
        f"{case.schema_error}. {NEXT_STEP}"
    )
    assert (raised.value.invalid_operations, raised.value.schema_error) == ((), case.schema_error)
    assert earlier is not None
    assert staged_branch.cache.get(branch=BRANCH_NAME) is earlier
