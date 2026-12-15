from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, Query, Request
from infrahub_sdk.schema.generated.read import (
    GenericSchemaRead,
    NodeSchemaRead,
    ProfileSchemaRead,
    TemplateSchemaRead,
)
from infrahub_sdk.schema.generated.write import InfrahubSchemaWrite
from infrahub_sdk.schema.validate import validate_schema as validate_write_schema
from pydantic import (
    BaseModel,
    Field,
    PrivateAttr,
    ValidatorFunctionWrapHandler,
    computed_field,
    create_model,
    model_validator,
)
from pydantic import ValidationError as PydanticValidationError
from pydantic_core import InitErrorDetails, PydanticCustomError
from starlette.responses import JSONResponse

from infrahub import lock
from infrahub.api.dependencies import get_branch_dep, get_context, get_current_user, get_db, get_permission_manager
from infrahub.api.exceptions import SchemaNotValidError
from infrahub.branch.status_checker import BranchStatusChecker
from infrahub.core import registry
from infrahub.core.account import GlobalPermission
from infrahub.core.branch import Branch
from infrahub.core.constants import GLOBAL_BRANCH_NAME, GlobalPermissions, PermissionDecision
from infrahub.core.merge.write_blocker import MergeWriteBlocker
from infrahub.core.models import (  # noqa: TC001
    SchemaBranchHash,
    SchemaDiff,
)
from infrahub.core.rollback import GraphRollbacker
from infrahub.core.schema import (
    GenericSchema,
    NodeSchema,
    ProfileSchema,
    SchemaRoot,
    SchemaWarning,
    TemplateSchema,
)
from infrahub.core.schema.cleared_fields import SchemaFieldClears, SchemaFieldClearsReader
from infrahub.core.schema.constants import SchemaNamespace  # noqa: TC001
from infrahub.core.schema.migration_runner import MigrationExecutor, SchemaUpdateMigrationRunner
from infrahub.core.schema.read_only_fields import read_only_field_warnings
from infrahub.core.schema.submitted_ids.repository import SchemaElementRepository
from infrahub.core.schema.submitted_ids.resolver import SubmittedSchemaIdResolver
from infrahub.core.schema.update_coordinator import SchemaUpdateCoordinator, WorkflowMigrations
from infrahub.core.schema_change.candidate import SchemaCandidateBuilder  # noqa: TC001
from infrahub.core.schema_change.factory import (
    build_schema_candidate_builder,
    build_schema_change_application_runner,
    build_schema_change_repository,
    build_staged_apply_gate,
    build_staged_impact_calculation_submitter,
    build_staged_schema_change_guard,
    build_staged_schema_provider,
)
from infrahub.core.schema_change.repository import SchemaChangeRepository  # noqa: TC001
from infrahub.core.schema_change.staging.apply_gate import StagedApplyGate  # noqa: TC001
from infrahub.core.schema_change.staging.calculation_submitter import StagedImpactCalculationSubmitter  # noqa: TC001
from infrahub.core.schema_change.staging.guard import StagedSchemaChangeGuard  # noqa: TC001
from infrahub.core.schema_change.staging.staged_schema import StagedSchemaProvider  # noqa: TC001
from infrahub.core.schema_change.staging.staged_schema_cache import StagedSchemaCache  # noqa: TC001
from infrahub.core.schema_change.staging.staged_schema_cache_registry import get_staged_schema_cache
from infrahub.core.schema_change.validation_refusal import ValidationRefusalRenderer
from infrahub.core.timestamp import Timestamp
from infrahub.core.validators.models.validate_migration import (
    SchemaValidateMigrationData,
    SchemaValidatorPathResponseData,
)
from infrahub.database import InfrahubDatabase  # noqa: TC001
from infrahub.events import EventMeta
from infrahub.events.schema_change_action import SchemaChangeStagedEvent
from infrahub.exceptions import BranchStatusError, ValidationError
from infrahub.log import get_log_data, get_logger
from infrahub.permissions import define_global_permission_from_branch
from infrahub.schema.export.models import SchemaExportDocument, SchemaExportMode
from infrahub.schema.export.runner import SchemaExportRunner  # noqa: TC001
from infrahub.schema.load_applier import SchemaLoadApplier, SchemaUpdateNotifier
from infrahub.schema.read_schema import build_read_schema
from infrahub.tasks.registry import reload_branch_registry
from infrahub.types import ATTRIBUTE_PYTHON_TYPES
from infrahub.worker import WORKER_IDENTITY
from infrahub.workflows.catalogue import SCHEMA_VALIDATE_MIGRATION
from infrahub.workflows.constants import WorkflowPriority

if TYPE_CHECKING:
    from collections.abc import Sequence
    from typing import Self

    from infrahub.auth.session import AccountSession
    from infrahub.context import InfrahubContext
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.candidate import SchemaCandidate
    from infrahub.permissions import PermissionManager
    from infrahub.services import InfrahubServices
    from infrahub.services.adapters.workflow import InfrahubWorkflow


log = get_logger()
router = APIRouter(prefix="/schema")


class SchemaReadAPI(BaseModel):
    main: str = Field(description="Main hash for the entire schema")
    nodes: list[NodeSchemaRead] = Field(default_factory=list)
    generics: list[GenericSchemaRead] = Field(default_factory=list)
    profiles: list[ProfileSchemaRead] = Field(default_factory=list)
    templates: list[TemplateSchemaRead] = Field(default_factory=list)
    namespaces: list[SchemaNamespace] = Field(default_factory=list)


class SchemaLoadAPI(InfrahubSchemaWrite):
    _internal_schema: SchemaRoot = PrivateAttr()
    _contract_warnings: list[SchemaWarning] = PrivateAttr(default_factory=list)
    _payload: dict[str, Any] = PrivateAttr(default_factory=dict)

    @model_validator(mode="wrap")
    @classmethod
    def validate_write_contract(cls, data: Any, handler: ValidatorFunctionWrapHandler) -> Self:
        # Wrapped rather than run before validation so the warnings, which are only visible on the
        # raw payload, can be carried on the instance the handler returns.
        result = validate_write_schema(schema=data) if isinstance(data, dict) else None
        # One line error per violation, located on the offending field, so the request-validation
        # response names each field and the value it received.
        if result is not None and not result.valid:
            raise PydanticValidationError.from_exception_data(
                title=cls.__name__,
                line_errors=[
                    InitErrorDetails(
                        type=PydanticCustomError("value_error", "{reason}", {"reason": error.reason}),
                        loc=error.loc,
                        input=error.input,
                    )
                    for error in result.errors
                ],
            )

        instance: Self = handler(data)

        if result is not None:
            instance._contract_warnings = read_only_field_warnings(details=result.warnings)
        if isinstance(data, dict):
            instance._payload = data
        return instance

    @model_validator(mode="after")
    def build_internal_schema(self) -> Self:
        # Built here to surface validation errors at construction, without the Infrahub version so
        # that processing, merging and hashing never see it.
        self._internal_schema = SchemaRoot.model_validate(
            self.model_dump(exclude_none=True, exclude={"infrahub_version"})
        )
        return self

    @property
    def internal_schema(self) -> SchemaRoot:
        return self._internal_schema

    @property
    def contract_warnings(self) -> list[SchemaWarning]:
        return self._contract_warnings

    @property
    def payload(self) -> dict[str, Any]:
        """The schema file as submitted, where a null and a missing key are told apart."""
        return self._payload


class SchemasLoadAPI(BaseModel):
    schemas: list[SchemaLoadAPI]


class JSONSchema(BaseModel):
    title: str | None = Field(None, description="Title of the schema")
    description: str | None = Field(None, description="Description of the schema")
    type: str = Field(..., description="Type of the schema element (e.g., 'object', 'array', 'string')")
    properties: dict[str, Any] | None = Field(None, description="Properties of the object if type is 'object'")
    items: dict[str, Any] | list[dict[str, Any]] | None = Field(
        None, description="Items of the array if type is 'array'"
    )
    required: list[str] | None = Field(None, description="List of required properties if type is 'object'")
    schema_spec: str | None = Field(None, alias="$schema", description="Schema version identifier")
    additional_properties: bool | dict[str, Any] | None = Field(
        None, description="Specifies whether additional properties are allowed", alias="additionalProperties"
    )


class SchemaUpdate(BaseModel):
    hash: str = Field(..., description="The new hash for the entire schema")
    previous_hash: str = Field(..., description="The previous hash for the entire schema")
    diff: SchemaDiff = Field(..., description="The modifications to the schema")
    warnings: list[SchemaWarning] = Field(
        default_factory=list, description="Warnings encountered while loading the schema"
    )

    @computed_field
    def schema_updated(self) -> bool:
        """Indicates if the loading of the schema changed the existing schema."""
        return self.hash != self.previous_hash


class SchemaStageResponse(BaseModel):
    schema_change_id: str | None = Field(
        ..., description="The ID of the staged schema change; null when the files change nothing on the branch"
    )
    task_id: str | None = Field(
        ..., description="The ID of the task that calculates the impact; null when the files change nothing"
    )
    diff: SchemaDiff = Field(..., description="The modifications to the schema that the staged schema change holds")
    warnings: list[SchemaWarning] = Field(
        default_factory=list, description="Warnings encountered while reading the schema files"
    )


def _merge_candidate_schemas(schemas: Sequence[SchemaRoot]) -> SchemaRoot:
    """Merge multiple schemas into one suitable to be loaded.

    Raises:
        ValueError: When the provided sequence of schemas is empty.

    """
    if not schemas:
        raise ValueError("Cannot merge an empty list of schemas")

    merged = schemas[0]
    for schema in schemas[1:]:
        merged = merged.merge(schema=schema)

    return merged


def build_candidate_from_schemas(
    *,
    candidate_builder: SchemaCandidateBuilder,
    branch_schema: SchemaBranch,
    default_branch_schema: SchemaBranch,
    schemas: Sequence[SchemaRoot],
    clears: SchemaFieldClears,
) -> SchemaCandidate:
    """Merge the schema files of a request and build their candidate schema over the branch schema.

    Raises:
        SchemaNotValidError: When the files cannot be merged or laid over the branch schema, or when the candidate
            is not a valid update of the branch schema.
        SchemaNotFoundError: When a file gives a kind of the branch schema an ID that the branch schema does not hold.
        SchemaOperationsRebuildError: When the operations built from the files cannot be applied, or when the schema
            they build differs from the files laid over the branch schema.

    """
    try:
        candidate = candidate_builder.from_schema_root(
            branch_schema=branch_schema,
            schema_root=_merge_candidate_schemas(schemas=schemas),
            default_branch_schema=default_branch_schema,
            clears=clears,
        )
    except ValueError as exc:
        raise SchemaNotValidError(message=str(exc)) from exc

    if candidate.validation.errors:
        raise SchemaNotValidError(message=", ".join([error.to_string() for error in candidate.validation.errors]))

    return candidate


@dataclass(frozen=True)
class SubmittedSchemaFiles:
    schemas: list[SchemaRoot]
    """The schema of each file, in the order of the files."""

    warnings: list[SchemaWarning]
    clears: SchemaFieldClears
    """The fields that the files set to null."""


def read_submitted_schema_files(
    *, schemas: SchemasLoadAPI, clears_reader: SchemaFieldClearsReader
) -> SubmittedSchemaFiles:
    """Check each schema file of a request on its own, and read its warnings and the fields that it sets to null.

    Raises:
        SchemaNotValidError: When a file uses a reserved name.

    """
    errors: list[str] = []
    warnings: list[SchemaWarning] = []
    schema_roots: list[SchemaRoot] = []
    for schema in schemas.schemas:
        internal_schema = schema.internal_schema
        schema_roots.append(internal_schema)
        errors += internal_schema.validate_reserved_names()
        warnings += internal_schema.gather_warnings()
        warnings += schema.contract_warnings

    if errors:
        raise SchemaNotValidError(message=", ".join(errors))
    clears = clears_reader.read(payloads=[schema.payload for schema in schemas.schemas])
    return SubmittedSchemaFiles(schemas=schema_roots, warnings=warnings, clears=clears)


@dataclass(frozen=True)
class SubmittedSchemaCandidate:
    candidate: SchemaCandidate
    id_warnings: list[SchemaWarning]


async def build_candidate_from_submitted_schemas(
    *,
    db: InfrahubDatabase,
    candidate_builder: SchemaCandidateBuilder,
    branch_schema: SchemaBranch,
    default_branch_schema: SchemaBranch,
    schemas: Sequence[SchemaRoot],
    clears: SchemaFieldClears,
) -> SubmittedSchemaCandidate:
    """Resolve the IDs of the submitted schema files, then build their candidate schema over the branch schema.

    Raises:
        SchemaNotValidError: When a submitted ID refuses the load, or the candidate is not a valid update of the
            branch schema.
        SchemaNotFoundError: When a file gives a kind of the branch schema an ID that the branch schema does not hold.
        SchemaOperationsRebuildError: When the operations built from the files cannot be applied, or when the schema
            they build differs from the files laid over the branch schema.

    """
    resolution = await SubmittedSchemaIdResolver(lookup=SchemaElementRepository(db=db)).resolve(
        branch_schema=branch_schema, schemas=schemas
    )
    if resolution.errors:
        raise SchemaNotValidError(message=", ".join(resolution.errors))

    candidate = build_candidate_from_schemas(
        candidate_builder=candidate_builder,
        branch_schema=branch_schema,
        default_branch_schema=default_branch_schema,
        schemas=resolution.schemas,
        clears=clears,
    )
    return SubmittedSchemaCandidate(candidate=candidate, id_warnings=resolution.warnings)


async def get_staged_schema_provider(db: InfrahubDatabase = Depends(get_db)) -> StagedSchemaProvider:
    return build_staged_schema_provider(
        db=db,
        schema_manager=registry.schema,
        lock_registry=lock.registry,
        registry_reloader=reload_branch_registry,
        default_branch_name=registry.default_branch,
        cache=get_staged_schema_cache(),
    )


_STAGED_QUERY = Query(
    default=False,
    description="Describe the schema that the schema change staged on the branch would produce.",
)


async def _read_schema_branch(
    branch: Branch, staged: bool, staged_schema_provider: StagedSchemaProvider
) -> SchemaBranch:
    if staged:
        return await staged_schema_provider.get(branch=branch)
    return registry.schema.get_schema_branch(name=branch.name)


@router.get("")
async def get_schema(
    branch: Branch = Depends(get_branch_dep),
    namespaces: list[str] | None = Query(default=None),
    staged: bool = _STAGED_QUERY,
    staged_schema_provider: StagedSchemaProvider = Depends(get_staged_schema_provider),
    _: AccountSession = Depends(get_current_user),
) -> SchemaReadAPI:
    log.debug("schema_request", branch=branch.name, staged=staged)
    schema_branch = await _read_schema_branch(
        branch=branch, staged=staged, staged_schema_provider=staged_schema_provider
    )
    all_schemas = schema_branch.get_schemas_for_namespaces(namespaces=namespaces)

    return SchemaReadAPI(
        main=schema_branch.get_hash(),
        nodes=[
            build_read_schema(model=NodeSchemaRead, schema=value)
            for value in all_schemas
            if isinstance(value, NodeSchema) and value.namespace != "Internal"
        ],
        generics=[
            build_read_schema(model=GenericSchemaRead, schema=value)
            for value in all_schemas
            if isinstance(value, GenericSchema) and value.namespace != "Internal"
        ],
        profiles=[
            build_read_schema(model=ProfileSchemaRead, schema=value)
            for value in all_schemas
            if isinstance(value, ProfileSchema) and value.namespace != "Internal"
        ],
        templates=[
            build_read_schema(model=TemplateSchemaRead, schema=value)
            for value in all_schemas
            if isinstance(value, TemplateSchema) and value.namespace != "Internal"
        ],
        namespaces=schema_branch.get_namespaces(),
    )


@router.get("/summary")
async def get_schema_summary(
    branch: Branch = Depends(get_branch_dep),
    staged: bool = _STAGED_QUERY,
    staged_schema_provider: StagedSchemaProvider = Depends(get_staged_schema_provider),
    _: AccountSession = Depends(get_current_user),
) -> SchemaBranchHash:
    log.debug("schema_summary_request", branch=branch.name, staged=staged)
    schema_branch = await _read_schema_branch(
        branch=branch, staged=staged, staged_schema_provider=staged_schema_provider
    )
    return schema_branch.get_hash_full()


async def get_schema_export_runner(request: Request) -> SchemaExportRunner:
    return request.app.state.schema_export_runner


@router.get("/export", response_model_exclude_unset=True)
async def export_schema(
    branch: Branch = Depends(get_branch_dep),
    runner: SchemaExportRunner = Depends(get_schema_export_runner),
    mode: SchemaExportMode = SchemaExportMode.BRIEF,
    namespaces: list[str] | None = Query(default=None),
    _: AccountSession = Depends(get_current_user),
) -> SchemaExportDocument:
    log.debug("schema_export_request", branch=branch.name, mode=mode.value, namespaces=namespaces)
    return await runner.export(branch_name=branch.name, mode=mode, namespaces=namespaces)


@router.get("/{schema_kind}")
async def get_schema_by_kind(
    schema_kind: str,
    branch: Branch = Depends(get_branch_dep),
    staged: bool = _STAGED_QUERY,
    staged_schema_provider: StagedSchemaProvider = Depends(get_staged_schema_provider),
    _: AccountSession = Depends(get_current_user),
) -> ProfileSchemaRead | NodeSchemaRead | GenericSchemaRead | TemplateSchemaRead:
    log.debug("schema_kind_request", branch=branch.name, staged=staged)

    if staged:
        # The staged schema holds every kind of the branch, so a kind that it lacks is not read from another branch.
        staged_schema = await staged_schema_provider.get(branch=branch)
        schema = staged_schema.get(name=schema_kind, duplicate=False)
    else:
        schema = registry.schema.get(name=schema_kind, branch=branch, duplicate=False)

    api_schema: dict[str, type[ProfileSchemaRead | NodeSchemaRead | GenericSchemaRead | TemplateSchemaRead]] = {
        "profile": ProfileSchemaRead,
        "node": NodeSchemaRead,
        "generic": GenericSchemaRead,
        "template": TemplateSchemaRead,
    }
    key = ""

    if isinstance(schema, ProfileSchema):
        key = "profile"
    if isinstance(schema, NodeSchema):
        key = "node"
    if isinstance(schema, GenericSchema):
        key = "generic"
    if isinstance(schema, TemplateSchema):
        key = "template"

    return build_read_schema(model=api_schema[key], schema=schema)


@router.get("/json_schema/{schema_kind}")
async def get_json_schema_by_kind(
    schema_kind: str, branch: Branch = Depends(get_branch_dep), _: AccountSession = Depends(get_current_user)
) -> JSONSchema:
    log.debug("json_schema_kind_request", branch=branch.name)

    fields: dict[str, Any] = {}

    schema = registry.schema.get(name=schema_kind, branch=branch)

    for attr in schema.attributes:
        field_type = ATTRIBUTE_PYTHON_TYPES[attr.kind]

        default_value = attr.default_value if attr.optional else ...
        field_info = Field(default=default_value, description=attr.description)
        if attr.enum or attr.kind == "Dropdown":
            extras: dict[str, Any]
            if attr.kind == "Dropdown" and attr.choices:
                extras = {"enum": [choice.name for choice in attr.choices]}
            else:
                extras = {"enum": attr.enum}
            field_info = Field(default=default_value, description=attr.description, json_schema_extra=extras)
        fields[attr.name] = (field_type, field_info)

    # Use Pydantic's create_model to dynamically create the class, ignore types because fields are Any, and mypy hates that
    json_schema = create_model(schema.name, **fields).model_json_schema()

    json_schema["description"] = schema.description
    json_schema["$schema"] = "http://json-schema.org/draft-07/schema#"

    return json_schema


class SchemaMigrationValidator:
    """Checks the data of a branch against the validations of a schema candidate, and refuses a candidate that fails."""

    def __init__(self, workflow: InfrahubWorkflow, renderer: ValidationRefusalRenderer) -> None:
        self.workflow = workflow
        self.renderer = renderer

    async def validate(self, *, branch: Branch, candidate: SchemaCandidate, context: InfrahubContext) -> None:
        """Run the validations of the candidate on the data of the branch.

        Raises:
            SchemaNotValidError: When a validation fails; the message names the causes of each one.

        """
        constraints = candidate.validation.constraints
        validate_migration_data = SchemaValidateMigrationData(
            branch=branch,
            schema_branch=candidate.schema,
            constraints=constraints,
            is_isolated=True,
        )
        responses = await self.workflow.execute_workflow(
            workflow=SCHEMA_VALIDATE_MIGRATION,
            context=context,
            expected_return=list[SchemaValidatorPathResponseData],
            parameters={"message": validate_migration_data},
            priority=WorkflowPriority.HIGH,
        )
        refusal = self.renderer.render(responses=responses, constraints=constraints, operations=candidate.operations)
        if refusal is not None:
            raise SchemaNotValidError(refusal)


async def _refuse_blocked_branch(branch_status_checker: BranchStatusChecker, branch: Branch) -> None:
    """Raise when the branch status or a merge blocks writes to the branch.

    Raises:
        ValidationError: if the branch does not accept writes.

    """
    try:
        await branch_status_checker.check(branch=branch)
    except BranchStatusError as err:
        raise ValidationError(input_value=str(err)) from err


async def get_staged_schema_change_guard(db: InfrahubDatabase = Depends(get_db)) -> StagedSchemaChangeGuard:
    return build_staged_schema_change_guard(db=db)


@router.post("/load")
async def load_schema(
    request: Request,
    schemas: SchemasLoadAPI,
    db: InfrahubDatabase = Depends(get_db),
    branch: Branch = Depends(get_branch_dep),
    account_session: AccountSession = Depends(get_current_user),
    permission_manager: PermissionManager = Depends(get_permission_manager),
    context: InfrahubContext = Depends(get_context),
    force: bool = Query(default=False, description="Load the schema although a schema change is staged on the branch."),
    staged_change_guard: StagedSchemaChangeGuard = Depends(get_staged_schema_change_guard),
) -> SchemaUpdate:
    branch_status_checker = BranchStatusChecker(
        db=db, merge_write_blocker=MergeWriteBlocker(cache=request.app.state.service.cache)
    )
    await _refuse_blocked_branch(branch_status_checker=branch_status_checker, branch=branch)

    permission_manager.raise_for_permission(
        permission=define_global_permission_from_branch(
            permission=GlobalPermissions.MANAGE_SCHEMA, branch_name=branch.name
        )
    )

    if branch.name in {GLOBAL_BRANCH_NAME, registry.default_branch}:
        permission_manager.raise_for_permission(
            permission=GlobalPermission(
                action=GlobalPermissions.EDIT_DEFAULT_BRANCH.value, decision=PermissionDecision.ALLOW_DEFAULT.value
            ),
        )

    candidate_builder = build_schema_candidate_builder()
    clears_reader = SchemaFieldClearsReader()
    service: InfrahubServices = request.app.state.service
    migration_validator = SchemaMigrationValidator(workflow=service.workflow, renderer=ValidationRefusalRenderer())
    coordinator = SchemaUpdateCoordinator(
        db=db,
        schema_manager=registry.schema,
        rollbacker=GraphRollbacker(db=db),
        migration_runner=SchemaUpdateMigrationRunner(executor=MigrationExecutor.WORKFLOW, workflow=service.workflow),
    )
    runner = build_schema_change_application_runner(
        db=db, executor=coordinator, default_branch_name=registry.default_branch
    )
    log.info("schema_load_request", branch=branch.name)

    files = read_submitted_schema_files(schemas=schemas, clears_reader=clears_reader)
    warnings = list(files.warnings)

    async with lock.registry.global_schema_lock():
        # The branch may have changed while this load waited for the lock, so it is read again and used from here on.
        stored_branch = await Branch.get_by_name(db=db, name=branch.name)
        await _refuse_blocked_branch(branch_status_checker=branch_status_checker, branch=stored_branch)

        branch_schema = registry.schema.get_schema_branch(name=branch.name)
        default_branch_schema = registry.schema.get_schema_branch(name=registry.default_branch)
        original_hash = branch_schema.get_hash()

        submitted = await build_candidate_from_submitted_schemas(
            db=db,
            candidate_builder=candidate_builder,
            branch_schema=branch_schema,
            default_branch_schema=default_branch_schema,
            schemas=files.schemas,
            clears=files.clears,
        )
        candidate = submitted.candidate
        result = candidate.validation
        warnings += submitted.id_warnings
        warnings += candidate.warnings

        if not result.diff.all:
            return SchemaUpdate(hash=original_hash, previous_hash=original_hash, diff=result.diff, warnings=warnings)

        await staged_change_guard.refuse_unless_forced(branch=stored_branch.name, force=force)

        # ----------------------------------------------------------
        # Validate if the new schema is valid with the content of the database
        # ----------------------------------------------------------
        await migration_validator.validate(branch=stored_branch, candidate=candidate, context=context)

        origin_schema = branch_schema.duplicate()

        log.info("Schema has diff, will need to be updated", diff=result.diff.all, branch=branch.name)

        applier = SchemaLoadApplier(
            runner=runner,
            notifier=SchemaUpdateNotifier(
                branch_registry=registry, schema_hash_refresher=service.component, event_service=service.event
            ),
        )
        updated_hash = await applier.apply(
            branch=stored_branch,
            origin_schema=origin_schema,
            candidate=candidate,
            account_id=account_session.account_id,
            context=context,
            request_id=get_log_data().get("request_id", ""),
            # The caller blocks on this request: a priority stamped into the
            # context puts the migration task tree in the interactive lane.
            migrations_run=WorkflowMigrations(context=context.model_copy(update={"priority": WorkflowPriority.HIGH})),
        )

    return SchemaUpdate(hash=updated_hash, previous_hash=original_hash, diff=result.diff, warnings=warnings)


async def get_staged_schemas() -> StagedSchemaCache:
    """Return the staged schema cache on the event loop, since FastAPI runs a sync dependency in a worker thread."""
    return get_staged_schema_cache()


async def get_schema_candidate_builder() -> SchemaCandidateBuilder:
    """Build the candidate builder on the event loop, since FastAPI runs a sync dependency in a worker thread."""
    return build_schema_candidate_builder()


async def get_staged_schema_change_repository(db: InfrahubDatabase = Depends(get_db)) -> SchemaChangeRepository:
    return build_schema_change_repository(db=db)


async def get_staged_impact_calculation_submitter(
    request: Request, db: InfrahubDatabase = Depends(get_db)
) -> StagedImpactCalculationSubmitter:
    return build_staged_impact_calculation_submitter(db=db, workflow=request.app.state.service.workflow)


async def get_staged_apply_gate(request: Request, db: InfrahubDatabase = Depends(get_db)) -> StagedApplyGate:
    service: InfrahubServices = request.app.state.service
    return build_staged_apply_gate(db=db, cache=service.cache, worker_liveness=service.component)


@router.post("/stage", status_code=202)
async def stage_schema(
    request: Request,
    schemas: SchemasLoadAPI,
    db: InfrahubDatabase = Depends(get_db),
    branch: Branch = Depends(get_branch_dep),
    account_session: AccountSession = Depends(get_current_user),
    permission_manager: PermissionManager = Depends(get_permission_manager),
    context: InfrahubContext = Depends(get_context),
    candidate_builder: SchemaCandidateBuilder = Depends(get_schema_candidate_builder),
    repository: SchemaChangeRepository = Depends(get_staged_schema_change_repository),
    submitter: StagedImpactCalculationSubmitter = Depends(get_staged_impact_calculation_submitter),
    apply_gate: StagedApplyGate = Depends(get_staged_apply_gate),
    staged_schemas: StagedSchemaCache = Depends(get_staged_schemas),
) -> SchemaStageResponse:
    service: InfrahubServices = request.app.state.service
    branch_status_checker = BranchStatusChecker(db=db, merge_write_blocker=MergeWriteBlocker(cache=service.cache))
    await _refuse_blocked_branch(branch_status_checker=branch_status_checker, branch=branch)

    permission_manager.raise_for_permission(
        permission=define_global_permission_from_branch(
            permission=GlobalPermissions.MANAGE_SCHEMA, branch_name=branch.name
        )
    )

    if branch.name in {GLOBAL_BRANCH_NAME, registry.default_branch}:
        permission_manager.raise_for_permission(
            permission=GlobalPermission(
                action=GlobalPermissions.EDIT_DEFAULT_BRANCH.value, decision=PermissionDecision.ALLOW_DEFAULT.value
            ),
        )

    clears_reader = SchemaFieldClearsReader()
    log.info("schema_stage_request", branch=branch.name)

    files = read_submitted_schema_files(schemas=schemas, clears_reader=clears_reader)
    warnings = list(files.warnings)
    # An apply holds the schema lock until it ends, and a stopped one never releases it.
    await apply_gate.refuse_unfinished_apply(branch_name=branch.name)

    async with lock.registry.global_schema_lock():
        # The branch may have changed while this request waited for the lock, so it is read again and used from here on.
        stored_branch = await Branch.get_by_name(db=db, name=branch.name)
        await _refuse_blocked_branch(branch_status_checker=branch_status_checker, branch=stored_branch)
        await apply_gate.refuse_unfinished_apply(branch_name=stored_branch.name)

        submitted = await build_candidate_from_submitted_schemas(
            db=db,
            candidate_builder=candidate_builder,
            branch_schema=registry.schema.get_schema_branch(name=branch.name),
            default_branch_schema=registry.schema.get_schema_branch(name=registry.default_branch),
            schemas=files.schemas,
            clears=files.clears,
        )
        candidate = submitted.candidate
        diff = candidate.validation.diff
        warnings += submitted.id_warnings
        warnings += candidate.warnings

        if not diff.all:
            return SchemaStageResponse(schema_change_id=None, task_id=None, diff=diff, warnings=warnings)

        if not candidate.operations:
            # A schema change needs an operation, and staging must not fail because its operations missed a change.
            log.warning(
                "Staging no schema change for files whose changes gave no operation",
                branch=stored_branch.name,
                diff=diff.all,
            )
            return SchemaStageResponse(schema_change_id=None, task_id=None, diff=diff, warnings=warnings)

        staged = await repository.stage_schema_change(
            branch=stored_branch.name,
            operations=candidate.operations,
            at=Timestamp(),
            user_id=account_session.account_id,
        )
        if staged is None:
            await apply_gate.refuse_apply_found_running(branch_name=stored_branch.name)

    # This process ignores the message that the event sends to every process.
    staged_schemas.clear(branch=stored_branch.name)
    # The event tells that the schema change is stored, so it is sent whether or not the calculation then starts.
    await service.event.send(
        event=SchemaChangeStagedEvent(
            branch_name=stored_branch.name,
            schema_change_id=staged.schema_change_id,
            meta=EventMeta(
                initiator_id=WORKER_IDENTITY,
                request_id=get_log_data().get("request_id", ""),
                account_id=account_session.account_id,
                branch=stored_branch,
                context=context.to_event_context(),
            ),
        )
    )
    workflow = await submitter.submit(branch_name=stored_branch.name, impact_id=staged.impact_id, context=context)
    return SchemaStageResponse(
        schema_change_id=staged.schema_change_id, task_id=str(workflow.id), diff=diff, warnings=warnings
    )


@router.post("/check")
async def check_schema(
    request: Request,
    schemas: SchemasLoadAPI,
    db: InfrahubDatabase = Depends(get_db),
    branch: Branch = Depends(get_branch_dep),
    context: InfrahubContext = Depends(get_context),
    _: AccountSession = Depends(get_current_user),
) -> JSONResponse:
    candidate_builder = build_schema_candidate_builder()
    clears_reader = SchemaFieldClearsReader()
    service: InfrahubServices = request.app.state.service
    migration_validator = SchemaMigrationValidator(workflow=service.workflow, renderer=ValidationRefusalRenderer())
    log.info("schema_check_request", branch=branch.name)

    files = read_submitted_schema_files(schemas=schemas, clears_reader=clears_reader)
    warnings = list(files.warnings)

    submitted = await build_candidate_from_submitted_schemas(
        db=db,
        candidate_builder=candidate_builder,
        branch_schema=registry.schema.get_schema_branch(name=branch.name),
        default_branch_schema=registry.schema.get_schema_branch(name=registry.default_branch),
        schemas=files.schemas,
        clears=files.clears,
    )
    candidate = submitted.candidate
    warnings += submitted.id_warnings
    warnings += candidate.warnings

    # ----------------------------------------------------------
    # Validate if the new schema is valid with the content of the database
    # ----------------------------------------------------------
    await migration_validator.validate(branch=branch, candidate=candidate, context=context)

    return JSONResponse(
        status_code=202,
        content={
            "diff": candidate.validation.diff.model_dump(),
            "warnings": [warning.model_dump(mode="json") for warning in warnings],
        },
    )
