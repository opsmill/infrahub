"""The rebase of a branch that was open when Infrahub was upgraded from a version that stored no schema change."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.cli.db import update_core_schema
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.graph import GRAPH_VERSION
from infrahub.core.initialization import create_branch
from infrahub.core.rebase.errors import RebaseRolledBackError
from infrahub.core.rebase.stopped_rebase_ender import StoppedRebaseOutcome
from infrahub.core.registry import registry
from infrahub.core.schema_change.constants import (
    SCHEMA_CHANGE_HISTORY_MAX_LIMIT,
    SCHEMA_CHANGE_OPERATIONS_MAX_LIMIT,
)
from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationStatus,
    SchemaChangeSource,
    SchemaChangeStepDirection,
    SchemaChangeStepStatus,
)
from infrahub.core.schema_change.factory import (
    build_merge_application_repository,
    build_rebase_application_repository,
    build_schema_candidate_builder,
    build_schema_change_history_reader,
    build_schema_change_repository,
)
from infrahub.core.schema_change.repository import AppliedSchemaChangeRange
from infrahub.database.validation import verify_graph
from tests.component.core.agnostic_retirement.support import rebase_branch
from tests.component.core.merge.helpers import merge_branch
from tests.component.core.rebase.helpers import USER_ID, RebaseStopper, build_ender, plan_rebase
from tests.component.core.rebase.refused_rebase import BranchEditor, rebase_and_read_refusal
from tests.helpers.failing_migration import MigrationFailure, failing_migration
from tests.helpers.open_branches_at_upgrade import (
    GRAPH_VERSION_BEFORE_THE_UPGRADE,
    remove_attribute_of_the_core_schema_update,
    upgrade_with_open_branches,
)
from tests.helpers.schema_change import read_schema_change_records
from tests.helpers.schema_load import kind_definition, store_default_branch_schema
from tests.helpers.stored_attributes import read_stored_attribute_values
from tests.node_creation import create_and_save

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.merge_application_repository import MergeApplicationRecord
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.database import InfrahubDatabase
    from tests.adapters.cache import MemoryCache
    from tests.adapters.workflow import WorkflowRecorder

WIDGET_KIND = "TestingWidget"
GAUGE_KIND = "TestingGauge"
TEXT: dict[str, Any] = {"kind": "Text", "optional": True}
NAME: dict[str, Any] = {"name": "name", "kind": "Text"}
COLOR: dict[str, Any] = {"name": "color", **TEXT}
FINISH: dict[str, Any] = {"name": "finish", **TEXT}
COATING: dict[str, Any] = {"name": "coating", **TEXT}
SIZE: dict[str, Any] = {"name": "size", "kind": "Number", "optional": True, "default_value": 3}
WEIGHT: dict[str, Any] = {"name": "weight", "kind": "Number", "optional": True, "default_value": 7}
EXTRA: dict[str, Any] = {"name": "extra", "kind": "Number", "optional": True, "default_value": 5}
LATE: dict[str, Any] = {"name": "late", "kind": "Number", "optional": True, "default_value": 9}

WIDGET = kind_definition("Widget", attributes=[NAME, COLOR, FINISH])
SHELF = kind_definition("Shelf", attributes=[NAME, {"name": "left", **TEXT}, {"name": "right", **TEXT}])
CRATE = kind_definition("Crate", attributes=[NAME])
SERIAL: dict[str, Any] = {"name": "serial", **TEXT}
INSTRUMENT = kind_definition("Instrument", attributes=[SERIAL])
INHERITS_INSTRUMENT = {"inherit_from": ["TestingInstrument"]}
GAUGE = kind_definition("Gauge", attributes=[NAME], **INHERITS_INSTRUMENT)

UNCHANGED = "unchanged-schema"
CHANGED = "changed-before-the-upgrade"
CHANGED_ON_BOTH_BRANCHES = "changed-on-both-branches"
CHANGED_BEFORE_THE_CORE_SCHEMA_UPDATE = "changed-before-the-core-schema-update"
LOADED_AFTER_THE_UPGRADE = "loaded-after-the-upgrade"
REMOVED_AFTER_THE_UPGRADE = "removed-after-the-upgrade"
ROLLED_BACK = "rolled-back-after-its-first-step"
STOPPED = "stopped-after-its-completion"
NAME_TAKEN = "attribute-takes-a-name"
NAMES_EXCHANGED = "attributes-exchange-their-names"
KIND_NAME_TAKEN = "kind-takes-a-name"
NAMES_EXCHANGED_ON_THE_DEFAULT_BRANCH = "opened-before-an-exchange-of-names"
INHERITED_ATTRIBUTE_DEFINED = "inherited-attribute-defined-on-the-kind"

BEFORE_THE_BRANCHES = "of-the-default-branch-before-the-branches"
AFTER_THE_BRANCHES = "of-the-default-branch-after-the-branches"
WIDGETS_OF_THE_DEFAULT_BRANCH = (BEFORE_THE_BRANCHES, AFTER_THE_BRANCHES)
WIDGETS_OF_A_BRANCH = ("first-of-the-branch", "second-of-the-branch")

REUSED_NAME_ADVICE = (
    "Make the branch's changes again on a new branch, and make each change that reuses a name in a separate "
    "schema load."
)

RENAME_OF_COLOR = "element_property TestingWidget.color.name"
ADDITION_OF_EXTRA = "element_add TestingWidget.extra"
REMOVAL_OF_EXTRA = "element_remove TestingWidget.extra"


@dataclass(frozen=True)
class StoredChange:
    """What the database holds for a schema change."""

    schema_change_id: str
    branch: str
    source: SchemaChangeSource
    operations: list[str]
    """Each operation as `<type> <kind>.<element>[.<property>]`, in the order of position."""

    @property
    def content(self) -> tuple[str, SchemaChangeSource, list[str]]:
        return self.branch, self.source, self.operations


@dataclass(frozen=True)
class UpgradedDatabase:
    """A database that was upgraded while its branches were open, from a version that stored no schema change."""

    default_branch: Branch
    branches: dict[str, Branch]
    """Each branch that was open at the upgrade, by its name."""

    widget_ids: dict[str, dict[str, str]]
    """The ID of each widget that a branch reads once it is rebased, by the name of the widget, by the name of the branch."""


def _describe(operation: SchemaOperation) -> str:
    names = [operation.kind, operation.element_name, operation.property_name]
    return f"{operation.operation_type.value} {'.'.join(name for name in names if name is not None)}"


async def _read_changes_of_steps(
    db: InfrahubDatabase, application: MergeApplicationRecord
) -> list[tuple[SchemaChangeStepDirection, StoredChange]]:
    """Return the direction and the schema change of each step of a rebase, in the order of the steps."""
    reader = build_schema_change_history_reader(db=db)
    schema_changes = await reader.list_step_schema_changes(step_ids=[step.uuid for step in application.steps])
    operation_pages = await reader.list_operations(
        schema_change_ids=[schema_change.uuid for schema_change in schema_changes.values()],
        limit=SCHEMA_CHANGE_OPERATIONS_MAX_LIMIT,
        offset=0,
    )
    return [
        (
            step.direction,
            StoredChange(
                schema_change_id=schema_changes[step.uuid].uuid,
                branch=schema_changes[step.uuid].branch,
                source=schema_changes[step.uuid].source,
                operations=[
                    _describe(stored.operation) for stored in operation_pages[schema_changes[step.uuid].uuid].operations
                ],
            ),
        )
        for step in application.steps
    ]


async def _read_applied_changes(db: InfrahubDatabase, branch_name: str) -> dict[int, StoredChange]:
    """Return the applied schema changes of a branch, by their version."""
    applied = await build_schema_change_repository(db=db).list_applied_schema_changes(
        ranges=[AppliedSchemaChangeRange(branch=branch_name)]
    )
    return {
        stored.version: StoredChange(
            schema_change_id=stored.schema_change_id,
            branch=branch_name,
            source=stored.source,
            operations=[_describe(operation) for operation in stored.operations],
        )
        for stored in applied[branch_name].schema_changes
    }


async def _read_changes_after_the_upgrade(db: InfrahubDatabase, database: UpgradedDatabase) -> list[StoredChange]:
    """Return the schema change of the core schema update, then the one that the default branch loaded after it."""
    changes = list((await _read_applied_changes(db=db, branch_name=database.default_branch.name)).values())
    assert [change.source for change in changes] == [SchemaChangeSource.CORE_SCHEMA_UPDATE, SchemaChangeSource.USER]
    assert "element_add BuiltinTag.description" in changes[0].operations
    assert changes[1].operations == ["element_add TestingWidget.weight"]
    return changes


async def _read_history(db: InfrahubDatabase, branch_name: str) -> set[str]:
    """Return the ID of each schema change that the history of a branch lists."""
    page = await build_schema_change_history_reader(db=db).list_schema_changes(
        branch=branch_name, limit=SCHEMA_CHANGE_HISTORY_MAX_LIMIT, offset=0
    )
    return {entry.schema_change.uuid for entry in page.entries}


async def _read_ids_of_merged_changes(db: InfrahubDatabase, branch_name: str) -> list[str]:
    """Return the ID of the schema change of the branch that each step of its latest merge applied, in the order of the steps."""
    merge = await build_merge_application_repository(db=db).get_latest_merge_application(branch=branch_name)
    assert merge is not None, f"The merge of the branch {branch_name} stored no application"
    return [step.source_schema_change_id for step in merge.steps]


async def _read_application(db: InfrahubDatabase, branch_name: str) -> MergeApplicationRecord | None:
    return await build_rebase_application_repository(db=db).get_latest_merge_application(branch=branch_name)


async def _read_applied_application(db: InfrahubDatabase, branch_name: str) -> MergeApplicationRecord:
    application = await _read_application(db=db, branch_name=branch_name)
    assert application is not None, f"The rebase of the branch {branch_name} stored no application"
    assert application.application.status is SchemaChangeApplicationStatus.APPLIED
    return application


async def _assert_branch_is_upgraded(
    db: InfrahubDatabase, database: UpgradedDatabase, branch_name: str, attributes: dict[str, Any]
) -> None:
    """Assert that the rebase opened the branch at the current graph version, and that each widget holds these values and its name."""
    stored = await Branch.get_by_name(db=db, name=branch_name)
    assert (stored.status, stored.graph_version, stored.rebase_started_at) == (BranchStatus.OPEN, GRAPH_VERSION, None)
    widget_schema = registry.schema.get_schema_branch(name=branch_name).get_node(name=WIDGET_KIND, duplicate=False)
    assert sorted(widget_schema.attribute_names) == sorted(["name", *attributes])
    widget_ids = database.widget_ids[branch_name]
    values = await read_stored_attribute_values(db=db, branch=stored, node_ids=list(widget_ids.values()))
    assert {name: values[widget_id] for name, widget_id in widget_ids.items()} == {
        name: {"name": [name], **{attribute: [value] for attribute, value in attributes.items()}} for name in widget_ids
    }
    await verify_graph(db=db)


async def _rename_attributes(editor: BranchEditor, kind_name: str, renames: list[tuple[str, str]]) -> None:
    """Load one schema file for each rename, given as the name of the attribute and its new name."""
    for name, new_name in renames:
        await editor.load(editor.renamed_attribute(kind_name, {"name": name, **TEXT}, new_name))


async def _rename_color_and_add_extra(editor: BranchEditor) -> None:
    await _rename_attributes(editor, "Widget", [("color", "paint")])
    await editor.load(kind_definition("Widget", attributes=[EXTRA]))


@dataclass
class RefusedRebaseCase:
    name: str
    branch_name: str
    branch_whose_changes_cannot_be_stated: str
    reused_names: list[str]
    """The names that the refusal gives, so that the user finds the change that reuses one."""

    advice: str = REUSED_NAME_ADVICE


REFUSED_REBASE_CASES = [
    RefusedRebaseCase(
        name="attribute_takes_the_name_that_another_attribute_had",
        branch_name=NAME_TAKEN,
        branch_whose_changes_cannot_be_stated=NAME_TAKEN,
        reused_names=[WIDGET_KIND, "color", "coating"],
    ),
    RefusedRebaseCase(
        name="two_attributes_exchange_their_names",
        branch_name=NAMES_EXCHANGED,
        branch_whose_changes_cannot_be_stated=NAMES_EXCHANGED,
        reused_names=[WIDGET_KIND, "color", "coating"],
    ),
    RefusedRebaseCase(
        name="kind_takes_the_name_that_another_kind_had",
        branch_name=KIND_NAME_TAKEN,
        branch_whose_changes_cannot_be_stated=KIND_NAME_TAKEN,
        reused_names=["TestingShelf"],
    ),
    RefusedRebaseCase(
        name="two_attributes_exchange_their_names_on_the_default_branch",
        branch_name=NAMES_EXCHANGED_ON_THE_DEFAULT_BRANCH,
        branch_whose_changes_cannot_be_stated="main",
        reused_names=["TestingShelf", "left", "right"],
        advice=(
            f"Make the changes of the branch '{NAMES_EXCHANGED_ON_THE_DEFAULT_BRANCH}' again on a new branch, which "
            "starts with the current schema of the default branch."
        ),
    ),
]


class TestRebaseOfABranchThatWasOpenAtTheUpgrade:
    """The tests share one database and run in order.

    The default branch stores no schema change until the first test that requests `default_branch_changed_after_the_upgrade`.
    """

    @pytest.fixture(scope="class")
    async def upgraded_database(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> UpgradedDatabase:
        """Change the schema of the default branch and of the branches, then upgrade.

        The default branch exchanges two names, then renames `finish` to `coating` and adds `size`. One branch is open
        before the first of these changes, one before the last two, and the others are created after them.
        """
        main = default_branch_scope_class
        main_editor = BranchEditor(db=db, branch=main)
        remove_attribute_of_the_core_schema_update(schema_branch=register_core_models_schema_scope_class)
        await store_default_branch_schema(db=db, default_branch=main)
        await main_editor.load(WIDGET, SHELF, CRATE, GAUGE, generics=[INSTRUMENT])
        ids_of_the_default_branch: dict[str, str] = {}
        first = await create_and_save(
            db=db, branch=main, schema=WIDGET_KIND, name=BEFORE_THE_BRANCHES, color="red", finish="matt"
        )
        ids_of_the_default_branch[BEFORE_THE_BRANCHES] = first.id

        branches: dict[str, Branch] = {}
        widget_ids: dict[str, dict[str, str]] = {}

        async def open_branch(name: str, finish: dict[str, Any]) -> BranchEditor:
            branches[name] = await create_branch(db=db, branch_name=name)
            widget_ids[name] = {}
            for widget_name in WIDGETS_OF_A_BRANCH:
                widget = await create_and_save(
                    db=db,
                    branch=branches[name],
                    schema=WIDGET_KIND,
                    name=widget_name,
                    color="red",
                    **{finish["name"]: "matt"},
                )
                widget_ids[name][widget_name] = widget.id
            return BranchEditor(db=db, branch=branches[name])

        await open_branch(NAMES_EXCHANGED_ON_THE_DEFAULT_BRANCH, finish=FINISH)
        await _rename_attributes(main_editor, "Shelf", [("left", "middle"), ("right", "left"), ("middle", "right")])

        await _rename_color_and_add_extra(await open_branch(CHANGED_ON_BOTH_BRANCHES, finish=FINISH))
        await _rename_attributes(main_editor, "Widget", [("finish", "coating")])
        await main_editor.load(kind_definition("Widget", attributes=[SIZE]))

        await open_branch(UNCHANGED, finish=COATING)
        for name in (CHANGED, CHANGED_BEFORE_THE_CORE_SCHEMA_UPDATE, STOPPED):
            await _rename_color_and_add_extra(await open_branch(name, finish=COATING))
        for name in (LOADED_AFTER_THE_UPGRADE, REMOVED_AFTER_THE_UPGRADE, ROLLED_BACK):
            editor = await open_branch(name, finish=COATING)
            await editor.load(kind_definition("Widget", attributes=[EXTRA]))
        await _rename_attributes(
            await open_branch(NAME_TAKEN, finish=COATING), "Widget", [("color", "shade"), ("coating", "color")]
        )
        await _rename_attributes(
            await open_branch(NAMES_EXCHANGED, finish=COATING),
            "Widget",
            [("color", "shade"), ("coating", "color"), ("shade", "coating")],
        )
        editor = await open_branch(KIND_NAME_TAKEN, finish=COATING)
        await editor.load(editor.renamed_kind("Shelf", "Rack"))
        await editor.load(editor.renamed_kind("Crate", "Shelf"))
        editor = await open_branch(INHERITED_ATTRIBUTE_DEFINED, finish=COATING)
        await editor.load(
            kind_definition("Gauge", attributes=[{**SERIAL, "label": "Serial number"}], **INHERITS_INSTRUMENT)
        )

        last = await create_and_save(
            db=db, branch=main, schema=WIDGET_KIND, name=AFTER_THE_BRANCHES, color="red", coating="matt"
        )
        ids_of_the_default_branch[AFTER_THE_BRANCHES] = last.id
        await upgrade_with_open_branches(db=db, default_branch=main, branches=list(branches.values()))
        return UpgradedDatabase(
            default_branch=main,
            branches=branches,
            widget_ids={name: {**ids_of_the_default_branch, **ids} for name, ids in widget_ids.items()},
        )

    @pytest.fixture(scope="class")
    async def default_branch_changed_after_the_upgrade(
        self, db: InfrahubDatabase, upgraded_database: UpgradedDatabase
    ) -> UpgradedDatabase:
        """Update the core schema as the upgrade does, then load `weight` on the default branch."""
        await update_core_schema(db=db, candidate_builder=build_schema_candidate_builder(), initialize=False)
        await BranchEditor(db=db, branch=upgraded_database.default_branch).load(
            kind_definition("Widget", attributes=[WEIGHT])
        )
        return upgraded_database

    async def test_rebase_of_a_branch_without_a_schema_change_has_no_application_and_stores_no_schema_change(
        self, db: InfrahubDatabase, upgraded_database: UpgradedDatabase, dependency_provider: Provider
    ) -> None:
        await rebase_branch(
            db=db,
            default_branch=upgraded_database.default_branch,
            branch=upgraded_database.branches[UNCHANGED],
            dependency_provider=dependency_provider,
        )

        assert await _read_application(db=db, branch_name=UNCHANGED) is None
        assert await _read_applied_changes(db=db, branch_name=UNCHANGED) == {}
        await _assert_branch_is_upgraded(
            db=db,
            database=upgraded_database,
            branch_name=UNCHANGED,
            attributes={"color": "red", "coating": "matt", "size": 3},
        )

    async def test_rebase_applies_and_stores_the_schema_changes_that_only_the_branch_made_before_the_upgrade(
        self, db: InfrahubDatabase, upgraded_database: UpgradedDatabase, dependency_provider: Provider
    ) -> None:
        await rebase_branch(
            db=db,
            default_branch=upgraded_database.default_branch,
            branch=upgraded_database.branches[CHANGED],
            dependency_provider=dependency_provider,
        )

        application = await _read_applied_application(db=db, branch_name=CHANGED)
        steps = await _read_changes_of_steps(db=db, application=application)
        assert [(direction, change.content) for direction, change in steps] == [
            (
                SchemaChangeStepDirection.BRANCH_ON_DEFAULT,
                (CHANGED, SchemaChangeSource.UPGRADE, [RENAME_OF_COLOR]),
            ),
            (
                SchemaChangeStepDirection.BRANCH_ON_DEFAULT,
                (CHANGED, SchemaChangeSource.UPGRADE, [ADDITION_OF_EXTRA]),
            ),
        ]
        assert await _read_applied_changes(db=db, branch_name=CHANGED) == {
            version: change for version, (_, change) in enumerate(steps, start=1)
        }
        await _assert_branch_is_upgraded(
            db=db,
            database=upgraded_database,
            branch_name=CHANGED,
            attributes={"paint": "red", "coating": "matt", "size": 3, "extra": 5},
        )

    async def test_schema_change_that_the_branch_loaded_after_the_upgrade_keeps_its_id_and_follows_the_earlier_ones(
        self, db: InfrahubDatabase, upgraded_database: UpgradedDatabase, dependency_provider: Provider
    ) -> None:
        branch = upgraded_database.branches[LOADED_AFTER_THE_UPGRADE]
        await BranchEditor(db=db, branch=branch).load(
            kind_definition("Widget", attributes=[{**EXTRA, "label": "Spare parts"}, LATE])
        )
        [loaded] = (await _read_applied_changes(db=db, branch_name=branch.name)).values()
        assert loaded.content == (
            branch.name,
            SchemaChangeSource.USER,
            ["element_property TestingWidget.extra.label", "element_add TestingWidget.late"],
        )

        await rebase_branch(
            db=db,
            default_branch=upgraded_database.default_branch,
            branch=branch,
            dependency_provider=dependency_provider,
        )

        application = await _read_applied_application(db=db, branch_name=branch.name)
        steps = await _read_changes_of_steps(db=db, application=application)
        assert [direction for direction, _ in steps] == [SchemaChangeStepDirection.BRANCH_ON_DEFAULT] * 2
        [(_, built), (_, kept)] = steps
        assert built.content == (branch.name, SchemaChangeSource.UPGRADE, [ADDITION_OF_EXTRA])
        assert kept == loaded
        assert await _read_applied_changes(db=db, branch_name=branch.name) == {1: built, 2: loaded}
        await _assert_branch_is_upgraded(
            db=db,
            database=upgraded_database,
            branch_name=branch.name,
            attributes={"color": "red", "coating": "matt", "size": 3, "extra": 5, "late": 9},
        )

    async def test_attribute_added_before_the_upgrade_and_removed_after_it_leaves_schema_changes_that_a_merge_can_apply(
        self, db: InfrahubDatabase, upgraded_database: UpgradedDatabase, dependency_provider: Provider
    ) -> None:
        branch = upgraded_database.branches[REMOVED_AFTER_THE_UPGRADE]
        await BranchEditor(db=db, branch=branch).load(
            kind_definition("Widget", attributes=[{**EXTRA, "state": "absent"}])
        )
        [loaded] = (await _read_applied_changes(db=db, branch_name=branch.name)).values()
        assert loaded.content == (branch.name, SchemaChangeSource.USER, [REMOVAL_OF_EXTRA])

        await rebase_branch(
            db=db,
            default_branch=upgraded_database.default_branch,
            branch=branch,
            dependency_provider=dependency_provider,
        )

        application = await _read_applied_application(db=db, branch_name=branch.name)
        steps = await _read_changes_of_steps(db=db, application=application)
        assert [direction for direction, _ in steps] == [SchemaChangeStepDirection.BRANCH_ON_DEFAULT] * 2
        [(_, built), (_, kept)] = steps
        assert built.content == (branch.name, SchemaChangeSource.UPGRADE, [ADDITION_OF_EXTRA])
        assert kept == loaded
        assert await _read_applied_changes(db=db, branch_name=branch.name) == {1: built, 2: loaded}
        plan = (
            await plan_rebase(
                db=db,
                branch=await Branch.get_by_name(db=db, name=branch.name),
                default_branch=upgraded_database.default_branch,
            )
        ).plan
        assert (len(plan.branch_on_default), plan.refusals) == (2, [])
        await _assert_branch_is_upgraded(
            db=db,
            database=upgraded_database,
            branch_name=branch.name,
            attributes={"color": "red", "coating": "matt", "size": 3},
        )

    async def test_rebase_that_fails_after_a_built_step_leaves_the_schema_changes_of_the_branch_as_they_were(
        self, db: InfrahubDatabase, upgraded_database: UpgradedDatabase, dependency_provider: Provider
    ) -> None:
        """The step of the schema change that was built is applied, then the step of the load that the branch stored fails."""
        branch = upgraded_database.branches[ROLLED_BACK]
        await BranchEditor(db=db, branch=branch).load(kind_definition("Widget", attributes=[LATE]))
        before = await Branch.get_by_name(db=db, name=branch.name)
        applied_before = await _read_applied_changes(db=db, branch_name=branch.name)
        [loaded] = applied_before.values()

        with (
            failing_migration(
                failure=MigrationFailure(
                    kind=WIDGET_KIND, field_name="late", error="The migration failed on purpose", after_writes=True
                )
            ),
            pytest.raises(RebaseRolledBackError, match=branch.name),
        ):
            await rebase_branch(
                db=db,
                default_branch=upgraded_database.default_branch,
                branch=branch,
                dependency_provider=dependency_provider,
            )

        application = await _read_application(db=db, branch_name=branch.name)
        assert application is not None
        assert application.application.status is SchemaChangeApplicationStatus.ROLLED_BACK
        assert [step.status for step in application.steps] == [
            SchemaChangeStepStatus.ROLLED_BACK,
            SchemaChangeStepStatus.FAILED,
        ]
        [(_, rolled_back), (_, not_applied)] = await _read_changes_of_steps(db=db, application=application)
        assert rolled_back.content == (branch.name, SchemaChangeSource.UPGRADE, [ADDITION_OF_EXTRA])
        assert not_applied == loaded
        assert await _read_applied_changes(db=db, branch_name=branch.name) == applied_before
        assert await _read_history(db=db, branch_name=branch.name) == {loaded.schema_change_id}
        stored = await Branch.get_by_name(db=db, name=branch.name)
        assert (stored.status, stored.graph_version, stored.branched_from) == (
            BranchStatus.NEED_UPGRADE_REBASE,
            GRAPH_VERSION_BEFORE_THE_UPGRADE,
            before.branched_from,
        )
        await verify_graph(db=db)

        await rebase_branch(
            db=db,
            default_branch=upgraded_database.default_branch,
            branch=stored,
            dependency_provider=dependency_provider,
        )

        application = await _read_applied_application(db=db, branch_name=branch.name)
        [(_, built), (_, kept)] = await _read_changes_of_steps(db=db, application=application)
        assert built.content == rolled_back.content
        assert kept == loaded
        assert await _read_applied_changes(db=db, branch_name=branch.name) == {1: built, 2: loaded}
        assert rolled_back.schema_change_id not in await read_schema_change_records(db=db)
        await _assert_branch_is_upgraded(
            db=db,
            database=upgraded_database,
            branch_name=branch.name,
            attributes={"color": "red", "coating": "matt", "size": 3, "extra": 5, "late": 9},
        )

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in REFUSED_REBASE_CASES])
    async def test_rebase_is_refused_before_any_write_when_a_name_was_reused_before_the_upgrade(
        self,
        case: RefusedRebaseCase,
        db: InfrahubDatabase,
        upgraded_database: UpgradedDatabase,
        dependency_provider: Provider,
    ) -> None:
        refusal = await rebase_and_read_refusal(
            db=db,
            default_branch=upgraded_database.default_branch,
            branch_name=case.branch_name,
            dependency_provider=dependency_provider,
        )

        assert case.advice in refusal
        names = [case.branch_whose_changes_cannot_be_stated, *case.reused_names]
        assert [name for name in names if not re.search(rf"(?<![\w-]){name}(?![\w-])", refusal)] == []
        application = await _read_application(db=db, branch_name=case.branch_name)
        assert application is not None
        assert application.steps == ()
        assert await _read_applied_changes(db=db, branch_name=case.branch_name) == {}
        stored = await Branch.get_by_name(db=db, name=case.branch_name)
        assert (stored.status, stored.graph_version) == (
            BranchStatus.NEED_UPGRADE_REBASE,
            GRAPH_VERSION_BEFORE_THE_UPGRADE,
        )
        await verify_graph(db=db)

    async def test_end_finishes_a_rebase_that_stopped_after_its_completion_and_the_branch_still_needs_the_upgrade_rebase(
        self,
        db: InfrahubDatabase,
        upgraded_database: UpgradedDatabase,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        stopper = RebaseStopper(db=db, default_branch=upgraded_database.default_branch, cache=memory_cache)
        await stopper.stop_during_the_removal(branch=await Branch.get_by_name(db=db, name=STOPPED))
        stopped = await Branch.get_by_name(db=db, name=STOPPED)

        outcome = await build_ender(db=db).end(branch=stopped, user_id=USER_ID)

        assert outcome is StoppedRebaseOutcome.FINISHED
        stored = await Branch.get_by_name(db=db, name=STOPPED)
        assert (stored.status, stored.graph_version, stored.rebase_started_at) == (
            BranchStatus.NEED_UPGRADE_REBASE,
            GRAPH_VERSION_BEFORE_THE_UPGRADE,
            None,
        )
        application = await _read_applied_application(db=db, branch_name=STOPPED)
        applied = await _read_applied_changes(db=db, branch_name=STOPPED)
        assert applied == {
            version: change
            for version, (_, change) in enumerate(await _read_changes_of_steps(db=db, application=application), start=1)
        }
        assert [change.content for change in applied.values()] == [
            (STOPPED, SchemaChangeSource.UPGRADE, [RENAME_OF_COLOR]),
            (STOPPED, SchemaChangeSource.UPGRADE, [ADDITION_OF_EXTRA]),
        ]
        await verify_graph(db=db)

    async def test_rebase_after_a_finished_one_applies_the_stored_schema_changes_of_both_branches_and_builds_none(
        self,
        db: InfrahubDatabase,
        default_branch_changed_after_the_upgrade: UpgradedDatabase,
        dependency_provider: Provider,
    ) -> None:
        """The branch is the one whose stopped rebase was finished, and the default branch has changed its schema since."""
        database = default_branch_changed_after_the_upgrade
        stored_before = list((await _read_applied_changes(db=db, branch_name=STOPPED)).values())
        stored_on_the_default_branch = await _read_changes_after_the_upgrade(db=db, database=database)

        await rebase_branch(
            db=db,
            default_branch=database.default_branch,
            branch=database.branches[STOPPED],
            dependency_provider=dependency_provider,
        )

        application = await _read_applied_application(db=db, branch_name=STOPPED)
        assert await _read_changes_of_steps(db=db, application=application) == [
            *[(SchemaChangeStepDirection.DEFAULT_ON_BRANCH, change) for change in stored_on_the_default_branch],
            *[(SchemaChangeStepDirection.BRANCH_ON_DEFAULT, change) for change in stored_before],
        ]
        assert [change.content for change in stored_before] == [
            (STOPPED, SchemaChangeSource.UPGRADE, [RENAME_OF_COLOR]),
            (STOPPED, SchemaChangeSource.UPGRADE, [ADDITION_OF_EXTRA]),
        ]
        assert await _read_applied_changes(db=db, branch_name=STOPPED) == dict(enumerate(stored_before, start=3))
        await _assert_branch_is_upgraded(
            db=db,
            database=database,
            branch_name=STOPPED,
            attributes={"paint": "red", "coating": "matt", "size": 3, "extra": 5, "weight": 7},
        )

    async def test_rebase_applies_the_schema_changes_of_the_default_branch_from_before_the_upgrade_then_the_stored_ones(
        self,
        db: InfrahubDatabase,
        default_branch_changed_after_the_upgrade: UpgradedDatabase,
        dependency_provider: Provider,
    ) -> None:
        database = default_branch_changed_after_the_upgrade
        main = database.default_branch.name
        stored_on_the_default_branch = await _read_changes_after_the_upgrade(db=db, database=database)

        await rebase_branch(
            db=db,
            default_branch=database.default_branch,
            branch=database.branches[CHANGED_ON_BOTH_BRANCHES],
            dependency_provider=dependency_provider,
        )

        application = await _read_applied_application(db=db, branch_name=CHANGED_ON_BOTH_BRANCHES)
        steps = await _read_changes_of_steps(db=db, application=application)
        assert [(direction, change.content) for direction, change in steps] == [
            (
                SchemaChangeStepDirection.DEFAULT_ON_BRANCH,
                (main, SchemaChangeSource.UPGRADE, ["element_property TestingWidget.finish.name"]),
            ),
            (
                SchemaChangeStepDirection.DEFAULT_ON_BRANCH,
                (main, SchemaChangeSource.UPGRADE, ["element_add TestingWidget.size"]),
            ),
            *[(SchemaChangeStepDirection.DEFAULT_ON_BRANCH, change.content) for change in stored_on_the_default_branch],
            (
                SchemaChangeStepDirection.BRANCH_ON_DEFAULT,
                (CHANGED_ON_BOTH_BRANCHES, SchemaChangeSource.UPGRADE, [RENAME_OF_COLOR]),
            ),
            (
                SchemaChangeStepDirection.BRANCH_ON_DEFAULT,
                (CHANGED_ON_BOTH_BRANCHES, SchemaChangeSource.UPGRADE, [ADDITION_OF_EXTRA]),
            ),
        ]
        assert [change for _, change in steps[2:4]] == stored_on_the_default_branch
        await _assert_branch_is_upgraded(
            db=db,
            database=database,
            branch_name=CHANGED_ON_BOTH_BRANCHES,
            attributes={"paint": "red", "coating": "matt", "size": 3, "extra": 5, "weight": 7},
        )

    async def test_no_read_of_the_schema_changes_of_a_branch_returns_one_built_for_the_default_branch(
        self, db: InfrahubDatabase, default_branch_changed_after_the_upgrade: UpgradedDatabase
    ) -> None:
        """The application of an earlier rebase in this class owns the schema changes that were built for the default branch."""
        main = default_branch_changed_after_the_upgrade.default_branch.name
        application = await _read_applied_application(db=db, branch_name=CHANGED_ON_BOTH_BRANCHES)
        steps = await _read_changes_of_steps(db=db, application=application)
        [_, _, core_schema_update, load_of_the_default_branch, *changes_of_the_branch] = [change for _, change in steps]

        for branch_name, expected in (
            (main, {1: core_schema_update, 2: load_of_the_default_branch}),
            (CHANGED_ON_BOTH_BRANCHES, dict(enumerate(changes_of_the_branch, start=3))),
        ):
            assert await _read_applied_changes(db=db, branch_name=branch_name) == expected
            assert await _read_history(db=db, branch_name=branch_name) == {
                change.schema_change_id for change in expected.values()
            }

    async def test_final_check_passes_when_only_the_branch_changed_its_schema_before_the_core_schema_update(
        self,
        db: InfrahubDatabase,
        default_branch_changed_after_the_upgrade: UpgradedDatabase,
        dependency_provider: Provider,
    ) -> None:
        database = default_branch_changed_after_the_upgrade
        stored_on_the_default_branch = await _read_changes_after_the_upgrade(db=db, database=database)

        await rebase_branch(
            db=db,
            default_branch=database.default_branch,
            branch=database.branches[CHANGED_BEFORE_THE_CORE_SCHEMA_UPDATE],
            dependency_provider=dependency_provider,
        )

        application = await _read_applied_application(db=db, branch_name=CHANGED_BEFORE_THE_CORE_SCHEMA_UPDATE)
        steps = await _read_changes_of_steps(db=db, application=application)
        assert [change for _, change in steps[:2]] == stored_on_the_default_branch
        assert [change.content for _, change in steps[2:]] == [
            (CHANGED_BEFORE_THE_CORE_SCHEMA_UPDATE, SchemaChangeSource.UPGRADE, [RENAME_OF_COLOR]),
            (CHANGED_BEFORE_THE_CORE_SCHEMA_UPDATE, SchemaChangeSource.UPGRADE, [ADDITION_OF_EXTRA]),
        ]
        await _assert_branch_is_upgraded(
            db=db,
            database=database,
            branch_name=CHANGED_BEFORE_THE_CORE_SCHEMA_UPDATE,
            attributes={"paint": "red", "coating": "matt", "size": 3, "extra": 5, "weight": 7},
        )

    async def test_merge_after_the_rebase_gives_the_default_branch_the_renamed_attribute_and_the_values_of_both_branches(
        self,
        db: InfrahubDatabase,
        default_branch_changed_after_the_upgrade: UpgradedDatabase,
        dependency_provider: Provider,
    ) -> None:
        """The branch is the one that the test before this one rebased, and the merge changes the schema of the default branch."""
        database = default_branch_changed_after_the_upgrade
        main = database.default_branch
        branch_name = CHANGED_BEFORE_THE_CORE_SCHEMA_UPDATE
        stored_on_the_default_branch = await _read_changes_after_the_upgrade(db=db, database=database)
        built = list((await _read_applied_changes(db=db, branch_name=branch_name)).values())

        await merge_branch(
            db=db,
            branch=database.branches[branch_name],
            default_branch=main,
            dependency_provider=dependency_provider,
            user_id=USER_ID,
        )

        assert await _read_ids_of_merged_changes(db=db, branch_name=branch_name) == [
            change.schema_change_id for change in built
        ]
        merged = list((await _read_applied_changes(db=db, branch_name=main.name)).values())
        assert merged[:2] == stored_on_the_default_branch
        assert [change.content for change in merged[2:]] == [
            (main.name, SchemaChangeSource.UPGRADE, [RENAME_OF_COLOR]),
            (main.name, SchemaChangeSource.UPGRADE, [ADDITION_OF_EXTRA]),
        ]
        stored_schema = await registry.schema.load_schema_from_db(db=db, branch=main)
        assert sorted(stored_schema.get_node(name=WIDGET_KIND, duplicate=False).attribute_names) == [
            "coating",
            "extra",
            "name",
            "paint",
            "size",
            "weight",
        ]
        widget_ids = database.widget_ids[branch_name]
        values = await read_stored_attribute_values(db=db, branch=main, node_ids=list(widget_ids.values()))
        assert {name: values[widget_id] for name, widget_id in widget_ids.items()} == {
            name: {"name": [name], "paint": ["red"], "coating": ["matt"], "size": [3], "extra": [5], "weight": [7]}
            for name in (*WIDGETS_OF_THE_DEFAULT_BRANCH, *WIDGETS_OF_A_BRANCH)
        }
        await verify_graph(db=db)

    async def test_merge_applies_the_built_schema_change_of_the_branch_then_the_one_that_it_loaded_after_the_upgrade(
        self,
        db: InfrahubDatabase,
        default_branch_changed_after_the_upgrade: UpgradedDatabase,
        dependency_provider: Provider,
    ) -> None:
        """Before the upgrade, the branch defined an attribute that its kind inherited. The test before this one merged a branch."""
        database = default_branch_changed_after_the_upgrade
        main = database.default_branch
        branch_name = INHERITED_ATTRIBUTE_DEFINED
        stored_on_the_default_branch = list((await _read_applied_changes(db=db, branch_name=main.name)).values())
        definition_of_serial = [
            "element_property TestingGauge.serial.inherited",
            "element_property TestingGauge.serial.label",
        ]
        label_of_name = ["element_property TestingGauge.name.label"]
        await BranchEditor(db=db, branch=database.branches[branch_name]).load(
            kind_definition("Gauge", attributes=[{**NAME, "label": "Gauge name"}], **INHERITS_INSTRUMENT)
        )
        [loaded] = (await _read_applied_changes(db=db, branch_name=branch_name)).values()
        assert loaded.content == (branch_name, SchemaChangeSource.USER, label_of_name)

        rebased = await rebase_branch(
            db=db,
            default_branch=main,
            branch=database.branches[branch_name],
            dependency_provider=dependency_provider,
        )

        application = await _read_applied_application(db=db, branch_name=branch_name)
        steps = await _read_changes_of_steps(db=db, application=application)
        nbr_default_branch_steps = len(stored_on_the_default_branch)
        assert nbr_default_branch_steps == 4
        assert [change for _, change in steps[:nbr_default_branch_steps]] == stored_on_the_default_branch
        [(_, built), (_, kept)] = steps[nbr_default_branch_steps:]
        assert built.content == (branch_name, SchemaChangeSource.UPGRADE, definition_of_serial)
        assert kept == loaded

        await merge_branch(
            db=db,
            branch=rebased,
            default_branch=main,
            dependency_provider=dependency_provider,
            user_id=USER_ID,
        )

        assert await _read_ids_of_merged_changes(db=db, branch_name=branch_name) == [
            built.schema_change_id,
            loaded.schema_change_id,
        ]
        merged = list((await _read_applied_changes(db=db, branch_name=main.name)).values())
        assert merged[:nbr_default_branch_steps] == stored_on_the_default_branch
        assert [change.content for change in merged[nbr_default_branch_steps:]] == [
            (main.name, SchemaChangeSource.UPGRADE, definition_of_serial),
            (main.name, SchemaChangeSource.USER, label_of_name),
        ]
        stored_schema = await registry.schema.load_schema_from_db(db=db, branch=main)
        gauge = stored_schema.get_node(name=GAUGE_KIND, duplicate=False)
        serial = gauge.get_attribute(name="serial")
        assert (serial.inherited, serial.label, gauge.get_attribute(name="name").label) == (
            False,
            "Serial number",
            "Gauge name",
        )
        await verify_graph(db=db)
