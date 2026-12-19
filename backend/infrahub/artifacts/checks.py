from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub_sdk.protocols import CoreArtifactCheck
from prefect import get_run_logger

from infrahub.core.constants import Severity, ValidatorConclusion
from infrahub.core.timestamp import Timestamp

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient


def artifact_check_name(*, artifact_name: str, target_name: str) -> str:
    return f"{artifact_name}: {target_name}"


def artifact_target_name(*, display_label: str | None, target_id: str) -> str:
    """Return the name of a target in its artifact check: its display label, or its ID when the label is empty."""
    return display_label or target_id


async def save_artifact_check(
    client: InfrahubClient,
    *,
    validator_id: str,
    check_id: str | None,
    artifact_id: str | None,
    name: str,
    origin: str,
    conclusion: ValidatorConclusion,
    severity: Severity,
    message: str,
) -> CoreArtifactCheck:
    """Write the check of one target, updating the check found by its ID, else by its artifact, else creating it."""
    if check_id:
        existing_checks = await client.filters(kind=CoreArtifactCheck, ids=[check_id], validator__ids=[validator_id])
    elif artifact_id:
        existing_checks = await client.filters(
            kind=CoreArtifactCheck, validator__ids=[validator_id], artifact_id__value=artifact_id
        )
    else:
        existing_checks = []

    if existing_checks:
        check = existing_checks[0]
        check.name.value = name
        check.created_at.value = Timestamp().to_string()
        check.conclusion.value = conclusion.value
        check.severity.value = severity.value
        check.message.value = message
        check.changed.value = None
        check.checksum.value = None
        check.artifact_id.value = artifact_id
        check.storage_id.value = None
        await check.save()
        return check

    check = await client.create(
        kind=CoreArtifactCheck,
        data={
            "id": check_id,
            "name": name,
            "origin": origin,
            "kind": "ArtifactDefinition",
            "validator": validator_id,
            "created_at": Timestamp().to_string(),
            "message": message,
            "conclusion": conclusion.value,
            "severity": severity.value,
            "artifact_id": artifact_id,
        },
    )
    await check.create()
    return check


async def record_artifact_target_failure(
    client: InfrahubClient,
    *,
    validator_id: str,
    check_id: str | None,
    artifact_id: str | None,
    artifact_name: str,
    origin: str,
    target_id: str,
    target_name: str,
    error: Exception,
) -> None:
    try:
        await save_artifact_check(
            client=client,
            validator_id=validator_id,
            check_id=check_id,
            artifact_id=artifact_id,
            name=artifact_check_name(artifact_name=artifact_name, target_name=target_name),
            origin=origin,
            conclusion=ValidatorConclusion.FAILURE,
            severity=Severity.CRITICAL,
            message=f"Failed to render artifact: {error}",
        )
    # Recording the failure must not replace the failed conclusion of the target.
    except Exception:
        log = get_run_logger()
        log.exception("Unable to record the artifact check failure", extra={"target_id": target_id})
