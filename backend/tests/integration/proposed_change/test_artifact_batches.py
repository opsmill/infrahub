from __future__ import annotations

from typing import TYPE_CHECKING

from anyio import Path as AsyncPath
from infrahub_sdk.protocols import CoreArtifactCheck, CoreTransformJinja2
from prefect import get_client as get_prefect_client
from prefect.client.schemas.filters import FlowRunFilter, FlowRunFilterName

from infrahub.artifacts.models import ArtifactCheckTarget, CheckArtifactCreate
from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import BranchContext, InfrahubContext
from infrahub.core.constants import InfrahubKind, ValidatorConclusion
from infrahub.core.initialization import create_branch
from infrahub.core.node import Node
from infrahub.core.schema import AttributeSchema, NodeSchema, SchemaRoot
from infrahub.git import InfrahubRepository
from infrahub.workers.dependencies import get_workflow
from infrahub.workflows.catalogue import GIT_REPOSITORIES_CHECK_ARTIFACT_CREATE
from tests.helpers.file_repo import FileRepo
from tests.helpers.flow import call_in_flow
from tests.helpers.schema import load_schema
from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    from pathlib import Path

    from infrahub_sdk import InfrahubClient

    from infrahub.core.branch import Branch
    from infrahub.core.protocols import CoreAccount
    from infrahub.database import InfrahubDatabase

SOURCE_BRANCH = "artifact-batch-check"
DEVICE_KIND = "TestNetworkDevice"


class TestArtifactBatches(TestInfrahubApp):
    async def test_batch_runs_real_artifacts_and_persists_each_conclusion(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        admin_account: CoreAccount,
        default_branch: Branch,
        tmp_path: Path,
        git_repos_dir: Path,
    ) -> None:
        schema = SchemaRoot(
            nodes=[
                NodeSchema(
                    name="NetworkDevice",
                    namespace="Test",
                    default_filter="name__value",
                    display_label="name__value",
                    inherit_from=["CoreArtifactTarget"],
                    uniqueness_constraints=[["name__value"]],
                    attributes=[
                        AttributeSchema(name="name", kind="Text", unique=True),
                        AttributeSchema(name="color", kind="Text", optional=True),
                    ],
                )
            ]
        )
        await load_schema(db=db, schema=schema, update_db=True)
        devices = []
        for name in ("broken", "working"):
            device = await Node.init(db=db, schema=DEVICE_KIND)
            await device.new(db=db, name=name)
            await device.save(db=db)
            devices.append(device)

        upstream = FileRepo(name="artifact-regen-e2e", sources_directory=tmp_path)
        template_path = "templates/device.j2"
        template = AsyncPath(upstream.path, template_path)
        await template.write_text(
            "{% set name = data.TestNetworkDevice.edges[0].node.name.value %}"
            '{% if name == "broken" %}{{ 1 / 0 }}{% endif %}Config for {{ name }}',
            encoding="utf-8",
        )
        upstream.repo.index.add([template_path])
        upstream.repo.index.commit("Render device names")
        repository = await Node.init(db=db, schema=InfrahubKind.REPOSITORY)
        await repository.new(db=db, name=upstream.name, location=upstream.path)
        await repository.save(db=db)
        repo = await InfrahubRepository.new(
            id=repository.id,
            name=upstream.name,
            location=upstream.path,
            client=client,
            infrahub_branch_name=default_branch.name,
        )
        commit = repo.get_commit_value(branch_name=default_branch.name)
        config_file = await call_in_flow(
            lambda: repo.get_repository_config(branch_name=default_branch.name, commit=commit)
        )
        assert config_file
        await repo.import_all_graphql_query(branch_name=default_branch.name, commit=commit, config_file=config_file)
        await repo.import_jinja2_transforms(branch_name=default_branch.name, commit=commit, config_file=config_file)
        transform = await client.get(kind=CoreTransformJinja2, name__value="render-jinja")
        query_id = transform.query.id

        group = await Node.init(db=db, schema=InfrahubKind.STANDARDGROUP)
        await group.new(db=db, name="artifact-batch-targets", members=devices)
        await group.save(db=db)
        definition = await Node.init(db=db, schema=InfrahubKind.ARTIFACTDEFINITION)
        await definition.new(
            db=db,
            name="artifact-batch-definition",
            artifact_name="device-config",
            content_type="text/plain",
            targets=group,
            transformation=transform.id,
            parameters={"value": {}},
        )
        await definition.save(db=db)
        await create_branch(branch_name=SOURCE_BRANCH, db=db)
        await load_schema(db=db, schema=schema, branch_name=SOURCE_BRANCH, update_db=False)
        proposed_change = await Node.init(db=db, schema=InfrahubKind.PROPOSEDCHANGE)
        await proposed_change.new(
            db=db, name="Check artifact batch", source_branch=SOURCE_BRANCH, destination_branch=default_branch.name
        )
        await proposed_change.save(db=db)
        validator = await Node.init(db=db, schema=InfrahubKind.ARTIFACTVALIDATOR)
        await validator.new(db=db, proposed_change=proposed_change, definition=definition)
        await validator.save(db=db)

        context = InfrahubContext(
            branch=BranchContext(name=SOURCE_BRANCH),
            account=AccountSession(account_id=admin_account.id, auth_type=AuthType.API),
        )
        models = tuple(
            CheckArtifactCreate(
                artifact_name="device-config",
                artifact_definition=definition.id,
                artifact_definition_name="artifact-batch-definition",
                commit=commit,
                content_type="text/plain",
                transform_type=InfrahubKind.TRANSFORMJINJA2,
                transform_location=template_path,
                repository_id=repository.id,
                repository_name=upstream.name,
                repository_kind=InfrahubKind.REPOSITORY,
                branch_name=SOURCE_BRANCH,
                target_id=device.id,
                target_kind=DEVICE_KIND,
                target_name=name,
                query="GetJinjaDevice",
                query_id=query_id,
                timeout=20,
                variables={"ids": [device.id]},
                validator_id=validator.id,
                context=context,
            )
            for name, device in zip(("broken", "working"), devices, strict=True)
        )
        creation_flows = FlowRunFilter(name=FlowRunFilterName(any_=["Check artifact creation"]))
        async with get_prefect_client() as prefect_client:
            before = {run.id for run in await prefect_client.read_flow_runs(flow_run_filter=creation_flows)}
            first, second = models
            result = await call_in_flow(
                lambda: get_workflow().execute_workflow(
                    workflow=GIT_REPOSITORIES_CHECK_ARTIFACT_CREATE,
                    context=context,
                    parameters={
                        "model": first,
                        "additional_targets": [ArtifactCheckTarget.model_validate(second.model_dump())],
                    },
                    expected_return=ValidatorConclusion,
                )
            )
            after = {run.id for run in await prefect_client.read_flow_runs(flow_run_filter=creation_flows)}

        assert result == ValidatorConclusion.FAILURE
        assert len(after - before) == 1
        checks = await client.filters(kind=CoreArtifactCheck, validator__ids=[validator.id])
        assert {check.name.value: check.conclusion.value for check in checks} == {
            "device-config: broken": ValidatorConclusion.FAILURE.value,
            "device-config: working": ValidatorConclusion.SUCCESS.value,
        }
        passed = next(check for check in checks if check.name.value == "device-config: working")
        assert passed.storage_id.value
        assert await client.object_store.get(identifier=passed.storage_id.value) == "Config for working"
