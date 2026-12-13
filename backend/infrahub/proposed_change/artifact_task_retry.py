from __future__ import annotations

from abc import ABC, abstractmethod
from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pydantic

from infrahub.artifacts.checks import artifact_check_name
from infrahub.core.constants import CheckType, ValidatorConclusion, ValidatorState
from infrahub.core.manager import NodeManager
from infrahub.core.protocols import CoreArtifactCheck, CoreArtifactValidator, CoreProposedChange
from infrahub.exceptions import ValidationError
from infrahub.proposed_change.artifact_retry import UNRESOLVED_CHECK_CONCLUSIONS
from infrahub.proposed_change.check_run import CheckRunRequest
from infrahub.proposed_change.constants import ProposedChangeState
from infrahub.workflows.catalogue import GIT_REPOSITORIES_CHECK_ARTIFACT_CREATE, REQUEST_ARTIFACT_DEFINITION_CHECK

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping, Sequence

    from infrahub.database import InfrahubDatabase

RUN_CHECKS_AGAIN = "Run the artifact checks of the proposed change again."

VALIDATOR_FIELDS: dict[str, None] = {"state": None, "conclusion": None, "proposed_change": None, "definition": None}
CHECK_FIELDS: dict[str, None] = {"name": None, "conclusion": None, "artifact_id": None, "validator": None}


class ArtifactTargetRun(pydantic.BaseModel):
    """The parameters of a run that checks one artifact target, as far as they identify its validator and check."""

    validator_id: str
    target_id: str = pydantic.Field(min_length=1)
    check_id: str | None = None
    artifact_id: str | None = None
    artifact_name: str
    target_name: str

    @property
    def check_name(self) -> str:
        return artifact_check_name(artifact_name=self.artifact_name, target_name=self.target_name)

    def matches_artifact(self, check: CoreArtifactCheck) -> bool:
        # A check may acquire its first artifact after the task starts. Only a check ID proves that link.
        if self.check_id is not None and self.artifact_id is None:
            return True
        return not check.artifact_id.value or check.artifact_id.value == self.artifact_id


class ArtifactDefinitionReference(pydantic.BaseModel):
    definition_id: str


class ArtifactDefinitionRun(pydantic.BaseModel):
    """The parameters of a run that checks the targets of one artifact definition, as far as they identify its validator."""

    proposed_change: str
    artifact_definition: ArtifactDefinitionReference


@dataclass(frozen=True)
class RetryRefusal:
    """Why a finished artifact check task cannot be retried."""

    reason: str


@dataclass(frozen=True)
class ArtifactCheckTask:
    """A finished artifact check task, as its run identifies it."""

    workflow_name: str | None
    parameters: dict[str, Any]


UNSUPPORTED_TASK = RetryRefusal(reason="This task is not an artifact check task.")
UNREADABLE_PARAMETERS = RetryRefusal(
    reason=f"The parameters stored for this task do not identify its artifact validator. {RUN_CHECKS_AGAIN}"
)
VALIDATOR_NOT_FOUND = RetryRefusal(reason=f"The artifact validator of this task was not found. {RUN_CHECKS_AGAIN}")
CHECK_NOT_FOUND = RetryRefusal(reason=f"The artifact check of this task was not found. {RUN_CHECKS_AGAIN}")
VALIDATOR_PASSED = RetryRefusal(
    reason="The artifact checks of this task's validator passed, so there is nothing to retry."
)
NO_UNRESOLVED_CHECK = RetryRefusal(
    reason=f"No failed or unfinished artifact check was found for this task's validator. {RUN_CHECKS_AGAIN}"
)
PROPOSED_CHANGE_NOT_FOUND = RetryRefusal(reason="The proposed change of this task was not found.")


class ArtifactTaskRetryResolver(ABC):
    """Resolves finished artifact check tasks to the failed-only check run that retries each of them.

    The validators, checks and proposed changes of the tasks of one call are read together, not task by task.
    """

    def __init__(self, db: InfrahubDatabase, node_manager: type[NodeManager]) -> None:
        self.db = db
        self.node_manager = node_manager

    @property
    @abstractmethod
    def workflow_name(self) -> str:
        """The name of the workflow whose runs this resolver reads."""

    @abstractmethod
    async def resolve(self, parameters: Sequence[dict[str, Any]]) -> list[CheckRunRequest | RetryRefusal]:
        """Return, for each task, the check run that retries what it left failed or unfinished, or why none does.

        Args:
            parameters: The parameters stored with the run of each task.

        Returns:
            One outcome per task, in the order of `parameters`.

        """

    def _read_runs[RunT: pydantic.BaseModel](
        self, run_type: type[RunT], parameters: Sequence[dict[str, Any]]
    ) -> tuple[dict[int, RunT], dict[int, CheckRunRequest | RetryRefusal]]:
        runs: dict[int, RunT] = {}
        outcomes: dict[int, CheckRunRequest | RetryRefusal] = {}
        for position, task_parameters in enumerate(parameters):
            try:
                runs[position] = run_type.model_validate(task_parameters.get("model"))
            except pydantic.ValidationError:
                outcomes[position] = UNREADABLE_PARAMETERS
        return runs, outcomes

    async def _read_validators(self, filters: dict[str, Any]) -> list[CoreArtifactValidator]:
        return await self.node_manager.query(
            db=self.db, schema=CoreArtifactValidator, filters=filters, fields=VALIDATOR_FIELDS
        )

    async def _read_proposed_change_states(self, ids: Collection[str]) -> dict[str, ProposedChangeState]:
        if not ids:
            return {}
        proposed_changes = await self.node_manager.query(
            db=self.db, schema=CoreProposedChange, filters={"ids": sorted(ids)}, fields={"state": None}
        )
        return {
            proposed_change.id: ProposedChangeState(proposed_change.state.value.value)
            for proposed_change in proposed_changes
        }

    def _refuse_validator(self, validator: CoreArtifactValidator) -> RetryRefusal | None:
        state = validator.state.value.value
        if state != ValidatorState.COMPLETED.value:
            return RetryRefusal(
                reason=(
                    f"The artifact checks of this task's validator are not complete (state: {state}). "
                    "If they are still running, retry after they finish. "
                    "Otherwise, run the artifact checks of the proposed change again."
                )
            )
        if validator.conclusion.value.value == ValidatorConclusion.SUCCESS.value:
            return VALIDATOR_PASSED
        return None

    def _refuse_proposed_change(self, state: ProposedChangeState | None) -> RetryRefusal | None:
        if state is None:
            return PROPOSED_CHANGE_NOT_FOUND
        try:
            state.validate_state_check_run()
        except ValidationError as exc:
            return RetryRefusal(reason=exc.message)
        return None


class ArtifactTargetTaskRetryResolver(ArtifactTaskRetryResolver):
    """Resolves the tasks that each checked one artifact target to a retry limited to the checks of that target.

    Prefer the check ID, then the artifact ID. Only a unique check without an artifact can match by name.
    """

    @property
    def workflow_name(self) -> str:
        return GIT_REPOSITORIES_CHECK_ARTIFACT_CREATE.name

    async def resolve(self, parameters: Sequence[dict[str, Any]]) -> list[CheckRunRequest | RetryRefusal]:
        runs, outcomes = self._read_runs(run_type=ArtifactTargetRun, parameters=parameters)
        validators: dict[str, CoreArtifactValidator] = {}
        if runs:
            validators = {
                validator.id: validator
                for validator in await self._read_validators(
                    filters={"ids": sorted({run.validator_id for run in runs.values()})}
                )
            }
        checks = await self._find_checks(
            runs={position: run for position, run in runs.items() if run.validator_id in validators}
        )
        proposed_change_ids = {
            validator_id: await validator.proposed_change.get_peer_id(db=self.db)
            for validator_id, validator in validators.items()
        }
        proposed_change_states = await self._read_proposed_change_states(
            ids={proposed_change_id for proposed_change_id in proposed_change_ids.values() if proposed_change_id}
        )

        for position, run in runs.items():
            validator = validators.get(run.validator_id)
            if validator is None:
                outcomes[position] = VALIDATOR_NOT_FOUND
                continue
            proposed_change_id = proposed_change_ids[validator.id]
            outcomes[position] = self._decide(
                run=run,
                validator=validator,
                checks=checks[position],
                proposed_change_id=proposed_change_id,
                proposed_change_state=proposed_change_states.get(proposed_change_id) if proposed_change_id else None,
            )
        return [outcomes[position] for position in range(len(parameters))]

    def _decide(
        self,
        run: ArtifactTargetRun,
        validator: CoreArtifactValidator,
        checks: list[CoreArtifactCheck],
        proposed_change_id: str | None,
        proposed_change_state: ProposedChangeState | None,
    ) -> CheckRunRequest | RetryRefusal:
        if len(checks) != 1 or not run.matches_artifact(checks[0]):
            return CHECK_NOT_FOUND
        check = checks[0]
        if check.conclusion.value.value not in UNRESOLVED_CHECK_CONCLUSIONS:
            return RetryRefusal(reason=f"The artifact check '{run.check_name}' passed, so there is nothing to retry.")
        refusal = self._refuse_validator(validator=validator)
        if refusal is not None:
            return refusal
        if proposed_change_id is None:
            return PROPOSED_CHANGE_NOT_FOUND
        refusal = self._refuse_proposed_change(state=proposed_change_state)
        if refusal is not None:
            return refusal
        return CheckRunRequest(
            proposed_change=proposed_change_id,
            check_type=CheckType.ARTIFACT,
            retry_failed_only=True,
            validator_id=validator.id,
            check_ids=[check.id],
            retry_target_id=run.target_id,
        )

    async def _find_checks(self, runs: Mapping[int, ArtifactTargetRun]) -> dict[int, list[CoreArtifactCheck]]:
        named_runs = [run for run in runs.values() if run.check_id is not None]
        checks_by_id = await self._group_checks(
            validator_ids={run.validator_id for run in named_runs},
            filters={"ids": sorted({run.check_id for run in named_runs if run.check_id is not None})},
            key=lambda check: check.id,
        )
        artifact_runs = [run for run in runs.values() if run.check_id is None and run.artifact_id is not None]
        checks_by_artifact = await self._group_checks(
            validator_ids={run.validator_id for run in artifact_runs},
            filters={
                "artifact_id__values": sorted({run.artifact_id for run in artifact_runs if run.artifact_id is not None})
            },
            key=lambda check: check.artifact_id.value,
        )
        name_runs = [
            run
            for run in runs.values()
            if run.check_id is None and not checks_by_artifact[run.validator_id, run.artifact_id]
        ]
        checks_by_name = await self._group_checks(
            validator_ids={run.validator_id for run in name_runs},
            filters={"name__values": sorted({run.check_name for run in name_runs})},
            key=lambda check: check.name.value,
        )

        found: dict[int, list[CoreArtifactCheck]] = {}
        for position, run in runs.items():
            if run.check_id is not None:
                found[position] = checks_by_id[run.validator_id, run.check_id]
            else:
                found[position] = (
                    checks_by_artifact[run.validator_id, run.artifact_id]
                    or checks_by_name[run.validator_id, run.check_name]
                )
        return found

    async def _group_checks(
        self,
        validator_ids: Collection[str],
        filters: dict[str, Any],
        key: Callable[[CoreArtifactCheck], str | None],
    ) -> defaultdict[tuple[str | None, str | None], list[CoreArtifactCheck]]:
        grouped: defaultdict[tuple[str | None, str | None], list[CoreArtifactCheck]] = defaultdict(list)
        if not validator_ids:
            return grouped
        checks = await self.node_manager.query(
            db=self.db,
            schema=CoreArtifactCheck,
            filters={"validator__ids": sorted(validator_ids), **filters},
            fields=CHECK_FIELDS,
        )
        for check in checks:
            grouped[await check.validator.get_peer_id(db=self.db), key(check)].append(check)
        return grouped


class ArtifactDefinitionTaskRetryResolver(ArtifactTaskRetryResolver):
    """Resolves the tasks that each checked the targets of one artifact definition to a retry of its validator."""

    @property
    def workflow_name(self) -> str:
        return REQUEST_ARTIFACT_DEFINITION_CHECK.name

    async def resolve(self, parameters: Sequence[dict[str, Any]]) -> list[CheckRunRequest | RetryRefusal]:
        runs, outcomes = self._read_runs(run_type=ArtifactDefinitionRun, parameters=parameters)
        validators = await self._find_validators(runs=runs)
        proposed_change_states = await self._read_proposed_change_states(
            ids={run.proposed_change for run in runs.values()}
        )
        unresolved_validator_ids = await self._find_validators_with_unresolved_checks(
            validators=list(validators.values())
        )

        for position, run in runs.items():
            validator = validators.get(position)
            if validator is None:
                outcomes[position] = VALIDATOR_NOT_FOUND
                continue
            outcomes[position] = self._decide(
                run=run,
                validator=validator,
                has_unresolved_check=validator.id in unresolved_validator_ids,
                proposed_change_state=proposed_change_states.get(run.proposed_change),
            )
        return [outcomes[position] for position in range(len(parameters))]

    async def _find_validators(self, runs: Mapping[int, ArtifactDefinitionRun]) -> dict[int, CoreArtifactValidator]:
        if not runs:
            return {}
        candidates = await self._read_validators(
            filters={
                "proposed_change__ids": sorted({run.proposed_change for run in runs.values()}),
                "definition__ids": sorted({run.artifact_definition.definition_id for run in runs.values()}),
            }
        )
        validators_by_owner = {
            (
                await candidate.proposed_change.get_peer_id(db=self.db),
                await candidate.definition.get_peer_id(db=self.db),
            ): candidate
            for candidate in candidates
        }
        found: dict[int, CoreArtifactValidator] = {}
        for position, run in runs.items():
            validator = validators_by_owner.get((run.proposed_change, run.artifact_definition.definition_id))
            if validator is not None:
                found[position] = validator
        return found

    def _decide(
        self,
        run: ArtifactDefinitionRun,
        validator: CoreArtifactValidator,
        has_unresolved_check: bool,
        proposed_change_state: ProposedChangeState | None,
    ) -> CheckRunRequest | RetryRefusal:
        refusal = self._refuse_validator(validator=validator)
        if refusal is not None:
            return refusal
        if not has_unresolved_check:
            return NO_UNRESOLVED_CHECK
        refusal = self._refuse_proposed_change(state=proposed_change_state)
        if refusal is not None:
            return refusal
        return CheckRunRequest(
            proposed_change=run.proposed_change,
            check_type=CheckType.ARTIFACT,
            retry_failed_only=True,
            validator_id=validator.id,
        )

    async def _find_validators_with_unresolved_checks(self, validators: Sequence[CoreArtifactValidator]) -> set[str]:
        failed_validator_ids = sorted(
            {validator.id for validator in validators if self._refuse_validator(validator=validator) is None}
        )
        if not failed_validator_ids:
            return set()
        unresolved_checks = await self.node_manager.query(
            db=self.db,
            schema=CoreArtifactCheck,
            filters={"validator__ids": failed_validator_ids, "conclusion__values": list(UNRESOLVED_CHECK_CONCLUSIONS)},
            fields={"validator": None},
        )
        return {
            validator_id
            for check in unresolved_checks
            if (validator_id := await check.validator.get_peer_id(db=self.db)) is not None
        }


class ArtifactTaskRetryPlanner:
    """Plans the retry of finished artifact check tasks with the resolver of the workflow of each task."""

    def __init__(self, resolvers: list[ArtifactTaskRetryResolver]) -> None:
        self.resolvers = resolvers

    def supports(self, workflow_name: str | None) -> bool:
        return any(resolver.workflow_name == workflow_name for resolver in self.resolvers)

    async def plan(self, tasks: Sequence[ArtifactCheckTask]) -> list[CheckRunRequest | RetryRefusal]:
        """Return, for each task, the check run that retries what it left failed or unfinished, or why none does.

        Returns:
            One outcome per task, in the order of `tasks`.

        """
        outcomes: list[CheckRunRequest | RetryRefusal] = [UNSUPPORTED_TASK] * len(tasks)
        for resolver in self.resolvers:
            positions = [
                position for position, task in enumerate(tasks) if task.workflow_name == resolver.workflow_name
            ]
            if not positions:
                continue
            resolved = await resolver.resolve(parameters=[tasks[position].parameters for position in positions])
            for position, outcome in zip(positions, resolved, strict=True):
                outcomes[position] = outcome
        return outcomes


def build_artifact_task_retry_planner(db: InfrahubDatabase) -> ArtifactTaskRetryPlanner:
    return ArtifactTaskRetryPlanner(
        resolvers=[
            ArtifactTargetTaskRetryResolver(db=db, node_manager=NodeManager),
            ArtifactDefinitionTaskRetryResolver(db=db, node_manager=NodeManager),
        ]
    )
