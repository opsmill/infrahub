from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.account import GlobalPermission
from infrahub.core.constants import GlobalPermissions, PermissionDecision, ValidatorConclusion, ValidatorState
from infrahub.core.merge.builder import build_repository_import_guard
from infrahub.core.protocols import CoreValidator
from infrahub.core.registry import registry
from infrahub.core.schema_change.factory import build_staged_schema_change_guard
from infrahub.exceptions import BranchNotFoundError, StagedSchemaChangeRefusedError, ValidationError

from .checker import validator_blocks_merge, verify_proposed_change_is_mergeable
from .constants import ProposedChangeAction, ProposedChangeState

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.protocols import CoreGenericAccount, CoreProposedChange
    from infrahub.core.schema_change.staging.guard import StagedSchemaChangeGuard
    from infrahub.database import InfrahubDatabase
    from infrahub.graphql.initialization import GraphqlContext


class Check(ABC):
    @abstractmethod
    async def evaluate(
        self,
        proposed_change: CoreProposedChange,
        proposed_change_author: CoreGenericAccount,
        db: InfrahubDatabase,
        graphql_context: GraphqlContext,
    ) -> None: ...


class IsAuthor(Check):
    async def evaluate(
        self,
        proposed_change: CoreProposedChange,  # noqa: ARG002
        proposed_change_author: CoreGenericAccount,
        db: InfrahubDatabase,  # noqa: ARG002
        graphql_context: GraphqlContext,
    ) -> None:
        if proposed_change_author.id != graphql_context.active_account_session.account_id:
            raise ValidationError("You are not the author of the proposed change")


class StateIs(Check):
    def __init__(self, expected: Sequence[ProposedChangeState]) -> None:
        self.expected = expected

    async def evaluate(
        self,
        proposed_change: CoreProposedChange,
        proposed_change_author: CoreGenericAccount,  # noqa: ARG002
        db: InfrahubDatabase,  # noqa: ARG002
        graphql_context: GraphqlContext,  # noqa: ARG002
    ) -> None:
        if proposed_change.state.value.value not in self.expected:
            raise ValidationError(f"The proposed change is not {', '.join([i.value for i in self.expected])}")


class DraftIs(Check):
    def __init__(self, expected: bool) -> None:
        self.expected = expected

    async def evaluate(
        self,
        proposed_change: CoreProposedChange,
        proposed_change_author: CoreGenericAccount,  # noqa: ARG002
        db: InfrahubDatabase,  # noqa: ARG002
        graphql_context: GraphqlContext,  # noqa: ARG002
    ) -> None:
        if proposed_change.is_draft.value != self.expected:
            if self.expected:
                raise ValidationError("The proposed change is not a draft")
            raise ValidationError("The proposed change is a draft")


class HasPermission(Check):
    def __init__(self, permission: GlobalPermission) -> None:
        self.permission = permission

    async def evaluate(
        self,
        proposed_change: CoreProposedChange,  # noqa: ARG002
        proposed_change_author: CoreGenericAccount,  # noqa: ARG002
        db: InfrahubDatabase,  # noqa: ARG002
        graphql_context: GraphqlContext,
    ) -> None:
        if not graphql_context.active_permissions.has_permission(permission=self.permission):
            raise ValidationError("You do not have the permission to perform this action")


class IsMergeable(Check):
    async def evaluate(
        self,
        proposed_change: CoreProposedChange,
        proposed_change_author: CoreGenericAccount,  # noqa: ARG002
        db: InfrahubDatabase,
        graphql_context: GraphqlContext,
    ) -> None:
        try:
            await verify_proposed_change_is_mergeable(
                proposed_change=proposed_change,
                db=db,
                account_session=graphql_context.active_account_session,
            )
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc


class RepositoryImportsUsable(Check):
    async def evaluate(
        self,
        proposed_change: CoreProposedChange,
        proposed_change_author: CoreGenericAccount,  # noqa: ARG002
        db: InfrahubDatabase,
        graphql_context: GraphqlContext,  # noqa: ARG002
    ) -> None:
        try:
            source_branch = await registry.get_branch(db=db, branch=proposed_change.source_branch.value)
        except BranchNotFoundError:
            # A deleted source branch has no imports to check.
            return
        await build_repository_import_guard(db=db).verify(branch=source_branch)


class MergeChecksPassed(Check):
    def __init__(self, staged_change_guard: StagedSchemaChangeGuard) -> None:
        self.staged_change_guard = staged_change_guard

    async def evaluate(
        self,
        proposed_change: CoreProposedChange,
        proposed_change_author: CoreGenericAccount,  # noqa: ARG002
        db: InfrahubDatabase,
        graphql_context: GraphqlContext,  # noqa: ARG002
    ) -> None:
        try:
            await self.staged_change_guard.refuse_proposed_change_merge(branch=proposed_change.source_branch.value)
        except StagedSchemaChangeRefusedError as exc:
            raise ValidationError("Apply or discard the staged schema on the source branch before merging.") from exc

        validators = await proposed_change.validations.get_peers(db=db, peer_type=CoreValidator)
        for validator in validators.values():
            if not validator_blocks_merge(validator):
                continue
            if validator.conclusion.value.value == ValidatorConclusion.FAILURE:
                raise ValidationError("Resolve failed checks before merging.")
            if validator.state.value.value == ValidatorState.COMPLETED:
                raise ValidationError("Run checks again to get a conclusive result before merging.")
            raise ValidationError("Wait for checks to finish before merging.")


@dataclass
class ActionRule:
    action: ProposedChangeAction
    checks: list[Check]

    async def evaluate(
        self,
        proposed_change: CoreProposedChange,
        proposed_change_author: CoreGenericAccount,
        db: InfrahubDatabase,
        graphql_context: GraphqlContext,
    ) -> dict[str, str | bool | None]:
        for check in self.checks:
            try:
                await check.evaluate(
                    proposed_change=proposed_change,
                    proposed_change_author=proposed_change_author,
                    db=db,
                    graphql_context=graphql_context,
                )
            except ValidationError as exc:
                return {"action": self.action.value, "available": False, "unavailability_reason": exc.message}

        return {"action": self.action.value, "available": True, "unavailability_reason": None}


class ActionRulesEvaluator:
    def __init__(self, rules: list[ActionRule]) -> None:
        self.rules = rules

    async def evaluate(
        self,
        proposed_change: CoreProposedChange,
        proposed_change_author: CoreGenericAccount,
        db: InfrahubDatabase,
        graphql_context: GraphqlContext,
    ) -> list[dict[str, str | bool | None]]:
        report: list[dict[str, str | bool | None]] = [
            await rule.evaluate(
                proposed_change=proposed_change,
                proposed_change_author=proposed_change_author,
                db=db,
                graphql_context=graphql_context,
            )
            for rule in self.rules
        ]
        return report


MERGE_PROPOSED_CHANGE_PERMISSION = GlobalPermission(
    action=GlobalPermissions.MERGE_PROPOSED_CHANGE.value,
    decision=PermissionDecision.ALLOW_ALL.value,
)
REVIEW_PROPOSED_CHANGE_PERMISSION = GlobalPermission(
    action=GlobalPermissions.REVIEW_PROPOSED_CHANGE.value,
    decision=PermissionDecision.ALLOW_ALL.value,
)

_NON_MERGE_RULES = [
    ActionRule(action=ProposedChangeAction.OPEN, checks=[StateIs(expected=[ProposedChangeState.CLOSED])]),
    ActionRule(action=ProposedChangeAction.CLOSE, checks=[StateIs(expected=[ProposedChangeState.OPEN])]),
    ActionRule(
        action=ProposedChangeAction.SET_DRAFT,
        checks=[IsAuthor(), StateIs(expected=[ProposedChangeState.OPEN]), DraftIs(expected=False)],
    ),
    ActionRule(
        action=ProposedChangeAction.UNSET_DRAFT,
        checks=[IsAuthor(), StateIs(expected=[ProposedChangeState.OPEN]), DraftIs(expected=True)],
    ),
    ActionRule(
        action=ProposedChangeAction.APPROVE,
        checks=[
            StateIs(expected=[ProposedChangeState.OPEN]),
            HasPermission(permission=REVIEW_PROPOSED_CHANGE_PERMISSION),
        ],
    ),
    ActionRule(
        action=ProposedChangeAction.CANCEL_APPROVE,
        checks=[
            StateIs(expected=[ProposedChangeState.OPEN]),
            HasPermission(permission=REVIEW_PROPOSED_CHANGE_PERMISSION),
        ],
    ),
    ActionRule(
        action=ProposedChangeAction.REJECT,
        checks=[
            StateIs(expected=[ProposedChangeState.OPEN]),
            HasPermission(permission=REVIEW_PROPOSED_CHANGE_PERMISSION),
        ],
    ),
    ActionRule(
        action=ProposedChangeAction.CANCEL_REJECT,
        checks=[
            StateIs(expected=[ProposedChangeState.OPEN]),
            HasPermission(permission=REVIEW_PROPOSED_CHANGE_PERMISSION),
        ],
    ),
]


def build_action_rules_evaluator(db: InfrahubDatabase) -> ActionRulesEvaluator:
    merge_rule = ActionRule(
        action=ProposedChangeAction.MERGE,
        checks=[
            StateIs(expected=[ProposedChangeState.OPEN]),
            DraftIs(expected=False),
            HasPermission(permission=MERGE_PROPOSED_CHANGE_PERMISSION),
            IsMergeable(),
            RepositoryImportsUsable(),
            MergeChecksPassed(staged_change_guard=build_staged_schema_change_guard(db=db)),
        ],
    )
    return ActionRulesEvaluator(rules=[*_NON_MERGE_RULES, merge_rule])
