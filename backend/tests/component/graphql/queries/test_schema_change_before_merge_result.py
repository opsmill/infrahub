from __future__ import annotations

from dataclasses import dataclass, replace
from inspect import isawaitable
from typing import TYPE_CHECKING

import pytest

from infrahub import config
from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.core.account import GlobalPermission
from infrahub.core.constants import GlobalPermissions, PermissionDecision, SchemaPathType
from infrahub.core.initialization import create_branch
from infrahub.core.merge.constraints import MergeConstraintValidationResult
from infrahub.core.path import SchemaPath
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema_change.before_merge.models import BeforeMergeMigrationCounts, BeforeMergeStepValidation
from infrahub.core.schema_change.before_merge.record_builder import BeforeMergeRecordBuilder
from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationStatus,
    SchemaChangeStepDirection,
    SchemaChangeStepStatus,
    SchemaOperationSection,
)
from infrahub.core.schema_change.factory import (
    build_before_merge_result_repository,
    build_merge_application_repository,
    build_schema_change_repository,
)
from infrahub.core.schema_change.merge_application_repository import SchemaChangeCopy
from infrahub.core.schema_change.replay.conflict_resolutions import ConflictSide, SchemaConflictResolutions
from infrahub.core.schema_change.replay.name_lineage import SchemaElementKey
from infrahub.core.schema_change.replay.renamed_field_detector import RenamedFieldRefusal
from infrahub.core.timestamp import Timestamp
from infrahub.graphql.initialization import prepare_graphql_params
from tests.component.core.schema_change.before_merge.helpers import result_with_data_validation
from tests.component.core.schema_change.failing_node_helpers import create_named_node, create_viewer
from tests.component.core.schema_change.helpers import (
    build_direct_planned_step,
    pinned_apply_grace_period,
    store_applied_schema_change,
)
from tests.helpers.db_query_counter import CountingInfrahubDatabase
from tests.helpers.graphql import graphql, graphql_query
from tests.helpers.schema import load_schema
from tests.helpers.schema.tag import TAG
from tests.helpers.schema_change import stage_seeded_change, stated_cause
from tests.unit.core.merge.helpers import NODE_VALUE, errored_outcome, failed_outcome, passed_outcome
from tests.unit.core.schema_change.replay.helpers import rename_element, set_element_property

if TYPE_CHECKING:
    from graphql import GraphQLFieldResolver, GraphQLResolveInfo

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

DEVICE = "DcimDevice"
RESULT = "InfrahubSchemaChangeBeforeMergeResult"
STATUS_QUERY = """
{
  InfrahubSchemaChangeBeforeMergeResult {
    status stage error refusals
    steps { count edges { node { position } } }
    data_validations { count edges { node { position } } }
  }
}
"""
RESULT_QUERY = """
{
  InfrahubSchemaChangeBeforeMergeResult {
    impact_type status stage refusals
    steps {
      count
      edges {
        node {
          position direction status target_version
          validations { ...Validations }
        }
      }
    }
    data_validations { ...Validations }
  }
}
fragment Validations on InfrahubSchemaChangeValidations {
  count
  edges {
    node {
      result
      causes { position }
      failing_nodes { total count hidden_count edges { node { id kind detail } } }
    }
  }
}
"""


@dataclass(frozen=True)
class StoredResult:
    branch: Branch
    sessions: dict[PermissionDecision | None, AccountSession]
    branch_device: str
    main_device: str
    default_step: BeforeMergeStepValidation
    branch_step: BeforeMergeStepValidation


@dataclass(frozen=True)
class RecalculationCase:
    name: str
    selection: str
    with_step: bool = False


RECALCULATION_CASES: list[RecalculationCase] = [
    RecalculationCase(name="data_validations", selection="data_validations { count edges { node { result } } }"),
    RecalculationCase(name="steps", selection="steps { count edges { node { status } } }", with_step=True),
    RecalculationCase(
        name="validations", selection="steps { edges { node { validations { count } } } }", with_step=True
    ),
    RecalculationCase(name="migrations", selection="steps { edges { node { migrations { count } } } }", with_step=True),
    RecalculationCase(
        name="failing_nodes", selection="data_validations { edges { node { failing_nodes { total } } } }"
    ),
]


class TestBeforeMergeResult:
    @pytest.fixture(scope="class")
    async def stored(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        default_permission_backend_scope_class: None,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> StoredResult:
        main = default_branch_scope_class
        device = TAG.duplicate()
        device.namespace = "Dcim"
        device.name = device.label = "Device"
        await load_schema(db=db, schema=SchemaRoot(nodes=[device]))
        sessions: dict[PermissionDecision | None, AccountSession] = {
            decision: await create_viewer(db=db, name=decision.name.lower(), viewable=[("Dcim", "Device", decision)])
            for decision in PermissionDecision
        }
        sessions[None] = await create_viewer(
            db=db,
            name="merge-only",
            viewable=[],
            global_permissions=[
                GlobalPermission(
                    action=GlobalPermissions.MERGE_BRANCH.value, decision=PermissionDecision.ALLOW_ALL.value
                )
            ],
        )
        account_id = sessions[PermissionDecision.ALLOW_ALL].account_id
        branch = await create_branch(db=db, branch_name="add-devices")
        branch_device = await create_named_node(db=db, branch=branch, kind=DEVICE, name="branch-router")
        main_device = await create_named_node(db=db, branch=main, kind=DEVICE, name="main-router")
        changes = build_schema_change_repository(db=db)
        rename = rename_element(
            kind=DEVICE, section=SchemaOperationSection.ATTRIBUTES, name="description", new_name="notes"
        )
        unique = set_element_property(
            kind=DEVICE, section=SchemaOperationSection.ATTRIBUTES, name="name", property_name="unique", value=True
        )
        first = await store_applied_schema_change(repository=changes, branch=main.name, operations=[rename], version=1)
        second = await store_applied_schema_change(
            repository=changes, branch=branch.name, operations=[unique], version=1
        )
        default_step = build_direct_planned_step(schema_change_id=first.schema_change_id, operations=[rename])
        branch_step = build_direct_planned_step(schema_change_id=second.schema_change_id, operations=[unique])
        refusal = RenamedFieldRefusal(
            field=SchemaElementKey(kind=DEVICE, section=SchemaOperationSection.ATTRIBUTES, name="description"),
            new_name="notes",
            renamed_by=ConflictSide.DEFAULT_BRANCH,
            schema_change=default_step.schema_change,
            node_ids=(branch_device.id, main_device.id),
            nodes_total=2,
        )
        path = SchemaPath(
            path_type=SchemaPathType.ATTRIBUTE, schema_kind=DEVICE, field_name="name", property_name="unique"
        )
        failed = failed_outcome(constraint_name="attribute.unique.update", path=path, total=1)
        steps = (
            BeforeMergeStepValidation(
                step=replace(default_step, direction=SchemaChangeStepDirection.DEFAULT_ON_BRANCH),
                status=SchemaChangeStepStatus.PASSES,
                validations=(),
                target_version=None,
            ),
            BeforeMergeStepValidation(
                step=replace(branch_step, direction=SchemaChangeStepDirection.BRANCH_ON_DEFAULT),
                status=SchemaChangeStepStatus.WOULD_FAIL,
                validations=(
                    replace(failed, failing_node_ids=(branch_device.id,), causes=(stated_cause(position=0),)),
                ),
                target_version=2,
            ),
        )
        data_validations = (
            replace(failed, failing_node_ids=(main_device.id,)),
            passed_outcome(constraint_name="attribute.optional.update", path=path),
        )
        result = result_with_data_validation(branch=branch, schema=register_core_models_schema_scope_class)
        result = replace(
            result,
            reading=replace(
                result.reading,
                default_branch=main,
                facts=replace(
                    result.reading.facts,
                    calculated_at=Timestamp(),
                    branched_from=Timestamp(branch.get_branched_from()),
                    schema_hash=branch.active_schema_hash.main,
                    default_branch_schema_hash=main.active_schema_hash.main,
                    branch_version=1,
                    default_branch_version=1,
                    resolutions_hash=SchemaConflictResolutions().hash(),
                ),
                refusals=(refusal.count_message,),
                merge_refusals=(refusal.message,),
            ),
            validation=replace(
                result.validation,
                steps=steps,
                constraint_result=MergeConstraintValidationResult(validations=data_validations),
            ),
            counts=BeforeMergeMigrationCounts(by_step=((), ())),
        )
        records = BeforeMergeRecordBuilder().build(result=result, user_id=account_id)
        await build_before_merge_result_repository(db=db).store_done(branch=branch.name, records=records)
        return StoredResult(
            branch=branch,
            sessions=sessions,
            branch_device=branch_device.id,
            main_device=main_device.id,
            default_step=steps[0],
            branch_step=steps[1],
        )

    @pytest.fixture(scope="class")
    async def rolled_back_application(
        self, db: InfrahubDatabase, stored: StoredResult, default_branch_scope_class: Branch, staged_branch: Branch
    ) -> str:
        merges = build_merge_application_repository(db=db)
        user_id = stored.sessions[PermissionDecision.ALLOW_ALL].account_id
        main = default_branch_scope_class.name
        for branch in (stored.branch, staged_branch):
            refused = await merges.create_merge_application(
                target_branch=main,
                source_branch=branch.name,
                branched_from=Timestamp(branch.get_branched_from()),
                at=Timestamp(),
                steps=[stored.default_step.step],
                user_id=user_id,
            )
            assert await merges.close_merge_application(
                application_id=refused.application_id,
                status=SchemaChangeApplicationStatus.REFUSED,
                error="The merge was refused.",
                user_id=user_id,
            )

        application = await merges.create_merge_application(
            target_branch=main,
            source_branch=stored.branch.name,
            branched_from=Timestamp(stored.branch.get_branched_from()),
            at=Timestamp(),
            steps=[stored.branch_step.step],
            user_id=user_id,
        )
        (step_id,) = application.step_ids
        assert await merges.mark_step_running(step_id=step_id, at=Timestamp())
        assert await merges.mark_step_applied(step_id=step_id)
        path = stored.branch_step.validations[0].schema_path
        await merges.create_final_validation_records(
            application_id=application.application_id,
            validations=[
                replace(stored.branch_step.validations[0], causes=()),
                replace(errored_outcome(constraint_name="attribute.unique.update", path=path), error="Check failed."),
            ],
        )
        assert await merges.close_merge_application(
            application_id=application.application_id,
            status=SchemaChangeApplicationStatus.ROLLED_BACK,
            error="The final check failed.",
            user_id=user_id,
        )
        return application.application_id

    async def test_anonymous_session_is_refused(
        self, db: InfrahubDatabase, stored: StoredResult, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(config.SETTINGS.main, "allow_anonymous_access", True)
        result = await graphql_query(
            db=db,
            branch=stored.branch,
            query="{ InfrahubSchemaChangeBeforeMergeResult { status } }",
            account_session=AccountSession(authenticated=False, account_id="anonymous", auth_type=AuthType.NONE),
        )
        assert result.errors
        assert [error.message for error in result.errors] == ["Authentication is required to perform this operation"]
        assert result.data == {RESULT: None}

    @pytest.fixture(scope="class")
    async def staged_branch(self, db: InfrahubDatabase, stored: StoredResult) -> Branch:
        branch = await create_branch(db=db, branch_name="staged-only")
        await stage_seeded_change(db=db, branch_name=branch.name)
        return branch

    async def test_default_branch_and_branch_without_a_result_return_null(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, stored: StoredResult, staged_branch: Branch
    ) -> None:
        for branch in (default_branch_scope_class, staged_branch):
            result = await graphql_query(
                db=db, branch=branch, query=STATUS_QUERY, account_session=stored.sessions[PermissionDecision.ALLOW_ALL]
            )
            assert result.errors is None
            assert result.data == {RESULT: None}

    @pytest.mark.parametrize("decision", [*PermissionDecision, pytest.param(None, id="merge_only")])
    async def test_steps_and_data_validations_require_view_on_both_branches_to_show_failing_nodes(
        self, db: InfrahubDatabase, stored: StoredResult, decision: PermissionDecision | None
    ) -> None:
        result = await graphql_query(
            db=db, branch=stored.branch, query=RESULT_QUERY, account_session=stored.sessions[decision]
        )
        assert result.errors is None
        assert result.data
        impact = result.data[RESULT]
        assert impact["impact_type"] == "BEFORE_MERGE"
        assert impact["status"] == "DONE"
        assert impact["stage"] is None
        assert impact["refusals"] == [
            "The default branch renamed the attribute 'description' of 'DcimDevice' to 'notes', and the branch changed "
            "its value on 2 nodes. Set the value of 'description' on the branch back to its value when the branch was "
            "created or last rebased, rebase the branch, then set the value again under the name 'notes'."
        ]
        steps = impact["steps"]
        assert steps["count"] == 2
        first, second = [edge["node"] for edge in steps["edges"]]
        assert first == {
            "position": 0,
            "direction": "DEFAULT_ON_BRANCH",
            "status": "PASSES",
            "target_version": None,
            "validations": {"count": 0, "edges": []},
        }
        assert second["position"] == 1
        assert second["direction"] == "BRANCH_ON_DEFAULT"
        assert second["status"] == "WOULD_FAIL"
        assert second["target_version"] == 2
        assert second["validations"]["count"] == 1
        (step_validation,) = second["validations"]["edges"]
        assert step_validation["node"]["causes"] == [{"position": 0}]
        assert impact["data_validations"]["count"] == 2
        failed, passed = impact["data_validations"]["edges"]
        assert failed["node"]["causes"] == []
        assert passed["node"] == {
            "result": "PASSED",
            "causes": [],
            "failing_nodes": {"total": 0, "count": 0, "hidden_count": 0, "edges": []},
        }
        for validation, device in ((step_validation, stored.branch_device), (failed, stored.main_device)):
            assert validation["node"]["result"] == "FAILED"
            if decision == PermissionDecision.ALLOW_ALL:
                assert validation["node"]["failing_nodes"] == {
                    "total": 1,
                    "count": 1,
                    "hidden_count": 0,
                    "edges": [{"node": {"id": device, "kind": DEVICE, "detail": f"serial='{NODE_VALUE}'"}}],
                }
            else:
                assert validation["node"]["failing_nodes"] == {"total": 1, "count": 0, "hidden_count": 1, "edges": []}

    async def test_counts_load_no_child_records_or_unrequested_merge_steps(
        self, db: InfrahubDatabase, stored: StoredResult, rolled_back_application: str
    ) -> None:
        counting_db = CountingInfrahubDatabase.from_db(db=db)
        result = await graphql_query(
            db=counting_db,
            branch=stored.branch,
            account_session=stored.sessions[PermissionDecision.ALLOW_ALL],
            query="""{
              InfrahubSchemaChangeBeforeMergeResult {
                steps { count }
                data_validations { count }
                merge_application { id final_validations { count } }
              }
            }""",
        )
        assert result.errors is None
        assert result.data == {
            RESULT: {
                "steps": {"count": 2},
                "data_validations": {"count": 2},
                "merge_application": {"id": rolled_back_application, "final_validations": {"count": 2}},
            }
        }
        for name in (
            "schema-change-impact-step-page",
            "schema-change-impact-validation-page",
            "schema-change-application-validation-page",
        ):
            assert counting_db.count_for(name) == 1
            assert counting_db.items_for(name, "records") == 0
        assert counting_db.count_for("schema-change-merge-application") == 1
        assert counting_db.items_for("schema-change-merge-application", "steps") == 0
        assert counting_db.count_for("schema-change-step-page") == 0

    async def test_only_totals_are_read_for_failing_nodes_across_a_page(
        self, db: InfrahubDatabase, stored: StoredResult
    ) -> None:
        counting_db = CountingInfrahubDatabase.from_db(db=db)
        result = await graphql_query(
            db=counting_db,
            branch=stored.branch,
            account_session=stored.sessions[PermissionDecision.ALLOW_ALL],
            query="""{
              InfrahubSchemaChangeBeforeMergeResult {
                data_validations { edges { node { failing_nodes { failures: total } } } }
              }
            }""",
        )
        assert result.errors is None
        assert result.data == {
            RESULT: {
                "data_validations": {
                    "edges": [
                        {"node": {"failing_nodes": {"failures": 1}}},
                        {"node": {"failing_nodes": {"failures": 0}}},
                    ]
                }
            }
        }
        assert counting_db.count_for("schema-change-validation-failing-node-totals") == 1
        assert counting_db.rows_for("schema-change-validation-failing-node-totals") == 2
        assert counting_db.count_for("schema-change-validation-failing-nodes") == 0
        assert counting_db.count_for("node_list_get_stored_labels") == 0

    async def test_same_page_can_request_counts_records_and_causes_through_aliases_and_fragments(
        self, db: InfrahubDatabase, stored: StoredResult
    ) -> None:
        result = await graphql_query(
            db=db,
            branch=stored.branch,
            account_session=stored.sessions[PermissionDecision.ALLOW_ALL],
            query="""
              {
                InfrahubSchemaChangeBeforeMergeResult {
                  steps(offset: 1) { edges { node {
                    summary: validations { count }
                    outcomes: validations { edges { node { result } } }
                    detail: validations { ...Causes }
                  } } }
                }
              }
              fragment Causes on InfrahubSchemaChangeValidations {
                edges { node { sources: causes { position } } }
              }
            """,
        )
        assert result.errors is None
        assert result.data == {
            RESULT: {
                "steps": {
                    "edges": [
                        {
                            "node": {
                                "summary": {"count": 1},
                                "outcomes": {"edges": [{"node": {"result": "FAILED"}}]},
                                "detail": {"edges": [{"node": {"sources": [{"position": 0}]}}]},
                            }
                        }
                    ]
                }
            }
        }

    async def test_data_validation_pages_keep_the_count_and_order(
        self, db: InfrahubDatabase, stored: StoredResult
    ) -> None:
        result = await graphql_query(
            db=db,
            branch=stored.branch,
            account_session=stored.sessions[PermissionDecision.ALLOW_ALL],
            query="""{
              InfrahubSchemaChangeBeforeMergeResult {
                first: data_validations(limit: 1) { count edges { node { position } } }
                second: data_validations(limit: 1, offset: 1) { count edges { node { position } } }
              }
            }""",
        )
        assert result.errors is None
        assert result.data == {
            RESULT: {
                "first": {"count": 2, "edges": [{"node": {"position": 0}}]},
                "second": {"count": 2, "edges": [{"node": {"position": 1}}]},
            }
        }

    @pytest.fixture(scope="class")
    async def recalculation_branch(self, db: InfrahubDatabase, stored: StoredResult) -> Branch:
        return await create_branch(db=db, branch_name="recalculate")

    @pytest.mark.parametrize("field", ["steps", "final_validations"])
    async def test_empty_page_of_a_refused_merge_is_unavailable_after_deletion(
        self,
        db: InfrahubDatabase,
        stored: StoredResult,
        default_branch_scope_class: Branch,
        recalculation_branch: Branch,
        field: str,
    ) -> None:
        viewer = stored.sessions[PermissionDecision.ALLOW_ALL]
        repository = build_merge_application_repository(db=db)
        branch = recalculation_branch.name
        created = await repository.create_merge_application(
            target_branch=default_branch_scope_class.name,
            source_branch=branch,
            branched_from=Timestamp(recalculation_branch.get_branched_from()),
            at=Timestamp(),
            steps=(),
            user_id=viewer.account_id,
        )
        error = "Cannot merge because data constraints failed."
        assert await repository.close_merge_application(
            application_id=created.application_id,
            status=SchemaChangeApplicationStatus.REFUSED,
            error=error,
            user_id=viewer.account_id,
        )
        query = f"""
            query($branch: String!) {{
                InfrahubSchemaChangeMergeApplication(source_branch: $branch) {{
                    id status error {field} {{ count edges {{ node {{ position }} }} }}
                }}
            }}
        """
        root = "InfrahubSchemaChangeMergeApplication"
        result = await graphql_query(
            db=db, branch=recalculation_branch, account_session=viewer, query=query, variables={"branch": branch}
        )
        assert result.errors is None
        assert result.data == {
            root: {
                "id": created.application_id,
                "status": "REFUSED",
                "error": error,
                field: {"count": 0, "edges": []},
            }
        }

        async def delete_application(
            resolve: GraphQLFieldResolver, parent: object, info: GraphQLResolveInfo, **kwargs: object
        ) -> object:
            if info.field_name == field:
                assert await repository.delete_unapplied_merge_applications(branch=branch, batch_size=1) == 1
            value = resolve(parent, info, **kwargs)
            return await value if isawaitable(value) else value

        params = await prepare_graphql_params(db=db, branch=recalculation_branch, account_session=viewer)
        missing = await graphql(
            schema=params.schema,
            context_value=params.context,
            source=query,
            variable_values={"branch": branch},
            middleware=[delete_application],
        )
        assert missing.errors
        assert [(error.path, error.message) for error in missing.errors] == [
            ([root, field], "The schema change result is no longer available. Retry the query.")
        ]
        assert missing.data == {root: None}

    async def test_completed_result_without_steps_or_data_validations_returns_empty_pages(
        self,
        db: InfrahubDatabase,
        stored: StoredResult,
        recalculation_branch: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> None:
        viewer = stored.sessions[PermissionDecision.ALLOW_ALL]
        branch = recalculation_branch
        outcome = result_with_data_validation(branch=branch, schema=register_core_models_schema_scope_class)
        outcome = replace(
            outcome, validation=replace(outcome.validation, constraint_result=MergeConstraintValidationResult())
        )
        records = BeforeMergeRecordBuilder().build(result=outcome, user_id=viewer.account_id)
        await build_before_merge_result_repository(db=db).store_done(branch=branch.name, records=records)
        result = await graphql_query(db=db, branch=branch, query=STATUS_QUERY, account_session=viewer)
        assert result.errors is None
        assert result.data == {
            RESULT: {
                "status": "DONE",
                "stage": None,
                "error": None,
                "refusals": [],
                "steps": {"count": 0, "edges": []},
                "data_validations": {"count": 0, "edges": []},
            }
        }

    @pytest.mark.parametrize("case", RECALCULATION_CASES, ids=lambda case: case.name)
    async def test_replacing_the_result_before_a_nested_read_requires_a_retry(
        self,
        db: InfrahubDatabase,
        stored: StoredResult,
        recalculation_branch: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        case: RecalculationCase,
    ) -> None:
        viewer = stored.sessions[PermissionDecision.ALLOW_ALL]
        branch = recalculation_branch
        repository = build_before_merge_result_repository(db=db)
        outcome = result_with_data_validation(branch=branch, schema=register_core_models_schema_scope_class)
        if case.with_step:
            outcome = replace(
                outcome,
                validation=replace(outcome.validation, steps=(stored.default_step,)),
                counts=BeforeMergeMigrationCounts(by_step=((),)),
            )
        assert outcome.is_refused
        records = BeforeMergeRecordBuilder().build(result=outcome, user_id=viewer.account_id)
        await repository.store_done(branch=branch.name, records=records)

        async def recalculate(
            resolve: GraphQLFieldResolver, parent: object, info: GraphQLResolveInfo, **kwargs: object
        ) -> object:
            if info.field_name == case.name:
                await repository.start(
                    branch=branch.name,
                    at=Timestamp(),
                    user_id=viewer.account_id,
                    expected_impact_id=records.impact.uuid,
                )
            value = resolve(parent, info, **kwargs)
            return await value if isawaitable(value) else value

        params = await prepare_graphql_params(db=db, branch=branch, account_session=viewer)
        result = await graphql(
            schema=params.schema,
            context_value=params.context,
            source=f"{{ {RESULT} {{ status refusals {case.selection} }} }}",
            middleware=[recalculate],
        )
        assert result.errors
        assert [error.message for error in result.errors] == [
            "The schema change result is no longer available. Retry the query."
        ]
        assert result.errors[0].path
        assert result.errors[0].path[-1] == case.name
        assert result.data == {RESULT: None}

    @pytest.mark.parametrize("decision", [*PermissionDecision, pytest.param(None, id="merge_only")])
    async def test_latest_merge_returns_its_final_validations_after_rollback(
        self,
        db: InfrahubDatabase,
        stored: StoredResult,
        rolled_back_application: str,
        decision: PermissionDecision | None,
    ) -> None:
        result = await graphql_query(
            db=db,
            branch=stored.branch,
            account_session=stored.sessions[decision],
            query="""{
              InfrahubSchemaChangeBeforeMergeResult {
                merge_application {
                  id status error
                  steps { edges { node { status target_version } } }
                  final_validations {
                    edges { node { result error failing_nodes { total hidden_count edges { node { id } } } } }
                  }
                }
              }
            }""",
        )
        assert result.errors is None
        assert result.data
        application = result.data[RESULT]["merge_application"]
        assert application["id"] == rolled_back_application
        assert application["status"] == "ROLLED_BACK"
        assert application["error"] == "The final check failed."
        assert application["steps"] == {"edges": [{"node": {"status": "ROLLED_BACK", "target_version": None}}]}
        failed, errored = application["final_validations"]["edges"]
        allowed = decision == PermissionDecision.ALLOW_ALL
        assert failed["node"] == {
            "result": "FAILED",
            "error": None,
            "failing_nodes": {
                "total": 1,
                "hidden_count": 0 if allowed else 1,
                "edges": [{"node": {"id": stored.branch_device}}] if allowed else [],
            },
        }
        assert errored["node"] == {
            "result": "ERROR",
            "error": "Check failed.",
            "failing_nodes": {"total": 0, "hidden_count": 0, "edges": []},
        }

    @pytest.mark.usefixtures("rolled_back_application")
    async def test_staged_impact_has_no_data_validations_or_merge_application(
        self, db: InfrahubDatabase, stored: StoredResult, staged_branch: Branch
    ) -> None:
        result = await graphql_query(
            db=db,
            branch=staged_branch,
            account_session=stored.sessions[PermissionDecision.ALLOW_ALL],
            query="""{
              InfrahubSchemaChange(status: [STAGED]) {
                edges { node { impact {
                  merge_application { id }
                  data_validations { count edges { node { position } } }
                } } }
              }
            }""",
        )
        assert result.errors is None
        assert result.data
        (edge,) = result.data["InfrahubSchemaChange"]["edges"]
        assert edge["node"]["impact"] == {"merge_application": None, "data_validations": {"count": 0, "edges": []}}

    async def test_data_change_on_the_default_branch_marks_the_result_data_changed_and_not_out_of_date(
        self, db: InfrahubDatabase, stored: StoredResult, default_branch_scope_class: Branch
    ) -> None:
        viewer = stored.sessions[PermissionDecision.ALLOW_ALL]
        query = "{ InfrahubSchemaChangeBeforeMergeResult { data_changed out_of_date } }"
        before = await graphql_query(db=db, branch=stored.branch, account_session=viewer, query=query)
        assert before.errors is None
        assert before.data == {RESULT: {"data_changed": False, "out_of_date": False}}

        await create_named_node(db=db, branch=default_branch_scope_class, kind=DEVICE, name="later-router")
        after = await graphql_query(db=db, branch=stored.branch, account_session=viewer, query=query)
        assert after.errors is None
        assert after.data == {RESULT: {"data_changed": True, "out_of_date": False}}

    async def test_schema_change_on_the_branch_marks_the_result_out_of_date(
        self, db: InfrahubDatabase, stored: StoredResult
    ) -> None:
        viewer = stored.sessions[PermissionDecision.ALLOW_ALL]
        query = "{ InfrahubSchemaChangeBeforeMergeResult { out_of_date } }"
        counting_db = CountingInfrahubDatabase.from_db(db=db)
        before = await graphql_query(db=counting_db, branch=stored.branch, account_session=viewer, query=query)
        assert before.errors is None
        assert before.data == {RESULT: {"out_of_date": False}}
        assert counting_db.count_for("schema-change-applied-versions") == 1
        assert counting_db.rows_for("schema-change-applied-versions") == 2
        assert counting_db.count_for("schema-conflict-selection") == 1

        await load_schema(db=db, branch_name=stored.branch.name, schema=SchemaRoot(nodes=[TAG]))
        counting_db.reset_counts()
        after = await graphql_query(db=counting_db, branch=stored.branch, account_session=viewer, query=query)
        assert after.errors is None
        assert after.data == {RESULT: {"out_of_date": True}}
        assert counting_db.count_for("schema-conflict-selection") == 0

    async def test_applied_step_gets_its_target_version_only_when_linked_to_the_copy(
        self, db: InfrahubDatabase, stored: StoredResult, default_branch_scope_class: Branch
    ) -> None:
        merges = build_merge_application_repository(db=db)
        main = default_branch_scope_class.name
        viewer = stored.sessions[PermissionDecision.ALLOW_ALL]
        step = stored.branch_step.step
        application = await merges.create_merge_application(
            target_branch=main,
            source_branch=stored.branch.name,
            branched_from=Timestamp(stored.branch.get_branched_from()),
            at=Timestamp(),
            steps=[stored.default_step.step, step],
            user_id=viewer.account_id,
        )
        for step_id in application.step_ids:
            assert await merges.mark_step_running(step_id=step_id, at=Timestamp())
            assert await merges.mark_step_applied(step_id=step_id)

        async def check_versions(branch: str, version: int, target_version: int | None) -> None:
            result = await graphql_query(
                db=db,
                branch=stored.branch,
                account_session=viewer,
                query="""{
                  InfrahubSchemaChangeBeforeMergeResult {
                    merge_application {
                      steps { edges { node { direction target_version schema_change { branch version } } } }
                    }
                  }
                }""",
            )
            assert result.errors is None
            assert result.data
            edges = result.data[RESULT]["merge_application"]["steps"]["edges"]
            assert [edge["node"] for edge in edges] == [
                {
                    "direction": "DEFAULT_ON_BRANCH",
                    "target_version": None,
                    "schema_change": {"branch": main, "version": 1},
                },
                {
                    "direction": "BRANCH_ON_DEFAULT",
                    "target_version": target_version,
                    "schema_change": {"branch": branch, "version": version},
                },
            ]

        await check_versions(branch=stored.branch.name, version=1, target_version=None)
        assert await merges.complete_merge_application(
            application_id=application.application_id,
            default_branch=main,
            copies=[
                SchemaChangeCopy(
                    step_id=application.step_ids[1],
                    version=2,
                    operations=step.operations,
                    operation_positions=step.operation_positions,
                )
            ],
            parent_id=stored.default_step.step.schema_change.schema_change_id,
            user_id=viewer.account_id,
        )
        await check_versions(branch=main, version=2, target_version=2)

    @pytest.fixture(scope="class")
    async def calculation_branch(
        self,
        db: InfrahubDatabase,
        stored: StoredResult,
        branch_name: str,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> Branch:
        viewer = stored.sessions[PermissionDecision.ALLOW_ALL]
        branch = await create_branch(db=db, branch_name=branch_name)
        repository = build_before_merge_result_repository(db=db)
        expected_impact_id = None
        if branch_name == "waiting":
            previous = result_with_data_validation(branch=branch, schema=register_core_models_schema_scope_class)
            previous = replace(
                previous,
                validation=replace(previous.validation, steps=(stored.default_step,)),
                counts=BeforeMergeMigrationCounts(by_step=((),)),
            )
            records = BeforeMergeRecordBuilder().build(result=previous, user_id=viewer.account_id)
            await repository.store_done(branch=branch.name, records=records)
            expected_impact_id = records.impact.uuid
        at = Timestamp().subtract(hours=1) if branch_name == "expired" else Timestamp()
        impact_id = await repository.start(
            branch=branch.name, at=at, user_id=viewer.account_id, expected_impact_id=expected_impact_id
        )
        assert impact_id is not None
        if branch_name == "stopped":
            assert await repository.set_stage(impact_id=impact_id, stage="Reading the branch and its schema")
        if branch_name == "failed":
            assert await repository.fail(impact_id=impact_id, error="The calculation failed to read the branch.")
        return branch

    @pytest.mark.parametrize(
        ("branch_name", "expected_status", "expected_error"),
        [
            ("waiting", "WAITING", None),
            ("expired", "WAITING", None),
            ("stopped", "FAILED", "The calculation stopped before it finished."),
            ("failed", "FAILED", "The calculation failed to read the branch."),
        ],
        scope="class",
    )
    async def test_new_calculation_replaces_previous_results_and_reading_its_state_leaves_the_record_intact(
        self,
        db: InfrahubDatabase,
        stored: StoredResult,
        calculation_branch: Branch,
        expected_status: str,
        expected_error: str | None,
    ) -> None:
        viewer = stored.sessions[PermissionDecision.ALLOW_ALL]
        branch = calculation_branch
        repository = build_before_merge_result_repository(db=db)
        before = await repository.get(branch=branch.name)
        with pinned_apply_grace_period():
            result = await graphql_query(db=db, branch=branch, account_session=viewer, query=STATUS_QUERY)
        assert result.errors is None
        assert result.data == {
            RESULT: {
                "status": expected_status,
                "stage": None,
                "error": expected_error,
                "refusals": [],
                "steps": {"count": 0, "edges": []},
                "data_validations": {"count": 0, "edges": []},
            }
        }
        assert await repository.get(branch=branch.name) == before
