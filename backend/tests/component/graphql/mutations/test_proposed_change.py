import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from unittest.mock import ANY, call, patch
from uuid import uuid4

import pytest
from fast_depends import Provider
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
    ValidatorConclusion,
    ValidatorState,
)
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.node.lock_utils import build_object_lock_name
from infrahub.core.protocols import CoreArtifactValidator, CoreProposedChange, CoreRepository
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.database import InfrahubDatabase
from infrahub.graphql.initialization import prepare_graphql_params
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
    repository_id: str
    definition_ids: list[str]
    validator_id: str
    check_ids: list[str]
    other_validator_id: str
    other_check_id: str
    schema_validator_id: str
    standard_check_id: str


@dataclass(frozen=True)
class RetryValidatorState:
    label: str
    state: ValidatorState
    conclusion: ValidatorConclusion
    check_conclusions: tuple[ValidatorConclusion, ...]


@dataclass(frozen=True)
class FailedRetryScenario:
    proposed_change_id: str
    validator_ids: dict[str, str]
    check_ids: dict[str, list[str]]


@dataclass(frozen=True)
class FailedRetryRequestCase:
    name: str
    scenario: str
    validator_label: str | None = None
    check_indexes: tuple[int, ...] | None = None
    error: str | None = None


STARTUP_VALIDATOR = "Artifact Validator: startup-config"
INTERFACES_VALIDATOR = "Artifact Validator: interfaces"

FAILED_RETRY_SCENARIOS: dict[str, tuple[RetryValidatorState, ...]] = {
    "no-validator": (),
    "passed": (
        RetryValidatorState(
            label=STARTUP_VALIDATOR,
            state=ValidatorState.COMPLETED,
            conclusion=ValidatorConclusion.SUCCESS,
            check_conclusions=(ValidatorConclusion.SUCCESS,),
        ),
    ),
    "running": (
        RetryValidatorState(
            label=STARTUP_VALIDATOR,
            state=ValidatorState.IN_PROGRESS,
            conclusion=ValidatorConclusion.UNKNOWN,
            check_conclusions=(ValidatorConclusion.UNKNOWN,),
        ),
        RetryValidatorState(
            label=INTERFACES_VALIDATOR,
            state=ValidatorState.COMPLETED,
            conclusion=ValidatorConclusion.FAILURE,
            check_conclusions=(ValidatorConclusion.FAILURE,),
        ),
    ),
    "failed-without-failed-check": (
        RetryValidatorState(
            label=STARTUP_VALIDATOR,
            state=ValidatorState.COMPLETED,
            conclusion=ValidatorConclusion.FAILURE,
            check_conclusions=(ValidatorConclusion.FAILURE, ValidatorConclusion.SUCCESS),
        ),
        RetryValidatorState(
            label=INTERFACES_VALIDATOR,
            state=ValidatorState.COMPLETED,
            conclusion=ValidatorConclusion.FAILURE,
            check_conclusions=(ValidatorConclusion.SUCCESS,),
        ),
    ),
    "failed-and-passed": (
        RetryValidatorState(
            label=STARTUP_VALIDATOR,
            state=ValidatorState.COMPLETED,
            conclusion=ValidatorConclusion.FAILURE,
            check_conclusions=(ValidatorConclusion.UNKNOWN, ValidatorConclusion.SUCCESS),
        ),
        RetryValidatorState(
            label=INTERFACES_VALIDATOR,
            state=ValidatorState.COMPLETED,
            conclusion=ValidatorConclusion.SUCCESS,
            check_conclusions=(ValidatorConclusion.SUCCESS,),
        ),
    ),
}

NOTHING_TO_RETRY = "No failed artifact check to retry."
STARTUP_NOT_COMPLETED = (
    "Artifact checks have not completed for Artifact Validator: startup-config. "
    "Wait for them to finish, or run the artifact checks again if they were interrupted."
)
INTERFACES_WITHOUT_FAILED_CHECK = (
    "No failed artifact check was found for Artifact Validator: interfaces. Run the artifact checks again."
)

REFUSED_FAILED_RETRY_CASES = [
    FailedRetryRequestCase(name="no-artifact-validator", scenario="no-validator", error=NOTHING_TO_RETRY),
    FailedRetryRequestCase(name="every-validator-passed", scenario="passed", error=NOTHING_TO_RETRY),
    FailedRetryRequestCase(
        name="selected-validator-passed", scenario="passed", validator_label=STARTUP_VALIDATOR, error=NOTHING_TO_RETRY
    ),
    FailedRetryRequestCase(name="a-validator-is-running", scenario="running", error=STARTUP_NOT_COMPLETED),
    FailedRetryRequestCase(
        name="selected-validator-is-running",
        scenario="running",
        validator_label=STARTUP_VALIDATOR,
        error=STARTUP_NOT_COMPLETED,
    ),
    FailedRetryRequestCase(
        name="a-failed-validator-has-no-failed-check",
        scenario="failed-without-failed-check",
        error=INTERFACES_WITHOUT_FAILED_CHECK,
    ),
    FailedRetryRequestCase(
        name="selected-failed-validator-has-no-failed-check",
        scenario="failed-without-failed-check",
        validator_label=INTERFACES_VALIDATOR,
        error=INTERFACES_WITHOUT_FAILED_CHECK,
    ),
    FailedRetryRequestCase(
        name="selected-checks-did-not-fail",
        scenario="failed-without-failed-check",
        validator_label=STARTUP_VALIDATOR,
        check_indexes=(1,),
        error="None of the selected artifact checks failed or is unfinished.",
    ),
]

ACCEPTED_FAILED_RETRY_CASES = [
    FailedRetryRequestCase(name="failed-and-passed-validators", scenario="failed-and-passed"),
    FailedRetryRequestCase(
        name="selected-failed-validator-while-another-runs", scenario="running", validator_label=INTERFACES_VALIDATOR
    ),
    FailedRetryRequestCase(
        name="selected-checks-include-a-failed-one",
        scenario="failed-without-failed-check",
        validator_label=STARTUP_VALIDATOR,
        check_indexes=(0, 1),
    ),
]


def _failed_retry_variables(scenario: FailedRetryScenario, case: FailedRetryRequestCase) -> dict[str, Any]:
    validator_id = None if case.validator_label is None else scenario.validator_ids[case.validator_label]
    check_ids = None
    if case.validator_label is not None and case.check_indexes is not None:
        check_ids = [scenario.check_ids[case.validator_label][index] for index in case.check_indexes]
    return {
        "proposed_change": scenario.proposed_change_id,
        "check_type": "ARTIFACT",
        "retry_failed_only": True,
        "validator_id": validator_id,
        "check_ids": check_ids,
    }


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
        definitions = []
        for name in ("scoped-artifact-definition", "other-scoped-artifact-definition"):
            definition = await Node.init(db=db, schema=InfrahubKind.ARTIFACTDEFINITION)
            await definition.new(
                db=db,
                name=name,
                artifact_name="configuration",
                content_type="text/plain",
                parameters={"value": {}},
                targets=group,
                transformation=transformation,
            )
            await definition.save(db=db)
            definitions.append(definition)
        definition = definitions[0]
        validator = await Node.init(db=db, schema=InfrahubKind.ARTIFACTVALIDATOR)
        await validator.new(
            db=db,
            proposed_change=proposed_change,
            definition=definition,
            state=ValidatorState.COMPLETED.value,
            conclusion=ValidatorConclusion.FAILURE.value,
        )
        await validator.save(db=db)
        other_validator = await Node.init(db=db, schema=InfrahubKind.ARTIFACTVALIDATOR)
        await other_validator.new(db=db, proposed_change=other_proposed_change, definition=definition)
        await other_validator.save(db=db)
        schema_validator = await Node.init(db=db, schema=InfrahubKind.SCHEMAVALIDATOR)
        await schema_validator.new(db=db, proposed_change=proposed_change)
        await schema_validator.save(db=db)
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
            repository_id=repository.id,
            definition_ids=[definition.id for definition in definitions],
            validator_id=validator.id,
            check_ids=check_ids,
            other_validator_id=other_validator.id,
            other_check_id=other_check.id,
            schema_validator_id=schema_validator.id,
            standard_check_id=standard_check.id,
        )

    @pytest.fixture(scope="class")
    async def failed_retry_scenarios(
        self, db: InfrahubDatabase, artifact_check_scope: ArtifactCheckScope
    ) -> dict[str, FailedRetryScenario]:
        scenarios = {}
        for name, validator_states in FAILED_RETRY_SCENARIOS.items():
            proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
            await proposed_change.new(
                db=db,
                name=f"failed-retry-{name}",
                destination_branch="main",
                source_branch=artifact_check_scope.source_branch.name,
            )
            await proposed_change.save(db=db)
            validator_ids: dict[str, str] = {}
            check_ids: dict[str, list[str]] = {}
            definition_ids = artifact_check_scope.definition_ids[: len(validator_states)]
            for definition_id, validator_state in zip(definition_ids, validator_states, strict=True):
                validator = await Node.init(db=db, schema=InfrahubKind.ARTIFACTVALIDATOR)
                await validator.new(
                    db=db,
                    label=validator_state.label,
                    proposed_change=proposed_change,
                    definition=definition_id,
                    state=validator_state.state.value,
                    conclusion=validator_state.conclusion.value,
                )
                await validator.save(db=db)
                validator_ids[validator_state.label] = validator.id
                check_ids[validator_state.label] = []
                for index, conclusion in enumerate(validator_state.check_conclusions):
                    check = await Node.init(db=db, schema=InfrahubKind.ARTIFACTCHECK)
                    await check.new(
                        db=db,
                        name=f"configuration: device-{index}",
                        origin=artifact_check_scope.repository_id,
                        kind="ArtifactDefinition",
                        validator=validator,
                        conclusion=conclusion.value,
                    )
                    await check.save(db=db)
                    check_ids[validator_state.label].append(check.id)
            scenarios[name] = FailedRetryScenario(
                proposed_change_id=proposed_change.id, validator_ids=validator_ids, check_ids=check_ids
            )
        return scenarios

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
        for validator_id in (str(uuid4()), scope.other_validator_id, scope.schema_validator_id):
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

    @pytest.mark.parametrize("case", REFUSED_FAILED_RETRY_CASES, ids=lambda case: case.name)
    async def test_failed_only_retry_without_failed_work_is_refused_without_dispatch(
        self,
        db: InfrahubDatabase,
        create_test_admin: Node,
        failed_retry_scenarios: dict[str, FailedRetryScenario],
        case: FailedRetryRequestCase,
    ) -> None:
        scenario = failed_retry_scenarios[case.scenario]
        recorder = WorkflowRecorder()
        service = await InfrahubServices.new(database=db, workflow=recorder)
        account_session = AccountSession(
            authenticated=True, account_id=create_test_admin.id, session_id=None, auth_type=AuthType.API
        )

        result = await graphql_mutation(
            query=RUN_SCOPED_CHECK,
            db=db,
            variables=_failed_retry_variables(scenario=scenario, case=case),
            service=service,
            account_session=account_session,
        )

        assert result.errors
        assert [error.message for error in result.errors] == [case.error]
        assert recorder.submit_calls == []
        validators = await NodeManager.query(
            db=db,
            schema=CoreArtifactValidator,
            filters={"proposed_change__ids": [scenario.proposed_change_id]},
        )
        assert {
            validator.label.value: (validator.state.value.value, validator.conclusion.value.value)
            for validator in validators
        } == {
            validator_state.label: (validator_state.state.value, validator_state.conclusion.value)
            for validator_state in FAILED_RETRY_SCENARIOS[case.scenario]
        }

    @pytest.mark.parametrize("case", ACCEPTED_FAILED_RETRY_CASES, ids=lambda case: case.name)
    async def test_failed_only_retry_with_failed_work_is_forwarded_to_pipeline(
        self,
        db: InfrahubDatabase,
        create_test_admin: Node,
        artifact_check_scope: ArtifactCheckScope,
        failed_retry_scenarios: dict[str, FailedRetryScenario],
        case: FailedRetryRequestCase,
    ) -> None:
        scenario = failed_retry_scenarios[case.scenario]
        recorder = WorkflowRecorder()
        service = await InfrahubServices.new(database=db, workflow=recorder)
        account_session = AccountSession(
            authenticated=True, account_id=create_test_admin.id, session_id=None, auth_type=AuthType.API
        )
        variables = _failed_retry_variables(scenario=scenario, case=case)

        result = await graphql_mutation(
            query=RUN_SCOPED_CHECK,
            db=db,
            variables=variables,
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
            proposed_change=scenario.proposed_change_id,
            source_branch=artifact_check_scope.source_branch.name,
            source_branch_sync_with_git=artifact_check_scope.source_branch.sync_with_git,
            destination_branch="main",
            check_type=CheckType.ARTIFACT,
            retry_failed_only=True,
            validator_id=variables["validator_id"],
            check_ids=variables["check_ids"],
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
                change: { id: $proposed_change }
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
