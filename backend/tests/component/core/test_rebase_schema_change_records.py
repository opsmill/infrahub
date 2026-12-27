"""What the rebase of a branch leaves of its stored schema changes.

Each test rebases a branch of its own after the same schema of the default branch, stored whole in the database; the
last test of a class then changes that schema.
"""

from __future__ import annotations

import re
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
from tests.helpers.open_branches_at_upgrade import GRAPH_VERSION_BEFORE_THE_UPGRADE, upgrade_with_open_branches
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


async def _parents(db: InfrahubDatabase, branch: Branch) -> dict[str, list[str]]:
    """Return the parent of each schema change of the branch, by the ID of the schema change."""
    records = await read_branch_schema_change_records(db=db, branch=branch.name)
    return {
        uuid: record.peers(SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_PARENT.value)
        for uuid, record in records.items()
        if record.labels == (SchemaChangeRecordLabel.SCHEMA_CHANGE.value,)
    }


@pytest.fixture(scope="class")
async def default_branch_with_widgets(
    db: InfrahubDatabase,
    default_branch_scope_class: Branch,
    register_core_models_schema_scope_class: SchemaBranch,
) -> Branch:
    """Store the whole schema of the default branch in the database, as an installed instance holds it, then load the widget kind."""
    default_branch = default_branch_scope_class
    await store_default_branch_schema(db=db, default_branch=default_branch)

    await load_schema_file(db=db, branch=default_branch, schema_file=widget_file([NAME, COLOR, FINISH]))
    return default_branch


class TestRebaseOfABranchThatWasOpenAtTheUpgrade:
    async def test_upgrade_reports_a_branch_whose_schema_changes_cannot_be_built_as_failed_and_rebases_the_next_branch(
        self,
        db: InfrahubDatabase,
        default_branch_with_widgets: Branch,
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
        await upgrade_with_open_branches(db=db, default_branch=default_branch_with_widgets, branches=[refused, rebased])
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
            GRAPH_VERSION_BEFORE_THE_UPGRADE,
            refused.branched_from,
        )
        application = await build_rebase_application_repository(db=db).get_latest_merge_application(branch=refused.name)
        assert application is not None
        assert (application.application.status, application.application.error) == (
            SchemaChangeApplicationStatus.REFUSED,
            "Infrahub did not store the schema changes that the branch 'upgrade-refused' made before the upgrade of "
            "Infrahub, and cannot calculate them from the schema of the branch. The branch 'upgrade-refused' renamed "
            "the attributes 'color', 'finish' of 'TestingWidget' so that one of them took the name that another one "
            "had. Make the branch's changes again on a new branch, and make each change that reuses a name in a "
            "separate schema load.",
        )
        assert await _applied_schema_changes(db=db, branch=refused) == ()
        assert (rebased_branch.status, rebased_branch.graph_version) == (
            BranchStatus.OPEN,
            GRAPH_VERSION,
        )
        [stored] = await _applied_schema_changes(db=db, branch=rebased)
        assert (stored.source, stored.version) == (SchemaChangeSource.UPGRADE, 1)
        assert [_target(operation) for operation in stored.operations] == [
            (SchemaOperationType.ELEMENT_ADD, WIDGET_KIND, ATTRIBUTES, "weight", None)
        ]
        await verify_graph(db=db, kinds=INTERNAL_SCHEMA_NODE_KINDS)

    async def test_rebase_reads_the_stored_schema_of_the_default_branch_when_the_registry_holds_an_older_one(
        self,
        db: InfrahubDatabase,
        default_branch_with_widgets: Branch,
        dependency_provider: Provider,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        """The worker's memory holds the default branch's schema from before its last load, as one that has not refreshed it."""
        default_branch = default_branch_with_widgets
        branch = await create_branch(branch_name="default-branch-changed-after", db=db)
        await load_schema_file(
            db=db,
            branch=branch,
            schema_file=widget_file(
                [_with_id(branch, NAME), _with_id(branch, COLOR), _with_id(branch, FINISH), WEIGHT]
            ),
        )
        await upgrade_with_open_branches(db=db, default_branch=default_branch, branches=[branch])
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
        [added_size] = await _applied_schema_changes(db=db, branch=default_branch)
        schema_after_the_load = registry.schema.get_schema_branch(name=default_branch.name)
        registry.schema.set_schema_branch(name=default_branch.name, schema=schema_before_the_load)
        try:
            await _rebase(db=db, default_branch=default_branch, branch=branch, dependency_provider=dependency_provider)
        finally:
            registry.schema.set_schema_branch(name=default_branch.name, schema=schema_after_the_load)

        [stored] = await _applied_schema_changes(db=db, branch=branch)
        assert (stored.source, stored.version) == (SchemaChangeSource.UPGRADE, added_size.version + 1)
        assert [_target(operation) for operation in stored.operations] == [
            (SchemaOperationType.ELEMENT_ADD, WIDGET_KIND, ATTRIBUTES, "weight", None)
        ]
        rebased_widget = registry.schema.get_schema_branch(name=branch.name).get(name=WIDGET_KIND, duplicate=False)
        assert sorted(rebased_widget.attribute_names) == ["color", "finish", "name", "size", "weight"]
        await verify_graph(db=db, kinds=INTERNAL_SCHEMA_NODE_KINDS)


class TestRebaseOfABranchWithStoredSchemaChanges:
    async def test_rebase_moves_the_schema_changes_after_the_last_one_of_the_default_branch(
        self,
        db: InfrahubDatabase,
        default_branch_with_widgets: Branch,
        dependency_provider: Provider,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        default_branch = default_branch_with_widgets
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
        assert await _parents(db=db, branch=branch) == {
            label.schema_change_id: [added_size.schema_change_id],
            weight.schema_change_id: [label.schema_change_id],
        }
        await verify_graph(db=db, kinds=INTERNAL_SCHEMA_NODE_KINDS)
