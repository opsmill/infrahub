from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from infrahub_sdk.protocols import CoreCheckDefinition

from infrahub.core.regeneration.definitions import selects_repository

from .models import RequestCheckDefinitionRun

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient

    from .models import CheckDefinitionRunSource


@dataclass(frozen=True, kw_only=True)
class CheckDefinitionRunPlan:
    """The runs to request for the check definitions of a branch, and the definitions left out because they have no query."""

    requests: list[RequestCheckDefinitionRun] = field(default_factory=list)
    without_query: list[str] = field(default_factory=list)
    """The names of the check definitions that have no query."""


class CheckDefinitionRunPlanner:
    """Chooses the check definitions of one branch that a run over every check definition requests."""

    def __init__(self, *, client: InfrahubClient, branch: str) -> None:
        self.client = client
        self.branch = branch

    async def plan(
        self,
        *,
        source: CheckDefinitionRunSource,
        include_repository_ids: list[str] | None,
        exclude_repository_ids: list[str] | None,
    ) -> CheckDefinitionRunPlan:
        """Return one run over every member for each check definition that has a query and whose repository is selected."""
        definitions = await self.client.filters(
            kind=CoreCheckDefinition,
            branch=self.branch,
            include=["query", "repository"],
            populate_store=False,
        )
        plan = CheckDefinitionRunPlan()
        for definition in sorted(definitions, key=lambda definition: definition.name.value):
            repository_id = definition.repository.id
            if repository_id is None or not selects_repository(
                repository_id=repository_id,
                exclude_repository_ids=exclude_repository_ids,
                include_repository_ids=include_repository_ids,
            ):
                continue
            if definition.query.id is None:
                plan.without_query.append(definition.name.value)
                continue
            plan.requests.append(
                RequestCheckDefinitionRun(
                    branch=self.branch,
                    check_definition_id=definition.id,
                    repository_id=repository_id,
                    source=source,
                )
            )
        return plan
