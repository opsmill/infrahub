from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest
from infrahub_sdk.protocols import CoreArtifact, CoreArtifactCheck
from prefect import flow

from infrahub.artifacts.models import CheckArtifactCreate
from infrahub.artifacts.repositories import ArtifactRenderer, ArtifactRepositories, build_artifact_repositories
from infrahub.artifacts.tasks import create
from infrahub.core.constants import InfrahubKind, ValidatorConclusion
from infrahub.core.initialization import create_branch
from infrahub.core.node import Node
from infrahub.git.integrator import ArtifactGenerateResult
from infrahub.proposed_change.tasks import _run_artifact_target
from tests.constants import TestKind
from tests.helpers.dependency_override import override_dependency
from tests.helpers.schema import CAR_SCHEMA, save_schema
from tests.helpers.workflow_override import override_workflow

from .conftest import ArtifactRegenTestBase, ArtifactWorkerDouble

if TYPE_CHECKING:
    from contextlib import AbstractContextManager

    from fast_depends import Provider
    from infrahub_sdk import InfrahubClient

    from infrahub.core.branch import Branch
    from infrahub.core.protocols import CoreAccount
    from infrahub.database import InfrahubDatabase

SOURCE_BRANCH = "artifact-check-retry"


@dataclass(frozen=True, kw_only=True)
class Dataset:
    repository_id: str
    definition_id: str
    query_id: str
    target_id: str


class SuccessfulArtifactRepository:
    async def render_artifact(
        self, artifact: CoreArtifact, artifact_created: bool, message: CheckArtifactCreate
    ) -> ArtifactGenerateResult:
        artifact.status.value = "Ready"
        await artifact.save()
        return ArtifactGenerateResult(
            changed=True, checksum="rendered-checksum", storage_id="rendered-storage", artifact_id=artifact.id
        )


class SuccessfulArtifactRepositories(ArtifactRepositories):
    async def open(self, client: InfrahubClient, model: CheckArtifactCreate) -> ArtifactRenderer:
        return SuccessfulArtifactRepository()


class UnavailableArtifactRepositories(ArtifactRepositories):
    async def open(self, client: InfrahubClient, model: CheckArtifactCreate) -> ArtifactRenderer:
        raise RuntimeError("Repository setup failed")


class QuotedErrorArtifactRepositories(ArtifactRepositories):
    async def open(self, client: InfrahubClient, model: CheckArtifactCreate) -> ArtifactRenderer:
        raise RuntimeError("'NoneType' object has no attribute 'name'")


class CancelledArtifactRepositories(ArtifactRepositories):
    async def open(self, client: InfrahubClient, model: CheckArtifactCreate) -> ArtifactRenderer:
        raise asyncio.CancelledError


def use_repositories(repositories: ArtifactRepositories, dependency_provider: Provider) -> AbstractContextManager[None]:
    return override_dependency(
        build_artifact_repositories, lambda: repositories, dependency_provider=dependency_provider
    )


async def get_only_check(client: InfrahubClient, validator_id: str) -> CoreArtifactCheck:
    checks = await client.filters(kind=CoreArtifactCheck, validator__ids=[validator_id])
    assert len(checks) == 1
    return checks[0]


async def assert_rendered(client: InfrahubClient, validator_id: str, check_id: str) -> CoreArtifactCheck:
    """Assert that the only check of the validator is the given check, rendered successfully."""
    check = await get_only_check(client=client, validator_id=validator_id)
    assert check.id == check_id
    assert check.conclusion.value == ValidatorConclusion.SUCCESS.value
    assert check.message.value == "Artifact rendered successfully"
    return check


class TerminalArtifactWorkflow(ArtifactWorkerDouble):
    async def run_check(self, model: CheckArtifactCreate) -> ValidatorConclusion:
        try:
            return await create(model=model)
        except asyncio.CancelledError as exc:
            raise RuntimeError("Artifact worker terminated without a result") from exc


class TestArtifactCheckRetry(ArtifactRegenTestBase):
    @pytest.fixture(scope="class")
    async def dataset(self, db: InfrahubDatabase, client: InfrahubClient) -> Dataset:
        await save_schema(db=db, schema=CAR_SCHEMA)
        target = await Node.init(db=db, schema=TestKind.PERSON)
        await target.new(db=db, name="before-rename")
        await target.save(db=db)

        repository = await Node.init(db=db, schema=InfrahubKind.REPOSITORY)
        await repository.new(db=db, name="artifact-check-retry", location="https://github.com/test/artifacts.git")
        await repository.save(db=db)

        group = await Node.init(db=db, schema=InfrahubKind.STANDARDGROUP)
        await group.new(db=db, name="artifact-check-targets", members=[target])
        await group.save(db=db)

        query = await Node.init(db=db, schema=InfrahubKind.GRAPHQLQUERY)
        await query.new(
            db=db,
            name="ArtifactCheckTarget",
            query="query ArtifactCheckTarget { TestingPerson { edges { node { name { value } } } } }",
            models=[TestKind.PERSON],
        )
        await query.save(db=db)

        transform = await Node.init(db=db, schema=InfrahubKind.TRANSFORMJINJA2)
        await transform.new(
            db=db,
            name="artifact-check-transform",
            query=query,
            repository=repository,
            template_path="template.j2",
        )
        await transform.save(db=db)

        definition = await Node.init(db=db, schema=InfrahubKind.ARTIFACTDEFINITION)
        await definition.new(
            db=db,
            name="artifact-check-definition",
            artifact_name="startup-config",
            content_type="text/plain",
            targets=group,
            transformation=transform,
            parameters={"value": {}},
        )
        await definition.save(db=db)
        await create_branch(branch_name=SOURCE_BRANCH, db=db)

        return Dataset(
            repository_id=repository.get_id(),
            definition_id=definition.get_id(),
            query_id=query.get_id(),
            target_id=target.get_id(),
        )

    @pytest.fixture
    async def check_model(
        self,
        dataset: Dataset,
        db: InfrahubDatabase,
        default_branch: Branch,
        admin_account: CoreAccount,
    ) -> CheckArtifactCreate:
        proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
        await proposed_change.new(
            db=db,
            name=f"artifact-check-{uuid4()}",
            source_branch=SOURCE_BRANCH,
            destination_branch=default_branch.name,
        )
        await proposed_change.save(db=db)
        validator = await Node.init(db=db, schema=InfrahubKind.ARTIFACTVALIDATOR)
        await validator.new(db=db, proposed_change=proposed_change, definition=dataset.definition_id)
        await validator.save(db=db)
        return CheckArtifactCreate(
            artifact_name="startup-config",
            artifact_definition=dataset.definition_id,
            artifact_definition_name="artifact-check-definition",
            commit="commit",
            content_type="text/plain",
            transform_type=InfrahubKind.TRANSFORMJINJA2,
            transform_location="template.j2",
            repository_id=dataset.repository_id,
            repository_name="artifact-check-retry",
            repository_kind=InfrahubKind.REPOSITORY,
            branch_name=SOURCE_BRANCH,
            target_id=dataset.target_id,
            target_kind=TestKind.PERSON,
            target_name="before-rename",
            query="ArtifactCheckTarget",
            query_id=dataset.query_id,
            timeout=10,
            variables={},
            validator_id=validator.get_id(),
            context=self._make_context(admin_account, default_branch),
        )

    async def test_setup_failure_is_persisted_and_retry_updates_the_same_check_after_rename(
        self, check_model: CheckArtifactCreate, client: InfrahubClient, dependency_provider: Provider
    ) -> None:
        with use_repositories(UnavailableArtifactRepositories(), dependency_provider):
            failed = await create(model=check_model)

        assert failed == ValidatorConclusion.FAILURE
        failed_check = await get_only_check(client=client, validator_id=check_model.validator_id)
        assert failed_check.conclusion.value == ValidatorConclusion.FAILURE.value
        assert failed_check.message.value == "Failed to render artifact: Repository setup failed"
        assert failed_check.target_id.value == check_model.target_id
        assert failed_check.artifact_id.value is None
        assert await client.filters(kind=CoreArtifact, branch=SOURCE_BRANCH, object__ids=[check_model.target_id]) == []

        target = await client.get(kind=TestKind.PERSON, id=check_model.target_id, branch=SOURCE_BRANCH)
        target.name.value = "after-rename"
        await target.save()
        retry = check_model.model_copy(update={"check_id": failed_check.id, "target_name": "after-rename"})
        with use_repositories(SuccessfulArtifactRepositories(), dependency_provider):
            succeeded = await create(model=retry)

        assert succeeded == ValidatorConclusion.SUCCESS
        check = await assert_rendered(client=client, validator_id=check_model.validator_id, check_id=failed_check.id)
        assert check.name.value == "startup-config: after-rename"
        assert check.severity.value == "info"
        assert check.changed.value is True
        assert check.checksum.value == "rendered-checksum"
        assert check.storage_id.value == "rendered-storage"
        artifacts = await client.filters(kind=CoreArtifact, branch=SOURCE_BRANCH, object__ids=[check_model.target_id])
        assert len(artifacts) == 1
        assert check.artifact_id.value == artifacts[0].id

    async def test_check_that_fails_again_with_the_same_error_keeps_the_error(
        self, check_model: CheckArtifactCreate, client: InfrahubClient, dependency_provider: Provider
    ) -> None:
        with use_repositories(QuotedErrorArtifactRepositories(), dependency_provider):
            first = await create(model=check_model)
            failed_check = await get_only_check(client=client, validator_id=check_model.validator_id)
            second = await create(model=check_model.model_copy(update={"check_id": failed_check.id}))

        assert [first, second] == [ValidatorConclusion.FAILURE, ValidatorConclusion.FAILURE]
        check = await get_only_check(client=client, validator_id=check_model.validator_id)
        assert check.id == failed_check.id
        assert check.conclusion.value == ValidatorConclusion.FAILURE.value
        assert check.severity.value == "critical"
        assert check.message.value == "Failed to render artifact: 'NoneType' object has no attribute 'name'"

    async def test_cancelled_check_reuses_its_reserved_identity_on_retry(
        self, check_model: CheckArtifactCreate, client: InfrahubClient, dependency_provider: Provider
    ) -> None:
        reserved_id = str(uuid4())
        check_model = check_model.model_copy(update={"check_id": reserved_id})
        with (
            use_repositories(CancelledArtifactRepositories(), dependency_provider),
            pytest.raises(asyncio.CancelledError, match=r"^$"),
        ):
            await create(model=check_model)

        cancelled_check = await get_only_check(client=client, validator_id=check_model.validator_id)
        assert cancelled_check.id == reserved_id
        assert cancelled_check.conclusion.value == ValidatorConclusion.UNKNOWN.value
        assert cancelled_check.message.value == "Rendering artifact"

        with use_repositories(SuccessfulArtifactRepositories(), dependency_provider):
            succeeded = await create(model=check_model)

        assert succeeded == ValidatorConclusion.SUCCESS
        await assert_rendered(client=client, validator_id=check_model.validator_id, check_id=reserved_id)

    async def test_parent_records_the_failure_on_the_reserved_check_when_a_child_terminates_without_result(
        self, check_model: CheckArtifactCreate, client: InfrahubClient, dependency_provider: Provider
    ) -> None:
        reserved_id = str(uuid4())
        check_model = check_model.model_copy(update={"check_id": reserved_id})

        # The target check logs through the run logger, which needs a flow run.
        @flow(name="artifact-target-check")
        async def run_target() -> ValidatorConclusion:
            return await _run_artifact_target(client=client, check_model=check_model)

        with override_workflow(workflow=TerminalArtifactWorkflow(), dependency_provider=dependency_provider):
            with use_repositories(CancelledArtifactRepositories(), dependency_provider):
                failed = await run_target()
            assert failed == ValidatorConclusion.FAILURE
            failed_check = await get_only_check(client=client, validator_id=check_model.validator_id)
            assert failed_check.id == reserved_id
            assert failed_check.conclusion.value == ValidatorConclusion.FAILURE.value
            assert (
                failed_check.message.value == "Failed to render artifact: Artifact worker terminated without a result"
            )

            with use_repositories(SuccessfulArtifactRepositories(), dependency_provider):
                succeeded = await run_target()

        assert succeeded == ValidatorConclusion.SUCCESS
        await assert_rendered(client=client, validator_id=check_model.validator_id, check_id=reserved_id)

    async def test_different_targets_with_the_same_label_keep_distinct_checks(
        self, check_model: CheckArtifactCreate, client: InfrahubClient, dependency_provider: Provider
    ) -> None:
        other_target = await client.create(
            kind=TestKind.PERSON, branch=SOURCE_BRANCH, data={"name": check_model.target_name}
        )
        await other_target.save()
        other_model = check_model.model_copy(update={"target_id": other_target.id})
        with use_repositories(UnavailableArtifactRepositories(), dependency_provider):
            first = await create(model=check_model)
            second = await create(model=other_model)

        assert [first, second] == [ValidatorConclusion.FAILURE, ValidatorConclusion.FAILURE]
        checks = await client.filters(kind=CoreArtifactCheck, validator__ids=[check_model.validator_id])
        assert len({check.id for check in checks}) == 2
        assert [check.name.value for check in checks] == ["startup-config: before-rename"] * 2
        assert [check.conclusion.value for check in checks] == [ValidatorConclusion.FAILURE.value] * 2
