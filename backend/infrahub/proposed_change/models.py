import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from infrahub.checks.models import ProposedChangeCheckDefinition
from infrahub.core.constants import CheckType
from infrahub.core.regeneration.models import RegenerationTrigger
from infrahub.generators.models import ProposedChangeGeneratorDefinition
from infrahub.message_bus import InfrahubMessage
from infrahub.message_bus.types import ProposedChangeArtifactDefinition, ProposedChangeBranchDiff


class UserCheckScope(BaseModel):
    """Limits a run of user checks to one validator, to some of its results, or to the results that did not pass."""

    retry_failed_only: bool = Field(default=False, description="Run only the members whose result failed or is unknown")
    validator_id: str | None = Field(default=None, description="The user validator whose check definition runs")
    check_ids: list[str] | None = Field(
        default=None, description="The results of the validator whose members run; requires a validator ID"
    )


class BaseProposedChangeWithDiffMessage(InfrahubMessage):
    """Sent trigger the refresh of artifacts that are impacted by the proposed change."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    proposed_change: str = Field(..., description="The unique ID of the Proposed Change")
    source_branch: str = Field(..., description="The source branch of the proposed change")
    source_branch_sync_with_git: bool = Field(..., description="Indicates if the source branch should sync with git")
    destination_branch: str = Field(..., description="The destination branch of the proposed change")
    branch_diff: ProposedChangeBranchDiff = Field(..., description="The calculated diff between the two branches")


class RequestProposedChangeDataIntegrity(BaseProposedChangeWithDiffMessage):
    """Sent trigger data integrity checks for a proposed change."""


class RequestProposedChangeRunGenerators(BaseProposedChangeWithDiffMessage):
    """Sent trigger the generators that are impacted by the proposed change to run."""

    refresh_artifacts: bool = Field(..., description="Whether to regenerate artifacts after the generators are run")
    do_repository_checks: bool = Field(
        ..., description="Whether to run repository and user checks after the generators are run"
    )


class RequestProposedChangeRepositoryChecks(BaseProposedChangeWithDiffMessage):
    """Sent when a proposed change is created to trigger additional checks."""

    run_internal_checks: bool = Field(..., description="Whether to run the internal checks of each repository")
    run_user_checks: bool = Field(..., description="Whether to run the user checks of the repositories")
    user_check_scope: UserCheckScope | None = Field(
        default=None, description="Limits the user checks to one validator or to some of its results"
    )


class RequestProposedChangeUserTests(BaseProposedChangeWithDiffMessage):
    """Sent trigger to run tests (smoke, units, integrations) for a proposed change."""


class RequestArtifactDefinitionCheck(BaseModel):
    """Sent to validate the generation of artifacts in relation to a proposed change."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    artifact_definition: ProposedChangeArtifactDefinition = Field(..., description="The Artifact Definition")
    branch_diff: ProposedChangeBranchDiff = Field(..., description="The calculated diff between the two branches")
    proposed_change: str = Field(..., description="The unique ID of the Proposed Change")
    source_branch: str = Field(..., description="The source branch")
    source_branch_sync_with_git: bool = Field(..., description="Indicates if the source branch should sync with git")
    destination_branch: str = Field(..., description="The target branch")
    retry_failed_only: bool = False
    validator_id: str | None = None
    check_ids: list[str] | None = None


class RequestProposedChangeUserChecks(BaseProposedChangeWithDiffMessage):
    """Sent to select the check definitions a proposed change affects and run their checks."""

    scope: UserCheckScope | None = Field(
        default=None, description="Runs only the check definitions and members of this scope, and deletes nothing"
    )


class RequestUserCheckDefinitionCheck(BaseProposedChangeWithDiffMessage):
    """Sent to run the checks of one check definition selected for a proposed change."""

    request_type: Literal["definition_check"] = "definition_check"
    check_definition: ProposedChangeCheckDefinition = Field(..., description="The check definition to run")
    selection_reasons: list[RegenerationTrigger] = Field(
        ..., description="Why the check definition was selected for this proposed change"
    )
    scope: UserCheckScope | None = Field(
        default=None, description="Runs only the members of this scope, and deletes nothing"
    )


class RequestUserCheckValidatorDeletion(BaseModel):
    """Sent to delete the validator of a check definition that a proposed change no longer runs."""

    request_type: Literal["validator_deletion"] = "validator_deletion"
    check_definition_id: str = Field(..., description="The ID of the check definition")
    validator_id: str = Field(..., description="The ID of the validator to delete")
    proposed_change: str = Field(..., description="The unique ID of the Proposed Change")
    source_branch: str = Field(..., description="The source branch of the Proposed Change")


type UserCheckDefinitionRequest = Annotated[
    RequestUserCheckDefinitionCheck | RequestUserCheckValidatorDeletion, Field(discriminator="request_type")
]


class RunGeneratorAsCheckModel(BaseModel):
    """A check that runs a generator."""

    generator_definition: ProposedChangeGeneratorDefinition = Field(..., description="The Generator definition")
    generator_instance: str | None = Field(
        default=None, description="The id of the generator instance if it previously existed"
    )
    commit: str = Field(..., description="The commit to target")
    repository_id: str = Field(..., description="The unique ID of the Repository")
    repository_name: str = Field(..., description="The name of the Repository")
    repository_kind: str = Field(..., description="The kind of the Repository")
    branch_name: str = Field(..., description="The branch where the check is run")
    target_id: str = Field(..., description="The ID of the target object for this generator")
    target_name: str = Field(..., description="Name of the generator target")
    query: str = Field(..., description="The name of the query to use when collecting data")
    variables: dict = Field(..., description="Input variables when running the generator")
    validator_id: str = Field(..., description="The ID of the validator")
    proposed_change: str = Field(..., description="The unique ID of the Proposed Change")


class RequestGeneratorDefinitionCheck(BaseModel):
    """Sent to trigger Generators to run for a proposed change."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    generator_definition: ProposedChangeGeneratorDefinition = Field(..., description="The Generator Definition")
    branch_diff: ProposedChangeBranchDiff = Field(..., description="The calculated diff between the two branches")
    proposed_change: str = Field(..., description="The unique ID of the Proposed Change")
    source_branch: str = Field(..., description="The source branch")
    source_branch_sync_with_git: bool = Field(..., description="Indicates if the source branch should sync with git")
    destination_branch: str = Field(..., description="The target branch")


class RequestProposedChangePipeline(BaseModel):
    """Sent request the start of a pipeline connected to a proposed change."""

    proposed_change: str = Field(..., description="The unique ID of the proposed change")
    source_branch: str = Field(..., description="The source branch of the proposed change")
    source_branch_sync_with_git: bool = Field(..., description="Indicates if the source branch should sync with git")
    destination_branch: str = Field(..., description="The destination branch of the proposed change")
    check_type: CheckType = Field(
        default=CheckType.ALL, description="Can be used to restrict the pipeline to a specific type of job"
    )
    pipeline_id: uuid.UUID = Field(
        default_factory=uuid.uuid4, description="The unique ID of the execution of this pipeline"
    )
    retry_failed_only: bool = False
    validator_id: str | None = None
    check_ids: list[str] | None = None


class RequestProposedChangeRefreshArtifacts(BaseProposedChangeWithDiffMessage):
    """Sent trigger the refresh of artifacts that are impacted by the proposed change."""

    retry_failed_only: bool = False
    validator_id: str | None = None
    check_ids: list[str] | None = None
