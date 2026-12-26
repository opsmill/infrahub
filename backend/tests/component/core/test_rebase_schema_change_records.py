"""What the rebase of a branch leaves of its stored schema changes.

Each test rebases a branch of its own after the same schema of the default branch, stored whole in the database; the
last test of a class then changes that schema.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.cli.db import trigger_rebase_branches
from infrahub.context import InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.branch.tasks import rebase_branch
from infrahub.core.graph import GRAPH_VERSION
from infrahub.core.initialization import create_branch
from infrahub.core.registry import registry
from infrahub.core.schema.constants import INTERNAL_SCHEMA_NODE_KINDS
from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationStatus,
    SchemaChangeEdgeType,
    SchemaChangeRecordLabel,
    SchemaChangeSource,
    SchemaOperationSection,
    SchemaOperationType,
)
from infrahub.core.schema_change.factory import build_rebase_application_repository, build_schema_change_repository
from infrahub.core.schema_change.repository import AppliedSchemaChangeRange
from infrahub.database.validation import verify_graph
from infrahub.workers.dependencies import build_database, get_cache
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.component import build_command_heartbeat, override_worker_component
from tests.helpers.dependency_override import override_dependency
from tests.helpers.schema_change import read_branch_schema_change_records
from tests.helpers.schema_load import store_default_branch_schema, widget_file

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.replay.planner import StoredSchemaChange
    from infrahub.database import InfrahubDatabase
    from tests.adapters.cache import MemoryCache
    from tests.adapters.workflow import WorkflowRecorder

WIDGET_KIND = "TestingWidget"
OLDER_GRAPH_VERSION = 84
ATTRIBUTES = SchemaOperationSection.ATTRIBUTES

NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
COLOR: dict[str, Any] = {"name": "color", "kind": "Text", "optional": True}
FINISH: dict[str, Any] = {"name": "finish", "kind": "Text", "optional": True}
WEIGHT: dict[str, Any] = {"name": "weight", "kind": "Number", "optional": True}
SIZE: dict[str, Any] = {"name": "size", "kind": "Text", "optional": True}

SWAP_OF_TWO_ATTRIBUTE_NAMES: list[tuple[str, str]] = [("color", "shade"), ("finish", "color"), ("shade", "finish")]
"""The renames that a branch loads one after the other, so that the attributes `color` and `finish` swap their names."""

REBASE_RESULT = re.compile(r"Rebased branch '([^']+)' \(ID: ([^)]+)\) (\w+)")

OperationTarget = tuple[SchemaOperationType, str, SchemaOperationSection | None, str | None, str | None]


def _with_id(branch: Branch, attribute: dict[str, Any], **changes: str) -> dict[str, Any]:
    """Return the attribute of the widget kind with the ID that the branch holds for it, and with the changes given."""
    widget = registry.schema.get_schema_branch(name=branch.name).get(name=WIDGET_KIND, duplicate=False)
    return {**attribute, "id": widget.get_attribute(name=attribute["name"]).get_id(), **changes}


def _target(operation: SchemaOperation) -> OperationTarget:
    return (
        operation.operation_type,
        operation.kind,
        operation.section,
        operation.element_name,
        operation.property_name,
    )


async def _rename(db: InfrahubDatabase, branch: Branch, name: str, new_name: str) -> None:
    """Load the widget kind on the branch with one of its attributes renamed and the others as the branch holds them."""
    widget = registry.schema.get_schema_branch(name=branch.name).get(name=WIDGET_KIND, duplicate=False)
    attributes = [
        {
            "id": attribute.get_id(),
            "name": new_name if attribute.name == name else attribute.name,
            "kind": attribute.kind,
            "optional": attribute.optional,
            "unique": attribute.unique,
        }
        for attribute in widget.attributes
        if not attribute.inherited
    ]
    assert name in widget.attribute_names
    await load_schema_file(db=db, branch=branch, schema_file=widget_file(attributes))


async def _set_older_graph_version(db: InfrahubDatabase, branch: Branch) -> None:
    branch.graph_version = OLDER_GRAPH_VERSION
    branch.status = BranchStatus.NEED_UPGRADE_REBASE
    await branch.save(db=db)


async def _rebase(db: InfrahubDatabase, default_branch: Branch, branch: Branch, dependency_provider: Provider) -> None:
    context = InfrahubContext.init(
        branch=default_branch, account=AccountSession(account_id=str(uuid4()), auth_type=AuthType.NONE)
    )
    async with override_worker_component(db=db, cache=await get_cache(), dependency_provider=dependency_provider):
        with override_dependency(build_database, lambda singleton=True: db, dependency_provider=dependency_provider):  # noqa: ARG005
            await rebase_branch(branch=branch.name, context=context)


async def _applied_schema_changes(db: InfrahubDatabase, branch: Branch) -> tuple[StoredSchemaChange, ...]:
    applied = await build_schema_change_repository(db=db).list_applied_schema_changes(
        ranges=[AppliedSchemaChangeRange(branch=branch.name)]
    )
    return applied[branch.name].schema_changes


@dataclass(frozen=True)
class StoredBranchRecords:
    labels: list[str]
    """The label of each record of the branch, sorted."""

    parents: dict[str, list[str]]
    """The parent of each schema change of the branch, by the ID of the schema change."""


async def _stored_records(db: InfrahubDatabase, branch: Branch) -> StoredBranchRecords:
    records = await read_branch_schema_change_records(db=db, branch=branch.name)
    return StoredBranchRecords(
        labels=sorted(label for record in records.values() for label in record.labels),
        parents={
            uuid: record.peers(SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_PARENT.value)
            for uuid, record in records.items()
            if record.labels == (SchemaChangeRecordLabel.SCHEMA_CHANGE.value,)
        },
    )


@dataclass(frozen=True)
class DefaultBranchSchema:
    branch: Branch
    schema_change_id: str
    """The one schema change of the default branch, which has the version 1."""


@pytest.fixture(scope="class")
async def default_branch_schema(
    db: InfrahubDatabase,
    default_branch_scope_class: Branch,
    register_core_models_schema_scope_class: SchemaBranch,
) -> DefaultBranchSchema:
    """Store the whole schema of the default branch in the database, as an installed instance holds it, then load the widget kind."""
    default_branch = default_branch_scope_class
    await store_default_branch_schema(db=db, default_branch=default_branch)

    await load_schema_file(db=db, branch=default_branch, schema_file=widget_file([NAME, COLOR, FINISH]))
    [schema_change] = await _applied_schema_changes(db=db, branch=default_branch)
    assert schema_change.version == 1
    return DefaultBranchSchema(branch=default_branch, schema_change_id=schema_change.schema_change_id)


class TestRebaseOfABranchWithAnOlderGraphVersion:
    async def test_rebase_stores_the_rename_before_the_change_of_the_kind_of_the_renamed_attribute(
        self,
        db: InfrahubDatabase,
        default_branch_schema: DefaultBranchSchema,
        dependency_provider: Provider,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        branch = await create_branch(branch_name="renamed-then-retyped", db=db)
        await _rename(db=db, branch=branch, name="color", new_name="paint")
        await load_schema_file(
            db=db,
            branch=branch,
            schema_file=widget_file(
                [
                    _with_id(branch, NAME),
                    _with_id(branch, {**COLOR, "name": "paint"}, kind="TextArea"),
                    _with_id(branch, FINISH),
                ]
            ),
        )
        await _set_older_graph_version(db=db, branch=branch)

        await _rebase(
            db=db, default_branch=default_branch_schema.branch, branch=branch, dependency_provider=dependency_provider
        )

        renames, others = await _applied_schema_changes(db=db, branch=branch)
        assert [(stored.source, stored.version) for stored in (renames, others)] == [
            (SchemaChangeSource.UPGRADE, 2),
            (SchemaChangeSource.UPGRADE, 3),
        ]
        assert [_target(operation) for operation in renames.operations] == [
            (SchemaOperationType.ELEMENT_PROPERTY, WIDGET_KIND, ATTRIBUTES, "color", "name")
        ]
        assert [_target(operation) for operation in others.operations] == [
            (SchemaOperationType.ELEMENT_PROPERTY, WIDGET_KIND, ATTRIBUTES, "paint", "kind")
        ]
        assert await _stored_records(db=db, branch=branch) == StoredBranchRecords(
            labels=["SchemaChange", "SchemaChange", "SchemaChangeOperation", "SchemaChangeOperation"],
            parents={
                renames.schema_change_id: [default_branch_schema.schema_change_id],
                others.schema_change_id: [renames.schema_change_id],
            },
        )
        await verify_graph(db=db, kinds=INTERNAL_SCHEMA_NODE_KINDS)

    async def test_rebase_stores_no_schema_change_for_a_branch_with_the_schema_of_the_default_branch(
        self,
        db: InfrahubDatabase,
        default_branch_schema: DefaultBranchSchema,
        dependency_provider: Provider,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        branch = await create_branch(branch_name="unchanged-schema", db=db)
        await _set_older_graph_version(db=db, branch=branch)

        await _rebase(
            db=db, default_branch=default_branch_schema.branch, branch=branch, dependency_provider=dependency_provider
        )

        assert await _stored_records(db=db, branch=branch) == StoredBranchRecords(labels=[], parents={})
        rebased_branch = await Branch.get_by_name(db=db, name=branch.name)
        assert (rebased_branch.status, rebased_branch.graph_version) == (
            BranchStatus.OPEN,
            GRAPH_VERSION,
        )

    async def test_upgrade_reports_a_branch_whose_schema_changes_cannot_be_built_as_failed_and_rebases_the_next_branch(
        self,
        db: InfrahubDatabase,
        default_branch_schema: DefaultBranchSchema,
        dependency_provider: Provider,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        refused = await create_branch(branch_name="upgrade-refused", db=db)
        for name, new_name in SWAP_OF_TWO_ATTRIBUTE_NAMES:
            await _rename(db=db, branch=refused, name=name, new_name=new_name)
        rebased = await create_branch(branch_name="upgrade-rebased", db=db)
        await load_schema_file(
            db=db,
            branch=rebased,
            schema_file=widget_file(
                [_with_id(rebased, NAME), _with_id(rebased, COLOR), _with_id(rebased, FINISH), WEIGHT]
            ),
        )
        for branch in (refused, rebased):
            await _set_older_graph_version(db=db, branch=branch)
        refused_records_before = await read_branch_schema_change_records(db=db, branch=refused.name)
        capsys.readouterr()

        with override_dependency(build_database, lambda singleton=True: db, dependency_provider=dependency_provider):  # noqa: ARG005
            await trigger_rebase_branches(
                db=db, branches=[refused, rebased], heartbeat=build_command_heartbeat(cache=memory_cache)
            )

        report = " ".join(capsys.readouterr().out.split())
        assert REBASE_RESULT.findall(report) == [
            ("upgrade-refused", str(refused.uuid), "FAILED"),
            ("upgrade-rebased", str(rebased.uuid), "SUCCESS"),
        ]
        refused_branch, rebased_branch = [
            await Branch.get_by_name(db=db, name=name) for name in (refused.name, rebased.name)
        ]
        assert (refused_branch.status, refused_branch.graph_version, refused_branch.branched_from) == (
            BranchStatus.NEED_UPGRADE_REBASE,
            OLDER_GRAPH_VERSION,
            refused.branched_from,
        )
        application = await build_rebase_application_repository(db=db).get_latest_merge_application(branch=refused.name)
        assert application is not None
        assert (application.application.status, application.application.error) == (
            SchemaChangeApplicationStatus.ROLLED_BACK,
            "Failed to rebase branch 'upgrade-refused'. The schema changes of the branch upgrade-refused could not be "
            "built from its schema during its rebase: The branch renamed the attributes 'color', 'finish' of "
            "'TestingWidget' so that one of them took the name that another one had. The rebase was rolled back and "
            "the branch is unchanged. Make the branch's changes again on a new branch, and make each change that "
            "reuses a name in a separate schema load.",
        )
        refused_records = await read_branch_schema_change_records(db=db, branch=refused.name)
        records_of_the_rebase = {
            uuid: record for uuid, record in refused_records.items() if uuid not in refused_records_before
        }
        assert Counter(record.label for record in records_of_the_rebase.values()) == {
            SchemaChangeRecordLabel.APPLICATION.value: 1,
            SchemaChangeRecordLabel.STEP.value: len(SWAP_OF_TWO_ATTRIBUTE_NAMES),
            SchemaChangeRecordLabel.MIGRATION.value: len(SWAP_OF_TWO_ATTRIBUTE_NAMES),
        }
        # The records of the rebase add edges to the schema changes and to their operations.
        assert {
            uuid: replace(
                refused_records[uuid], edges=tuple(edge for edge in refused_records[uuid].edges if edge in before.edges)
            )
            for uuid, before in refused_records_before.items()
        } == refused_records_before
        assert [stored.source for stored in await _applied_schema_changes(db=db, branch=refused)] == [
            SchemaChangeSource.USER
        ] * len(SWAP_OF_TWO_ATTRIBUTE_NAMES)
        assert (rebased_branch.status, rebased_branch.graph_version) == (
            BranchStatus.OPEN,
            GRAPH_VERSION,
        )
        [stored] = await _applied_schema_changes(db=db, branch=rebased)
        assert (stored.source, stored.version) == (SchemaChangeSource.UPGRADE, 2)
        assert [_target(operation) for operation in stored.operations] == [
            (SchemaOperationType.ELEMENT_ADD, WIDGET_KIND, ATTRIBUTES, "weight", None)
        ]
        await verify_graph(db=db, kinds=INTERNAL_SCHEMA_NODE_KINDS)

    async def test_rebase_stores_only_the_change_of_the_branch_when_the_default_branch_changed_after_the_branch(
        self,
        db: InfrahubDatabase,
        default_branch_schema: DefaultBranchSchema,
        dependency_provider: Provider,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        """The worker's memory holds the default branch's schema from before its last load, as one that has not refreshed it."""
        default_branch = default_branch_schema.branch
        branch = await create_branch(branch_name="default-branch-changed-after", db=db)
        await load_schema_file(
            db=db,
            branch=branch,
            schema_file=widget_file(
                [_with_id(branch, NAME), _with_id(branch, COLOR), _with_id(branch, FINISH), WEIGHT]
            ),
        )
        schema_before_the_load = registry.schema.get_schema_branch(name=default_branch.name).duplicate()
        await load_schema_file(
            db=db,
            branch=default_branch,
            schema_file=widget_file(
                [
                    _with_id(default_branch, NAME),
                    _with_id(default_branch, COLOR),
                    _with_id(default_branch, FINISH),
                    SIZE,
                ]
            ),
        )
        await _set_older_graph_version(db=db, branch=branch)
        schema_after_the_load = registry.schema.get_schema_branch(name=default_branch.name)
        registry.schema.set_schema_branch(name=default_branch.name, schema=schema_before_the_load)
        try:
            await _rebase(db=db, default_branch=default_branch, branch=branch, dependency_provider=dependency_provider)
        finally:
            registry.schema.set_schema_branch(name=default_branch.name, schema=schema_after_the_load)

        [stored] = await _applied_schema_changes(db=db, branch=branch)
        assert (stored.source, stored.version) == (SchemaChangeSource.UPGRADE, 3)
        assert [_target(operation) for operation in stored.operations] == [
            (SchemaOperationType.ELEMENT_ADD, WIDGET_KIND, ATTRIBUTES, "weight", None)
        ]


class TestRebaseOfABranchWithStoredSchemaChanges:
    async def test_rebase_moves_the_schema_changes_after_the_last_one_of_the_default_branch(
        self,
        db: InfrahubDatabase,
        default_branch_schema: DefaultBranchSchema,
        dependency_provider: Provider,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        default_branch = default_branch_schema.branch
        branch = await create_branch(branch_name="with-stored-schema-changes", db=db)
        await load_schema_file(
            db=db, branch=branch, schema_file=widget_file([_with_id(branch, COLOR, label="Paint colour")])
        )
        await load_schema_file(db=db, branch=branch, schema_file=widget_file([WEIGHT]))
        label, weight = await _applied_schema_changes(db=db, branch=branch)
        await load_schema_file(db=db, branch=default_branch, schema_file=widget_file([SIZE]))
        _, added_size = await _applied_schema_changes(db=db, branch=default_branch)

        await _rebase(db=db, default_branch=default_branch, branch=branch, dependency_provider=dependency_provider)

        rebased = await _applied_schema_changes(db=db, branch=branch)
        assert [(stored.schema_change_id, stored.version) for stored in rebased] == [
            (label.schema_change_id, added_size.version + 1),
            (weight.schema_change_id, added_size.version + 2),
        ]
        assert [stored.operations for stored in rebased] == [label.operations, weight.operations]
        assert (await _stored_records(db=db, branch=branch)).parents == {
            label.schema_change_id: [added_size.schema_change_id],
            weight.schema_change_id: [label.schema_change_id],
        }
        await verify_graph(db=db, kinds=INTERNAL_SCHEMA_NODE_KINDS)
