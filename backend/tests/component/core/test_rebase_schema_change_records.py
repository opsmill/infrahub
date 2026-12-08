"""What the rebase of a branch stores when the branch was created before schema changes were recorded.

Each test rebases a branch of its own after the same schema of the default branch, stored whole in the database.
"""

from __future__ import annotations

from dataclasses import dataclass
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
from infrahub.core.initialization import create_branch
from infrahub.core.registry import registry
from infrahub.core.schema_change.enums import (
    SchemaChangeEdgeType,
    SchemaChangeRecordLabel,
    SchemaChangeSource,
    SchemaOperationSection,
    SchemaOperationType,
)
from infrahub.core.schema_change.factory import build_schema_change_repository
from infrahub.core.schema_change.repository import AppliedSchemaChangeRange
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from infrahub.exceptions import RebaseSchemaChangeRecordsError
from infrahub.workers.dependencies import build_database
from tests.component.core.schema_change.helpers import load_schema_file
from tests.helpers.dependency_override import override_dependency
from tests.helpers.schema_change import read_branch_schema_change_records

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
GRAPH_VERSION_OF_THE_RECORDS = 85
SCHEMA_VERTEX_KINDS = ["SchemaNode", "SchemaGeneric", "SchemaAttribute", "SchemaRelationship"]
ATTRIBUTES = SchemaOperationSection.ATTRIBUTES

NAME: dict[str, Any] = {"name": "name", "kind": "Text", "unique": True}
COLOR: dict[str, Any] = {"name": "color", "kind": "Text", "optional": True}
FINISH: dict[str, Any] = {"name": "finish", "kind": "Text", "optional": True}
WEIGHT: dict[str, Any] = {"name": "weight", "kind": "Number", "optional": True}

OperationTarget = tuple[SchemaOperationType, str, SchemaOperationSection | None, str | None, str | None]


def _widget_file(attributes: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "version": "1.0",
        "nodes": [{"name": "Widget", "namespace": "Testing", "include_in_menu": False, "attributes": attributes}],
    }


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
    await load_schema_file(db=db, branch=branch, schema_file=_widget_file(attributes))


async def _set_older_graph_version(db: InfrahubDatabase, branch: Branch) -> None:
    branch.graph_version = OLDER_GRAPH_VERSION
    branch.status = BranchStatus.NEED_UPGRADE_REBASE
    await branch.save(db=db)


async def _rebase(db: InfrahubDatabase, default_branch: Branch, branch: Branch, dependency_provider: Provider) -> None:
    context = InfrahubContext.init(
        branch=default_branch, account=AccountSession(account_id=str(uuid4()), auth_type=AuthType.NONE)
    )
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
            uuid: [
                peer_id
                for edge_type, peer_id in record.edges
                if edge_type == SchemaChangeEdgeType.SCHEMA_CHANGE_HAS_PARENT.value
            ]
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
    await registry.schema.load_schema_to_db(
        schema=register_core_models_schema_scope_class, branch=default_branch, db=db, at=Timestamp()
    )
    stored_schema = await registry.schema.load_schema_from_db(db=db, branch=default_branch)
    registry.schema.set_schema_branch(name=default_branch.name, schema=stored_schema)
    default_branch.update_schema_hash()
    await default_branch.save(db=db)

    await load_schema_file(db=db, branch=default_branch, schema_file=_widget_file([NAME, COLOR, FINISH]))
    [schema_change] = await _applied_schema_changes(db=db, branch=default_branch)
    assert schema_change.version == 1
    return DefaultBranchSchema(branch=default_branch, schema_change_id=schema_change.schema_change_id)


@dataclass(frozen=True)
class RefusedRenamesCase:
    name: str
    renames: list[tuple[str, str]]
    """The renames that the branch loads one after the other, each as the name of an attribute at that load and its new name."""

    expected_attributes: str


REFUSED_RENAMES_CASES: list[RefusedRenamesCase] = [
    RefusedRenamesCase(
        name="swap_of_two_attribute_names",
        renames=[("color", "shade"), ("finish", "color"), ("shade", "finish")],
        expected_attributes="'color', 'finish'",
    ),
    RefusedRenamesCase(
        name="chain_of_two_renames",
        renames=[("finish", "coating"), ("color", "finish")],
        expected_attributes="'coating', 'color', 'finish'",
    ),
]


class TestRebaseOfABranchWithAnOlderGraphVersion:
    async def test_rebase_replaces_the_schema_changes_of_the_branch_with_one_that_holds_its_changes(
        self,
        db: InfrahubDatabase,
        default_branch_schema: DefaultBranchSchema,
        dependency_provider: Provider,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        branch = await create_branch(branch_name="added-attribute", db=db)
        await load_schema_file(
            db=db,
            branch=branch,
            schema_file=_widget_file(
                [_with_id(branch, NAME), _with_id(branch, COLOR), _with_id(branch, FINISH), WEIGHT]
            ),
        )
        [loaded] = await _applied_schema_changes(db=db, branch=branch)
        assert loaded.source == SchemaChangeSource.USER
        branched_from = branch.branched_from
        await _set_older_graph_version(db=db, branch=branch)

        await _rebase(
            db=db, default_branch=default_branch_schema.branch, branch=branch, dependency_provider=dependency_provider
        )

        [stored] = await _applied_schema_changes(db=db, branch=branch)
        assert stored.schema_change_id != loaded.schema_change_id
        assert (stored.source, stored.version) == (SchemaChangeSource.UPGRADE, 2)
        assert [_target(operation) for operation in stored.operations] == [
            (SchemaOperationType.ELEMENT_ADD, WIDGET_KIND, ATTRIBUTES, "weight", None)
        ]
        assert await _stored_records(db=db, branch=branch) == StoredBranchRecords(
            labels=["SchemaChange", "SchemaChangeOperation"],
            parents={stored.schema_change_id: [default_branch_schema.schema_change_id]},
        )
        rebased_branch = await Branch.get_by_name(db=db, name=branch.name)
        assert (rebased_branch.status, rebased_branch.graph_version) == (
            BranchStatus.OPEN,
            GRAPH_VERSION_OF_THE_RECORDS,
        )
        assert rebased_branch.branched_from != branched_from
        assert sorted(registry.schema.get_schema_branch(name=branch.name).get(name=WIDGET_KIND).attribute_names) == [
            "color",
            "finish",
            "name",
            "weight",
        ]
        await verify_graph(db=db, kinds=SCHEMA_VERTEX_KINDS)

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
            schema_file=_widget_file(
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
        await verify_graph(db=db, kinds=SCHEMA_VERTEX_KINDS)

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
            GRAPH_VERSION_OF_THE_RECORDS,
        )

    @pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in REFUSED_RENAMES_CASES])
    async def test_rebase_is_refused_before_any_write_when_the_branch_passed_a_name_from_one_attribute_to_another(
        self,
        db: InfrahubDatabase,
        default_branch_schema: DefaultBranchSchema,
        dependency_provider: Provider,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
        test_case: RefusedRenamesCase,
    ) -> None:
        branch = await create_branch(branch_name=test_case.name.replace("_", "-"), db=db)
        for name, new_name in test_case.renames:
            await _rename(db=db, branch=branch, name=name, new_name=new_name)
        await _set_older_graph_version(db=db, branch=branch)
        branched_from = branch.branched_from
        records_before = await read_branch_schema_change_records(db=db, branch=branch.name)
        assert len(await _applied_schema_changes(db=db, branch=branch)) == len(test_case.renames)

        with pytest.raises(
            RebaseSchemaChangeRecordsError,
            match=(
                rf"^The schema changes of the branch {branch.name} could not be built from its schema during its "
                rf"rebase: The branch renamed the attributes {test_case.expected_attributes} of 'TestingWidget' so "
                r"that one of them took the name that another one had\. Make the branch's changes again on a new "
                r"branch, and make each rename that reuses a name in a separate schema load\.$"
            ),
        ):
            await _rebase(
                db=db,
                default_branch=default_branch_schema.branch,
                branch=branch,
                dependency_provider=dependency_provider,
            )

        assert await read_branch_schema_change_records(db=db, branch=branch.name) == records_before
        refused_branch = await Branch.get_by_name(db=db, name=branch.name)
        assert (refused_branch.status, refused_branch.graph_version, refused_branch.branched_from) == (
            BranchStatus.NEED_UPGRADE_REBASE,
            OLDER_GRAPH_VERSION,
            branched_from,
        )
        await verify_graph(db=db, kinds=SCHEMA_VERTEX_KINDS)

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
        for name, new_name in REFUSED_RENAMES_CASES[0].renames:
            await _rename(db=db, branch=refused, name=name, new_name=new_name)
        rebased = await create_branch(branch_name="upgrade-rebased", db=db)
        await load_schema_file(
            db=db,
            branch=rebased,
            schema_file=_widget_file(
                [_with_id(rebased, NAME), _with_id(rebased, COLOR), _with_id(rebased, FINISH), WEIGHT]
            ),
        )
        for branch in (refused, rebased):
            await _set_older_graph_version(db=db, branch=branch)
        capsys.readouterr()

        with override_dependency(build_database, lambda singleton=True: db, dependency_provider=dependency_provider):  # noqa: ARG005
            await trigger_rebase_branches(db=db, branches=[refused, rebased])

        report = " ".join(capsys.readouterr().out.split())
        assert f"Rebased branch 'upgrade-refused' (ID: {refused.uuid}) FAILED" in report
        assert f"Rebased branch 'upgrade-rebased' (ID: {rebased.uuid}) SUCCESS" in report
        assert [
            (branch.status, branch.graph_version)
            for branch in [await Branch.get_by_name(db=db, name=name) for name in (refused.name, rebased.name)]
        ] == [
            (BranchStatus.NEED_UPGRADE_REBASE, OLDER_GRAPH_VERSION),
            (BranchStatus.OPEN, GRAPH_VERSION_OF_THE_RECORDS),
        ]
        assert [stored.source for stored in await _applied_schema_changes(db=db, branch=refused)] == [
            SchemaChangeSource.USER
        ] * len(REFUSED_RENAMES_CASES[0].renames)
        assert [stored.source for stored in await _applied_schema_changes(db=db, branch=rebased)] == [
            SchemaChangeSource.UPGRADE
        ]
