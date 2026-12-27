"""The scope inputs of `CoreProposedChangeRunCheck` when `check_type` is `USER`."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.core.constants import CheckType, InfrahubKind
from infrahub.core.initialization import create_branch
from infrahub.core.node import Node
from infrahub.proposed_change.models import RequestProposedChangePipeline
from infrahub.services import InfrahubServices
from infrahub.workflows.catalogue import REQUEST_PROPOSED_CHANGE_PIPELINE
from tests.adapters.workflow import WorkflowRecorder
from tests.helpers.graphql import graphql_mutation
from tests.helpers.test_app import TestInfrahubApp

from .test_proposed_change import RUN_SCOPED_CHECK

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase


@dataclass(frozen=True)
class UserCheckScope:
    proposed_change_id: str
    source_branch: Branch
    validator_id: str
    check_ids: list[str]
    other_validator_id: str
    other_check_id: str
    data_validator_id: str
    data_check_id: str


class TestUserCheckScopeInputs(TestInfrahubApp):
    @pytest.fixture(scope="class")
    async def user_check_scope(self, db: InfrahubDatabase, register_core_schema: SchemaBranch) -> UserCheckScope:
        source_branch = await create_branch(db=db, branch_name="trigger-scoped-user-retry")
        proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
        await proposed_change.new(
            db=db, name="scoped-user-retry", destination_branch="main", source_branch=source_branch.name
        )
        await proposed_change.save(db=db)
        other_proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
        await other_proposed_change.new(
            db=db, name="other-scoped-user-retry", destination_branch="main", source_branch=source_branch.name
        )
        await other_proposed_change.save(db=db)
        repository = await Node.init(db=db, schema=InfrahubKind.REPOSITORY)
        await repository.new(db=db, name="scoped-user-retry", location="https://github.com/test/checks.git")
        await repository.save(db=db)
        definition = await Node.init(db=db, schema=InfrahubKind.CHECKDEFINITION)
        await definition.new(
            db=db, name="scoped-user-check", file_path="checks/check.py", class_name="Check", repository=repository
        )
        await definition.save(db=db)

        validator = await Node.init(db=db, schema=InfrahubKind.USERVALIDATOR)
        await validator.new(
            db=db,
            label="Check: scoped-user-check",
            proposed_change=proposed_change,
            repository=repository,
            check_definition=definition,
        )
        await validator.save(db=db)
        other_validator = await Node.init(db=db, schema=InfrahubKind.USERVALIDATOR)
        await other_validator.new(
            db=db,
            label="Check: scoped-user-check",
            proposed_change=other_proposed_change,
            repository=repository,
            check_definition=definition,
        )
        await other_validator.save(db=db)
        data_validator = await Node.init(db=db, schema=InfrahubKind.DATAVALIDATOR)
        await data_validator.new(db=db, proposed_change=proposed_change)
        await data_validator.save(db=db)

        check_ids = []
        for index in range(2):
            check = await Node.init(db=db, schema=InfrahubKind.STANDARDCHECK)
            await check.new(
                db=db, name=f"member-{index}", origin=repository.id, kind="CheckDefinition", validator=validator
            )
            await check.save(db=db)
            check_ids.append(check.id)
        other_check = await Node.init(db=db, schema=InfrahubKind.STANDARDCHECK)
        await other_check.new(
            db=db, name="other-member", origin=repository.id, kind="CheckDefinition", validator=other_validator
        )
        await other_check.save(db=db)
        data_check = await Node.init(db=db, schema=InfrahubKind.STANDARDCHECK)
        await data_check.new(db=db, name="data", origin=repository.id, kind="DataIntegrity", validator=data_validator)
        await data_check.save(db=db)
        return UserCheckScope(
            proposed_change_id=proposed_change.id,
            source_branch=source_branch,
            validator_id=validator.id,
            check_ids=check_ids,
            other_validator_id=other_validator.id,
            other_check_id=other_check.id,
            data_validator_id=data_validator.id,
            data_check_id=data_check.id,
        )

    @pytest.fixture
    def account_session(self, create_test_admin: Node) -> AccountSession:
        return AccountSession(
            authenticated=True, account_id=create_test_admin.id, session_id=None, auth_type=AuthType.API
        )

    async def test_scoped_user_checks_forward_the_scope_to_the_pipeline(
        self, db: InfrahubDatabase, account_session: AccountSession, user_check_scope: UserCheckScope
    ) -> None:
        scope = user_check_scope
        recorder = WorkflowRecorder()
        service = await InfrahubServices.new(database=db, workflow=recorder)
        for retry_failed_only in (False, True):
            for validator_id, check_ids in (
                (None, None),
                (scope.validator_id, None),
                (scope.validator_id, scope.check_ids + scope.check_ids),
            ):
                if validator_id is None and not retry_failed_only:
                    continue
                recorder.reset()
                result = await graphql_mutation(
                    query=RUN_SCOPED_CHECK,
                    db=db,
                    variables={
                        "proposed_change": scope.proposed_change_id,
                        "check_type": "USER",
                        "retry_failed_only": retry_failed_only,
                        "validator_id": validator_id,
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
                    check_type=CheckType.USER,
                    retry_failed_only=retry_failed_only,
                    validator_id=validator_id,
                    check_ids=scope.check_ids if check_ids is not None else None,
                )

    async def test_user_scope_rejects_other_validators_and_checks_without_dispatch(
        self, db: InfrahubDatabase, account_session: AccountSession, user_check_scope: UserCheckScope
    ) -> None:
        scope = user_check_scope
        recorder = WorkflowRecorder()
        service = await InfrahubServices.new(database=db, workflow=recorder)
        for validator_id in (str(uuid4()), scope.other_validator_id, scope.data_validator_id):
            result = await graphql_mutation(
                query=RUN_SCOPED_CHECK,
                db=db,
                variables={
                    "proposed_change": scope.proposed_change_id,
                    "check_type": "USER",
                    "validator_id": validator_id,
                },
                service=service,
                account_session=account_session,
            )
            assert [error.message for error in result.errors or []] == [
                "validator_id must identify a user validator belonging to this proposed change"
            ]
        for check_id in (str(uuid4()), scope.other_check_id, scope.data_check_id):
            result = await graphql_mutation(
                query=RUN_SCOPED_CHECK,
                db=db,
                variables={
                    "proposed_change": scope.proposed_change_id,
                    "check_type": "USER",
                    "validator_id": scope.validator_id,
                    "check_ids": [scope.check_ids[0], check_id],
                },
                service=service,
                account_session=account_session,
            )
            assert [error.message for error in result.errors or []] == [
                "check_ids must identify user checks belonging to the selected validator"
            ]
        assert recorder.submit_calls == []

    async def test_a_user_validator_is_not_accepted_for_an_artifact_run(
        self, db: InfrahubDatabase, account_session: AccountSession, user_check_scope: UserCheckScope
    ) -> None:
        scope = user_check_scope
        recorder = WorkflowRecorder()
        service = await InfrahubServices.new(database=db, workflow=recorder)

        result = await graphql_mutation(
            query=RUN_SCOPED_CHECK,
            db=db,
            variables={
                "proposed_change": scope.proposed_change_id,
                "check_type": "ARTIFACT",
                "validator_id": scope.validator_id,
            },
            service=service,
            account_session=account_session,
        )

        assert [error.message for error in result.errors or []] == [
            "validator_id must identify an artifact validator belonging to this proposed change"
        ]
        assert recorder.submit_calls == []

    async def test_user_scope_rejects_malformed_inputs_without_dispatch(
        self, db: InfrahubDatabase, account_session: AccountSession, user_check_scope: UserCheckScope
    ) -> None:
        scope = user_check_scope
        recorder = WorkflowRecorder()
        service = await InfrahubServices.new(database=db, workflow=recorder)
        invalid_scopes = [
            ({"validator_id": " "}, "validator_id must not be blank"),
            ({"check_ids": scope.check_ids}, "check_ids requires validator_id"),
            (
                {"validator_id": scope.validator_id, "check_ids": [scope.check_ids[0], " "]},
                "check_ids must not be empty or contain blank IDs",
            ),
        ]
        for selectors, message in invalid_scopes:
            result = await graphql_mutation(
                query=RUN_SCOPED_CHECK,
                db=db,
                variables={"proposed_change": scope.proposed_change_id, "check_type": "USER", **selectors},
                service=service,
                account_session=account_session,
            )
            assert [error.message for error in result.errors or []] == [message]
        assert recorder.submit_calls == []
