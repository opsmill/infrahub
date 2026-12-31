from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Request, Response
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
    WithJsonSchema,
    computed_field,
    create_model,
    model_validator,
)
from pydantic import ValidationError as PydanticValidationError
from pydantic_core import InitErrorDetails, PydanticCustomError
from starlette.responses import JSONResponse

from infrahub import __version__, lock
from infrahub.api.dependencies import get_branch_dep, get_context, get_current_user, get_db, get_permission_manager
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
from infrahub.core.schema.update_coordinator import SchemaUpdateCoordinator, WorkflowMigrations
from infrahub.core.schema_change.candidate import SchemaCandidateBuilder  # noqa: TC001
from infrahub.core.schema_change.factory import (
    build_schema_candidate_builder,
    build_schema_change_application_runner,
    build_schema_change_repository,
    build_schema_change_stager,
    build_staged_apply_gate,
    build_staged_schema_change_guard,
    build_staged_schema_provider,
)
from infrahub.core.schema_change.staging.apply_gate import StagedApplyGate  # noqa: TC001
from infrahub.core.schema_change.staging.guard import StagedSchemaChangeGuard  # noqa: TC001
from infrahub.core.schema_change.staging.staged_schema_cache_registry import get_staged_schema_cache
from infrahub.core.schema_change.staging.stager import SchemaChangeStager  # noqa: TC001
from infrahub.core.schema_change.submitted_candidate import build_candidate_from_submitted_schemas
from infrahub.core.schema_change.validation_refusal import ValidationRefusalRenderer
from infrahub.core.validators.models.validate_migration import (
    SchemaValidateMigrationData,
    SchemaValidatorPathResponseData,
)
from infrahub.database import InfrahubDatabase  # noqa: TC001
from infrahub.exceptions import BranchStatusError, SchemaNotValidError, ValidationError
from infrahub.http_caching import ASK_BEFORE_PRIVATE_REUSE, matches_entity_tag
from infrahub.log import get_log_data, get_logger
from infrahub.permissions import define_global_permission_from_branch
from infrahub.schema.export.models import SchemaExportDocument, SchemaExportMode
from infrahub.schema.export.runner import SchemaExportRunner  # noqa: TC001
from infrahub.schema.load_applier import SchemaLoadApplier, SchemaUpdateNotifier
from infrahub.schema.read_schema import build_read_schema, build_read_schema_entity_tag
from infrahub.services import InfrahubServices  # noqa: TC001
from infrahub.tasks.registry import WorkerBranchRegistryReloader
from infrahub.types import ATTRIBUTE_PYTHON_TYPES
from infrahub.workflows.catalogue import SCHEMA_VALIDATE_MIGRATION
from infrahub.workflows.constants import WorkflowPriority

if TYPE_CHECKING:
    from typing import Self

    from infrahub.auth.session import AccountSession
    from infrahub.context import InfrahubContext
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.candidate import SchemaCandidate
    from infrahub.core.schema_change.staging.staged_schema import StagedSchemaProvider
    from infrahub.permissions import PermissionManager
    from infrahub.services.adapters.event import InfrahubEventService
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
    @property
    def schema_updated(self) -> bool:
        """Indicates if the loading of the schema changed the existing schema."""
        return self.hash != self.previous_hash


class SchemaStageResponse(BaseModel):
    schema_change_id: str | None = Field(
        ..., description="The ID of the staged schema change; null when the files change nothing on the branch"
    )
    task_id: str | None = Field(
        ...,
        description=(
            "The ID of the task that calculates the impact; null when the files change nothing, or when the "
            "calculation could not be started, which the impact of the staged schema change then reports"
        ),
    )
    diff: SchemaDiff = Field(..., description="The modifications to the schema that the staged schema change holds")
    warnings: list[SchemaWarning] = Field(
        default_factory=list, description="Warnings encountered while reading the schema files"
    )


@dataclass(frozen=True)
class SubmittedSchemaFiles:
    schemas: list[SchemaRoot]
    """The schema of each file, in the order of the files."""

    warnings: list[SchemaWarning]
    clears: SchemaFieldClears
    """The fields that the files set to null."""

    file_clears: list[SchemaFieldClears]
    """What each file states on its own, in the order of the files."""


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
    file_clears = clears_reader.read_files(payloads=[schema.payload for schema in schemas.schemas])
    return SubmittedSchemaFiles(
        schemas=schema_roots,
        warnings=warnings,
        clears=clears_reader.combine(file_clears=file_clears),
        file_clears=file_clears,
    )


async def get_service(request: Request) -> InfrahubServices:
    return request.app.state.service


def _build_staged_schema_provider(db: InfrahubDatabase, service: InfrahubServices) -> StagedSchemaProvider:
    return build_staged_schema_provider(
        db=db,
        schema_manager=registry.schema,
        lock_registry=lock.registry,
        registry_reloader=WorkerBranchRegistryReloader(db=db),
        default_branch_name=registry.default_branch,
        cache=get_staged_schema_cache(),
        infrahub_cache=service.cache,
        worker_liveness=service.component,
    )


StagedQuery = Annotated[
    bool, Query(description="Describe the schema that the schema change staged on the branch would produce.")
]

# Clients can send the same comma-separated header value over several field lines.
IfNoneMatchValues = Annotated[list[str], WithJsonSchema({"type": "string"})]


async def _read_schema_branch(
    branch: Branch, staged: bool, db: InfrahubDatabase, service: InfrahubServices
) -> SchemaBranch:
    if staged:
        return await _build_staged_schema_provider(db=db, service=service).get(branch=branch)
    return registry.schema.get_schema_branch(name=branch.name)


@router.get(
    "",
    response_model=SchemaReadAPI,
    responses={304: {"description": "The schema still matches an entity tag of the If-None-Match header."}},
)
async def get_schema(
    response: Response,
    branch: Branch = Depends(get_branch_dep),
    namespaces: list[str] | None = Query(default=None),
    staged: StagedQuery = False,
    if_none_match: Annotated[
        IfNoneMatchValues | None, Header(description="Entity tags of the copies of the schema that the client holds.")
    ] = None,
    db: InfrahubDatabase = Depends(get_db),
    service: InfrahubServices = Depends(get_service),
    _: AccountSession = Depends(get_current_user),
) -> SchemaReadAPI | Response:
    log.debug("schema_request", branch=branch.name, staged=staged)
    schema_branch = await _read_schema_branch(branch=branch, staged=staged, db=db, service=service)
    schema_hash = schema_branch.get_hash()

    entity_tag = build_read_schema_entity_tag(
        schema_hash=schema_hash,
        profile_hashes=schema_branch.profiles,
        template_hashes=schema_branch.templates,
        namespaces=namespaces,
        infrahub_version=__version__,
    )
    caching_headers = {"ETag": entity_tag, "Cache-Control": ASK_BEFORE_PRIVATE_REUSE}
    if if_none_match and matches_entity_tag(if_none_match=",".join(if_none_match), entity_tag=entity_tag):
        # The gzip middleware skips empty bodies, but a 304 must carry the same Vary fields as the 200.
        caching_headers["Vary"] = "Accept-Encoding"
        return Response(status_code=304, headers=caching_headers)
    response.headers.update(caching_headers)

    all_schemas = schema_branch.get_schemas_for_namespaces(namespaces=namespaces)
    return SchemaReadAPI(
        main=schema_hash,
        nodes=[
            build_read_schema(
                model=NodeSchemaRead, schema=value, schema_hash=schema_branch.get_stored_hash(schema=value)
            )
            for value in all_schemas
            if isinstance(value, NodeSchema) and value.namespace != "Internal"
        ],
        generics=[
            build_read_schema(
                model=GenericSchemaRead, schema=value, schema_hash=schema_branch.get_stored_hash(schema=value)
            )
            for value in all_schemas
            if isinstance(value, GenericSchema) and value.namespace != "Internal"
        ],
        profiles=[
            build_read_schema(
                model=ProfileSchemaRead, schema=value, schema_hash=schema_branch.get_stored_hash(schema=value)
            )
            for value in all_schemas
            if isinstance(value, ProfileSchema) and value.namespace != "Internal"
        ],
        templates=[
            build_read_schema(
                model=TemplateSchemaRead, schema=value, schema_hash=schema_branch.get_stored_hash(schema=value)
            )
            for value in all_schemas
            if isinstance(value, TemplateSchema) and value.namespace != "Internal"
        ],
        namespaces=schema_branch.get_namespaces(),
    )


@router.get("/summary")
async def get_schema_summary(
    branch: Branch = Depends(get_branch_dep),
    staged: StagedQuery = False,
    db: InfrahubDatabase = Depends(get_db),
    service: InfrahubServices = Depends(get_service),
    _: AccountSession = Depends(get_current_user),
) -> SchemaBranchHash:
    log.debug("schema_summary_request", branch=branch.name, staged=staged)
    schema_branch = await _read_schema_branch(branch=branch, staged=staged, db=db, service=service)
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
    staged: StagedQuery = False,
    db: InfrahubDatabase = Depends(get_db),
    service: InfrahubServices = Depends(get_service),
    _: AccountSession = Depends(get_current_user),
) -> ProfileSchemaRead | NodeSchemaRead | GenericSchemaRead | TemplateSchemaRead:
    log.debug("schema_kind_request", branch=branch.name, staged=staged)

    if staged:
        # The staged schema holds every kind of the branch, so a kind that it lacks is not read from another branch.
        staged_schema = await _build_staged_schema_provider(db=db, service=service).get(branch=branch)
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

    # Use Pydantic's create_model to dynamically create the class, ignore types because fields are Any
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


def _raise_for_schema_write_permission(permission_manager: PermissionManager, branch_name: str) -> None:
    """Raise when the account may not change the schema of the branch.

    Raises:
        PermissionDeniedError: When the account lacks `manage_schema` on the branch, or `edit_default_branch` on the
            default branch or the global branch.

    """
    permission_manager.raise_for_permission(
        permission=define_global_permission_from_branch(
            permission=GlobalPermissions.MANAGE_SCHEMA, branch_name=branch_name
        )
    )
    if branch_name in {GLOBAL_BRANCH_NAME, registry.default_branch}:
        permission_manager.raise_for_permission(
            permission=GlobalPermission(
                action=GlobalPermissions.EDIT_DEFAULT_BRANCH.value, decision=PermissionDecision.ALLOW_DEFAULT.value
            ),
        )


async def get_staged_schema_change_guard(db: InfrahubDatabase = Depends(get_db)) -> StagedSchemaChangeGuard:
    return build_staged_schema_change_guard(db=db)


async def get_branch_status_checker(request: Request, db: InfrahubDatabase = Depends(get_db)) -> BranchStatusChecker:
    service: InfrahubServices = request.app.state.service
    return BranchStatusChecker(db=db, merge_write_blocker=MergeWriteBlocker(cache=service.cache))


@router.post("/load")
async def load_schema(
    request: Request,
    schemas: SchemasLoadAPI,
    db: InfrahubDatabase = Depends(get_db),
    branch: Branch = Depends(get_branch_dep),
    account_session: AccountSession = Depends(get_current_user),
    permission_manager: PermissionManager = Depends(get_permission_manager),
    context: InfrahubContext = Depends(get_context),
    force: bool = Query(
        default=False, description="Load the schema even when a schema change is staged on the branch."
    ),
    staged_change_guard: StagedSchemaChangeGuard = Depends(get_staged_schema_change_guard),
    branch_status_checker: BranchStatusChecker = Depends(get_branch_status_checker),
) -> SchemaUpdate:
    await _refuse_blocked_branch(branch_status_checker=branch_status_checker, branch=branch)

    _raise_for_schema_write_permission(permission_manager=permission_manager, branch_name=branch.name)

    candidate_builder = build_schema_candidate_builder()
    clears_reader = SchemaFieldClearsReader()
    service: InfrahubServices = request.app.state.service
    migration_validator = SchemaMigrationValidator(workflow=service.workflow, renderer=ValidationRefusalRenderer())
    coordinator = SchemaUpdateCoordinator(
        db=db,
        schema_manager=registry.schema,
        rollbacker=GraphRollbacker(db=db),
        migration_runner=SchemaUpdateMigrationRunner(
            executor=MigrationExecutor.WORKFLOW,
            record_store=build_schema_change_repository(db=db),
            workflow=service.workflow,
        ),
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
            file_clears=files.file_clears,
        )
        candidate = submitted.candidate
        result = candidate.validation
        warnings += submitted.id_warnings
        warnings += submitted.rename_warnings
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


async def get_schema_candidate_builder() -> SchemaCandidateBuilder:
    """Build the candidate builder on the event loop, since FastAPI runs a sync dependency in a worker thread."""
    return build_schema_candidate_builder()


async def get_staging_event_service(request: Request) -> InfrahubEventService:
    service: InfrahubServices = request.app.state.service
    return service.event


async def get_staged_apply_gate(request: Request, db: InfrahubDatabase = Depends(get_db)) -> StagedApplyGate:
    service: InfrahubServices = request.app.state.service
    return build_staged_apply_gate(db=db, cache=service.cache, worker_liveness=service.component)


async def get_schema_change_stager(
    request: Request,
    db: InfrahubDatabase = Depends(get_db),
    candidate_builder: SchemaCandidateBuilder = Depends(get_schema_candidate_builder),
    branch_status_checker: BranchStatusChecker = Depends(get_branch_status_checker),
    event_service: InfrahubEventService = Depends(get_staging_event_service),
    apply_gate: StagedApplyGate = Depends(get_staged_apply_gate),
) -> SchemaChangeStager:
    service: InfrahubServices = request.app.state.service
    return build_schema_change_stager(
        db=db,
        lock_registry=lock.registry,
        candidate_builder=candidate_builder,
        schema_manager=registry.schema,
        registry_reloader=WorkerBranchRegistryReloader(db=db),
        branch_status_checker=branch_status_checker,
        default_branch_name=registry.default_branch,
        event_service=event_service,
        workflow=service.workflow,
        apply_gate=apply_gate,
    )


@router.post("/stage", status_code=202)
async def stage_schema(
    schemas: SchemasLoadAPI,
    branch: Branch = Depends(get_branch_dep),
    account_session: AccountSession = Depends(get_current_user),
    permission_manager: PermissionManager = Depends(get_permission_manager),
    context: InfrahubContext = Depends(get_context),
    branch_status_checker: BranchStatusChecker = Depends(get_branch_status_checker),
    stager: SchemaChangeStager = Depends(get_schema_change_stager),
) -> SchemaStageResponse:
    await _refuse_blocked_branch(branch_status_checker=branch_status_checker, branch=branch)

    _raise_for_schema_write_permission(permission_manager=permission_manager, branch_name=branch.name)

    log.info("schema_stage_request", branch=branch.name)
    files = read_submitted_schema_files(schemas=schemas, clears_reader=SchemaFieldClearsReader())
    result = await stager.stage(
        branch_name=branch.name,
        schemas=files.schemas,
        clears=files.clears,
        file_clears=files.file_clears,
        account_id=account_session.account_id,
        context=context,
        request_id=get_log_data().get("request_id", ""),
    )
    return SchemaStageResponse(
        schema_change_id=result.schema_change_id,
        task_id=result.task_id,
        diff=result.diff,
        warnings=[*files.warnings, *result.warnings],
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
        file_clears=files.file_clears,
    )
    candidate = submitted.candidate
    warnings += submitted.id_warnings
    warnings += submitted.rename_warnings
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
