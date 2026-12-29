import asyncio
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import ANY, call, patch
from uuid import uuid4

import pytest
from fast_depends import Provider
from graphql import ExecutionResult, parse
from infrahub_sdk import InfrahubClient
from prefect.client.orchestration import get_client

from infrahub import lock
from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.components import ComponentType
from infrahub.core import registry
from infrahub.core.account import GlobalPermission
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import (
    CheckType,
    GlobalPermissions,
    InfrahubKind,
    PermissionDecision,
    RepositoryInternalStatus,
)
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.node.lock_utils import build_object_lock_name
from infrahub.core.protocols import CoreProposedChange, CoreRepository
from infrahub.core.rebase.state_store import RebaseBranchStateStore
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.graphql.middleware import branch_status_middleware
from infrahub.lock import InfrahubLockRegistry
from infrahub.permissions import AssignedPermissions, PermissionBackend
from infrahub.proposed_change.constants import ProposedChangeState
from infrahub.proposed_change.models import RequestProposedChangePipeline
from infrahub.services import InfrahubServices
from infrahub.services.adapters.workflow.local import WorkflowLocalExecution
from infrahub.services.component import InfrahubComponent
from infrahub.workers.dependencies import build_client
from infrahub.workflows.catalogue import REQUEST_PROPOSED_CHANGE_PIPELINE
from infrahub.workflows.initialization import setup_deployments, setup_worker_pools
from tests.adapters.cache import MemoryCache
from tests.adapters.message_bus import BusRecorder, BusSimulator
from tests.adapters.workflow import WorkflowRecorder
from tests.helpers.dependency_override import override_dependency
from tests.helpers.git import LocalRemote, install_remote_helper
from tests.helpers.graphql import graphql, graphql_mutation
from tests.helpers.test_app import TestInfrahubApp

CREATE_PROPOSED_CHANGE = """
mutation ProposedChange(
  $destination: String!,
  $name: String!,
  $source: String!
  $state: String
  ) {
  CoreProposedChangeCreate(
    data: {
      name: {value: $name},
      source_branch: {value: $source},
      destination_branch: {value: $destination}
      state: {value: $state}
    }
  ) {
    ok
    object {
      id
    }
  }
}
"""

PROPOSED_CHANGE_REVIEW = """
mutation CoreProposedChangeReview(
    $proposed_change_id: String!,
    $decision: ProposedChangeApprovalDecision!
  ) {
  CoreProposedChangeReview(data:
    {
      id: $proposed_change_id,
      decision: $decision
    }
  ) {
    ok
  }
}
"""

RUN_CHECK = """
mutation RunCheck(
    $proposed_change: String!,
    $check_type: CheckType
  ) {
  CoreProposedChangeRunCheck(data:
    {
      id: $proposed_change,
      check_type: $check_type
    }
  ) {
    ok
  }
}
"""

RUN_CHECK_FAILED_ONLY = """
mutation RunCheckFailedOnly(
    $proposed_change: String!,
    $check_type: CheckType,
    $retry_failed_only: Boolean!
  ) {
  CoreProposedChangeRunCheck(data: {
    id: $proposed_change,
    check_type: $check_type,
    retry_failed_only: $retry_failed_only
  }) {
    ok
  }
}
"""

RUN_SCOPED_CHECK = """
mutation RunScopedCheck(
    $proposed_change: String!,
    $check_type: CheckType,
    $retry_failed_only: Boolean,
    $validator_id: String,
    $check_ids: [String!]
  ) {
  CoreProposedChangeRunCheck(data: {
    id: $proposed_change,
    check_type: $check_type,
    retry_failed_only: $retry_failed_only,
    validator_id: $validator_id,
    check_ids: $check_ids
  }) {
    ok
  }
}
"""


@dataclass(frozen=True)
class ArtifactCheckScope:
    proposed_change_id: str
    source_branch: Branch
    validator_id: str
    check_ids: list[str]
    other_validator_id: str
    other_check_id: str
    data_validator_id: str
    standard_check_id: str


UPDATE_PROPOSED_CHANGE = """
mutation UpdateProposedChange(
    $proposed_change: String!,
    $state: String
  ) {
  CoreProposedChangeUpdate(data:
    {
      id: $proposed_change,
      state: {value: $state}
    }
  ) {
    ok
  }
}
"""
UPDATE_PROPOSED_CHANGE_WITH_DRAFT = """
mutation UpdateProposedChange(
    $proposed_change: String!,
    $state: String
    $draft: Boolean
  ) {
  CoreProposedChangeUpdate(data:
    {
      id: $proposed_change,
      state: {value: $state},
      is_draft: {value: $draft}
    }
  ) {
    ok
  }
}
"""


async def test_create_invalid_branch_combinations(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    branch_name = str(uuid4().hex)
    invalid_branch = str(uuid4().hex)
    source_branch = Branch(name=branch_name)
    await source_branch.save(db=db)

    account = await Node.init(db=db, schema=InfrahubKind.ACCOUNT)
    await account.new(db=db, name="user", password="password")
    await account.save(db=db)

    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(
        db=db,
        branch=default_branch,
        account_session=AccountSession(authenticated=False, account_id=account.get_id(), auth_type=AuthType.NONE),
    )
    no_source = await graphql(
        schema=gql_params.schema,
        source=CREATE_PROPOSED_CHANGE,
        context_value=gql_params.context,
        root_value=None,
        variable_values={"source": invalid_branch, "destination": "main", "name": "invalid-source"},
    )

    invalid_combination = await graphql(
        schema=gql_params.schema,
        source=CREATE_PROPOSED_CHANGE,
        context_value=gql_params.context,
        root_value=None,
        variable_values={
            "source": source_branch.name,
            "destination": source_branch.name,
            "name": "invalid-combination",
        },
    )

    invalid_destination = await graphql(
        schema=gql_params.schema,
        source=CREATE_PROPOSED_CHANGE,
        context_value=gql_params.context,
        root_value=None,
        variable_values={
            "source": source_branch.name,
            "destination": "not-main",
            "name": "invalid-destination",
        },
    )

    assert no_source.errors
    assert "The specified source branch for this proposed change was not found" in str(no_source.errors)

    assert invalid_combination.errors
    assert "The source and destination branch can't be the same" in str(invalid_combination.errors)

    assert invalid_destination.errors
    assert "Currently only the 'main' branch is supported as a destination for a proposed change" in str(
        invalid_destination.errors
    )


async def test_create_invalid_state_combinations(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: None
) -> None:
    """Validate that we can't create a PC in an invalid state.

    While this wouldn't actually do anything it looks weird from an auditing point of view to have a
    proposed change that looks like it has been merged even though it never was.
    """
    branch_name = str(uuid4().hex)
    source_branch = Branch(name=branch_name)
    await source_branch.save(db=db)

    account = await Node.init(db=db, schema=InfrahubKind.ACCOUNT)
    await account.new(db=db, name="user", password="password")
    await account.save(db=db)
    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(
        db=db,
        branch=default_branch,
        account_session=AccountSession(authenticated=False, account_id=account.get_id(), auth_type=AuthType.NONE),
    )
    closed = await graphql(
        schema=gql_params.schema,
        source=CREATE_PROPOSED_CHANGE,
        context_value=gql_params.context,
        root_value=None,
        variable_values={
            "source": source_branch.name,
            "destination": "main",
            "name": "invalid-state",
            "state": "closed",
        },
    )
    assert closed.errors
    assert "A proposed change has to be in the open state during creation" in str(closed.errors)

    merged = await graphql(
        schema=gql_params.schema,
        source=CREATE_PROPOSED_CHANGE,
        context_value=gql_params.context,
        root_value=None,
        variable_values={
            "source": source_branch.name,
            "destination": "main",
            "name": "invalid-state",
            "state": "merged",
        },
    )

    assert closed.errors
    assert "A proposed change has to be in the open state during creation" in str(closed.errors)
    assert merged.errors
    assert "A proposed change has to be in the open state during creation" in str(merged.errors)


class DummyReviewProposedChangeAllow(PermissionBackend):
    async def load_permissions(
        self, db: InfrahubDatabase, branch: Branch, account_session: AccountSession
    ) -> AssignedPermissions:
        return {
            "global_permissions": [
                GlobalPermission(
                    action=GlobalPermissions.REVIEW_PROPOSED_CHANGE.value,
                    decision=PermissionDecision.ALLOW_ALL.value,
                )
            ],
            "object_permissions": [],
        }


async def test_cannot_approve_own_created_proposed_change(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: None
) -> None:
    registry.permission_backends = [DummyReviewProposedChangeAllow()]
    branch_name = str(uuid4().hex)
    source_branch = Branch(name=branch_name)
    await source_branch.save(db=db)

    account = await Node.init(db=db, schema=InfrahubKind.ACCOUNT)
    await account.new(db=db, name="user", password="password")
    await account.save(db=db)

    gql_params = await prepare_graphql_params(
        db=db,
        branch=default_branch,
        account_session=AccountSession(authenticated=False, account_id=account.get_id(), auth_type=AuthType.NONE),
    )
    open_proposed_change = await graphql(
        schema=gql_params.schema,
        source=CREATE_PROPOSED_CHANGE,
        context_value=gql_params.context,
        root_value=None,
        variable_values={
            "source": source_branch.name,
            "destination": "main",
            "name": "sample proposed change",
            "state": "open",
        },
    )
    assert not open_proposed_change.errors
    proposed_change_id = open_proposed_change.data["CoreProposedChangeCreate"]["object"]["id"]

    approve_proposed_change = await graphql(
        schema=gql_params.schema,
        source=PROPOSED_CHANGE_REVIEW,
        context_value=gql_params.context,
        root_value=None,
        variable_values={
            "proposed_change_id": proposed_change_id,
            "decision": "APPROVE",
        },
    )
    assert approve_proposed_change.errors
    assert "You cannot review your own proposed changes" in str(approve_proposed_change.errors)


async def test_review_holds_the_lock_of_the_proposed_change_without_redis(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(lock, "registry", InfrahubLockRegistry(local_only=True))
    registry.permission_backends = [DummyReviewProposedChangeAllow()]
    source_branch = Branch(name=str(uuid4().hex))
    await source_branch.save(db=db)

    account = await Node.init(db=db, schema=InfrahubKind.ACCOUNT)
    await account.new(db=db, name="user", password="password")
    await account.save(db=db)

    gql_params = await prepare_graphql_params(
        db=db,
        branch=default_branch,
        account_session=AccountSession(authenticated=False, account_id=account.get_id(), auth_type=AuthType.NONE),
    )
    open_proposed_change = await graphql(
        schema=gql_params.schema,
        source=CREATE_PROPOSED_CHANGE,
        context_value=gql_params.context,
        root_value=None,
        variable_values={
            "source": source_branch.name,
            "destination": "main",
            "name": "sample proposed change",
            "state": "open",
        },
    )
    assert not open_proposed_change.errors
    proposed_change_id = open_proposed_change.data["CoreProposedChangeCreate"]["object"]["id"]

    review_lock = lock.registry.get(name=build_object_lock_name(proposed_change_id))
    review = asyncio.create_task(
        graphql(
            schema=gql_params.schema,
            source=PROPOSED_CHANGE_REVIEW,
            context_value=gql_params.context,
            root_value=None,
            variable_values={"proposed_change_id": proposed_change_id, "decision": "APPROVE"},
        )
    )
    held_during_review = False
    while not review.done():
        held_during_review = held_during_review or await review_lock.locked()
        await asyncio.sleep(0)

    assert held_during_review
    assert not await review_lock.locked()
    assert "You cannot review your own proposed changes" in str(review.result().errors)


async def test_duplicate_open_proposed_change_validation(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: None
) -> None:
    """Validate that we cannot create a second open proposed change for the same source branch,.

    but can create one after the existing one is closed.

    """
    branch_name = str(uuid4().hex)
    source_branch = Branch(name=branch_name)
    await source_branch.save(db=db)

    account = await Node.init(db=db, schema=InfrahubKind.ACCOUNT)
    await account.new(db=db, name="user", password="password")
    await account.save(db=db)

    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(
        db=db,
        branch=default_branch,
        account_session=AccountSession(authenticated=False, account_id=account.get_id(), auth_type=AuthType.NONE),
    )

    # Create first proposed change - should succeed
    first_pc = await graphql(
        schema=gql_params.schema,
        source=CREATE_PROPOSED_CHANGE,
        context_value=gql_params.context,
        root_value=None,
        variable_values={
            "source": source_branch.name,
            "destination": "main",
            "name": "first-proposed-change",
        },
    )
    assert not first_pc.errors
    first_pc_id = first_pc.data["CoreProposedChangeCreate"]["object"]["id"]

    pcs = await NodeManager.query(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
    assert len(pcs) == 1
    assert pcs[0].source_branch.value == source_branch.name
    assert pcs[0].state.value.value == ProposedChangeState.OPEN.value
    assert pcs[0].name.value == "first-proposed-change"

    # Create second proposed change for same branch - should fail
    second_pc_attempt = await graphql(
        schema=gql_params.schema,
        source=CREATE_PROPOSED_CHANGE,
        context_value=gql_params.context,
        root_value=None,
        variable_values={
            "source": source_branch.name,
            "destination": "main",
            "name": "second-proposed-change",
        },
    )
    assert second_pc_attempt.errors
    assert f"An open proposed change already exists for branch '{source_branch.name}'" in str(second_pc_attempt.errors)

    pcs = await NodeManager.query(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
    assert len(pcs) == 1

    # Close the first proposed change
    close_pc = await graphql(
        schema=gql_params.schema,
        source=UPDATE_PROPOSED_CHANGE,
        context_value=gql_params.context,
        root_value=None,
        variable_values={
            "proposed_change": first_pc_id,
            "state": "closed",
        },
    )
    assert not close_pc.errors

    # Create second proposed change - should succeed now that first is closed
    second_pc = await graphql(
        schema=gql_params.schema,
        source=CREATE_PROPOSED_CHANGE,
        context_value=gql_params.context,
        root_value=None,
        variable_values={
            "source": source_branch.name,
            "destination": "main",
            "name": "second-proposed-change",
        },
    )
    assert not second_pc.errors

    pcs = await NodeManager.query(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
    assert len(pcs) == 2


class TestTriggerProposedChange(TestInfrahubApp):
    @pytest.fixture(scope="class")
    async def artifact_check_scope(
        self, db: InfrahubDatabase, register_core_schema: SchemaBranch
    ) -> ArtifactCheckScope:
        source_branch = await create_branch(db=db, branch_name="trigger-scoped-artifact-retry")
        proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
        await proposed_change.new(
            db=db, name="scoped-artifact-retry", destination_branch="main", source_branch=source_branch.name
        )
        await proposed_change.save(db=db)
        other_proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
        await other_proposed_change.new(
            db=db, name="other-scoped-artifact-retry", destination_branch="main", source_branch=source_branch.name
        )
        await other_proposed_change.save(db=db)
        repository = await Node.init(db=db, schema=InfrahubKind.REPOSITORY)
        await repository.new(db=db, name="scoped-artifact-retry", location="https://github.com/test/artifacts.git")
        await repository.save(db=db)
        group = await Node.init(db=db, schema=InfrahubKind.STANDARDGROUP)
        await group.new(db=db, name="scoped-artifact-targets")
        await group.save(db=db)
        query = await Node.init(db=db, schema=InfrahubKind.GRAPHQLQUERY)
        await query.new(db=db, name="ScopedArtifactQuery", query="query { CoreRepository { edges { node { id } } } }")
        await query.save(db=db)
        transformation = await Node.init(db=db, schema=InfrahubKind.TRANSFORMJINJA2)
        await transformation.new(
            db=db, name="scoped-artifact-transform", query=query, repository=repository, template_path="template.j2"
        )
        await transformation.save(db=db)
        definition = await Node.init(db=db, schema=InfrahubKind.ARTIFACTDEFINITION)
        await definition.new(
            db=db,
            name="scoped-artifact-definition",
            artifact_name="configuration",
            content_type="text/plain",
            parameters={"value": {}},
            targets=group,
            transformation=transformation,
        )
        await definition.save(db=db)
        validator = await Node.init(db=db, schema=InfrahubKind.ARTIFACTVALIDATOR)
        await validator.new(db=db, proposed_change=proposed_change, definition=definition)
        await validator.save(db=db)
        other_validator = await Node.init(db=db, schema=InfrahubKind.ARTIFACTVALIDATOR)
        await other_validator.new(db=db, proposed_change=other_proposed_change, definition=definition)
        await other_validator.save(db=db)
        data_validator = await Node.init(db=db, schema=InfrahubKind.DATAVALIDATOR)
        await data_validator.new(db=db, proposed_change=proposed_change)
        await data_validator.save(db=db)
        check_ids = []
        for index in range(2):
            check = await Node.init(db=db, schema=InfrahubKind.ARTIFACTCHECK)
            await check.new(
                db=db, name=f"artifact-{index}", origin=repository.id, kind="ArtifactDefinition", validator=validator
            )
            await check.save(db=db)
            check_ids.append(check.id)
        other_check = await Node.init(db=db, schema=InfrahubKind.ARTIFACTCHECK)
        await other_check.new(db=db, origin=repository.id, kind="ArtifactDefinition", validator=other_validator)
        await other_check.save(db=db)
        standard_check = await Node.init(db=db, schema=InfrahubKind.STANDARDCHECK)
        await standard_check.new(db=db, origin=repository.id, kind="ArtifactDefinition", validator=validator)
        await standard_check.save(db=db)
        return ArtifactCheckScope(
            proposed_change_id=proposed_change.id,
            source_branch=source_branch,
            validator_id=validator.id,
            check_ids=check_ids,
            other_validator_id=other_validator.id,
            other_check_id=other_check.id,
            data_validator_id=data_validator.id,
            standard_check_id=standard_check.id,
        )

    async def test_scoped_artifact_checks_forward_the_scope_in_either_mode(
        self, db: InfrahubDatabase, create_test_admin: Node, artifact_check_scope: ArtifactCheckScope
    ) -> None:
        scope = artifact_check_scope
        recorder = WorkflowRecorder()
        service = await InfrahubServices.new(database=db, workflow=recorder)
        account_session = AccountSession(
            authenticated=True, account_id=create_test_admin.id, session_id=None, auth_type=AuthType.API
        )
        for retry_failed_only in (False, True):
            for check_ids in (None, scope.check_ids + scope.check_ids):
                recorder.reset()
                result = await graphql_mutation(
                    query=RUN_SCOPED_CHECK,
                    db=db,
                    variables={
                        "proposed_change": scope.proposed_change_id,
                        "check_type": "ARTIFACT",
                        "retry_failed_only": retry_failed_only,
                        "validator_id": scope.validator_id,
                        "check_ids": check_ids,
                    },
                    service=service,
                    account_session=account_session,
                )
                assert not result.errors
                assert result.data == {"CoreProposedChangeRunCheck": {"ok": True}}
                assert len(recorder.submit_calls) == 1
                submitted = recorder.submit_calls[0]
                request = submitted["parameters"]["model"]
                assert submitted["workflow"] == REQUEST_PROPOSED_CHANGE_PIPELINE
                assert request == RequestProposedChangePipeline(
                    pipeline_id=request.pipeline_id,
                    proposed_change=scope.proposed_change_id,
                    source_branch=scope.source_branch.name,
                    source_branch_sync_with_git=scope.source_branch.sync_with_git,
                    destination_branch="main",
                    check_type=CheckType.ARTIFACT,
                    retry_failed_only=retry_failed_only,
                    validator_id=scope.validator_id,
                    check_ids=scope.check_ids if check_ids is not None else None,
                )

    async def test_invalid_artifact_scope_rejects_without_dispatch(
        self, db: InfrahubDatabase, create_test_admin: Node, artifact_check_scope: ArtifactCheckScope
    ) -> None:
        scope = artifact_check_scope
        recorder = WorkflowRecorder()
        service = await InfrahubServices.new(database=db, workflow=recorder)
        account_session = AccountSession(
            authenticated=True, account_id=create_test_admin.id, session_id=None, auth_type=AuthType.API
        )
        invalid_scopes = [
            ({"validator_id": ""}, "validator_id must not be blank"),
            ({"validator_id": "  "}, "validator_id must not be blank"),
            ({"check_ids": scope.check_ids}, "check_ids requires validator_id"),
            (
                {"validator_id": scope.validator_id, "check_ids": []},
                "check_ids must not be empty or contain blank IDs",
            ),
            (
                {"validator_id": scope.validator_id, "check_ids": [scope.check_ids[0], " "]},
                "check_ids must not be empty or contain blank IDs",
            ),
        ]
        for check_type in (None, "ALL", "DATA", "GENERATOR", "REPOSITORY", "SCHEMA", "TEST", "USER"):
            invalid_scopes.extend(
                [
                    (
                        {"validator_id": scope.validator_id, "check_type": check_type},
                        "validator_id and check_ids require check_type ARTIFACT",
                    ),
                    (
                        {"check_ids": scope.check_ids, "check_type": check_type},
                        "validator_id and check_ids require check_type ARTIFACT",
                    ),
                ]
            )
        for selectors, message in invalid_scopes:
            result = await graphql_mutation(
                query=RUN_SCOPED_CHECK,
                db=db,
                variables={"proposed_change": scope.proposed_change_id, "check_type": "ARTIFACT", **selectors},
                service=service,
                account_session=account_session,
            )
            assert result.errors
            assert [error.message for error in result.errors] == [message]
        assert recorder.submit_calls == []

    async def test_artifact_scope_rejects_other_validators_and_checks_without_dispatch(
        self, db: InfrahubDatabase, create_test_admin: Node, artifact_check_scope: ArtifactCheckScope
    ) -> None:
        scope = artifact_check_scope
        recorder = WorkflowRecorder()
        service = await InfrahubServices.new(database=db, workflow=recorder)
        account_session = AccountSession(
            authenticated=True, account_id=create_test_admin.id, session_id=None, auth_type=AuthType.API
        )
        for validator_id in (str(uuid4()), scope.other_validator_id, scope.data_validator_id):
            result = await graphql_mutation(
                query=RUN_SCOPED_CHECK,
                db=db,
                variables={
                    "proposed_change": scope.proposed_change_id,
                    "check_type": "ARTIFACT",
                    "validator_id": validator_id,
                },
                service=service,
                account_session=account_session,
            )
            assert result.errors
            assert [error.message for error in result.errors] == [
                "validator_id must identify an artifact validator belonging to this proposed change"
            ]
        for check_id in (str(uuid4()), scope.other_check_id, scope.standard_check_id):
            result = await graphql_mutation(
                query=RUN_SCOPED_CHECK,
                db=db,
                variables={
                    "proposed_change": scope.proposed_change_id,
                    "check_type": "ARTIFACT",
                    "validator_id": scope.validator_id,
                    "check_ids": [scope.check_ids[0], check_id],
                },
                service=service,
                account_session=account_session,
            )
            assert result.errors
            assert [error.message for error in result.errors] == [
                "check_ids must identify artifact checks belonging to the selected validator"
            ]
        assert recorder.submit_calls == []

    async def test_run_check_is_refused_from_any_branch_after_the_merge_of_the_source_branch_failed(
        self,
        db: InfrahubDatabase,
        create_test_admin: Node,
    ) -> None:
        source_branch = await create_branch(db=db, branch_name="run-check-merge-failed")
        unrelated_branch = await create_branch(db=db, branch_name="run-check-unrelated")
        proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
        await proposed_change.new(
            db=db, name="merge-failed", destination_branch="main", source_branch=source_branch.name
        )
        await proposed_change.save(db=db)
        source_branch.status = BranchStatus.MERGE_FAILED
        await source_branch.save(db=db)
        recorder = WorkflowRecorder()
        service = await InfrahubServices.new(database=db, workflow=recorder)

        result = await graphql_mutation(
            query=RUN_CHECK,
            db=db,
            branch=unrelated_branch,
            variables={"proposed_change": proposed_change.id, "check_type": "ALL"},
            service=service,
            account_session=AccountSession(
                authenticated=True, account_id=create_test_admin.id, session_id=None, auth_type=AuthType.API
            ),
        )

        assert [error.message for error in result.errors or []] == [
            "A previous merge failed and left the default branch protected. Writes stay blocked until an "
            "administrator runs `infrahub recover merge`. Please contact an administrator."
        ]
        assert recorder.submit_calls == []

    async def test_failed_only_artifact_retry_is_forwarded_to_pipeline(
        self,
        db: InfrahubDatabase,
        create_test_admin: Node,
    ) -> None:
        source_branch = await create_branch(db=db, branch_name="trigger-failed-artifact-retry")
        proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
        await proposed_change.new(
            db=db, name="failed-artifact-retry", destination_branch="main", source_branch=source_branch.name
        )
        await proposed_change.save(db=db)
        recorder = WorkflowRecorder()
        service = await InfrahubServices.new(database=db, workflow=recorder)
        account_session = AccountSession(
            authenticated=True, account_id=create_test_admin.id, session_id=None, auth_type=AuthType.API
        )

        result = await graphql_mutation(
            query=RUN_CHECK_FAILED_ONLY,
            db=db,
            variables={
                "proposed_change": proposed_change.id,
                "check_type": "ARTIFACT",
                "retry_failed_only": True,
            },
            service=service,
            account_session=account_session,
        )

        assert not result.errors
        assert result.data == {"CoreProposedChangeRunCheck": {"ok": True}}
        assert len(recorder.submit_calls) == 1
        submitted = recorder.submit_calls[0]
        request = submitted["parameters"]["model"]
        assert submitted["workflow"] == REQUEST_PROPOSED_CHANGE_PIPELINE
        assert request == RequestProposedChangePipeline(
            pipeline_id=request.pipeline_id,
            proposed_change=proposed_change.id,
            source_branch=source_branch.name,
            source_branch_sync_with_git=source_branch.sync_with_git,
            destination_branch="main",
            check_type=CheckType.ARTIFACT,
            retry_failed_only=True,
        )

    async def test_failed_only_retry_rejects_other_categories_without_dispatch(
        self,
        db: InfrahubDatabase,
        create_test_admin: Node,
        service: InfrahubServices,
    ) -> None:
        source_branch = await create_branch(db=db, branch_name="trigger-invalid-failed-retry")
        proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
        await proposed_change.new(
            db=db, name="invalid-failed-retry", destination_branch="main", source_branch=source_branch.name
        )
        await proposed_change.save(db=db)
        account_session = AccountSession(
            authenticated=True, account_id=create_test_admin.id, session_id=None, auth_type=AuthType.API
        )

        with patch(
            "infrahub.services.adapters.workflow.local.WorkflowLocalExecution.submit_workflow"
        ) as submit_workflow:
            for check_type in (None, "ALL", "DATA", "GENERATOR", "REPOSITORY", "SCHEMA", "TEST", "USER"):
                result = await graphql_mutation(
                    query=RUN_CHECK_FAILED_ONLY,
                    db=db,
                    variables={
                        "proposed_change": proposed_change.id,
                        "check_type": check_type,
                        "retry_failed_only": True,
                    },
                    service=service,
                    account_session=account_session,
                )
                assert result.errors
                assert [error.message for error in result.errors] == ["retry_failed_only requires check_type ARTIFACT"]
            submit_workflow.assert_not_called()

        reloaded = await NodeManager.get_one(db=db, id=proposed_change.id, kind=InfrahubKind.PROPOSEDCHANGE)
        assert reloaded is not None
        assert reloaded.state.value.value == ProposedChangeState.OPEN.value
        assert (
            await NodeManager.query(
                db=db, schema="CoreValidator", filters={"proposed_change__ids": [proposed_change.id]}
            )
            == []
        )

    async def test_trigger_proposed_change(
        self,
        db: InfrahubDatabase,
        create_test_admin: Node,
        client: InfrahubClient,
        service: InfrahubServices,
    ) -> None:
        source_branch = await create_branch(db=db, branch_name="triggered-proposed-change")

        proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
        await proposed_change.new(db=db, name="change123", destination_branch="main", source_branch=source_branch.name)
        await proposed_change.save(db=db)
        account_session = AccountSession(
            authenticated=True, account_id=create_test_admin.id, session_id=None, auth_type=AuthType.API
        )

        with patch(
            "infrahub.services.adapters.workflow.local.WorkflowLocalExecution.submit_workflow"
        ) as mock_submit_workflow:
            all_result = await graphql_mutation(
                query=RUN_CHECK,
                db=db,
                variables={"proposed_change": proposed_change.id},
                service=service,
                account_session=account_session,
            )
            assert all_result.data
            assert not all_result.errors

            artifact_result = await graphql_mutation(
                query=RUN_CHECK,
                db=db,
                variables={"proposed_change": proposed_change.id, "check_type": "ARTIFACT"},
                service=service,
                account_session=account_session,
            )

            assert artifact_result.data
            assert not artifact_result.errors

            update_status = await graphql_mutation(
                query=UPDATE_PROPOSED_CHANGE,
                db=db,
                variables={"proposed_change": proposed_change.id, "state": "canceled"},
                service=service,
                account_session=account_session,
            )

            calls = mock_submit_workflow.call_args_list
            assert len(calls) == 2
            first_model = calls[0].kwargs["parameters"]["model"]
            second_model = calls[1].kwargs["parameters"]["model"]

            expected_calls = [
                call(
                    workflow=REQUEST_PROPOSED_CHANGE_PIPELINE,
                    parameters={
                        "model": RequestProposedChangePipeline(
                            pipeline_id=first_model.pipeline_id,
                            proposed_change=proposed_change.id,
                            source_branch=source_branch.name,
                            source_branch_sync_with_git=source_branch.sync_with_git,
                            destination_branch=proposed_change.destination_branch.value,
                            check_type=CheckType.ALL,
                        )
                    },
                    context=ANY,
                ),
                call(
                    workflow=REQUEST_PROPOSED_CHANGE_PIPELINE,
                    parameters={
                        "model": RequestProposedChangePipeline(
                            pipeline_id=second_model.pipeline_id,
                            proposed_change=proposed_change.id,
                            source_branch=source_branch.name,
                            source_branch_sync_with_git=source_branch.sync_with_git,
                            destination_branch=proposed_change.destination_branch.value,
                            check_type=CheckType.ARTIFACT,
                        )
                    },
                    context=ANY,
                ),
            ]
            mock_submit_workflow.assert_has_calls(expected_calls)

        with patch(
            "infrahub.services.adapters.workflow.local.WorkflowLocalExecution.submit_workflow"
        ) as mock_submit_workflow:
            canceled_result = await graphql_mutation(
                query=RUN_CHECK,
                db=db,
                variables={"proposed_change": proposed_change.id, "check_type": "DATA"},
                service=service,
                account_session=account_session,
            )

            assert not update_status.errors
            assert canceled_result.errors
            assert "Unable to trigger check on proposed changes that aren't in the open state" in str(
                canceled_result.errors[0]
            )

            mock_submit_workflow.assert_not_called()


async def test_update_merged_proposed_change(db: InfrahubDatabase, register_core_models_schema: None) -> None:
    branch_name = "merged-proposed-change"
    source_branch = Branch(name=branch_name)
    await source_branch.save(db=db)

    proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
    await proposed_change.new(
        db=db, name="pc-merged-1234", destination_branch="main", source_branch=branch_name, state="merged"
    )
    await proposed_change.save(db=db)

    service = await InfrahubServices.new(database=db, message_bus=BusSimulator())

    update_status = await graphql_mutation(
        query=UPDATE_PROPOSED_CHANGE,
        db=db,
        variables={"proposed_change": proposed_change.id, "state": "canceled"},
        service=service,
    )

    assert update_status.errors
    assert "A proposed change in the merged state is not allowed to be updated" in str(update_status.errors[0])


async def test_merge_draft_proposed_change(db: InfrahubDatabase, register_core_models_schema: None) -> None:
    branch_name = "draft-proposed-change"
    source_branch = Branch(name=branch_name)
    await source_branch.save(db=db)

    proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
    await proposed_change.new(
        db=db, name="draft-pc-1234", destination_branch="main", source_branch=branch_name, state="open", is_draft=True
    )
    await proposed_change.save(db=db)

    service = await InfrahubServices.new(database=db, message_bus=BusSimulator())

    update_status = await graphql_mutation(
        query=UPDATE_PROPOSED_CHANGE,
        db=db,
        variables={"proposed_change": proposed_change.id, "state": "merged"},
        service=service,
    )

    assert update_status.errors
    assert "A draft proposed change is not allowed to be merged" in str(update_status.errors[0])

    proposed_change.is_draft.value = False
    await proposed_change.save(db=db)

    update_status = await graphql_mutation(
        query=UPDATE_PROPOSED_CHANGE_WITH_DRAFT,
        db=db,
        variables={"proposed_change": proposed_change.id, "state": "merged", "draft": True},
        service=service,
    )

    assert update_status.errors
    assert "A draft proposed change is not allowed to be merged" in str(update_status.errors[0])


async def test_merge_proposed_change_with_branch_upgrade_rebase_status(
    db: InfrahubDatabase, register_core_models_schema: None
) -> None:
    branch_name = "upgrade-rebase-status-proposed-change"
    source_branch = Branch(name=branch_name)
    source_branch.status = BranchStatus.NEED_UPGRADE_REBASE
    await source_branch.save(db=db)

    proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
    await proposed_change.new(db=db, name="pc-1234", destination_branch="main", source_branch=branch_name, state="open")
    await proposed_change.save(db=db)

    service = await InfrahubServices.new(database=db, message_bus=BusSimulator())

    update_status = await graphql_mutation(
        query=UPDATE_PROPOSED_CHANGE,
        db=db,
        variables={"proposed_change": proposed_change.id, "state": "merged"},
        service=service,
    )

    assert update_status.errors
    assert "The branch must be upgraded and rebased prior to merging the proposed change" in str(
        update_status.errors[0]
    )


MERGE_PROPOSED_CHANGE = """
mutation($proposed_change: String!) {
    CoreProposedChangeMerge(data: { id: $proposed_change }) {
        ok
    }
}
"""


@pytest.mark.parametrize(
    ("query", "variables"),
    [
        pytest.param(UPDATE_PROPOSED_CHANGE, {"state": "merged"}, id="update_to_merged"),
        pytest.param(MERGE_PROPOSED_CHANGE, {}, id="merge_mutation"),
    ],
)
async def test_merge_proposed_change_is_refused_until_the_rebase_of_the_source_branch_ended(
    query: str,
    variables: dict[str, str],
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: None,
) -> None:
    source_branch = await create_branch(db=db, branch_name="unfinished-rebase")
    await RebaseBranchStateStore(db=db, branch_registry=registry).start(branch=source_branch, at=Timestamp())
    started = await Branch.get_by_name(db=db, name="unfinished-rebase")
    proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
    await proposed_change.new(
        db=db, name="pc-unfinished-rebase", destination_branch="main", source_branch="unfinished-rebase", state="open"
    )
    await proposed_change.save(db=db)
    workflow = WorkflowRecorder()
    service = await InfrahubServices.new(database=db, message_bus=BusSimulator(), workflow=workflow)

    update_status = await graphql_mutation(
        query=query, db=db, variables={"proposed_change": proposed_change.id, **variables}, service=service
    )

    assert [error.message for error in update_status.errors or []] == [
        "A rebase of branch 'unfinished-rebase' is running, or it stopped and Infrahub has not ended it yet. "
        "Request the merge again once the rebase has ended."
    ]
    assert workflow.calls == []
    stored = await NodeManager.get_one(db=db, id=proposed_change.id, kind=CoreProposedChange, raise_on_error=True)
    assert stored.state.value.value == ProposedChangeState.OPEN.value
    assert (await Branch.get_by_name(db=db, name="unfinished-rebase")).model_dump() == started.model_dump()


async def test_proposed_change_of_a_branch_that_is_rebased_is_refused_on_the_branch_and_created_on_the_default_branch(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: None
) -> None:
    account = await Node.init(db=db, schema=InfrahubKind.ACCOUNT)
    await account.new(db=db, name="author", password="password")
    await account.save(db=db)
    account_session = AccountSession(authenticated=False, account_id=account.get_id(), auth_type=AuthType.NONE)
    source_branch = await create_branch(db=db, branch_name="running-rebase")
    await RebaseBranchStateStore(db=db, branch_registry=registry).start(branch=source_branch, at=Timestamp())
    workflow = WorkflowRecorder()
    service = await InfrahubServices.new(
        database=db, cache=MemoryCache(), message_bus=BusSimulator(), workflow=workflow
    )

    async def create_proposed_change(branch: Branch, name: str) -> ExecutionResult:
        branch.update_schema_hash()
        gql_params = await prepare_graphql_params(
            db=db, branch=branch, service=service, account_session=account_session
        )
        return await graphql(
            schema=gql_params.schema,
            source=CREATE_PROPOSED_CHANGE,
            context_value=gql_params.context,
            root_value=None,
            variable_values={"source": source_branch.name, "destination": "main", "name": name},
            middleware=branch_status_middleware(parse(CREATE_PROPOSED_CHANGE)),
        )

    refused = await create_proposed_change(branch=source_branch, name="sent-on-the-branch")

    assert [error.message for error in refused.errors or []] == [
        "A rebase of branch 'running-rebase' is running, or it stopped and Infrahub has not ended it yet. "
        "Send the request again once the rebase has ended."
    ]
    assert workflow.calls == []

    created = await create_proposed_change(branch=default_branch, name="sent-on-the-default-branch")

    assert created.errors is None
    [proposed_change] = await NodeManager.query(
        db=db, schema=CoreProposedChange, filters={"source_branch__value": source_branch.name}
    )
    assert (
        proposed_change.name.value,
        proposed_change.destination_branch.value,
        proposed_change.state.value.value,
    ) == ("sent-on-the-default-branch", "main", ProposedChangeState.OPEN.value)
    [submitted] = workflow.calls
    assert submitted["workflow"] == REQUEST_PROPOSED_CHANGE_PIPELINE
    assert submitted["parameters"]["model"].proposed_change == proposed_change.id


async def test_merge_proposed_change_whose_source_branch_was_deleted_names_the_source_branch_as_the_cause(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: None
) -> None:
    proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
    await proposed_change.new(
        db=db, name="pc-deleted-branch", destination_branch="main", source_branch="deleted-branch", state="open"
    )
    await proposed_change.save(db=db)
    workflow = WorkflowRecorder()
    service = await InfrahubServices.new(database=db, message_bus=BusSimulator(), workflow=workflow)

    result = await graphql_mutation(
        query=MERGE_PROPOSED_CHANGE, db=db, variables={"proposed_change": proposed_change.id}, service=service
    )

    assert [error.message for error in result.errors or []] == [
        "The specified source branch for this proposed change was not found."
    ]
    assert workflow.calls == []


class TestMergeProposedChangePermissionFailure(TestInfrahubApp):
    async def test_merge_proposed_change_permission_failure(
        self,
        db: InfrahubDatabase,
        default_permission_backend: None,
        register_core_models_schema: None,
        session_first_account: AccountSession,
        session_admin: AccountSession,
        client: InfrahubClient,
        dependency_provider: Provider,
    ) -> None:
        with override_dependency(build_client, lambda: client, dependency_provider=dependency_provider):
            cache = MemoryCache()
            message_bus = BusRecorder()
            service = await InfrahubServices.new(
                database=db,
                message_bus=message_bus,
                workflow=WorkflowLocalExecution(),
                cache=cache,
                client=client,
                component=InfrahubComponent(
                    cache=cache, db=db, message_bus=message_bus, component_type=ComponentType.NONE
                ),
            )

            async with get_client(sync_client=False) as prefect_client:
                await setup_worker_pools(client=prefect_client)
                await setup_deployments(prefect_client)

            branch_name = "merge-proposed-change-perm"
            await create_branch(branch_name=branch_name, db=db)

            proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
            await proposed_change.new(
                db=db, name="pc-merge-perm-1234", destination_branch="main", source_branch=branch_name, state="open"
            )
            await proposed_change.save(db=db)

            update_status = await graphql_mutation(
                query=UPDATE_PROPOSED_CHANGE,
                db=db,
                variables={"proposed_change": proposed_change.id, "state": "merged"},
                account_session=session_first_account,
                service=service,
            )

            assert update_status.errors
            assert update_status.errors[0].message == "You are not allowed to merge proposed changes"

            update_status = await graphql_mutation(
                query=UPDATE_PROPOSED_CHANGE,
                db=db,
                variables={"proposed_change": proposed_change.id, "state": "merged"},
                account_session=session_admin,
                service=service,
            )

            assert not update_status.errors


class TestMergeProposedChangeUnexpectedFailure(TestInfrahubApp):
    async def test_merge_proposed_change_unexpected_failure_resets_state(
        self,
        db: InfrahubDatabase,
        default_permission_backend: None,
        register_core_models_schema: None,
        session_admin: AccountSession,
        client: InfrahubClient,
        dependency_provider: Provider,
    ) -> None:
        with override_dependency(build_client, lambda: client, dependency_provider=dependency_provider):
            cache = MemoryCache()
            message_bus = BusRecorder()
            service = await InfrahubServices.new(
                database=db,
                message_bus=message_bus,
                workflow=WorkflowLocalExecution(),
                cache=cache,
                client=client,
                component=InfrahubComponent(
                    cache=cache, db=db, message_bus=message_bus, component_type=ComponentType.NONE
                ),
            )

            async with get_client(sync_client=False) as prefect_client:
                await setup_worker_pools(client=prefect_client)
                await setup_deployments(prefect_client)

            branch_name = "merge-proposed-change-fail"
            await create_branch(branch_name=branch_name, db=db)

            proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
            await proposed_change.new(
                db=db, name="pc-merge-fail-1234", destination_branch="main", source_branch=branch_name, state="open"
            )
            await proposed_change.save(db=db)

            with patch(
                "infrahub.proposed_change.tasks.merge_branch",
                side_effect=RuntimeError("simulated post-merge failure"),
            ):
                update_status = await graphql_mutation(
                    query=UPDATE_PROPOSED_CHANGE,
                    db=db,
                    variables={"proposed_change": proposed_change.id, "state": "merged"},
                    account_session=session_admin,
                    service=service,
                )

            assert update_status.errors
            assert update_status.errors[0].message == (
                f"Merge failure when trying to merge {branch_name}: simulated post-merge failure"
            )

            refreshed_pc = await NodeManager.get_one(db=db, id=proposed_change.id, raise_on_error=True)
            assert refreshed_pc.get_attribute("state").value.value == ProposedChangeState.OPEN.value
            branch = await Branch.get_by_name(db=db, name=branch_name)
            assert branch.status == BranchStatus.OPEN


class TestMergeProposedChangeHeldByGit(TestInfrahubApp):
    """A merge that the check of the remote heads refuses fails with that refusal and leaves the branch open."""

    TRUNK_COMMIT = "a" * 40
    BRANCH_COMMIT = "b" * 40

    async def open_proposed_change(
        self,
        db: InfrahubDatabase,
        branch_name: str,
        repository_name: str,
        location: str,
        trunk_commit: str,
        records_trunk_commit: bool = False,
    ) -> Node:
        """Open a proposed change on a branch that changed one repository, as the sync records them.

        Args:
            records_trunk_commit: Leave the branch on the commit of main, as before the sync imports a commit of it.

        """
        repository = await Node.init(db=db, schema=InfrahubKind.REPOSITORY)
        await repository.new(
            db=db,
            name=repository_name,
            location=location,
            commit=trunk_commit,
            internal_status=RepositoryInternalStatus.ACTIVE.value,
        )
        await repository.save(db=db)
        branch = await create_branch(branch_name=branch_name, db=db)
        branch.sync_with_git = True
        await branch.save(db=db)
        if not records_trunk_commit:
            on_branch = await NodeManager.get_one(
                db=db, id=repository.id, kind=CoreRepository, branch=branch, raise_on_error=True
            )
            on_branch.commit.value = self.BRANCH_COMMIT
            await on_branch.save(db=db)
        proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
        await proposed_change.new(
            db=db, name=f"pc-{branch_name}", destination_branch="main", source_branch=branch_name, state="open"
        )
        await proposed_change.save(db=db)
        return proposed_change

    async def merge(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        session_admin: AccountSession,
        dependency_provider: Provider,
        proposed_change: Node,
    ) -> list[str]:
        """Merge the proposed change through the mutation, and return the error messages."""
        with override_dependency(build_client, lambda: client, dependency_provider=dependency_provider):
            cache = MemoryCache()
            message_bus = BusRecorder()
            service = await InfrahubServices.new(
                database=db,
                message_bus=message_bus,
                workflow=WorkflowLocalExecution(),
                cache=cache,
                client=client,
                component=InfrahubComponent(
                    cache=cache, db=db, message_bus=message_bus, component_type=ComponentType.NONE
                ),
            )
            async with get_client(sync_client=False) as prefect_client:
                await setup_worker_pools(client=prefect_client)
                await setup_deployments(prefect_client)

            update_status = await graphql_mutation(
                query=UPDATE_PROPOSED_CHANGE,
                db=db,
                variables={"proposed_change": proposed_change.id, "state": "merged"},
                account_session=session_admin,
                service=service,
            )
        return [error.message for error in update_status.errors or []]

    async def assert_still_open(self, db: InfrahubDatabase, proposed_change: Node, branch_name: str) -> None:
        refreshed = await NodeManager.get_one(
            db=db, id=proposed_change.id, kind=CoreProposedChange, raise_on_error=True
        )
        assert refreshed.state.value.value == ProposedChangeState.OPEN.value
        assert (await Branch.get_by_name(db=db, name=branch_name)).status == BranchStatus.OPEN

    async def test_a_remote_head_infrahub_has_not_recorded_fails_the_merge_with_the_refusal(
        self,
        db: InfrahubDatabase,
        default_permission_backend: None,
        register_core_models_schema: None,
        session_admin: AccountSession,
        client: InfrahubClient,
        dependency_provider: Provider,
        tmp_path: Path,
    ) -> None:
        branch_name = "held-by-a-remote-head"
        remote = LocalRemote.create(directory=tmp_path / "remote", trunk="main", branches=[])
        remote_head = remote.commit(branch_name=branch_name, files={"held.txt": "held\n"})
        proposed_change = await self.open_proposed_change(
            db=db,
            branch_name=branch_name,
            repository_name="held-repo",
            location=str(remote.directory),
            trunk_commit=str(remote.repo.commit("main")),
        )

        errors = await self.merge(
            db=db,
            client=client,
            session_admin=session_admin,
            dependency_provider=dependency_provider,
            proposed_change=proposed_change,
        )

        assert errors == [
            f"Unable to merge branch {branch_name}, because Infrahub has not recorded the latest commit of branch "
            f"{branch_name} of repository held-repo ({remote_head} on the remote, {self.BRANCH_COMMIT} in Infrahub). "
            "Merge again after Infrahub records the latest commit of that branch."
        ]
        await self.assert_still_open(db=db, proposed_change=proposed_change, branch_name=branch_name)

    async def test_a_new_commit_of_a_branch_that_records_the_trunk_commit_fails_the_merge_with_the_refusal(
        self,
        db: InfrahubDatabase,
        default_permission_backend: None,
        register_core_models_schema: None,
        session_admin: AccountSession,
        client: InfrahubClient,
        dependency_provider: Provider,
        tmp_path: Path,
    ) -> None:
        """The branch has nothing to merge in the graph, so only its remote head shows the commit that the merge would lose."""
        branch_name = "held-by-a-new-commit"
        remote = LocalRemote.create(directory=tmp_path / "remote", trunk="main", branches=[])
        trunk_commit = str(remote.repo.commit("main"))
        remote_head = remote.commit(branch_name=branch_name, files={"transform.j2": "{{ data }}\n"})
        proposed_change = await self.open_proposed_change(
            db=db,
            branch_name=branch_name,
            repository_name="new-commit-repo",
            location=str(remote.directory),
            trunk_commit=trunk_commit,
            records_trunk_commit=True,
        )

        errors = await self.merge(
            db=db,
            client=client,
            session_admin=session_admin,
            dependency_provider=dependency_provider,
            proposed_change=proposed_change,
        )

        assert errors == [
            f"Unable to merge branch {branch_name}, because Infrahub has not recorded the latest commit of branch "
            f"{branch_name} of repository new-commit-repo ({remote_head} on the remote, {trunk_commit} in Infrahub). "
            "Merge again after Infrahub records the latest commit of that branch."
        ]
        await self.assert_still_open(db=db, proposed_change=proposed_change, branch_name=branch_name)

    async def test_a_remote_that_refuses_the_credentials_fails_the_merge_with_the_refusal(
        self,
        db: InfrahubDatabase,
        default_permission_backend: None,
        register_core_models_schema: None,
        session_admin: AccountSession,
        client: InfrahubClient,
        dependency_provider: Provider,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        branch_name = "held-by-the-credentials"
        location = install_remote_helper(
            tmp_path, monkeypatch, script="echo \"fatal: Authentication failed for 'fake://nowhere/'\" >&2\nexit 128"
        )
        proposed_change = await self.open_proposed_change(
            db=db,
            branch_name=branch_name,
            repository_name="refused-repo",
            location=location,
            trunk_commit=self.TRUNK_COMMIT,
        )

        errors = await self.merge(
            db=db,
            client=client,
            session_admin=session_admin,
            dependency_provider=dependency_provider,
            proposed_change=proposed_change,
        )

        assert errors == [
            f"Unable to merge branch {branch_name}, because Infrahub cannot read the remote of a repository with its "
            "credentials. Authentication failed for refused-repo, please validate the credentials. The Git merge "
            "would fail the same way, after the merge in Infrahub. Fix the credentials, then merge again."
        ]
        await self.assert_still_open(db=db, proposed_change=proposed_change, branch_name=branch_name)


async def test_create_thread(
    db: InfrahubDatabase,
    register_core_models_schema: None,
    session_first_account: AccountSession,
    session_admin: AccountSession,
) -> None:
    service = await InfrahubServices.new(
        database=db, message_bus=BusRecorder(), workflow=WorkflowLocalExecution(), cache=MemoryCache()
    )
    branch_name = "branch-1234"
    proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
    await proposed_change.new(db=db, name="pc-1234", destination_branch="main", source_branch=branch_name, state="open")
    await proposed_change.save(db=db)

    CREATE_THREAD = """
    mutation CoreChangeThreadCreate($proposed_change: String!) {
        CoreChangeThreadCreate(
            data: {
                change: { peer: { id: $proposed_change } }
                label: { value: "Conversation" }
                resolved: { value: false }
            }
        ) {
            object {
                id
                display_label
                __typename
            }
            ok
            __typename
        }
    }
    """
    response = await graphql_mutation(
        query=CREATE_THREAD,
        db=db,
        variables={"proposed_change": proposed_change.id},
        account_session=session_first_account,
        service=service,
    )
    assert not response.errors
    assert response.data
