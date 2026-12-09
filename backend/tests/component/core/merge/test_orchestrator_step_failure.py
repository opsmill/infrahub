from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest
from fast_depends import dependency_provider as provider

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.merge.write_blocker import MergeWriteBlocker
from infrahub.core.registry import registry
from infrahub.core.schema.constants import INTERNAL_SCHEMA_NODE_KINDS
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus, SchemaChangeStepStatus
from infrahub.core.schema_change.factory import build_merge_application_repository
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from infrahub.exceptions import MergeFailedError
from tests.component.core.schema_change.helpers import read_schema_change_records

from .helpers import (
    WIDGET_KIND,
    BranchWithTwoSchemaChanges,
    DefaultBranchState,
    FailedMerge,
    MergeFailure,
    build_branch_with_two_schema_changes,
    fail_after_the_save_of_a_step,
    fail_at_the_final_check,
    fail_at_the_write_of_the_copies,
    fail_in_the_graph_merge,
    fail_merge_with_the_components_of_a_merge,
    merge_with_the_components_of_a_merge,
    read_default_branch_state,
)

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

USER_ID = "4d0c7e2a-6b19-4f3e-8a52-c1d9e7f30b64"
BRANCH_NAME = "widget-finish"


@dataclass(frozen=True)
class FailedMergeCase:
    name: str
    fail_at: MergeFailure
    expected_message: str
    schema_saved_before_the_failure: bool
    expected_step_statuses: list[SchemaChangeStepStatus]
    """The status of the two steps of the application once the merge is rolled back."""


FAILED_MERGE_CASES: list[FailedMergeCase] = [
    FailedMergeCase(
        name="graph_merge",
        fail_at=fail_in_the_graph_merge,
        expected_message=(
            "Failed to merge branch 'widget-finish': the merge of the branch's data failed, and the task log of the "
            "merge holds its error. The merge was rolled back and the default branch is unchanged. Fix the cause and "
            "merge again."
        ),
        schema_saved_before_the_failure=False,
        expected_step_statuses=[SchemaChangeStepStatus.NOT_REACHED, SchemaChangeStepStatus.NOT_REACHED],
    ),
    FailedMergeCase(
        name="first_step",
        fail_at=fail_after_the_save_of_a_step(failing_step=1),
        expected_message=(
            "Failed to merge branch 'widget-finish': the schema change "
            "'testingwidget_description_update_and_1_more' (version 2) failed in the save of the schema. The merge "
            "was rolled back and the default branch is unchanged. Fix the cause and merge again."
        ),
        schema_saved_before_the_failure=True,
        expected_step_statuses=[SchemaChangeStepStatus.FAILED, SchemaChangeStepStatus.NOT_REACHED],
    ),
    FailedMergeCase(
        name="second_step",
        fail_at=fail_after_the_save_of_a_step(failing_step=2),
        expected_message=(
            "Failed to merge branch 'widget-finish': the schema change "
            "'testingwidget_description_update_and_1_more' (version 3) failed in the save of the schema. The merge "
            "was rolled back and the default branch is unchanged. Fix the cause and merge again."
        ),
        schema_saved_before_the_failure=True,
        expected_step_statuses=[SchemaChangeStepStatus.ROLLED_BACK, SchemaChangeStepStatus.FAILED],
    ),
    FailedMergeCase(
        name="final_check",
        fail_at=fail_at_the_final_check,
        expected_message=(
            "Failed to merge branch 'widget-finish': the final check failed. The merge was rolled back and the default "
            "branch is unchanged. Fix the cause and merge again."
        ),
        schema_saved_before_the_failure=True,
        expected_step_statuses=[SchemaChangeStepStatus.ROLLED_BACK, SchemaChangeStepStatus.ROLLED_BACK],
    ),
    FailedMergeCase(
        name="write_of_the_copies",
        fail_at=fail_at_the_write_of_the_copies,
        expected_message=(
            "Failed to merge branch 'widget-finish': the write of the schema changes of the default branch failed. "
            "The merge was rolled back and the default branch is unchanged. Fix the cause and merge again."
        ),
        schema_saved_before_the_failure=True,
        expected_step_statuses=[SchemaChangeStepStatus.ROLLED_BACK, SchemaChangeStepStatus.ROLLED_BACK],
    ),
]


@dataclass(frozen=True)
class FailedMergeRun:
    """One merge of the branch that failed at the point of its case and was rolled back."""

    case: FailedMergeCase
    failed: FailedMerge
    state_before: DefaultBranchState
    applications_before: list[str]
    """The ID of each application of a merge of the branch that the database held before this merge."""


async def _merge_application_ids(db: InfrahubDatabase) -> list[str]:
    """Return the ID of each application of a merge of the branch."""
    return sorted(
        uuid
        for uuid, record in (await read_schema_change_records(db=db)).items()
        if record.label == "SchemaChangeApplication" and record.properties.get("source_branch") == BRANCH_NAME
    )


class TestMergeThatFailsAtEachPoint:
    """A merge that fails after its first write leaves the default branch as it was, and its application rolled back.

    The merges run on the same branch, one after the other: each one is rolled back, which leaves the branch open
    for the next one. The last test merges the branch once every other one ran.
    """

    @pytest.fixture(scope="class")
    def dependency_provider(self) -> Provider:
        return provider

    @pytest.fixture(scope="class")
    async def branch_with_two_schema_changes(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> BranchWithTwoSchemaChanges:
        return await build_branch_with_two_schema_changes(
            db=db, default_branch=default_branch_scope_class, branch_name=BRANCH_NAME
        )

    @pytest.fixture(scope="class", params=[pytest.param(case, id=case.name) for case in FAILED_MERGE_CASES])
    async def failed_merge(
        self,
        request: pytest.FixtureRequest,
        db: InfrahubDatabase,
        branch_with_two_schema_changes: BranchWithTwoSchemaChanges,
        dependency_provider: Provider,
    ) -> FailedMergeRun:
        case: FailedMergeCase = request.param
        default_branch = branch_with_two_schema_changes.default_branch
        state_before = await read_default_branch_state(db=db, default_branch=default_branch)
        applications_before = await _merge_application_ids(db=db)
        return FailedMergeRun(
            case=case,
            failed=await fail_merge_with_the_components_of_a_merge(
                db=db,
                branch_name=BRANCH_NAME,
                default_branch=default_branch,
                dependency_provider=dependency_provider,
                user_id=USER_ID,
                fail_at=case.fail_at,
            ),
            state_before=state_before,
            applications_before=applications_before,
        )

    async def test_merge_raises_one_error_that_names_the_part_that_failed(self, failed_merge: FailedMergeRun) -> None:
        error = failed_merge.failed.error

        assert type(error) is MergeFailedError
        assert str(error) == failed_merge.case.expected_message
        assert isinstance(error.__cause__, Exception)

    async def test_stored_schema_its_hash_and_the_registry_are_the_ones_from_before_the_merge(
        self,
        db: InfrahubDatabase,
        branch_with_two_schema_changes: BranchWithTwoSchemaChanges,
        failed_merge: FailedMergeRun,
    ) -> None:
        default_branch = branch_with_two_schema_changes.default_branch
        hash_before = branch_with_two_schema_changes.stored_hash
        failure_point = failed_merge.failed.failure_point

        assert len(failure_point.stored_hashes) == 1
        assert (failure_point.stored_hashes[0] != hash_before) is failed_merge.case.schema_saved_before_the_failure

        stored_default_branch = await Branch.get_by_name(db=db, name=default_branch.name)
        stored_schema = await registry.schema.load_schema_from_db(db=db, branch=stored_default_branch)
        registry_schema = registry.schema.get_schema_branch(name=default_branch.name)
        assert stored_default_branch.active_schema_hash.main == hash_before
        assert stored_default_branch.schema_changed_at == branch_with_two_schema_changes.schema_changed_at
        assert stored_schema.get_hash_full().main == hash_before
        assert registry_schema.get_hash_full().main == hash_before
        assert registry.branch[default_branch.name].active_schema_hash.main == hash_before
        assert default_branch.active_schema_hash.main == hash_before
        for schema in (stored_schema, registry_schema):
            widget = schema.get(name=WIDGET_KIND, duplicate=False)
            assert [attribute.name for attribute in widget.attributes if not attribute.inherited] == ["name"]
            assert widget.description == "A part"

        assert (await Branch.get_by_name(db=db, name=BRANCH_NAME)).status is BranchStatus.OPEN
        assert await MergeWriteBlocker(cache=failed_merge.failed.cache).get() is None

    async def test_default_branch_holds_the_edges_and_the_vertex_metadata_from_before_the_merge(
        self,
        db: InfrahubDatabase,
        branch_with_two_schema_changes: BranchWithTwoSchemaChanges,
        failed_merge: FailedMergeRun,
    ) -> None:
        state_after = await read_default_branch_state(
            db=db, default_branch=branch_with_two_schema_changes.default_branch
        )

        assert state_after.edges == failed_merge.state_before.edges
        assert state_after.vertex_metadata == failed_merge.state_before.vertex_metadata
        await verify_graph(db=db, kinds=[WIDGET_KIND, *INTERNAL_SCHEMA_NODE_KINDS])

    async def test_application_is_rolled_back_with_the_status_of_each_step(
        self, db: InfrahubDatabase, failed_merge: FailedMergeRun
    ) -> None:
        merging_branch = await Branch.get_by_name(db=db, name=BRANCH_NAME)
        assert merging_branch.merge_started_at is not None

        application = await build_merge_application_repository(db=db).get_merge_application(
            source_branch=BRANCH_NAME, merge_at=Timestamp(merging_branch.merge_started_at)
        )

        assert application is not None
        assert application.application.status is SchemaChangeApplicationStatus.ROLLED_BACK
        assert application.application.error == failed_merge.case.expected_message
        assert [step.status for step in application.steps] == failed_merge.case.expected_step_statuses

    async def test_application_of_the_failed_merge_before_it_is_replaced(
        self, db: InfrahubDatabase, failed_merge: FailedMergeRun
    ) -> None:
        applications = await _merge_application_ids(db=db)

        assert len(applications) == 1
        assert applications[0] not in failed_merge.applications_before

    async def test_merge_after_the_failed_merges_replaces_their_application_and_applies_both_schema_changes(
        self,
        db: InfrahubDatabase,
        branch_with_two_schema_changes: BranchWithTwoSchemaChanges,
        dependency_provider: Provider,
    ) -> None:
        default_branch = branch_with_two_schema_changes.default_branch
        applications_before = await _merge_application_ids(db=db)
        assert len(applications_before) == 1

        merge = await merge_with_the_components_of_a_merge(
            db=db,
            branch=await Branch.get_by_name(db=db, name=BRANCH_NAME),
            default_branch=default_branch,
            dependency_provider=dependency_provider,
            user_id=USER_ID,
        )

        applications = await _merge_application_ids(db=db)
        assert len(applications) == 1
        assert applications[0] not in applications_before
        application = await build_merge_application_repository(db=db).get_merge_application(
            source_branch=BRANCH_NAME, merge_at=merge.merge_at
        )
        assert application is not None
        assert application.application.uuid == applications[0]
        assert application.application.status is SchemaChangeApplicationStatus.APPLIED
        assert [step.status for step in application.steps] == [
            SchemaChangeStepStatus.APPLIED,
            SchemaChangeStepStatus.APPLIED,
        ]
        widget = registry.schema.get_schema_branch(name=default_branch.name).get(name=WIDGET_KIND, duplicate=False)
        assert [attribute.name for attribute in widget.attributes if not attribute.inherited] == [
            "color",
            "name",
            "serial",
        ]
        assert widget.description == "A part with a color and a serial"
        assert (await Branch.get_by_name(db=db, name=BRANCH_NAME)).status is BranchStatus.MERGED
        await verify_graph(db=db, kinds=[WIDGET_KIND, *INTERNAL_SCHEMA_NODE_KINDS])
