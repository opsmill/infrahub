from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from infrahub.core.regeneration.models import MemberRunReason  # noqa: TC001  (pydantic needs it at runtime)


class CheckDefinitionRunSource(StrEnum):
    """What started a run of a check definition."""

    IMPORT = "import"
    MERGE = "merge"
    USER = "user"


class RequestCheckDefinitionRun(BaseModel):
    """Runs one check definition on one branch, for every member or for the members named."""

    branch: str = Field(..., description="The branch to run the check definition on")
    check_definition_id: str = Field(..., description="The ID of the check definition")
    repository_id: str = Field(..., description="The ID of the repository that holds the check")
    target_members: list[str] = Field(
        default_factory=list,
        description="IDs of the members to run; empty runs every member of the target group",
    )
    source: CheckDefinitionRunSource = Field(..., description="What started this run")
    commit: str | None = Field(
        default=None,
        description="The repository commit to run the checks from; None runs the commit the repository has on the branch",
    )

    @property
    def evaluates_every_member(self) -> bool:
        """Whether this run examines the whole target group, the only case where a missing member means it left."""
        return not self.target_members


class CheckDefinitionModel(BaseModel):
    """A check definition with a query, as the selection and the run flows read it."""

    definition_type: Literal["check_definition"] = "check_definition"
    definition_id: str = Field(..., description="The ID of the check definition")
    definition_name: str = Field(..., description="The name of the check definition")
    query_id: str = Field(..., description="The ID of the query the check reads")
    query_name: str = Field(..., description="The name of the query the check reads")
    query_payload: str = Field(..., description="The GraphQL query string the check reads")
    repository_id: str = Field(..., description="The ID of the repository that holds the check")
    group_id: str | None = Field(default=None, description="The target group; None for a global check")
    file_path: str = Field(..., description="The path of the check in the repository")
    class_name: str = Field(..., description="The name of the check class")
    parameters: dict = Field(default_factory=dict, description="The parameters read from each member")
    timeout: int = Field(..., description="The timeout of one check run, in seconds")
    fingerprint: str | None = Field(
        default=None,
        description="Content hash of the definition's inputs, recomputed on each import. None when not yet computed.",
    )
    dependencies: list[str] | None = Field(
        default=None,
        description="Canonical repo-relative paths the check reads from. None means not yet computed.",
    )
    dependencies_complete: bool | None = Field(
        default=None,
        description="True when the dependency list is fully resolved. False when partial. None when not yet computed.",
    )

    @property
    def source_noun(self) -> str:
        return "check"

    @property
    def instance_noun(self) -> str:
        return "check instances"


class QuerylessCheckDefinition(BaseModel):
    """A check definition created without a query, which a proposed change runs for every member."""

    definition_type: Literal["queryless_check_definition"] = "queryless_check_definition"
    definition_id: str = Field(..., description="The ID of the check definition")
    definition_name: str = Field(..., description="The name of the check definition")
    repository_id: str = Field(..., description="The ID of the repository that holds the check")
    group_id: str | None = Field(default=None, description="The target group; None for a global check")


type ProposedChangeCheckDefinition = Annotated[
    CheckDefinitionModel | QuerylessCheckDefinition, Field(discriminator="definition_type")
]


class CheckDefinitionRunSummary(BaseModel):
    """The number of members of one run, by the reason each ran or did not."""

    counts_by_reason: dict[MemberRunReason, int] = Field(default_factory=dict)
