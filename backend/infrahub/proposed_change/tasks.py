from __future__ import annotations

import asyncio
import os
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from infrahub_sdk.exceptions import ModuleImportError, NodeNotFoundError, URLNotFoundError
from infrahub_sdk.node import InfrahubNode
from infrahub_sdk.protocols import (
    CoreArtifactCheck,
    CoreArtifactDefinition,
    CoreArtifactValidator,
    CoreGeneratorCheck,
    CoreGeneratorDefinition,
    CoreGeneratorInstance,
    CoreGeneratorValidator,
    CoreProposedChange,
)
from infrahub_sdk.schema.repository import InfrahubGeneratorDefinitionConfig
from prefect import flow, task
from prefect.cache_policies import NONE
from prefect.client.schemas.objects import (
    State,  # noqa: TC002
)
from prefect.logging import get_run_logger
from prefect.states import Completed, Failed
from pydantic import BaseModel

from infrahub import config, lock
from infrahub.artifacts.checks import artifact_check_name, artifact_target_name, save_artifact_check
from infrahub.artifacts.models import CheckArtifactCreate
from infrahub.checks.branch_schema import branch_has_check_instances
from infrahub.checks.instances import CheckInstanceStore
from infrahub.checks.members import CheckMemberLoader
from infrahub.context import InfrahubContext  # noqa: TC001  needed for prefect flow
from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.branch.tasks import merge_branch
from infrahub.core.constants import (
    CheckType,
    GeneratorInstanceStatus,
    InfrahubKind,
    RepositoryInternalStatus,
    Severity,
    ValidatorConclusion,
    ValidatorState,
)
from infrahub.core.diff.coordinator import DiffCoordinator
from infrahub.core.diff.model.diff import DiffElementType, SchemaConflict
from infrahub.core.diff.model.path import NodeDiffFieldSummary
from infrahub.core.diff.repository.repository import DiffRepository
from infrahub.core.integrity.object_conflict.conflict_recorder import ObjectConflictValidatorRecorder
from infrahub.core.manager import NodeManager
from infrahub.core.merge.cleared_value_resolver import ClearedValueResolver
from infrahub.core.merge.constraints import build_merge_constraint_result, gather_conflicted_fields
from infrahub.core.merge.schema_analyzer import MergeSchemaAnalyzer
from infrahub.core.protocols import CoreDataCheck, CoreGenericAccount, CoreValidator
from infrahub.core.protocols import CoreProposedChange as InternalCoreProposedChange
from infrahub.core.regeneration.definition_selection import DefinitionChangeSelector
from infrahub.core.regeneration.definitions import GATHER_ARTIFACT_DEFINITIONS, parse_artifact_definitions
from infrahub.core.regeneration.impact import FieldLevelImpactResolver
from infrahub.core.regeneration.member_selection import MemberSelector
from infrahub.core.regeneration.members import (
    map_subscriber_ids_by_member,
    member_run_reason,
)
from infrahub.core.regeneration.models import DefinitionSelect, MemberRunReason
from infrahub.core.regeneration.predicates import (
    definition_changed,
    query_changed,
    repo_diff_or_none,
    transform_changed,
)
from infrahub.core.regeneration.profiles import SchemaProfileExpander
from infrahub.core.schema.constants import INTERNAL_SCHEMA_NODE_KINDS
from infrahub.core.timestamp import Timestamp
from infrahub.core.validators.checks_runner import run_checks_and_update_validator, run_checks_until_drained
from infrahub.core.validators.constraint_merge import build_constraint_info_merger
from infrahub.core.validators.determiner import build_constraint_validator_determiner
from infrahub.core.validators.models.validate_migration import SchemaValidateMigrationData
from infrahub.core.validators.tasks import schema_validate_migrations
from infrahub.dependencies.registry import get_component_registry
from infrahub.events import EventMeta, ProposedChangeMergedEvent
from infrahub.exceptions import (
    MergeConflictsUnresolvedError,
    MergeConstraintsViolatedError,
    MergeFailedError,
    MergeRefusedError,
    MergeRepositoryImportError,
    RepositoryCredentialsRefusedError,
    RepositoryNotSynchronizedError,
    SchemaNotFoundError,
    ValidationError,
    WorkflowOrchestrationError,
)
from infrahub.generators.models import build_generator_definition
from infrahub.git.base import extract_repo_file_information
from infrahub.git.models import TriggerRepositoryInternalChecks, TriggerRepositoryUserChecks
from infrahub.git.repository import InfrahubRepository, get_initialized_repo
from infrahub.git.utils import fetch_artifact_definition_targets, fetch_proposed_change_generator_definition_targets
from infrahub.graphql.analyzer import InfrahubGraphQLQueryAnalyzer
from infrahub.graphql.execution import cached_parse
from infrahub.log import get_logger
from infrahub.message_bus.types import (
    ProposedChangeBranchDiff,
    ProposedChangeRepository,
)
from infrahub.proposed_change.artifact_retry import (
    UNRESOLVED_CHECK_CONCLUSIONS,
    ArtifactCheckState,
    ArtifactRunPlan,
    ArtifactRunPlanner,
    ArtifactTarget,
)
from infrahub.proposed_change.branch_diff import (
    GitRepositoryFileDiffer,
    RepositoryFileDiffPopulator,
    has_data_changes,
    has_node_changes,
    set_diff_summary_cache,
)
from infrahub.proposed_change.constants import ProposedChangeState
from infrahub.proposed_change.models import (
    RequestArtifactDefinitionCheck,
    RequestGeneratorDefinitionCheck,
    RequestProposedChangeDataIntegrity,
    RequestProposedChangePipeline,
    RequestProposedChangeRefreshArtifacts,
    RequestProposedChangeRepositoryChecks,
    RequestProposedChangeRunGenerators,
    RequestProposedChangeSchemaIntegrity,
    RequestProposedChangeUserChecks,
    RequestProposedChangeUserTests,
    RequestUserCheckValidatorDeletion,
    RunGeneratorAsCheckModel,
    UserCheckDefinitionRequest,
)
from infrahub.proposed_change.user_checks import (
    USER_CHECK_VALIDATION_LOCK_NAMESPACE,
    TargetGroupAdditionReader,
    UserCheckDefinitionValidation,
    UserCheckMemberPlanner,
    UserCheckPipeline,
    UserCheckPipelineSelector,
    UserValidatorStore,
)
from infrahub.pytest_plugin import InfrahubBackendPlugin
from infrahub.validators.tasks import start_validator
from infrahub.workers.dependencies import get_cache, get_client, get_database, get_event_service, get_workflow
from infrahub.workflows.catalogue import (
    GIT_REPOSITORIES_CHECK_ARTIFACT_CREATE,
    GIT_REPOSITORY_INTERNAL_CHECKS_TRIGGER,
    GIT_REPOSITORY_USER_CHECKS_TRIGGER,
    REQUEST_ARTIFACT_DEFINITION_CHECK,
    REQUEST_GENERATOR_DEFINITION_CHECK,
    REQUEST_PROPOSED_CHANGE_DATA_INTEGRITY,
    REQUEST_PROPOSED_CHANGE_REFRESH_ARTIFACTS,
    REQUEST_PROPOSED_CHANGE_REPOSITORY_CHECKS,
    REQUEST_PROPOSED_CHANGE_RUN_GENERATORS,
    REQUEST_PROPOSED_CHANGE_SCHEMA_INTEGRITY,
    REQUEST_PROPOSED_CHANGE_USER_TESTS,
    RUN_GENERATOR_AS_CHECK,
)
from infrahub.workflows.utils import add_tags

from .branch_diff import get_diff_summary_cache, get_modified_kinds
from .checker import verify_proposed_change_is_mergeable

if TYPE_CHECKING:
    from infrahub_sdk.client import InfrahubClient
    from infrahub_sdk.diff import NodeDiff

    from infrahub.core.models import SchemaUpdateConstraintInfo
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase


async def _proposed_change_transition_state(
    state: ProposedChangeState,
    database: InfrahubDatabase,
    user_id: str,
    proposed_change: InternalCoreProposedChange | None = None,
    proposed_change_id: str | None = None,
) -> None:
    async with database.start_session() as db:
        if proposed_change is None and proposed_change_id:
            proposed_change = await registry.manager.get_one(
                db=db, id=proposed_change_id, kind=InternalCoreProposedChange, raise_on_error=True
            )
        if proposed_change:
            proposed_change.state.value = state.value  # type: ignore[misc]
            await proposed_change.save(db=db, user_id=user_id)


# async def proposed_change_transition_merged(flow: Flow, flow_run: FlowRun, state: State) -> None:
#     await _proposed_change_transition_state(
#         proposed_change_id=flow_run.parameters["proposed_change_id"], state=ProposedChangeState.MERGED
#     )


# async def proposed_change_transition_open(flow: Flow, flow_run: FlowRun, state: State) -> None:
#     await _proposed_change_transition_state(
#         proposed_change_id=flow_run.parameters["proposed_change_id"], state=ProposedChangeState.OPEN
#     )


def _build_schema_integrity_validator_recorder(db: InfrahubDatabase) -> ObjectConflictValidatorRecorder:
    return ObjectConflictValidatorRecorder(
        db=db,
        validator_kind=InfrahubKind.SCHEMAVALIDATOR,
        validator_label="Schema Integrity",
        check_schema_kind=InfrahubKind.SCHEMACHECK,
    )


async def _record_schema_integrity_failure(
    database: InfrahubDatabase, proposed_change_id: str, schema_conflicts: list[SchemaConflict]
) -> None:
    """Record schema constraint violations found at merge time on the Schema Integrity validator."""
    async with database.start_transaction() as db:
        recorder = _build_schema_integrity_validator_recorder(db=db)
        await recorder.record_conflicts(proposed_change_id=proposed_change_id, conflicts=schema_conflicts)


async def _clear_schema_integrity_failure(
    database: InfrahubDatabase, proposed_change_id: str, recorded_before: Timestamp
) -> None:
    """Replace a failure of the Schema Integrity validator completed before `recorded_before` with a passing result."""
    async with database.start_transaction() as db:
        recorder = _build_schema_integrity_validator_recorder(db=db)
        await recorder.clear_failure(proposed_change_id=proposed_change_id, recorded_before=recorded_before)


async def _merge_branch_for_proposed_change(
    db: InfrahubDatabase,
    proposed_change: InternalCoreProposedChange,
    source_branch: Branch,
    context: InfrahubContext,
) -> State | None:
    """Merge the proposed change's source branch.

    Returns a ``Failed`` state if the merge is rejected or fails, or ``None`` if it succeeds. On any
    handled failure the proposed change is transitioned back to OPEN before the state is returned;
    unexpected exceptions propagate after the same transition.
    """
    log = get_run_logger()
    merge_succeeded = False
    proposed_change_id = proposed_change.get_id()
    try:
        await merge_branch(branch=source_branch.name, context=context, proposed_change_id=proposed_change_id)
        merge_succeeded = True
        return None
    except MergeConstraintsViolatedError as exc:
        # Record the violation so the Schema Integrity validator reflects the failure.
        await _record_schema_integrity_failure(
            database=db, proposed_change_id=proposed_change_id, schema_conflicts=exc.schema_conflicts
        )
        return Failed(message="Unable to merge proposed change containing failing checks")
    except (
        MergeConflictsUnresolvedError,
        MergeRefusedError,
        MergeRepositoryImportError,
        RepositoryNotSynchronizedError,
        RepositoryCredentialsRefusedError,
    ) as exc:
        # Each is a refusal before the graph merge that the user can clear, not a crash.
        return Failed(message=exc.message)
    except MergeFailedError as exc:
        return Failed(message=exc.message)
    except Exception as exc:
        log.exception("Unexpected failure during proposed change merge")
        return Failed(message=f"Merge failure when trying to merge {source_branch.name}: {exc}")
    except BaseException as exc:
        log.exception("Unexpected failure during proposed change merge")
        raise exc
    finally:
        if not merge_succeeded:
            await _proposed_change_transition_state(
                proposed_change=proposed_change,
                state=ProposedChangeState.OPEN,
                database=db,
                user_id=context.account.account_id,
            )


@flow(
    name="proposed-change-merge",
    flow_run_name="Merge propose change: {proposed_change_name} ",
    description="Merge a given proposed change.",
    # TODO need to investigate why these function are not working as expected
    # on_completion=[proposed_change_transition_merged],
    # on_failure=[proposed_change_transition_open],
    # on_crashed=[proposed_change_transition_open],
    # on_cancellation=[proposed_change_transition_open],
)
async def merge_proposed_change(
    proposed_change_id: str,
    proposed_change_name: str,  # noqa: ARG001
    context: InfrahubContext,
) -> State:
    log = get_run_logger()
    await add_tags(nodes=[proposed_change_id])
    database = await get_database()

    async with database.start_session() as db:
        proposed_change = await registry.manager.get_one(
            db=db,
            id=proposed_change_id,
            kind=InternalCoreProposedChange,
            raise_on_error=True,
            prefetch_relationships=True,
        )
        log.info("Validating if all conditions are met to merge the proposed change")

        try:
            await verify_proposed_change_is_mergeable(
                proposed_change=proposed_change,  # type: ignore[arg-type]
                db=db,
                account_session=context.account,
            )
        except ValueError as exc:
            await _proposed_change_transition_state(
                proposed_change=proposed_change,
                state=ProposedChangeState.OPEN,
                database=db,
                user_id=context.account.account_id,
            )
            return Failed(message=str(exc))

        source_branch = await Branch.get_by_name(db=db, name=proposed_change.source_branch.value)
        validations = await proposed_change.validations.get_peers(db=db, peer_type=CoreValidator)
        for validation in validations.values():
            validator_kind = validation.get_kind()
            if (
                validator_kind != InfrahubKind.DATAVALIDATOR
                and validation.conclusion.value.value != ValidatorConclusion.SUCCESS.value
            ):
                # Ignoring Data integrity checks as they are handled again later
                await _proposed_change_transition_state(
                    proposed_change=proposed_change,
                    state=ProposedChangeState.OPEN,
                    database=db,
                    user_id=context.account.account_id,
                )
                return Failed(message="Unable to merge proposed change containing failing checks")
            if validator_kind == InfrahubKind.DATAVALIDATOR:
                data_checks = await validation.checks.get_peers(db=db, peer_type=CoreDataCheck)
                for check in data_checks.values():
                    if check.conflicts.value and not check.keep_branch.value:
                        await _proposed_change_transition_state(
                            proposed_change=proposed_change,
                            state=ProposedChangeState.OPEN,
                            database=db,
                            user_id=context.account.account_id,
                        )
                        return Failed(
                            message="Data conflicts found on branch and missing decisions about what branch to keep"
                        )

        log.info("Proposed change is eligible to be merged")

        merge_failure = await _merge_branch_for_proposed_change(
            db=db,
            proposed_change=proposed_change,
            source_branch=source_branch,
            context=context,
        )
        if merge_failure is not None:
            return merge_failure

        log.info(f"Branch {source_branch.name} has been merged successfully")

        await _proposed_change_transition_state(
            proposed_change=proposed_change,
            state=ProposedChangeState.MERGED,
            database=db,
            user_id=context.account.account_id,
        )

        current_user = await NodeManager.get_one_by_id_or_default_filter(
            id=context.account.account_id, kind=CoreGenericAccount, db=db
        )
        event_context = context.to_event_context()
        event_service = await get_event_service()
        await event_service.send(
            event=ProposedChangeMergedEvent(
                proposed_change_id=proposed_change.id,
                proposed_change_name=proposed_change.name.value,
                proposed_change_state=proposed_change.state.value,
                merged_by_account_id=current_user.id,
                merged_by_account_name=current_user.name.value,
                meta=EventMeta.from_context(context=event_context),
            )
        )

        return Completed(message="proposed change merged successfully")


@flow(
    name="proposed-changes-cancel-branch",
    flow_run_name="Cancel all proposed change associated with branch {branch_name}",
    description="Cancel all Proposed change associated with a branch.",
)
async def cancel_proposed_changes_branch(branch_name: str) -> None:
    await add_tags(branches=[branch_name])

    client = get_client()

    proposed_changed_opened = await client.filters(
        kind=CoreProposedChange,
        include=["id", "source_branch"],
        state__value=ProposedChangeState.OPEN.value,
        source_branch__value=branch_name,
    )
    proposed_changed_closed = await client.filters(
        kind=CoreProposedChange,
        include=["id", "source_branch"],
        state__value=ProposedChangeState.CLOSED.value,
        source_branch__value=branch_name,
    )

    for proposed_change in proposed_changed_opened + proposed_changed_closed:
        await cancel_proposed_change(proposed_change=proposed_change, client=get_client())


@task(name="Cancel a proposed change", description="Cancel a proposed change", cache_policy=NONE)
async def cancel_proposed_change(proposed_change: CoreProposedChange, client: InfrahubClient) -> None:
    await add_tags(nodes=[proposed_change.id])
    log = get_run_logger()

    log.info("Canceling proposed change as the source branch was deleted")
    proposed_change = await client.get(kind=CoreProposedChange, id=proposed_change.id)
    proposed_change.state.value = ProposedChangeState.CANCELED.value
    await proposed_change.save()


@flow(name="proposed-changed-data-integrity", flow_run_name="Triggers data integrity check")
async def run_proposed_change_data_integrity_check(model: RequestProposedChangeDataIntegrity) -> None:
    """Triggers a data integrity validation check on the provided proposed change to start."""
    await add_tags(branches=[model.source_branch], nodes=[model.proposed_change])

    database = await get_database()
    async with database.start_session() as dbs:
        destination_branch = await registry.get_branch(db=dbs, branch=model.destination_branch)
        source_branch = await registry.get_branch(db=dbs, branch=model.source_branch)
        component_registry = get_component_registry()

        diff_coordinator = await component_registry.get_component(DiffCoordinator, db=dbs, branch=source_branch)
        diff_coordinator.set_logger(get_run_logger())
        await diff_coordinator.update_branch_diff(
            base_branch=destination_branch, diff_branch=source_branch, proposed_change_id=model.proposed_change
        )


@flow(name="proposed-changed-run-generator", flow_run_name="Run generators")
async def run_generators(model: RequestProposedChangeRunGenerators, context: InfrahubContext) -> None:
    await add_tags(branches=[model.source_branch], nodes=[model.proposed_change], db_change=True)

    log = get_run_logger()
    client = get_client()
    client.request_context = context.to_request_context()

    generators = await client.filters(
        kind=CoreGeneratorDefinition,
        prefetch_relationships=True,
        populate_store=True,
        branch=model.source_branch,
    )

    generator_definitions = [
        build_generator_definition(generator) for generator in generators if generator.execute_in_proposed_change.value
    ]

    diff_summary = await get_diff_summary_cache(pipeline_id=model.branch_diff.pipeline_id)
    modified_kinds = SchemaProfileExpander(schema_manager=registry.schema).expand(
        modified_kinds=get_modified_kinds(diff_summary=diff_summary, branch=model.source_branch),
        branch=model.source_branch,
    )

    for generator_definition in generator_definitions:
        # Select a generator definition when its query node or definition node was modified, when a
        # file inside its stored dependency closure changed, or when the diff touches a data kind the
        # query reads. The closure-based file gate replaces the previous "any file changed in a synced
        # repository" heuristic so an unrelated commit no longer re-runs every generator.
        select = DefinitionSelect.NONE
        for outcome, flag in (
            (
                query_changed(definition=generator_definition, diff_summary=diff_summary),
                DefinitionSelect.QUERY_CHANGED,
            ),
            (
                definition_changed(definition=generator_definition, diff_summary=diff_summary),
                DefinitionSelect.DEFINITION_CHANGED,
            ),
        ):
            select = select.add_flag(current=select, flag=flag, condition=outcome.matched)
            if outcome.reason is not None:
                log.info(outcome.reason)

        repo_diff_for_definition = repo_diff_or_none(
            branch_diff=model.branch_diff, repository_id=generator_definition.repository_id
        )
        if repo_diff_for_definition is not None:
            transform_outcome = transform_changed(definition=generator_definition, repo_diff=repo_diff_for_definition)
            select = select.add_flag(
                current=select, flag=DefinitionSelect.FILE_CHANGES, condition=transform_outcome.matched
            )
            if transform_outcome.reason is not None:
                log.info(transform_outcome.reason)

        read_kinds = InfrahubGraphQLQueryAnalyzer(
            query=generator_definition.query_payload,
            branch=registry.get_branch_from_registry(branch=model.source_branch),
            schema_branch=registry.schema.get_schema_branch(name=model.source_branch),
            document=cached_parse(generator_definition.query_payload),
        ).query_report.impacted_models
        select = select.add_flag(
            current=select,
            flag=DefinitionSelect.MODIFIED_KINDS,
            condition=any(changed_model in read_kinds for changed_model in modified_kinds),
        )

        if select:
            request_generator_def_check_model = RequestGeneratorDefinitionCheck(
                generator_definition=generator_definition,
                branch_diff=model.branch_diff,
                proposed_change=model.proposed_change,
                source_branch=model.source_branch,
                source_branch_sync_with_git=model.source_branch_sync_with_git,
                destination_branch=model.destination_branch,
            )
            await get_workflow().submit_workflow(
                workflow=REQUEST_GENERATOR_DEFINITION_CHECK,
                parameters={"model": request_generator_def_check_model},
                context=context,
            )

    if model.refresh_artifacts:
        request_refresh_artifact_model = RequestProposedChangeRefreshArtifacts(
            proposed_change=model.proposed_change,
            source_branch=model.source_branch,
            source_branch_sync_with_git=model.source_branch_sync_with_git,
            destination_branch=model.destination_branch,
            branch_diff=model.branch_diff,
        )
        await get_workflow().submit_workflow(
            workflow=REQUEST_PROPOSED_CHANGE_REFRESH_ARTIFACTS,
            parameters={"model": request_refresh_artifact_model},
            context=context,
        )

    if model.do_repository_checks:
        model_proposed_change_repo_checks = RequestProposedChangeRepositoryChecks(
            proposed_change=model.proposed_change,
            source_branch=model.source_branch,
            source_branch_sync_with_git=model.source_branch_sync_with_git,
            destination_branch=model.destination_branch,
            branch_diff=model.branch_diff,
            run_internal_checks=True,
            run_user_checks=True,
        )
        await get_workflow().submit_workflow(
            workflow=REQUEST_PROPOSED_CHANGE_REPOSITORY_CHECKS,
            context=context,
            parameters={"model": model_proposed_change_repo_checks},
        )


@flow(name="proposed-changed-schema-integrity", flow_run_name="Process schema integrity")
async def run_proposed_change_schema_integrity_check(model: RequestProposedChangeSchemaIntegrity) -> None:
    # A merge refused after this point checked newer data than this run, so its failure must be kept.
    check_started_at = Timestamp()
    # For now, we retrieve the latest schema for each branch from the registry
    # In the future it would be good to generate the object SchemaUpdateValidationResult from message.branch_diff
    await add_tags(branches=[model.source_branch], nodes=[model.proposed_change])

    database = await get_database()
    component_registry = get_component_registry()
    source_branch = registry.get_branch_from_registry(branch=model.source_branch)
    destination_branch = registry.get_branch_from_registry(branch=model.destination_branch)
    async with database.start_session(read_only=True) as analyzer_db:
        schema_analyzer = MergeSchemaAnalyzer(
            db=analyzer_db,
            source_branch=source_branch,
            destination_branch=destination_branch,
            diff_repository=await component_registry.get_component(
                DiffRepository, db=analyzer_db, branch=source_branch
            ),
            schema_manager=registry.schema,
            cleared_value_resolver=ClearedValueResolver(),
        )

        dest_schema = schema_analyzer.destination_schema
        candidate_schema = await schema_analyzer.get_candidate_schema_for_check()

    try:
        candidate_schema.duplicate().process(
            default_branch_schema=registry.schema.get_schema_branch(name=registry.default_branch)
        )
    except (ValueError, ValidationError, SchemaNotFoundError) as exc:
        error_msg = str(exc)
        parts = error_msg.split(":", 1)
        kind = parts[0].strip() if len(parts) > 1 and parts[0].strip() else "Unknown"
        schema_path = f"schema/{kind}"
        async with database.start_transaction() as db:
            object_conflict_validator_recorder = _build_schema_integrity_validator_recorder(db=db)
            await object_conflict_validator_recorder.record_conflicts(
                proposed_change_id=model.proposed_change,
                conflicts=[
                    SchemaConflict(
                        name=schema_path,
                        type="schema.process.validation",
                        kind=kind,
                        id=schema_path,
                        path=schema_path,
                        value=error_msg,
                        branch=model.source_branch,
                    )
                ],
            )
        return

    schema_diff = dest_schema.diff(other=candidate_schema)
    validation_result = dest_schema.validate_update(other=candidate_schema, diff=schema_diff)

    diff_summary = await get_diff_summary_cache(pipeline_id=model.branch_diff.pipeline_id)
    constraints_from_data_diff = await _get_proposed_change_schema_integrity_constraints(
        db=database, schema=candidate_schema, diff_summary=diff_summary, branch=source_branch
    )
    constraints_from_schema_diff = validation_result.constraints
    merger = build_constraint_info_merger()
    constraints = merger.merge(candidate_schema, constraints_from_data_diff, constraints_from_schema_diff)

    if not constraints:
        await _clear_schema_integrity_failure(
            database=database, proposed_change_id=model.proposed_change, recorded_before=check_started_at
        )
        return

    # ----------------------------------------------------------
    # Validate if the new schema is valid with the content of the database
    # ----------------------------------------------------------
    responses = await schema_validate_migrations(
        message=SchemaValidateMigrationData(
            branch=source_branch, schema_branch=candidate_schema, constraints=constraints, is_isolated=True
        )
    )

    async with database.start_session() as db:
        diff_repository = await component_registry.get_component(DiffRepository, db=db, branch=source_branch)
        conflicted_fields = await gather_conflicted_fields(
            diff_repository=diff_repository, branch_name=model.source_branch
        )

    conflicts = build_merge_constraint_result(
        responses=responses, conflicted_fields=conflicted_fields, branch="placeholder"
    ).schema_conflicts

    # TODO we need to report a failure if an error happened during the execution of a validator
    async with database.start_transaction() as db:
        object_conflict_validator_recorder = _build_schema_integrity_validator_recorder(db=db)
        await object_conflict_validator_recorder.record_conflicts(
            proposed_change_id=model.proposed_change, conflicts=conflicts
        )


async def _get_proposed_change_schema_integrity_constraints(
    db: InfrahubDatabase, schema: SchemaBranch, diff_summary: list[NodeDiff], branch: Branch
) -> list[SchemaUpdateConstraintInfo]:
    node_diff_field_summary_map: dict[str, NodeDiffFieldSummary] = {}

    for node_diff in diff_summary:
        node_kind = node_diff["kind"]
        if node_kind in INTERNAL_SCHEMA_NODE_KINDS:
            # A merge applies the schema changes of the branch in place of the schema vertices of its diff.
            continue
        if node_kind not in node_diff_field_summary_map:
            node_diff_field_summary_map[node_kind] = NodeDiffFieldSummary(kind=node_kind)
        field_summary = node_diff_field_summary_map[node_kind]
        node_id = node_diff["id"]
        for element in node_diff["elements"]:
            element_name = element["name"]
            # The SDK diff summary reports element_type using the DiffElementType member name
            # (e.g. "RELATIONSHIP_ONE"), not its value ("RelationshipOne").
            element_type = element["element_type"]
            if element_type in {DiffElementType.RELATIONSHIP_MANY.name, DiffElementType.RELATIONSHIP_ONE.name}:
                field_summary.add_relationship_node_uuid(name=element_name, node_uuid=node_id)
            elif element_type == DiffElementType.ATTRIBUTE.name:
                field_summary.add_attribute_node_uuid(name=element_name, node_uuid=node_id)

    async with db.start_session(read_only=True) as session_db:
        determiner = build_constraint_validator_determiner(db=session_db, branch=branch)
        return await determiner.get_constraints(
            schema_branch=schema, node_diffs=list(node_diff_field_summary_map.values())
        )


@flow(name="proposed-changed-repository-checks", flow_run_name="Process user defined checks")
async def repository_checks(model: RequestProposedChangeRepositoryChecks, context: InfrahubContext) -> None:
    await add_tags(branches=[model.source_branch], nodes=[model.proposed_change])

    for repository in model.branch_diff.repositories:
        if model.run_internal_checks:
            trigger_internal_checks_model = TriggerRepositoryInternalChecks(
                proposed_change=model.proposed_change,
                repository=repository.repository_id,
                source_branch=model.source_branch,
                target_branch=model.destination_branch,
                check_merge_conflicts=(
                    model.source_branch_sync_with_git
                    and not repository.read_only
                    and repository.internal_status == RepositoryInternalStatus.ACTIVE.value
                ),
            )
            await get_workflow().submit_workflow(
                workflow=GIT_REPOSITORY_INTERNAL_CHECKS_TRIGGER,
                context=context,
                parameters={"model": trigger_internal_checks_model},
            )

        if model.run_user_checks:
            trigger_user_checks_model = TriggerRepositoryUserChecks(
                proposed_change=model.proposed_change,
                repository_id=repository.repository_id,
                repository_name=repository.repository_name,
                repository_kind=InfrahubKind.READONLYREPOSITORY if repository.read_only else InfrahubKind.REPOSITORY,
                source_branch=model.source_branch,
                source_branch_sync_with_git=model.source_branch_sync_with_git,
                target_branch=model.destination_branch,
                branch_diff=model.branch_diff,
            )
            await get_workflow().submit_workflow(
                workflow=GIT_REPOSITORY_USER_CHECKS_TRIGGER,
                context=context,
                parameters={"model": trigger_user_checks_model},
            )


@flow(name="proposed-changed-user-checks", flow_run_name="Select the user checks to run")
async def request_proposed_change_user_checks(model: RequestProposedChangeUserChecks, context: InfrahubContext) -> None:
    await add_tags(branches=[model.source_branch], nodes=[model.proposed_change])
    log = get_run_logger()
    client = get_client()
    client.request_context = context.to_request_context()
    diff_summary = await get_diff_summary_cache(pipeline_id=model.branch_diff.pipeline_id)

    database = await get_database()
    async with database.start_session(read_only=True) as db:
        branch_rebased = await branch_has_check_instances(db=db, branch_name=model.source_branch)
        pipeline = UserCheckPipeline(
            client=client,
            workflow=get_workflow(),
            context=context,
            member_loader=CheckMemberLoader(client=client, branch=model.source_branch),
            instance_store=CheckInstanceStore(
                client=client, branch=model.source_branch, lock_registry=lock.registry, log=log
            ),
            addition_reader=TargetGroupAdditionReader(
                destination_member_loader=CheckMemberLoader(client=client, branch=model.destination_branch)
            ),
            selector=UserCheckPipelineSelector(
                definition_selector=DefinitionChangeSelector(
                    diff_summary=diff_summary,
                    branch_diff=model.branch_diff,
                    schema_expander=SchemaProfileExpander(schema_manager=registry.schema),
                    branch=model.source_branch,
                ),
                query_analyzer=FieldLevelImpactResolver(db=db, client=client),
                branch=model.source_branch,
            ),
            diff_summary=diff_summary,
            log=log,
        )
        await pipeline.run(model=model, branch_rebased=branch_rebased)


@flow(name="user-check-definition-validation", flow_run_name="Validate the user checks of a check definition")
async def validate_user_check_definition(model: UserCheckDefinitionRequest, context: InfrahubContext) -> None:
    check_definition_id = (
        model.check_definition_id
        if isinstance(model, RequestUserCheckValidatorDeletion)
        else model.check_definition.definition_id
    )
    await add_tags(nodes=[model.proposed_change, check_definition_id], db_change=True)
    log = get_run_logger()
    client = get_client()
    client.request_context = context.to_request_context()
    validators = UserValidatorStore(client=client, context=context, log=log)

    # The check instance lock is taken inside this one, never the other way round.
    async with lock.registry.get(
        name=f"{model.proposed_change}:{check_definition_id}", namespace=USER_CHECK_VALIDATION_LOCK_NAMESPACE
    ):
        if isinstance(model, RequestUserCheckValidatorDeletion):
            await validators.delete(
                validator_id=model.validator_id,
                check_definition_id=check_definition_id,
                reason="the proposed change no longer runs this check definition",
            )
            return

        diff_summary = await get_diff_summary_cache(pipeline_id=model.branch_diff.pipeline_id)
        database = await get_database()
        async with database.start_session(read_only=True) as db:
            impact_resolver = FieldLevelImpactResolver(db=db, client=client)
            member_loader = CheckMemberLoader(client=client, branch=model.source_branch)
            validation = UserCheckDefinitionValidation(
                client=client,
                workflow=get_workflow(),
                context=context,
                event_service=await get_event_service(),
                validators=validators,
                instance_store=CheckInstanceStore(
                    client=client, branch=model.source_branch, lock_registry=lock.registry, log=log
                ),
                member_loader=member_loader,
                addition_reader=TargetGroupAdditionReader(
                    destination_member_loader=CheckMemberLoader(client=client, branch=model.destination_branch)
                ),
                member_planner=UserCheckMemberPlanner(
                    definition_selector=DefinitionChangeSelector(
                        diff_summary=diff_summary,
                        branch_diff=model.branch_diff,
                        schema_expander=SchemaProfileExpander(schema_manager=registry.schema),
                        branch=model.source_branch,
                    ),
                    member_selector=MemberSelector(impact_resolver=impact_resolver),
                    query_analyzer=impact_resolver,
                    diff_summary=diff_summary,
                    branch=model.source_branch,
                ),
                diff_summary=diff_summary,
                log=log,
            )
            await validation.validate(model=model)


@flow(name="proposed-changed-user-tests", flow_run_name="Run unit tests in repositories")
async def run_proposed_change_user_tests(model: RequestProposedChangeUserTests) -> None:
    await add_tags(branches=[model.source_branch], nodes=[model.proposed_change])

    log = get_run_logger()
    client = get_client()

    try:
        proposed_change = await client.get(kind=CoreProposedChange, id=model.proposed_change)
    except NodeNotFoundError:
        log.warning(f"Proposed change ({model.proposed_change}) not found, skipping user tests execution")
        return

    def _execute(
        directory: Path, repository: ProposedChangeRepository, proposed_change: InfrahubNode
    ) -> int | pytest.ExitCode:
        # Check for both .infrahub.yml and .infrahub.yaml, prefer .yml if both exist
        config_file_yml = directory / ".infrahub.yml"
        config_file_yaml = directory / ".infrahub.yaml"

        if config_file_yml.is_file():
            config_file = str(config_file_yml)
        elif config_file_yaml.is_file():
            config_file = str(config_file_yaml)
        else:
            config_file = str(config_file_yml)  # Default to .yml for error messages
        test_directory = directory / "tests"
        log = get_logger()

        if not test_directory.is_dir():
            log.debug(
                event="repository_tests_ignored",
                proposed_change=proposed_change,
                repository=repository.repository_name,
                message="tests directory not found",
            )
            return 1

        # Check if config file exists and log error if neither extension is found
        if not config_file_yml.is_file() and not config_file_yaml.is_file():
            log.error(
                event="repository_tests_failed",
                proposed_change=proposed_change,
                repository=repository.repository_name,
                message="Configuration file not found (.infrahub.yml or .infrahub.yaml)",
            )
            return 1

        # Redirect stdout/stderr to avoid showing pytest lines in the git agent
        old_out = sys.stdout
        old_err = sys.stderr

        with Path(os.devnull).open(mode="w", encoding="utf-8") as devnull:
            sys.stdout = devnull
            sys.stderr = devnull

            exit_code = pytest.main(
                [
                    str(test_directory),
                    f"--infrahub-repo-config={config_file}",
                    f"--infrahub-address={config.SETTINGS.main.internal_address}",
                    "-qqqq",
                    "-s",
                ],
                plugins=[InfrahubBackendPlugin(client.config, repository.repository_id, proposed_change.id)],
            )

        # Restore stdout/stderr back to their orignal states
        sys.stdout = old_out
        sys.stderr = old_err

        return exit_code

    for repository in model.branch_diff.repositories:
        if model.source_branch_sync_with_git:
            repo = await get_initialized_repo(
                client=client,
                repository_id=repository.repository_id,
                name=repository.repository_name,
                repository_kind=repository.kind,
                infrahub_branch_name=model.source_branch,
            )
            commit = repo.get_commit_value(proposed_change.source_branch.value)
            worktree_directory = Path(repo.get_commit_worktree(commit=commit).directory)

            return_code = await asyncio.to_thread(_execute, worktree_directory, repository, proposed_change)
            log.info(msg=f"repository_tests_completed return_code={return_code}")


async def _prepare_artifact_checks(
    client: InfrahubClient,
    model: RequestArtifactDefinitionCheck,
    context: InfrahubContext,
    artifact_definition: CoreArtifactDefinition,
    targets: ArtifactDefinitionTargets,
    plan: ArtifactRunPlan,
    validator_id: str,
) -> PreparedArtifactChecks:
    members_by_id = {member.id: member for member in targets.members}
    check_models: list[CheckArtifactCreate] = []
    has_failed_target = False
    # A parameter that follows a relationship sends one API request per target, so targets are read one at a time.
    for target_id in plan.target_ids:
        member = members_by_id[target_id]
        artifact_id = targets.artifacts_by_member.get(target_id)
        check_id = plan.check_ids.get(target_id)
        if check_id is None and artifact_id is None:
            check_id = str(uuid.uuid4())
        target_name = artifact_target_name(display_label=member.display_label, target_id=member.id)
        try:
            check_models.append(
                await _build_artifact_check(
                    model=model,
                    context=context,
                    artifact_definition=artifact_definition,
                    member=member,
                    artifact_id=artifact_id,
                    validator_id=validator_id,
                    check_id=check_id,
                    target_name=target_name,
                )
            )
        # A target whose parameters cannot be read must stay visible as a failed check.
        except Exception as exc:
            log = get_run_logger()
            log.exception("Artifact target check failed", extra={"target_id": target_id})
            await _record_artifact_target_failure(
                client=client,
                validator_id=validator_id,
                check_id=check_id,
                artifact_id=artifact_id,
                artifact_name=model.artifact_definition.artifact_name,
                origin=model.artifact_definition.repository_id,
                target_id=target_id,
                target_name=target_name,
                error=exc,
            )
            has_failed_target = True
    return PreparedArtifactChecks(check_models=check_models, has_failed_target=has_failed_target)


async def _build_artifact_check(
    model: RequestArtifactDefinitionCheck,
    context: InfrahubContext,
    artifact_definition: CoreArtifactDefinition,
    member: InfrahubNode,
    artifact_id: str | None,
    validator_id: str,
    check_id: str | None,
    target_name: str,
) -> CheckArtifactCreate:
    repository = model.branch_diff.get_repository(repository_id=model.artifact_definition.repository_id)
    return CheckArtifactCreate(
        context=context,
        artifact_name=model.artifact_definition.artifact_name,
        artifact_id=artifact_id,
        artifact_definition=model.artifact_definition.definition_id,
        artifact_definition_name=model.artifact_definition.definition_name,
        commit=repository.source_commit,
        content_type=model.artifact_definition.content_type,
        transform_type=model.artifact_definition.transform_kind,
        transform_location=model.artifact_definition.transform_location,
        convert_query_response=model.artifact_definition.convert_query_response,
        repository_id=repository.repository_id,
        repository_name=repository.repository_name,
        repository_kind=repository.kind,
        branch_name=model.source_branch,
        query=model.artifact_definition.query_name,
        query_id=model.artifact_definition.query_id,
        variables=await member.extract(params=artifact_definition.parameters.value),
        target_id=member.id,
        target_kind=member.get_kind(),
        target_name=target_name,
        timeout=model.artifact_definition.timeout,
        validator_id=validator_id,
        check_id=check_id,
    )


async def _run_artifact_target(client: InfrahubClient, check_model: CheckArtifactCreate) -> ValidatorConclusion:
    try:
        return await get_workflow().execute_workflow(
            workflow=GIT_REPOSITORIES_CHECK_ARTIFACT_CREATE,
            context=check_model.context,
            parameters={"model": check_model},
            expected_return=ValidatorConclusion,
        )
    except WorkflowOrchestrationError:
        raise
    # A worker that ends without a result must leave a failed check on the target.
    except Exception as exc:
        log = get_run_logger()
        log.exception("Artifact target check failed", extra={"target_id": check_model.target_id})
        await _record_artifact_target_failure(
            client=client,
            validator_id=check_model.validator_id,
            check_id=check_model.check_id,
            artifact_id=check_model.artifact_id,
            artifact_name=check_model.artifact_name,
            origin=check_model.repository_id,
            target_id=check_model.target_id,
            target_name=check_model.target_name,
            error=exc,
        )
        return ValidatorConclusion.FAILURE


async def _record_artifact_target_failure(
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


async def _select_artifact_targets(
    model: RequestArtifactDefinitionCheck,
    client: InfrahubClient,
    artifacts_by_member: dict[str, str],
    members: list[InfrahubNode],
) -> list[InfrahubNode]:
    log = get_run_logger()
    diff_summary = await get_diff_summary_cache(pipeline_id=model.branch_diff.pipeline_id)
    database = await get_database()
    async with database.start_session() as db:
        impact_resolver = FieldLevelImpactResolver(db=db, client=client)
        query_report = impact_resolver.analyze(
            query_payload=model.artifact_definition.query_payload, query_branch=model.source_branch
        )
        definition_selection = DefinitionChangeSelector(
            diff_summary=diff_summary,
            branch_diff=model.branch_diff,
            schema_expander=SchemaProfileExpander(schema_manager=registry.schema),
            branch=model.source_branch,
        ).select(definition=model.artifact_definition, query_kinds=set(query_report.impacted_models))
        member_selection = await MemberSelector(impact_resolver=impact_resolver).select(
            definition_selection=definition_selection,
            diff_summary=diff_summary,
            query_branch=model.source_branch,
            subscriber_kind=InfrahubKind.ARTIFACT,
            query_report=query_report,
            subscriber_ids_by_member=artifacts_by_member,
            subscribed_ids=set(artifacts_by_member.values()),
            member_ids=[member.id for member in members],
            added_member_ids=set(),
        )
    if member_selection.widening is not None:
        log.warning(
            f"Artifact definition {model.artifact_definition.definition_name}: {member_selection.widening.detail}. "
            "All targets will be processed."
        )
    elif not member_selection.impacted_subscriber_ids:
        log.info(
            f"Artifact definition {model.artifact_definition.definition_name} has no applicable node changes. "
            "Existing artifacts will not be re-rendered."
        )

    if definition_selection.every_member:
        log.info("Query, definition or repository file change detected, all artifacts will be processed")

    selected_ids = set(member_selection.selected_ids())
    return [member for member in members if member.id in selected_ids]


@flow(
    name="artifacts-generation-validation",
    flow_run_name="Validating generation of artifacts for {model.artifact_definition.definition_name}",
)
async def validate_artifacts_generation(model: RequestArtifactDefinitionCheck, context: InfrahubContext) -> None:
    _validate_artifact_scope(validator_id=model.validator_id, check_ids=model.check_ids)
    await add_tags(branches=[model.source_branch], nodes=[model.proposed_change], db_change=True)
    async with lock.registry.get(
        name=f"{model.proposed_change}:{model.artifact_definition.definition_id}", namespace="artifact-validation"
    ):
        await _validate_artifacts_generation(model=model, context=context)


def _validate_artifact_scope(*, validator_id: str | None, check_ids: list[str] | None) -> None:
    if validator_id is not None and not validator_id.strip():
        raise ValidationError("validator_id must not be blank")
    if check_ids is not None:
        if validator_id is None:
            raise ValidationError("check_ids requires validator_id")
        if not check_ids or any(not check_id.strip() for check_id in check_ids):
            raise ValidationError("check_ids must not be empty or contain blank IDs")


def _validator_passed(validator: CoreArtifactValidator) -> bool:
    return (
        validator.state.value == ValidatorState.COMPLETED.value
        and validator.conclusion.value == ValidatorConclusion.SUCCESS.value
    )


def _check_state(check: CoreArtifactCheck) -> ArtifactCheckState:
    return ArtifactCheckState(
        check_id=check.id,
        artifact_id=check.artifact_id.value,
        name=check.name.value,
        conclusion=check.conclusion.value,
    )


async def _fetch_requested_checks(
    client: InfrahubClient, model: RequestArtifactDefinitionCheck
) -> list[CoreArtifactCheck] | None:
    if model.check_ids is None:
        return None
    checks = await client.filters(kind=CoreArtifactCheck, ids=model.check_ids, validator__ids=[model.validator_id])
    if {check.id for check in checks} != set(model.check_ids):
        raise ValidationError(
            "The selected artifact checks no longer belong to this validator. Refresh the checks view."
        )
    return checks


async def _fetch_unresolved_checks(
    client: InfrahubClient, validator: CoreArtifactValidator | None
) -> list[CoreArtifactCheck]:
    if validator is None:
        return []
    return await client.filters(
        kind=CoreArtifactCheck,
        validator__ids=[validator.id],
        conclusion__values=list(UNRESOLVED_CHECK_CONCLUSIONS),
    )


def _ensure_failed_retry_is_possible(
    model: RequestArtifactDefinitionCheck,
    previous_validator: CoreArtifactValidator,
    unresolved_checks: list[CoreArtifactCheck],
) -> None:
    if previous_validator.state.value != ValidatorState.COMPLETED.value:
        raise ValidationError(
            f"The previous artifact checks of {model.artifact_definition.definition_name} did not complete. "
            "Run the artifact checks again."
        )
    if not unresolved_checks:
        raise ValidationError(
            f"No failed artifact check was found for {model.artifact_definition.definition_name}. "
            "Run the artifact checks again."
        )


async def _delete_checks(client: InfrahubClient, checks: list[CoreArtifactCheck]) -> None:
    if not checks:
        return
    batch = await client.create_batch()
    for check in checks:
        batch.add(task=check.delete)
    async for _, _ in batch.execute():
        pass


@dataclass(frozen=True)
class ArtifactDefinitionTargets:
    members: list[InfrahubNode]
    artifacts_by_member: dict[str, str]


@dataclass(frozen=True)
class PreparedArtifactChecks:
    check_models: list[CheckArtifactCreate]
    """Render requests of the targets whose parameters were read."""

    has_failed_target: bool
    """The parameters of a target could not be read, and its check was saved as failed."""


async def _load_artifact_targets(
    client: InfrahubClient, model: RequestArtifactDefinitionCheck, artifact_definition: CoreArtifactDefinition
) -> ArtifactDefinitionTargets:
    # Artifacts are read before the group members, so the members in the client store keep their names.
    existing_artifacts = await client.filters(
        kind=InfrahubKind.ARTIFACT,
        definition__ids=[model.artifact_definition.definition_id],
        include=["object"],
        branch=model.source_branch,
    )
    group = await fetch_artifact_definition_targets(
        client=client, branch=model.source_branch, definition=artifact_definition
    )
    return ArtifactDefinitionTargets(
        members=[relationship.peer for relationship in group.members.peers],
        artifacts_by_member=map_subscriber_ids_by_member(
            existing_subscribers=existing_artifacts,
            definition_name=model.artifact_definition.definition_name,
            log=get_run_logger(),
        ),
    )


async def _start_artifact_validator(
    client: InfrahubClient,
    model: RequestArtifactDefinitionCheck,
    context: InfrahubContext,
    previous_validator: CoreArtifactValidator | None,
) -> CoreArtifactValidator:
    return await start_validator(
        client=client,
        validator=previous_validator,
        validator_type=CoreArtifactValidator,
        proposed_change=model.proposed_change,
        data={
            "label": f"Artifact Validator: {model.artifact_definition.definition_name}",
            "definition": model.artifact_definition.definition_id,
        },
        context=context,
    )


async def _validate_artifacts_generation(model: RequestArtifactDefinitionCheck, context: InfrahubContext) -> None:
    client = get_client()
    client.request_context = context.to_request_context()

    artifact_definition = await client.get(
        kind=CoreArtifactDefinition,
        id=model.artifact_definition.definition_id,
        branch=model.source_branch,
    )
    if model.retry_failed_only or model.validator_id is not None:
        proposed_change = await client.get(kind=CoreProposedChange, id=model.proposed_change)
        ProposedChangeState(proposed_change.state.value).validate_state_check_run()

    existing_validators = await client.filters(
        kind=CoreArtifactValidator,
        proposed_change__ids=[model.proposed_change],
        definition__ids=[model.artifact_definition.definition_id],
    )
    previous_validator = next(
        (
            validator
            for validator in existing_validators
            if model.validator_id is None or validator.id == model.validator_id
        ),
        None,
    )
    if model.validator_id is not None and previous_validator is None:
        raise ValidationError("The artifact validator does not belong to this proposed change and definition.")

    requested_checks = await _fetch_requested_checks(client=client, model=model)
    if model.retry_failed_only and (previous_validator is None or _validator_passed(validator=previous_validator)):
        return
    unresolved_checks = await _fetch_unresolved_checks(client=client, validator=previous_validator)
    if model.retry_failed_only and previous_validator is not None:
        _ensure_failed_retry_is_possible(
            model=model, previous_validator=previous_validator, unresolved_checks=unresolved_checks
        )

    # An unscoped ordinary run resets its validator first, so a failed preparation never leaves an earlier success.
    validator = (
        await _start_artifact_validator(
            client=client, model=model, context=context, previous_validator=previous_validator
        )
        if not model.retry_failed_only and model.check_ids is None
        else None
    )

    targets = await _load_artifact_targets(client=client, model=model, artifact_definition=artifact_definition)
    planner = ArtifactRunPlanner(
        artifact_name=model.artifact_definition.artifact_name,
        targets=[
            ArtifactTarget(
                target_id=member.id,
                label=member.display_label,
                artifact_id=targets.artifacts_by_member.get(member.id),
            )
            for member in targets.members
        ],
        unresolved_checks=[_check_state(check=check) for check in unresolved_checks],
    )
    requested_states = None if requested_checks is None else [_check_state(check=check) for check in requested_checks]
    if model.retry_failed_only:
        plan = planner.plan_failed_retry(requested_checks=requested_states)
    else:
        changed_members = await _select_artifact_targets(
            model=model, client=client, artifacts_by_member=targets.artifacts_by_member, members=targets.members
        )
        plan = planner.plan_changes(
            changed_target_ids={member.id for member in changed_members}, requested_checks=requested_states
        )

    if validator is None:
        validator = await _start_artifact_validator(
            client=client, model=model, context=context, previous_validator=previous_validator
        )
    obsolete_check_ids = set(plan.obsolete_check_ids)
    await _delete_checks(client=client, checks=[check for check in unresolved_checks if check.id in obsolete_check_ids])
    # One validator holds the conclusion of every target of the definition, so a run limited to some targets must
    # leave it failed while a failed check outside that scope remains, or the merge would no longer be blocked.
    if plan.keeps_failure:
        validator.conclusion.value = ValidatorConclusion.FAILURE.value

    prepared = await _prepare_artifact_checks(
        client=client,
        model=model,
        context=context,
        artifact_definition=artifact_definition,
        targets=targets,
        plan=plan,
        validator_id=validator.id,
    )
    if prepared.has_failed_target:
        validator.conclusion.value = ValidatorConclusion.FAILURE.value
    await run_checks_until_drained(
        checks=[_run_artifact_target(client=client, check_model=check_model) for check_model in prepared.check_models],
        validator=validator,
        context=context,
        event_service=await get_event_service(),
        proposed_change_id=model.proposed_change,
    )


@flow(
    name="run-generator-as-check",
    flow_run_name="Execute Generator {model.generator_definition.definition_name} for {model.target_name}",
)
async def run_generator_as_check(model: RunGeneratorAsCheckModel, context: InfrahubContext) -> ValidatorConclusion:
    await add_tags(branches=[model.branch_name], nodes=[model.proposed_change], db_change=True)

    client = get_client()
    client.request_context = context.to_request_context()
    log = get_run_logger()

    repository = await get_initialized_repo(
        client=client,
        repository_id=model.repository_id,
        name=model.repository_name,
        repository_kind=model.repository_kind,
        infrahub_branch_name=model.branch_name,
        commit=model.commit,
    )

    conclusion = ValidatorConclusion.SUCCESS

    generator_definition = InfrahubGeneratorDefinitionConfig(
        name=model.generator_definition.definition_name,
        class_name=model.generator_definition.class_name,
        file_path=model.generator_definition.file_path,
        query=model.generator_definition.query_name,
        targets=model.generator_definition.group_id,
        convert_query_response=model.generator_definition.convert_query_response,
        execute_in_proposed_change=model.generator_definition.execute_in_proposed_change,
        execute_after_merge=model.generator_definition.execute_after_merge,
    )

    commit_worktree = repository.get_commit_worktree(commit=model.commit)

    file_info = extract_repo_file_information(
        full_filename=commit_worktree.directory / generator_definition.file_path,
        repo_directory=repository.directory_root,
        worktree_directory=commit_worktree.directory,
    )
    generator_instance = await _define_instance(model=model, client=client)

    check_message = "Instance successfully generated"
    try:
        log.debug(f"repo information {file_info}")
        log.debug(f"Root directory : {repository.directory_root}")
        generator_class = generator_definition.load_class(
            import_root=repository.directory_root, relative_path=file_info.relative_repo_path_dir
        )

        generator = generator_class(
            query=generator_definition.query,
            client=client,
            branch=model.branch_name,
            params=model.variables,
            generator_instance=generator_instance.id,
            convert_query_response=generator_definition.convert_query_response,
            execute_after_merge=generator_definition.execute_after_merge,
            execute_in_proposed_change=generator_definition.execute_in_proposed_change,
            infrahub_node=InfrahubNode,
        )
        generator._init_client.request_context = context.to_request_context()
        await generator.run(identifier=generator_definition.name)
        generator_instance.status.value = GeneratorInstanceStatus.READY.value
    except ModuleImportError as exc:
        conclusion = ValidatorConclusion.FAILURE
        generator_instance.status.value = GeneratorInstanceStatus.ERROR.value
        check_message = f"Failed to import generator: {exc.message}"
        log.exception(check_message, exc_info=exc)
    except Exception as exc:
        conclusion = ValidatorConclusion.FAILURE
        generator_instance.status.value = GeneratorInstanceStatus.ERROR.value
        check_message = f"Failed to execute generator: {exc!s}"
        log.exception(check_message, exc_info=exc)

    log.info("Generator run completed, starting update")
    await generator_instance.update(do_full_update=True)

    check = None
    existing_check = await client.filters(
        kind=CoreGeneratorCheck, validator__ids=model.validator_id, instance__value=generator_instance.id
    )
    if existing_check:
        check = existing_check[0]

    if check:
        check.created_at.value = Timestamp().to_string()
        check.conclusion.value = conclusion.value
        await check.save(request_context=context.to_request_context())
    else:
        check = await client.create(
            kind=CoreGeneratorCheck,
            data={
                "name": model.target_name,
                "origin": model.repository_id,
                "kind": "GeneratorDefinition",
                "validator": model.validator_id,
                "created_at": Timestamp().to_string(),
                "message": check_message,
                "conclusion": conclusion.value,
                "instance": generator_instance.id,
            },
        )
        await check.save()

    return conclusion


async def _define_instance(model: RunGeneratorAsCheckModel, client: InfrahubClient) -> CoreGeneratorInstance:
    if model.generator_instance:
        instance = await client.get(kind=CoreGeneratorInstance, id=model.generator_instance, branch=model.branch_name)
        instance.status.value = GeneratorInstanceStatus.PENDING.value
        await instance.update(do_full_update=True)

    else:
        async with lock.registry.get(
            f"{model.target_id}-{model.generator_definition.definition_id}", namespace="generator"
        ):
            instances = await client.filters(
                kind=CoreGeneratorInstance,
                definition__ids=[model.generator_definition.definition_id],
                object__ids=[model.target_id],
                branch=model.branch_name,
            )
            if instances:
                instance = instances[0]
                instance.status.value = GeneratorInstanceStatus.PENDING.value
                await instance.update(do_full_update=True)
            else:
                instance = await client.create(
                    kind=CoreGeneratorInstance,
                    branch=model.branch_name,
                    data={
                        "name": f"{model.generator_definition.definition_name}: {model.target_name}",
                        "status": GeneratorInstanceStatus.PENDING.value,
                        "object": model.target_id,
                        "definition": model.generator_definition.definition_id,
                    },
                )
                await instance.save()
    return instance


@flow(
    name="request-generator-definition-check",
    flow_run_name="Validate Generator selection for {model.generator_definition.definition_name}",
)
async def request_generator_definition_check(model: RequestGeneratorDefinitionCheck, context: InfrahubContext) -> None:
    await add_tags(branches=[model.source_branch], nodes=[model.proposed_change])

    log = get_run_logger()
    client = get_client()
    client.request_context = context.to_request_context()

    proposed_change = await client.get(kind=InfrahubKind.PROPOSEDCHANGE, id=model.proposed_change)

    validator_name = f"Generator Validator: {model.generator_definition.definition_name}"
    await proposed_change.validations.fetch()

    previous_validator: CoreGeneratorValidator | None = None
    for relationship in proposed_change.validations.peers:
        existing_validator = relationship.peer
        if (
            existing_validator.typename == InfrahubKind.GENERATORVALIDATOR
            and existing_validator.definition.id == model.generator_definition.definition_id
        ):
            previous_validator = existing_validator

    validator = await start_validator(
        client=client,
        validator=previous_validator,
        validator_type=CoreGeneratorValidator,
        proposed_change=model.proposed_change,
        data={
            "label": validator_name,
            "definition": model.generator_definition.definition_id,
        },
        context=context,
    )

    # Needs to be fetched before fetching group members otherwise `object` relationship would override
    # existing node in client store without the `name` attribute due to #521
    existing_instances = await client.filters(
        kind=CoreGeneratorInstance,
        definition__ids=[model.generator_definition.definition_id],
        include=["object"],
        branch=model.source_branch,
    )

    group = await fetch_proposed_change_generator_definition_targets(
        client=client, branch=model.source_branch, definition=model.generator_definition
    )

    instance_by_member = map_subscriber_ids_by_member(
        existing_subscribers=existing_instances,
        definition_name=model.generator_definition.definition_name,
        log=log,
    )

    repository = model.branch_diff.get_repository(repository_id=model.generator_definition.repository_id)
    requested_instances = 0

    diff_summary = await get_diff_summary_cache(pipeline_id=model.branch_diff.pipeline_id)
    database = await get_database()
    async with database.start_session() as db:
        impact_resolver = FieldLevelImpactResolver(db=db, client=client)
        selection = await impact_resolver.resolve(
            query_report=impact_resolver.analyze(
                query_payload=model.generator_definition.query_payload, query_branch=model.source_branch
            ),
            diff_summary=diff_summary,
            query_branch=model.source_branch,
            subscriber_kind=InfrahubKind.GENERATORINSTANCE,
            every_target=list(instance_by_member.values()),
        )
    definition_name = model.generator_definition.definition_name
    impacted_instances = set(selection.ids)
    if selection.widening is not None:
        log.warning(
            f"Generator definition {definition_name}: {selection.widening.detail}. All targets will be processed."
        )
    elif not impacted_instances:
        log.info(
            f"Generator definition {definition_name} has no applicable node changes. Existing instances will not be re-run."
        )

    repo_diff_for_definition = repo_diff_or_none(
        branch_diff=model.branch_diff, repository_id=model.generator_definition.repository_id
    )
    managed_branch = (
        query_changed(definition=model.generator_definition, diff_summary=diff_summary).matched
        or definition_changed(definition=model.generator_definition, diff_summary=diff_summary).matched
        or (
            repo_diff_for_definition is not None
            and transform_changed(definition=model.generator_definition, repo_diff=repo_diff_for_definition).matched
        )
    )
    if managed_branch:
        log.info("Query, definition or repository file change detected, all instances will be processed")

    check_generator_run_models: list[RunGeneratorAsCheckModel] = []
    for relationship in group.members.peers:
        member = relationship.peer
        generator_instance = instance_by_member.get(member.id)
        if (
            member_run_reason(
                subscriber_id=generator_instance,
                subscribed=True,
                every_member=managed_branch,
                impacted_ids=impacted_instances,
            )
            is not MemberRunReason.NOT_IMPACTED
        ):
            requested_instances += 1
            log.info(f"Trigger execution of {model.generator_definition.definition_name} for {member.display_label}")
            check_generator_run_model = RunGeneratorAsCheckModel(
                generator_definition=model.generator_definition,
                generator_instance=generator_instance,
                commit=repository.source_commit,
                repository_id=repository.repository_id,
                repository_name=repository.repository_name,
                repository_kind=repository.kind,
                branch_name=model.source_branch,
                query=model.generator_definition.query_name,
                variables=await member.extract(params=model.generator_definition.parameters),
                target_id=member.id,
                target_name=member.display_label,
                validator_id=validator.id,
                proposed_change=model.proposed_change,
            )
            check_generator_run_models.append(check_generator_run_model)

    checks_coroutines = [
        get_workflow().execute_workflow(
            workflow=RUN_GENERATOR_AS_CHECK,
            parameters={"model": check_generator_run_model},
            expected_return=ValidatorConclusion,
            context=context,
        )
        for check_generator_run_model in check_generator_run_models
        if check_generator_run_model.generator_definition.execute_in_proposed_change
    ]

    await run_checks_and_update_validator(
        event_service=await get_event_service(),
        checks=checks_coroutines,
        validator=validator,
        context=context,
        proposed_change_id=proposed_change.id,
    )


@flow(name="proposed-changed-pipeline", flow_run_name="Execute proposed changed pipeline")
async def run_proposed_change_pipeline(model: RequestProposedChangePipeline, context: InfrahubContext) -> None:
    if model.retry_failed_only and model.check_type != CheckType.ARTIFACT:
        raise ValidationError("retry_failed_only requires check_type ARTIFACT")
    _validate_artifact_scope(validator_id=model.validator_id, check_ids=model.check_ids)
    if model.validator_id is not None and model.check_type != CheckType.ARTIFACT:
        raise ValidationError("validator_id and check_ids require check_type ARTIFACT")
    # A merge refused after this point checked newer data than this run, so its failure must be kept.
    pipeline_started_at = Timestamp()
    client = get_client()
    client.request_context = context.to_request_context()
    repositories = await _get_proposed_change_repositories(model=model, client=client)

    if model.retry_failed_only:
        await get_workflow().submit_workflow(
            workflow=REQUEST_PROPOSED_CHANGE_REFRESH_ARTIFACTS,
            parameters={
                "model": RequestProposedChangeRefreshArtifacts(
                    proposed_change=model.proposed_change,
                    source_branch=model.source_branch,
                    source_branch_sync_with_git=model.source_branch_sync_with_git,
                    destination_branch=model.destination_branch,
                    branch_diff=ProposedChangeBranchDiff(pipeline_id=model.pipeline_id, repositories=repositories),
                    retry_failed_only=True,
                    validator_id=model.validator_id,
                    check_ids=model.check_ids,
                )
            },
            context=context,
        )
        return

    if model.source_branch_sync_with_git and await _validate_repository_merge_conflicts(
        repositories=repositories, client=client
    ):
        if model.check_type is CheckType.USER:
            get_run_logger().warning("User checks cannot run while a repository has merge conflicts")
            return
        for repo in repositories:
            trigger_repo_checks_model = TriggerRepositoryInternalChecks(
                proposed_change=model.proposed_change,
                repository=repo.repository_id,
                source_branch=repo.source_branch,
                target_branch=repo.destination_branch,
                check_merge_conflicts=(
                    not repo.read_only and repo.internal_status == RepositoryInternalStatus.ACTIVE.value
                ),
            )
            await get_workflow().submit_workflow(
                workflow=GIT_REPOSITORY_INTERNAL_CHECKS_TRIGGER,
                context=context,
                parameters={"model": trigger_repo_checks_model},
            )
        return

    file_diff_populator = RepositoryFileDiffPopulator(differ=GitRepositoryFileDiffer(client=client))
    await file_diff_populator.populate(repositories=repositories)

    database = await get_database()
    async with database.start_session() as dbs:
        destination_branch = await registry.get_branch(db=dbs, branch=model.destination_branch)
        source_branch = await registry.get_branch(db=dbs, branch=model.source_branch)
        component_registry = get_component_registry()
        diff_coordinator = await component_registry.get_component(DiffCoordinator, db=dbs, branch=source_branch)
        diff_coordinator.set_logger(get_run_logger())
        await diff_coordinator.update_branch_diff(
            base_branch=destination_branch, diff_branch=source_branch, proposed_change_id=model.proposed_change
        )

    client = get_client()
    client.request_context = context.to_request_context()

    diff_summary = await client.get_diff_summary(branch=model.source_branch)
    await set_diff_summary_cache(pipeline_id=model.pipeline_id, diff_summary=diff_summary, cache=await get_cache())
    branch_diff = ProposedChangeBranchDiff(pipeline_id=model.pipeline_id, repositories=repositories)

    if model.check_type is CheckType.ARTIFACT:
        request_refresh_artifact_model = RequestProposedChangeRefreshArtifacts(
            proposed_change=model.proposed_change,
            source_branch=model.source_branch,
            source_branch_sync_with_git=model.source_branch_sync_with_git,
            destination_branch=model.destination_branch,
            branch_diff=branch_diff,
            validator_id=model.validator_id,
            check_ids=model.check_ids,
        )
        await get_workflow().submit_workflow(
            workflow=REQUEST_PROPOSED_CHANGE_REFRESH_ARTIFACTS,
            parameters={"model": request_refresh_artifact_model},
            context=context,
        )

    if model.check_type in {CheckType.ALL, CheckType.GENERATOR}:
        model_proposed_change_run_generator = RequestProposedChangeRunGenerators(
            proposed_change=model.proposed_change,
            source_branch=model.source_branch,
            source_branch_sync_with_git=model.source_branch_sync_with_git,
            destination_branch=model.destination_branch,
            branch_diff=branch_diff,
            refresh_artifacts=model.check_type is CheckType.ALL,
            do_repository_checks=model.check_type is CheckType.ALL,
        )
        await get_workflow().submit_workflow(
            workflow=REQUEST_PROPOSED_CHANGE_RUN_GENERATORS,
            context=context,
            parameters={"model": model_proposed_change_run_generator},
        )

    if model.check_type in {CheckType.ALL, CheckType.DATA} and has_node_changes(
        diff_summary=diff_summary, branch=model.source_branch
    ):
        model_proposed_change_data_integrity = RequestProposedChangeDataIntegrity(
            proposed_change=model.proposed_change,
            source_branch=model.source_branch,
            source_branch_sync_with_git=model.source_branch_sync_with_git,
            destination_branch=model.destination_branch,
            branch_diff=branch_diff,
        )
        await get_workflow().submit_workflow(
            workflow=REQUEST_PROPOSED_CHANGE_DATA_INTEGRITY,
            context=context,
            parameters={"model": model_proposed_change_data_integrity},
        )

    if model.check_type in {CheckType.REPOSITORY, CheckType.USER}:
        model_proposed_change_repo_checks = RequestProposedChangeRepositoryChecks(
            proposed_change=model.proposed_change,
            source_branch=model.source_branch,
            source_branch_sync_with_git=model.source_branch_sync_with_git,
            destination_branch=model.destination_branch,
            branch_diff=branch_diff,
            run_internal_checks=model.check_type is CheckType.REPOSITORY,
            run_user_checks=model.check_type is CheckType.USER,
        )
        await get_workflow().submit_workflow(
            workflow=REQUEST_PROPOSED_CHANGE_REPOSITORY_CHECKS,
            context=context,
            parameters={"model": model_proposed_change_repo_checks},
        )

    if model.check_type in {CheckType.ALL, CheckType.SCHEMA} and not has_data_changes(
        diff_summary=diff_summary, branch=model.source_branch
    ):
        # A merge refused for this proposed change records a failure that no later check would replace.
        await _clear_schema_integrity_failure(
            database=database, proposed_change_id=model.proposed_change, recorded_before=pipeline_started_at
        )
    elif model.check_type in {CheckType.ALL, CheckType.SCHEMA}:
        await get_workflow().submit_workflow(
            workflow=REQUEST_PROPOSED_CHANGE_SCHEMA_INTEGRITY,
            context=context,
            parameters={
                "model": RequestProposedChangeSchemaIntegrity(
                    proposed_change=model.proposed_change,
                    source_branch=model.source_branch,
                    source_branch_sync_with_git=model.source_branch_sync_with_git,
                    destination_branch=model.destination_branch,
                    branch_diff=branch_diff,
                )
            },
        )

    if model.check_type in {CheckType.ALL, CheckType.TEST}:
        await get_workflow().submit_workflow(
            workflow=REQUEST_PROPOSED_CHANGE_USER_TESTS,
            context=context,
            parameters={
                "model": RequestProposedChangeUserTests(
                    proposed_change=model.proposed_change,
                    source_branch=model.source_branch,
                    source_branch_sync_with_git=model.source_branch_sync_with_git,
                    destination_branch=model.destination_branch,
                    branch_diff=branch_diff,
                )
            },
        )


@flow(
    name="proposed-changed-refresh-artifacts",
    flow_run_name="Trigger artifacts refresh",
)
async def refresh_artifacts(model: RequestProposedChangeRefreshArtifacts, context: InfrahubContext) -> None:
    _validate_artifact_scope(validator_id=model.validator_id, check_ids=model.check_ids)
    await add_tags(branches=[model.source_branch], nodes=[model.proposed_change])
    log = get_run_logger()

    client = get_client()
    client.request_context = context.to_request_context()

    definition_information = await client.execute_graphql(
        query=GATHER_ARTIFACT_DEFINITIONS,
        branch_name=model.source_branch,
    )
    artifact_definitions = parse_artifact_definitions(
        definitions=definition_information[InfrahubKind.ARTIFACTDEFINITION]["edges"]
    )
    validators: list[CoreArtifactValidator] = []
    if model.validator_id is not None or model.retry_failed_only:
        validators = await client.filters(kind=CoreArtifactValidator, proposed_change__ids=[model.proposed_change])
    if model.validator_id is not None:
        validators = [validator for validator in validators if validator.id == model.validator_id]
        if not validators:
            raise ValidationError("The artifact validator does not belong to this proposed change.")
        definition_ids = {validator.definition.id for validator in validators}
        artifact_definitions = [
            definition for definition in artifact_definitions if definition.definition_id in definition_ids
        ]
        if not artifact_definitions:
            raise ValidationError(
                "The selected artifact definition no longer exists. Refresh the proposed change checks."
            )
    if model.retry_failed_only:
        proposed_change = await client.get(kind=CoreProposedChange, id=model.proposed_change)
        ProposedChangeState(proposed_change.state.value).validate_state_check_run()
        failed_definitions = {
            validator.definition.id for validator in validators if not _validator_passed(validator=validator)
        }
        definitions_by_id = {definition.definition_id: definition for definition in artifact_definitions}
        if failed_definitions - definitions_by_id.keys():
            raise ValidationError("Failed-only retry is unavailable: a failed artifact definition no longer exists.")
        for definition_id in sorted(failed_definitions):
            await get_workflow().submit_workflow(
                REQUEST_ARTIFACT_DEFINITION_CHECK,
                parameters={
                    "model": RequestArtifactDefinitionCheck(
                        artifact_definition=definitions_by_id[definition_id],
                        branch_diff=model.branch_diff,
                        proposed_change=model.proposed_change,
                        source_branch=model.source_branch,
                        source_branch_sync_with_git=model.source_branch_sync_with_git,
                        destination_branch=model.destination_branch,
                        retry_failed_only=True,
                        validator_id=model.validator_id,
                        check_ids=model.check_ids,
                    )
                },
                context=context,
            )
        return
    diff_summary = await get_diff_summary_cache(pipeline_id=model.branch_diff.pipeline_id)
    definition_selector = DefinitionChangeSelector(
        diff_summary=diff_summary,
        branch_diff=model.branch_diff,
        schema_expander=SchemaProfileExpander(schema_manager=registry.schema),
        branch=model.source_branch,
    )

    for artifact_definition in artifact_definitions:
        query_kinds = InfrahubGraphQLQueryAnalyzer(
            query=artifact_definition.query_payload,
            branch=registry.get_branch_from_registry(branch=model.source_branch),
            schema_branch=registry.schema.get_schema_branch(name=model.source_branch),
            document=cached_parse(artifact_definition.query_payload),
        ).query_report.impacted_models
        definition_selection = definition_selector.select(definition=artifact_definition, query_kinds=set(query_kinds))
        for trigger in definition_selection.reasons:
            log.info(trigger.detail)

        if definition_selection.selected:
            log.info(f"Trigger processing of {artifact_definition.definition_name}")
            request_artifacts_definitions_model = RequestArtifactDefinitionCheck(
                artifact_definition=artifact_definition,
                branch_diff=model.branch_diff,
                validator_id=model.validator_id,
                check_ids=model.check_ids,
                proposed_change=model.proposed_change,
                source_branch=model.source_branch,
                source_branch_sync_with_git=model.source_branch_sync_with_git,
                destination_branch=model.destination_branch,
            )

            await get_workflow().submit_workflow(
                REQUEST_ARTIFACT_DEFINITION_CHECK,
                parameters={"model": request_artifacts_definitions_model},
                context=context,
            )


DESTINATION_ALLREPOSITORIES = """
query DestinationBranchRepositories {
  CoreGenericRepository {
    edges {
      node {
        __typename
        id
        name {
          value
        }
        internal_status {
          value
        }
        commit {
          value
        }
      }
    }
  }
}
"""

SOURCE_REPOSITORIES = """
query MyQuery {
  CoreRepository {
    edges {
      node {
        __typename
        id
        name {
          value
        }
        internal_status {
          value
        }
        commit {
          value
        }
      }
    }
  }
}
"""
SOURCE_READONLY_REPOSITORIES = """
query MyQuery {
  CoreReadOnlyRepository {
    edges {
      node {
        __typename
        id
        name {
          value
        }
        internal_status {
          value
        }
        commit {
          value
        }
      }
    }
  }
}
"""


class Repository(BaseModel):
    repository_id: str
    repository_name: str
    read_only: bool
    commit: str
    internal_status: str


def _parse_proposed_change_repositories(
    model: RequestProposedChangePipeline, source: list[dict], destination: list[dict]
) -> list[ProposedChangeRepository]:
    """This function assumes that the repos is a list of the edges.

    The data should come from the queries:
    * DESTINATION_ALLREPOSITORIES
    * SOURCE_REPOSITORIES
    * SOURCE_READONLY_REPOSITORIES
    """
    destination_repos = _parse_repositories(repositories=destination)
    source_repos = _parse_repositories(repositories=source)
    pc_repos: dict[str, ProposedChangeRepository] = {}
    for repo in destination_repos:
        if repo.repository_id not in pc_repos:
            pc_repos[repo.repository_id] = ProposedChangeRepository(
                repository_id=repo.repository_id,
                repository_name=repo.repository_name,
                read_only=repo.read_only,
                internal_status=repo.internal_status,
                destination_commit=repo.commit,
                source_branch=model.source_branch,
                destination_branch=model.destination_branch,
            )
        else:
            pc_repos[repo.repository_id].destination_commit = repo.commit

    for repo in source_repos:
        if repo.repository_id not in pc_repos:
            pc_repos[repo.repository_id] = ProposedChangeRepository(
                repository_id=repo.repository_id,
                repository_name=repo.repository_name,
                read_only=repo.read_only,
                internal_status=repo.internal_status,
                source_commit=repo.commit,
                source_branch=model.source_branch,
                destination_branch=model.destination_branch,
            )
        else:
            pc_repos[repo.repository_id].source_commit = repo.commit
            pc_repos[repo.repository_id].internal_status = repo.internal_status

    return list(pc_repos.values())


def _parse_repositories(repositories: list[dict]) -> list[Repository]:
    """This function assumes that the repos is a list of the edges.

    The data should come from the queries:
    * DESTINATION_ALLREPOSITORIES
    * SOURCE_REPOSITORIES
    * SOURCE_READONLY_REPOSITORIES
    """
    return [
        Repository(
            repository_id=repo["node"]["id"],
            repository_name=repo["node"]["name"]["value"],
            read_only=repo["node"]["__typename"] == InfrahubKind.READONLYREPOSITORY,
            commit=repo["node"]["commit"]["value"] or "",
            internal_status=repo["node"]["internal_status"]["value"],
        )
        for repo in repositories
    ]


async def _get_proposed_change_repositories(
    model: RequestProposedChangePipeline, client: InfrahubClient
) -> list[ProposedChangeRepository]:
    destination_all = await client.execute_graphql(
        query=DESTINATION_ALLREPOSITORIES, branch_name=model.destination_branch
    )
    try:
        source_managed = await client.execute_graphql(query=SOURCE_REPOSITORIES, branch_name=model.source_branch)
        source_readonly = await client.execute_graphql(
            query=SOURCE_READONLY_REPOSITORIES, branch_name=model.source_branch
        )
    except URLNotFoundError:
        # If the URL is not found it means that the source branch has been deleted after the proposed change was created
        return []

    destination_all = destination_all[InfrahubKind.GENERICREPOSITORY]["edges"]
    source_all = (
        source_managed[InfrahubKind.REPOSITORY]["edges"] + source_readonly[InfrahubKind.READONLYREPOSITORY]["edges"]
    )

    return _parse_proposed_change_repositories(model=model, source=source_all, destination=destination_all)


@task(
    name="proposed-change-validate-repository-conflicts",
    task_run_name="Validate conflicts on repository",
    cache_policy=NONE,
)
async def _validate_repository_merge_conflicts(
    repositories: list[ProposedChangeRepository], client: InfrahubClient
) -> bool:
    log = get_run_logger()

    conflicts = False
    for repo in repositories:
        if repo.has_diff and not repo.is_staging:
            git_repo = await InfrahubRepository.init(
                id=repo.repository_id,
                name=repo.repository_name,
                client=client,
                infrahub_branch_name=repo.source_branch,
            )
            async with lock.registry.get(name=repo.repository_name, namespace="repository"):
                repo.conflicts = await git_repo.get_conflicts(
                    source_branch=repo.source_branch, dest_branch=repo.destination_branch
                )
                if repo.conflicts:
                    log.info(f"{len(repo.conflicts)} conflict(s) identified on {repo.repository_name}")
                    conflicts = True
                else:
                    log.info(f"no conflict identified for {repo.repository_name}")

    return conflicts
