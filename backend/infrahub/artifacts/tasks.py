from __future__ import annotations

from typing import TYPE_CHECKING

from prefect import flow, get_run_logger

from infrahub.artifacts.checks import artifact_check_name, record_artifact_target_failure, save_artifact_check
from infrahub.artifacts.models import ArtifactCheckTarget, CheckArtifactCreate  # noqa: TC001  needed for prefect flow
from infrahub.artifacts.repositories import get_artifact_repositories
from infrahub.core.constants import Severity, ValidatorConclusion
from infrahub.tasks.artifact import define_artifact
from infrahub.workers.dependencies import get_client
from infrahub.workflows.utils import add_tags

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient
    from infrahub_sdk.protocols import CoreArtifact

    from infrahub.artifacts.repositories import ArtifactRepositories


@flow(name="git-repository-check-artifact-create", flow_run_name="Check artifact creation")
async def create(
    model: CheckArtifactCreate, additional_targets: tuple[ArtifactCheckTarget, ...] = ()
) -> ValidatorConclusion:
    targets = (model, *(model.model_copy(update=target.model_dump()) for target in additional_targets))
    await add_tags(branches=[model.branch_name], nodes=[target.target_id for target in targets])
    client = get_client()
    client.request_context = model.context.to_request_context()
    repositories = get_artifact_repositories()
    if not additional_targets:
        return await _create_target(model=model, client=client, repositories=repositories)

    log = get_run_logger()
    conclusion = ValidatorConclusion.SUCCESS
    for target in targets:
        try:
            outcome = await _create_target(model=target, client=client, repositories=repositories)
        except Exception as exc:
            log.exception("Artifact target check failed", extra={"target_id": target.target_id})
            await record_artifact_target_failure(
                client=client,
                validator_id=target.validator_id,
                check_id=target.check_id,
                artifact_id=target.artifact_id,
                artifact_name=target.artifact_name,
                origin=target.repository_id,
                target_id=target.target_id,
                target_name=target.target_name,
                error=exc,
            )
            outcome = ValidatorConclusion.FAILURE
        if outcome == ValidatorConclusion.FAILURE:
            conclusion = outcome
    return conclusion


async def _create_target(
    model: CheckArtifactCreate, client: InfrahubClient, repositories: ArtifactRepositories
) -> ValidatorConclusion:
    log = get_run_logger()

    check = await save_artifact_check(
        client=client,
        validator_id=model.validator_id,
        check_id=model.check_id,
        artifact_id=model.artifact_id,
        name=artifact_check_name(artifact_name=model.artifact_name, target_name=model.target_name),
        origin=model.repository_id,
        conclusion=ValidatorConclusion.UNKNOWN,
        severity=Severity.INFO,
        message="Rendering artifact",
    )

    artifact: CoreArtifact | None = None
    try:
        repo = await repositories.open(client=client, model=model)
        artifact, artifact_created = await define_artifact(model=model)
        check.artifact_id.value = artifact.id
        result = await repo.render_artifact(artifact=artifact, artifact_created=artifact_created, message=model)
        check.changed.value = result.changed
        check.checksum.value = result.checksum
        check.artifact_id.value = result.artifact_id
        check.storage_id.value = result.storage_id
        check.message.value = "Artifact rendered successfully"
        conclusion = ValidatorConclusion.SUCCESS

    # Preparation and user transformation failures must remain visible as retryable check failures.
    except Exception as exc:  # noqa: BLE001
        conclusion = ValidatorConclusion.FAILURE
        check.severity.value = Severity.CRITICAL.value
        check.message.value = f"Failed to render artifact: {exc}"
        if artifact is not None:
            artifact.status.value = "Error"
            try:
                await artifact.save()
            # Reporting the artifact status must not hide the original check failure.
            except Exception:
                log.exception("Unable to record the artifact error status")

    check.conclusion.value = conclusion.value
    # The SDK omits a value equal to the one it first read, which would keep the interim message of a repeated failure.
    await check.update(do_full_update=True)

    return conclusion
