from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub_sdk.batch import InfrahubBatch
from prefect import flow, task
from prefect.cache_policies import NONE
from prefect.logging import get_run_logger
from prefect.utilities.annotations import quote

from infrahub.core.branch import Branch  # noqa: TC001
from infrahub.core.models import SchemaUpdateConstraintInfo
from infrahub.core.path import SchemaPath  # noqa: TC001
from infrahub.core.schema import GenericSchema, NodeSchema
from infrahub.core.validators.aggregated_checker import AggregatedConstraintChecker
from infrahub.core.validators.model import SchemaConstraintValidatorRequest
from infrahub.dependencies.registry import get_component_registry
from infrahub.workers.dependencies import get_database
from infrahub.workflows.utils import add_tags

from .models.validate_migration import SchemaValidateMigrationData, SchemaValidatorPathResponseData

if TYPE_CHECKING:
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase


@flow(name="schema_validate_migrations", flow_run_name="Validate schema migrations", persist_result=True)
async def schema_validate_migrations(message: SchemaValidateMigrationData) -> list[SchemaValidatorPathResponseData]:
    batch = InfrahubBatch(return_exceptions=True)
    log = get_run_logger()
    await add_tags(branches=[message.branch.name])

    if not message.constraints:
        log.info("No constaint to validate")
        return []

    log.info(f"{len(message.constraints)} constraint(s) to validate")
    # NOTE this task is a good candidate to add a progress bar
    for constraint in message.constraints:
        schema = message.schema_branch.get(name=constraint.path.schema_kind, duplicate=False)
        if not isinstance(schema, GenericSchema | NodeSchema):
            continue
        batch.add(
            task=schema_path_validate,
            node=constraint,
            branch=message.branch,
            constraint_name=constraint.constraint_name,
            node_schema=schema,
            schema_path=constraint.path,
            schema_branch=message.schema_branch,
            node_uuids=quote(constraint.node_uuids),
            is_isolated=message.is_isolated,
            database=await get_database(),
        )

    responses: list[SchemaValidatorPathResponseData] = []
    async for constraint, result in batch.execute():
        if isinstance(result, SchemaValidatorPathResponseData):
            responses.append(result)
        elif isinstance(result, Exception) and isinstance(constraint, SchemaUpdateConstraintInfo):
            log.error(
                _describe_failed_validation(constraint_name=constraint.constraint_name, schema_path=constraint.path),
                exc_info=result,
            )
            responses.append(
                SchemaValidatorPathResponseData(
                    error=str(result), constraint_name=constraint.constraint_name, schema_path=constraint.path
                )
            )
        else:
            raise TypeError(f"A schema validation task returned {result!r}, which is neither a response nor an error")
    return responses


def _describe_failed_validation(*, constraint_name: str, schema_path: SchemaPath) -> str:
    return f"The validation of {constraint_name} on {schema_path.get_path()} failed"


@task(
    name="schema-path-validate",
    task_run_name="Validate schema path {constraint_name} in {branch.name}",
    description="Validate if a given migration is compatible with the existing data",
    retries=3,
    cache_policy=NONE,
)
async def schema_path_validate(
    branch: Branch,
    constraint_name: str,
    node_schema: NodeSchema | GenericSchema,
    schema_path: SchemaPath,
    schema_branch: SchemaBranch,
    database: InfrahubDatabase,
    is_isolated: bool,
    node_uuids: list[str] | None = None,
) -> SchemaValidatorPathResponseData:
    async with database.start_session(read_only=True) as db:
        constraint_request = SchemaConstraintValidatorRequest(
            branch=branch,
            constraint_name=constraint_name,
            node_schema=node_schema,
            schema_path=schema_path,
            schema_branch=schema_branch,
            node_uuids=node_uuids,
            is_isolated=is_isolated,
        )

        component_registry = get_component_registry()
        aggregated_constraint_checker = await component_registry.get_component(
            AggregatedConstraintChecker, db=db, branch=branch
        )
        try:
            violations = await aggregated_constraint_checker.run_constraints(constraint_request)
        # A checker can raise any error, and the response reports it so that the validation fails and the task
        # does not, which also means that the task never retries a transient error.
        except Exception as exc:  # noqa: BLE001
            get_run_logger().exception(
                _describe_failed_validation(constraint_name=constraint_name, schema_path=schema_path)
            )
            return SchemaValidatorPathResponseData(
                error=str(exc), constraint_name=constraint_name, schema_path=schema_path
            )

        return SchemaValidatorPathResponseData(
            violations=violations, constraint_name=constraint_name, schema_path=schema_path
        )
