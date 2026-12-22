from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import InfrahubContext
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import InfrahubKind
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.protocols import CoreProposedChange
from infrahub.core.registry import registry
from infrahub.core.schema.constants import INTERNAL_SCHEMA_NODE_KINDS
from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationStatus,
    SchemaChangeStepStatus,
    SchemaChangeValidationResult,
)
from infrahub.core.schema_change.factory import build_merge_application_repository
from infrahub.database.validation import verify_graph
from infrahub.proposed_change.constants import ProposedChangeState
from infrahub.proposed_change.tasks import merge_proposed_change
from tests.component.core.merge.helpers import (
    WIDGET_COLOR,
    WIDGET_KIND,
    WIDGET_NAME,
    FinalValidation,
    components_of_a_merge,
    latest_merge_application,
    read_final_validations,
)
from tests.component.core.schema_change.helpers import load_schema_file
from tests.component.proposed_change.memory_kinds_schema_reader import stored_schema_with_memory_kinds
from tests.helpers.db_query_failer import DatabaseErrorQueryInfrahubDatabase
from tests.helpers.schema_load import widget_file

if TYPE_CHECKING:
    from fast_depends import Provider
    from prefect.client.schemas.objects import State

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

BRANCH_WITH_A_SHORTER_NAME = "widget-shorter-name"
BRANCH_WITH_A_DUPLICATE = "widget-duplicate"
BRANCH_WITH_A_COLOR = "widget-color"
BRANCH_WITH_A_RAISED_LIMIT = "widget-raised-limit"
NAME_CREATED_ON_BOTH_BRANCHES = "gear"
NAME_LONGER_THAN_THE_BRANCH_ALLOWS = "cog-with-a-long-name"
NAME_OF_THIRTY_CHARACTERS = "a widget name of 30 characters"
MAX_LENGTH_OF_THE_BRANCH = 8
FIRST_MAX_LENGTH_OF_THE_RAISED_LIMIT = 10
LAST_MAX_LENGTH_OF_THE_RAISED_LIMIT = 50
ATTRIBUTE_ADD_MIGRATION_QUERY = "migration_node_attribute_add_01"
DATABASE_MESSAGE = (
    f"Neo.DatabaseError.Statement.ExecutionFailed: could not write the value '{NAME_LONGER_THAN_THE_BRANCH_ALLOWS}'"
)


@dataclass(frozen=True)
class MergeAttempt:
    """One merge of a proposed change."""

    proposed_change_id: str
    proposed_change_state_before: str
    state: State


@dataclass(frozen=True)
class WidgetBranches:
    """Three branches of a default branch that holds widgets, each with a proposed change.

    The first branch limits the length of the name of a widget, and the default branch then created a widget with
    a longer name. The second branch and the default branch each created a widget with the same name. The third
    branch added the color of a widget, and its merge runs a migration on the widgets that the default branch
    created after it.
    """

    default_branch: Branch
    proposed_change_ids: dict[str, str]
    """The ID of the proposed change of each branch, by the name of the branch."""

    widget_of_the_default_branch_with_the_same_name: str


async def _create_widget(db: InfrahubDatabase, branch: Branch, name: str) -> Node:
    widget = await Node.init(db=db, schema=WIDGET_KIND, branch=branch)
    await widget.new(db=db, name=name)
    await widget.save(db=db)
    return widget


async def _create_account(db: InfrahubDatabase) -> str:
    account = await Node.init(db=db, schema=InfrahubKind.ACCOUNT)
    await account.new(db=db, name="merger", account_type="User", password="MergerPassword123")
    await account.save(db=db)
    return account.id


async def _create_merging_proposed_change(db: InfrahubDatabase, default_branch: Branch, source_branch: str) -> str:
    proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE, branch=default_branch)
    await proposed_change.new(
        db=db,
        name=f"merge-{source_branch}",
        source_branch=source_branch,
        destination_branch=default_branch.name,
        state=ProposedChangeState.MERGING.value,
    )
    await proposed_change.save(db=db)
    return proposed_change.id


async def _merge_proposed_change(
    *,
    db: InfrahubDatabase,
    database_of_the_merge: InfrahubDatabase,
    default_branch: Branch,
    proposed_change_id: str,
    account_id: str,
    dependency_provider: Provider,
) -> MergeAttempt:
    """Run the merge of a proposed change with the components of a merge.

    The workflows that the merge submits are held and none of them runs. The merge reads the stored schema with the
    kinds that the test holds in memory only.
    """
    proposed_change = await NodeManager.get_one(
        db=db, id=proposed_change_id, kind=CoreProposedChange, raise_on_error=True
    )

    async with components_of_a_merge(
        db=db, dependency_provider=dependency_provider, database_of_the_merge=database_of_the_merge
    ):
        with stored_schema_with_memory_kinds():
            state = await merge_proposed_change(
                proposed_change_id=proposed_change_id,
                proposed_change_name=proposed_change.name.value,
                context=InfrahubContext.init(
                    branch=default_branch, account=AccountSession(account_id=account_id, auth_type=AuthType.NONE)
                ),
                return_state=True,
            )
    return MergeAttempt(
        proposed_change_id=proposed_change_id,
        proposed_change_state_before=proposed_change.state.value.value,
        state=state,
    )


async def _proposed_change_state(db: InfrahubDatabase, proposed_change_id: str) -> str:
    proposed_change = await NodeManager.get_one(
        db=db, id=proposed_change_id, kind=CoreProposedChange, raise_on_error=True
    )
    return proposed_change.state.value.value


class TestMergeOfAProposedChangeWithSchemaChanges:
    """The last test merges its branch, so it runs after the tests that leave the default branch unchanged."""

    @pytest.fixture(scope="class")
    async def account_id(self, db: InfrahubDatabase, register_core_models_schema_scope_class: SchemaBranch) -> str:
        return await _create_account(db=db)

    @pytest.fixture(scope="class")
    async def widget_branches(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> WidgetBranches:
        default_branch = default_branch_scope_class
        await load_schema_file(db=db, branch=default_branch, schema_file=widget_file([WIDGET_NAME]))
        await _create_widget(db=db, branch=default_branch, name="sprocket")

        branch_with_a_shorter_name = await create_branch(branch_name=BRANCH_WITH_A_SHORTER_NAME, db=db)
        branch_with_a_duplicate = await create_branch(branch_name=BRANCH_WITH_A_DUPLICATE, db=db)
        branch_with_a_color = await create_branch(branch_name=BRANCH_WITH_A_COLOR, db=db)
        await _create_widget(db=db, branch=default_branch, name=NAME_LONGER_THAN_THE_BRANCH_ALLOWS)
        widget_of_the_default_branch = await _create_widget(
            db=db, branch=default_branch, name=NAME_CREATED_ON_BOTH_BRANCHES
        )

        await load_schema_file(
            db=db,
            branch=branch_with_a_shorter_name,
            schema_file=widget_file([{**WIDGET_NAME, "max_length": MAX_LENGTH_OF_THE_BRANCH}]),
        )
        await _create_widget(db=db, branch=branch_with_a_duplicate, name=NAME_CREATED_ON_BOTH_BRANCHES)
        await load_schema_file(db=db, branch=branch_with_a_color, schema_file=widget_file([WIDGET_NAME, WIDGET_COLOR]))
        return WidgetBranches(
            default_branch=default_branch,
            proposed_change_ids={
                branch_name: await _create_merging_proposed_change(
                    db=db, default_branch=default_branch, source_branch=branch_name
                )
                for branch_name in (BRANCH_WITH_A_SHORTER_NAME, BRANCH_WITH_A_DUPLICATE, BRANCH_WITH_A_COLOR)
            },
            widget_of_the_default_branch_with_the_same_name=widget_of_the_default_branch.id,
        )

    @pytest.fixture(scope="class")
    async def merge_refused_by_a_schema_change(
        self,
        db: InfrahubDatabase,
        widget_branches: WidgetBranches,
        account_id: str,
        dependency_provider_scope_class: Provider,
    ) -> MergeAttempt:
        return await _merge_proposed_change(
            db=db,
            database_of_the_merge=db,
            default_branch=widget_branches.default_branch,
            proposed_change_id=widget_branches.proposed_change_ids[BRANCH_WITH_A_SHORTER_NAME],
            account_id=account_id,
            dependency_provider=dependency_provider_scope_class,
        )

    @pytest.fixture(scope="class")
    async def merge_refused_by_a_constraint_of_the_data(
        self,
        db: InfrahubDatabase,
        widget_branches: WidgetBranches,
        account_id: str,
        dependency_provider_scope_class: Provider,
    ) -> MergeAttempt:
        return await _merge_proposed_change(
            db=db,
            database_of_the_merge=db,
            default_branch=widget_branches.default_branch,
            proposed_change_id=widget_branches.proposed_change_ids[BRANCH_WITH_A_DUPLICATE],
            account_id=account_id,
            dependency_provider=dependency_provider_scope_class,
        )

    @pytest.fixture(scope="class")
    async def merge_that_fails_in_a_migration(
        self,
        db: InfrahubDatabase,
        widget_branches: WidgetBranches,
        account_id: str,
        dependency_provider_scope_class: Provider,
    ) -> MergeAttempt:
        return await _merge_proposed_change(
            db=db,
            database_of_the_merge=DatabaseErrorQueryInfrahubDatabase.with_message(
                db=db, failing_query_names={ATTRIBUTE_ADD_MIGRATION_QUERY}, error_message=DATABASE_MESSAGE
            ),
            default_branch=widget_branches.default_branch,
            proposed_change_id=widget_branches.proposed_change_ids[BRANCH_WITH_A_COLOR],
            account_id=account_id,
            dependency_provider=dependency_provider_scope_class,
        )

    @pytest.fixture(scope="class")
    async def merge_of_a_limit_that_a_later_schema_change_raises(
        self,
        db: InfrahubDatabase,
        widget_branches: WidgetBranches,
        account_id: str,
        dependency_provider_scope_class: Provider,
    ) -> MergeAttempt:
        default_branch = widget_branches.default_branch
        branch = await create_branch(branch_name=BRANCH_WITH_A_RAISED_LIMIT, db=db)
        for max_length in (FIRST_MAX_LENGTH_OF_THE_RAISED_LIMIT, LAST_MAX_LENGTH_OF_THE_RAISED_LIMIT):
            await load_schema_file(
                db=db, branch=branch, schema_file=widget_file([{**WIDGET_NAME, "max_length": max_length}])
            )
        await _create_widget(db=db, branch=default_branch, name=NAME_OF_THIRTY_CHARACTERS)
        return await _merge_proposed_change(
            db=db,
            database_of_the_merge=db,
            default_branch=default_branch,
            proposed_change_id=await _create_merging_proposed_change(
                db=db, default_branch=default_branch, source_branch=BRANCH_WITH_A_RAISED_LIMIT
            ),
            account_id=account_id,
            dependency_provider=dependency_provider_scope_class,
        )

    async def test_merge_that_the_schema_changes_refuse_returns_the_refusal(
        self, db: InfrahubDatabase, widget_branches: WidgetBranches, merge_refused_by_a_schema_change: MergeAttempt
    ) -> None:
        attempt = merge_refused_by_a_schema_change

        assert attempt.state.is_failed()
        assert attempt.state.message == (
            "Schema change 'testingwidget_name_update_and_1_more' (version 2): The validation "
            "attribute.parameters.max_length.update of the attribute 'name' of 'TestingWidget' failed for 1 object. "
            "Cause: the change of 'parameters.max_length' on the attribute 'name' of 'TestingWidget'.\n"
            "Fix the objects that fail these validations, and merge again."
        )
        assert NAME_LONGER_THAN_THE_BRANCH_ALLOWS not in attempt.state.message
        assert attempt.proposed_change_state_before == "merging"
        assert await _proposed_change_state(db=db, proposed_change_id=attempt.proposed_change_id) == "open"

        application = await build_merge_application_repository(db=db).get_latest_merge_application(
            source_branch=BRANCH_WITH_A_SHORTER_NAME
        )
        assert application is not None
        assert application.application.status is SchemaChangeApplicationStatus.REFUSED
        assert application.application.error == attempt.state.message
        assert (await Branch.get_by_name(db=db, name=BRANCH_WITH_A_SHORTER_NAME)).status is BranchStatus.OPEN
        widget = registry.schema.get_node_schema(
            name=WIDGET_KIND, branch=widget_branches.default_branch, duplicate=False
        )
        assert widget.get_attribute(name="name").max_length is None

    async def test_merge_refused_by_data_constraints_directs_the_reviewer_to_the_saved_result(
        self,
        db: InfrahubDatabase,
        widget_branches: WidgetBranches,
        merge_refused_by_a_constraint_of_the_data: MergeAttempt,
    ) -> None:
        attempt = merge_refused_by_a_constraint_of_the_data

        assert attempt.state.is_failed()
        assert attempt.state.message == (
            "Cannot merge because data constraints failed. "
            "See the pre-merge results on the source branch for details you have permission to view."
        )
        assert attempt.proposed_change_state_before == "merging"
        assert await _proposed_change_state(db=db, proposed_change_id=attempt.proposed_change_id) == "open"
        assert (await Branch.get_by_name(db=db, name=BRANCH_WITH_A_DUPLICATE)).status is BranchStatus.OPEN
        widgets_with_the_name = await NodeManager.query(
            db=db,
            schema=WIDGET_KIND,
            branch=widget_branches.default_branch,
            filters={"name__value": NAME_CREATED_ON_BOTH_BRANCHES},
        )
        assert [widget.id for widget in widgets_with_the_name] == [
            widget_branches.widget_of_the_default_branch_with_the_same_name
        ]

    async def test_merge_that_fails_after_its_first_write_returns_what_failed(
        self, db: InfrahubDatabase, widget_branches: WidgetBranches, merge_that_fails_in_a_migration: MergeAttempt
    ) -> None:
        attempt = merge_that_fails_in_a_migration

        assert attempt.state.is_failed()
        assert attempt.state.message == (
            "Failed to merge branch 'widget-color': the schema change 'testingwidget_color_add' (version 2) failed "
            "in the migration node.attribute.add on schema/TestingWidget/color. The merge was rolled back and the "
            "default branch is unchanged. Fix the cause and merge again."
        )
        assert "Neo." not in attempt.state.message
        assert NAME_LONGER_THAN_THE_BRANCH_ALLOWS not in attempt.state.message
        assert attempt.proposed_change_state_before == "merging"
        assert await _proposed_change_state(db=db, proposed_change_id=attempt.proposed_change_id) == "open"

        application = await build_merge_application_repository(db=db).get_latest_merge_application(
            source_branch=BRANCH_WITH_A_COLOR
        )
        assert application is not None
        assert application.application.status is SchemaChangeApplicationStatus.ROLLED_BACK
        assert application.application.error == attempt.state.message
        assert [step.status for step in application.steps] == [SchemaChangeStepStatus.FAILED]
        assert (await Branch.get_by_name(db=db, name=BRANCH_WITH_A_COLOR)).status is BranchStatus.OPEN
        widget = registry.schema.get_node_schema(
            name=WIDGET_KIND, branch=widget_branches.default_branch, duplicate=False
        )
        assert [attribute.name for attribute in widget.attributes if not attribute.inherited] == ["name"]
        await verify_graph(db=db, kinds=[WIDGET_KIND, *INTERNAL_SCHEMA_NODE_KINDS])

    async def test_value_longer_than_a_limit_that_a_later_schema_change_raises_does_not_stop_the_merge(
        self,
        db: InfrahubDatabase,
        widget_branches: WidgetBranches,
        merge_of_a_limit_that_a_later_schema_change_raises: MergeAttempt,
    ) -> None:
        attempt = merge_of_a_limit_that_a_later_schema_change_raises

        assert attempt.state.is_completed()
        assert await _proposed_change_state(db=db, proposed_change_id=attempt.proposed_change_id) == "merged"
        application = await latest_merge_application(db=db, branch_name=BRANCH_WITH_A_RAISED_LIMIT)
        assert application.application.status is SchemaChangeApplicationStatus.APPLIED
        assert [step.status for step in application.steps] == [SchemaChangeStepStatus.APPLIED] * 2
        assert await read_final_validations(db=db, branch_name=BRANCH_WITH_A_RAISED_LIMIT) == [
            FinalValidation(
                constraint_name="attribute.parameters.max_length.update",
                path="schema/TestingWidget/name/parameters.max_length",
                result=SchemaChangeValidationResult.PASSED,
            )
        ]
        assert (await Branch.get_by_name(db=db, name=BRANCH_WITH_A_RAISED_LIMIT)).status is BranchStatus.MERGED
        widget = registry.schema.get_node_schema(
            name=WIDGET_KIND, branch=widget_branches.default_branch, duplicate=False
        )
        assert widget.get_attribute(name="name").max_length == LAST_MAX_LENGTH_OF_THE_RAISED_LIMIT
        widgets = await NodeManager.query(db=db, schema=WIDGET_KIND, branch=widget_branches.default_branch)
        assert sorted(node.get_attribute("name").value for node in widgets) == sorted(
            [
                NAME_OF_THIRTY_CHARACTERS,
                NAME_LONGER_THAN_THE_BRANCH_ALLOWS,
                NAME_CREATED_ON_BOTH_BRANCHES,
                "sprocket",
            ]
        )
