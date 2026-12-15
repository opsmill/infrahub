from __future__ import annotations

import asyncio
from collections import Counter
from typing import TYPE_CHECKING

from infrahub_sdk.protocols import CoreCheckDefinition

from infrahub.core.constants import ValidatorConclusion
from infrahub.core.regeneration.models import MemberRunReason
from infrahub.git.models import UserCheckData
from infrahub.workflows.catalogue import GIT_REPOSITORY_USER_CHECK_RUN

from .instances import CheckInstanceDefinition
from .models import CheckDefinitionRunSummary
from .repository import RepositoryAtCommit, load_repository_at_commit

if TYPE_CHECKING:
    import logging
    from collections.abc import Sequence

    from infrahub_sdk import InfrahubClient

    from infrahub.context import InfrahubContext
    from infrahub.services.adapters.workflow import InfrahubWorkflow

    from .instances import CheckInstanceStore
    from .members import CheckMemberLoader, GroupMember
    from .models import RequestCheckDefinitionRun


class CheckDefinitionRunError(Exception):
    """One or more members of a check definition run could not be run."""


def describe_counts(counts_by_reason: dict[MemberRunReason, int]) -> str:
    """Render the counts of a run as one task log line, for example ``2 ran: 2 every member``."""
    total = sum(counts_by_reason.values())
    details = ", ".join(f"{count} {reason.value.replace('_', ' ')}" for reason, count in counts_by_reason.items())
    return f"{total} ran: {details}" if details else "0 ran"


class CheckDefinitionRunner:
    """Runs one check definition on one branch, for every member of its target group or for the members named."""

    def __init__(
        self,
        *,
        client: InfrahubClient,
        workflow: InfrahubWorkflow,
        context: InfrahubContext,
        instance_store: CheckInstanceStore,
        member_loader: CheckMemberLoader,
        log: logging.Logger | logging.LoggerAdapter,
    ) -> None:
        self.client = client
        self.workflow = workflow
        self.context = context
        self.instance_store = instance_store
        self.member_loader = member_loader
        self.log = log

    async def run(self, model: RequestCheckDefinitionRun) -> CheckDefinitionRunSummary:
        """Store a check instance for each member that runs, run each of them, and return the counts by reason.

        Raises:
            CheckDefinitionRunError: when the run of at least one member raised an error.
            RepositoryWithoutCommitError: when no commit is requested and the repository has none on the branch.
            TargetGroupNotFoundError: when the target group of the definition does not exist on the branch.

        """
        definition = await self.client.get(kind=CoreCheckDefinition, id=model.check_definition_id, branch=model.branch)
        repository = await load_repository_at_commit(
            client=self.client, repository_id=model.repository_id, branch=model.branch, commit=model.commit
        )

        group_id = definition.targets.id
        if group_id is None:
            checks = await self._global_check(definition=definition, model=model, repository=repository)
        else:
            checks = await self._member_checks(
                definition=definition, group_id=group_id, model=model, repository=repository
            )

        counts_by_reason = dict(Counter(MemberRunReason(check.run_reason) for check in checks))
        self.log.info(f"{definition.name.value} on {model.branch}: {describe_counts(counts_by_reason)}")
        await self._execute(checks=checks)
        return CheckDefinitionRunSummary(counts_by_reason=counts_by_reason)

    @staticmethod
    def _build_check(
        *,
        definition: CoreCheckDefinition,
        repository: RepositoryAtCommit,
        branch: str,
        name: str,
        variables: dict,
        check_instance_id: str | None,
        run_reason: MemberRunReason,
    ) -> UserCheckData:
        return UserCheckData(
            check_definition_id=definition.id,
            commit=repository.commit,
            repository_id=repository.repository_id,
            repository_name=repository.name,
            repository_kind=repository.kind,
            branch_name=branch,
            file_path=definition.file_path.value,
            class_name=definition.class_name.value,
            timeout=definition.timeout.value,
            name=name,
            variables=variables,
            check_instance_id=check_instance_id,
            run_reason=run_reason,
        )

    async def _global_check(
        self, *, definition: CoreCheckDefinition, model: RequestCheckDefinitionRun, repository: RepositoryAtCommit
    ) -> list[UserCheckData]:
        instances = await self.instance_store.write(
            definition=CheckInstanceDefinition(
                definition_id=definition.id, definition_name=definition.name.value, targeted=False
            ),
            members=[],
            current_member_ids=[] if model.evaluates_every_member else None,
        )
        return [
            self._build_check(
                definition=definition,
                repository=repository,
                branch=model.branch,
                name=definition.name.value,
                variables={},
                check_instance_id=instances.instance_id(None),
                run_reason=MemberRunReason.EVERY_MEMBER,
            )
        ]

    async def _member_checks(
        self,
        *,
        definition: CoreCheckDefinition,
        group_id: str,
        model: RequestCheckDefinitionRun,
        repository: RepositoryAtCommit,
    ) -> list[UserCheckData]:
        group_members = await self.member_loader.load_target_group_members(group_id=group_id)
        running = self._select_members(group_members=group_members, target_members=model.target_members)
        reason = MemberRunReason.EVERY_MEMBER if model.evaluates_every_member else MemberRunReason.REQUESTED

        instances = await self.instance_store.write(
            definition=CheckInstanceDefinition(
                definition_id=definition.id, definition_name=definition.name.value, targeted=True
            ),
            members=running,
            current_member_ids=[member.member_id for member in group_members] if model.evaluates_every_member else None,
        )
        parameters = definition.parameters.value or {}
        nodes = await self.member_loader.load_member_nodes(members=running, parameters=parameters)

        checks: list[UserCheckData] = []
        for member in running:
            node = nodes.get(member.member_id)
            if node is None:
                self.log.warning(f"{member.member_id} of {definition.name.value} no longer exists on {model.branch}")
                continue
            checks.append(
                self._build_check(
                    definition=definition,
                    repository=repository,
                    branch=model.branch,
                    name=member.display_label,
                    variables=await node.extract(params=parameters),
                    check_instance_id=instances.instance_id(member.member_id),
                    run_reason=reason,
                )
            )
        return checks

    def _select_members(self, *, group_members: Sequence[GroupMember], target_members: list[str]) -> list[GroupMember]:
        if not target_members:
            return list(group_members)
        member_ids = {member.member_id for member in group_members}
        ignored = sorted(set(target_members) - member_ids)
        if ignored:
            self.log.info(f"Ignored nodes that are not members of the target group: {', '.join(ignored)}")
        requested = set(target_members)
        return [member for member in group_members if member.member_id in requested]

    async def _execute(self, *, checks: Sequence[UserCheckData]) -> None:
        results = await asyncio.gather(
            *[
                self.workflow.execute_workflow(
                    workflow=GIT_REPOSITORY_USER_CHECK_RUN,
                    context=self.context,
                    parameters={"model": check},
                    expected_return=ValidatorConclusion,
                )
                for check in checks
            ],
            return_exceptions=True,
        )
        # A cancelled member is a BaseException, not an Exception, so it must propagate rather than count as a failure.
        for result in results:
            if isinstance(result, asyncio.CancelledError):
                raise result
        failures = [
            (check, result) for check, result in zip(checks, results, strict=True) if isinstance(result, Exception)
        ]
        if not failures:
            return
        for check, error in failures:
            self.log.error(f"The check of {check.name} could not run: {error}", exc_info=error)
        # Every traceback is in the log above, so the first failure is enough to chain.
        raise CheckDefinitionRunError(f"{len(failures)} of {len(checks)} checks could not run") from failures[0][1]
