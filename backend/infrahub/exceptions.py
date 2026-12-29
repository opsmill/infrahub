from __future__ import annotations

from enum import StrEnum
from typing import TYPE_CHECKING, Any, assert_never

from infrahub.log import suppress_traceback_in_logs

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from pydantic import JsonValue

    from infrahub.core.path import SchemaPath
    from infrahub.core.schema_change.enums import SchemaOperationSection, SchemaOperationType
    from infrahub.core.schema_change.models import StagedOperationProblem
    from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
    from infrahub.core.timestamp import Timestamp
    from infrahub.git.models import PushRejectionReason
    from infrahub.pools.scope import Division


def _rebuild_error(cls: type[Error], args: tuple[Any, ...], state: Any) -> Error:
    obj = cls.__new__(cls)
    obj.args = args
    # Mirror object.__setstate__: state is a dict of instance attributes, or a
    # (dict_state, slots_state) tuple for subclasses that define __slots__, or None.
    if state is not None:
        dict_state, slots_state = state if isinstance(state, tuple) else (state, None)
        if dict_state:
            obj.__dict__.update(dict_state)
        if slots_state:
            for key, value in slots_state.items():
                setattr(obj, key, value)
    return obj


class Error(Exception):
    HTTP_CODE: int = 500
    DESCRIPTION: str = "Unknown Error"
    message: str = ""
    errors: list | None = None
    error_extensions: list[dict[str, JsonValue]] | None = None
    """Fields added to the REST `extensions` of each entry of `errors`, in the same order."""

    def __reduce__(self) -> tuple[Any, ...]:
        # BaseException.__reduce__ rebuilds via cls(*self.args), dropping any additional required
        # constructor arguments, so subclasses with extra parameters fail to unpickle. Rebuild via
        # __new__ + instance state instead so every subclass round-trips regardless of its
        # __init__ signature. __getstate__ captures both __dict__ and __slots__ state so
        # slotted subclasses round-trip too.
        return (_rebuild_error, (self.__class__, self.args, self.__getstate__()))

    def api_response(self) -> dict[str, Any]:
        """Return error response."""
        if isinstance(self.errors, list):
            return {"data": None, "errors": self.errors}
        return {
            "data": None,
            "errors": [{"message": str(self.message) or self.DESCRIPTION, "extensions": {"code": self.HTTP_CODE}}],
        }


class PropagatedFromWorkerError(Error):
    """Used to re-raise server side an error that happened worker side.

    Note we might want to improve this so we raise the exact same error that happened worker side.
    """

    def __init__(self, http_code: int, message: str) -> None:
        self.HTTP_CODE = http_code
        self.message = message


class RPCError(Error):
    HTTP_CODE: int = 502

    def __init__(self, message: str) -> None:
        self.message = message


class WorkerTimeoutError(Error):
    HTTP_CODE: int = 504
    DESCRIPTION: str = "No worker answered within the allowed time"

    def __init__(self, operation: str, timeout_seconds: float) -> None:
        self.operation = operation
        self.timeout_seconds = timeout_seconds
        self.message = f"No worker answered {operation} within {timeout_seconds:g} seconds"
        super().__init__(self.message)


class InitializationError(Error):
    DESCRIPTION: str = "The application hasn't been initialized properly"


class DatabaseError(Error):
    HTTP_CODE: int = 503
    DESCRIPTION = "Database unavailable"

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(self.message)


class ServiceUnavailableError(Error):
    HTTP_CODE: int = 503
    DESCRIPTION = "Service unavailable"

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(self.message)


class WorkflowOrchestrationError(ServiceUnavailableError):
    """Raised when the task manager cannot start a workflow run or follow it to a final state."""


class LockError(Error):
    pass


class LockWaitTimeoutError(LockError):
    """Raised when a lock taken in exclusive mode is still shared once its wait limit passes."""

    def __init__(self, name: str, wait_seconds: float) -> None:
        self.name = name
        self.wait_seconds = wait_seconds
        self.message = (
            f"The lock {name} was still held in shared mode after {wait_seconds} seconds; "
            "INFRAHUB_CACHE_EXCLUSIVE_LOCK_WAIT_SECS sets this wait limit"
        )
        super().__init__(self.message)


class GraphQLQueryError(Error):
    HTTP_CODE = 502

    def __init__(self, errors: list) -> None:
        self.errors = errors


class RepositoryError(Error):
    def __init__(self, identifier: str, message: str | None = None) -> None:
        self.identifier = identifier
        self.message = message or f"An error occurred with GitRepository '{identifier}'."
        super().__init__(self.message)


class RepositoryConnectionError(RepositoryError):
    def __init__(self, identifier: str, message: str | None = None) -> None:
        super().__init__(
            identifier=identifier,
            message=message
            or f"Unable to clone the repository {identifier}, please check the address and the credential",
        )


class RepositoryTLSError(RepositoryConnectionError):
    """Raised when Git does not accept the certificate of the remote."""

    def __init__(self, identifier: str, message: str | None = None) -> None:
        super().__init__(
            identifier=identifier,
            message=message or f"SSL verification failed for {identifier}, please validate the certificate chain.",
        )


class RepositoryNotFoundError(RepositoryConnectionError):
    """Raised when the remote reports the repository as not found, as a host also does for one the token cannot see."""


class RepositoryCredentialsError(RepositoryError):
    def __init__(self, identifier: str, message: str | None = None, git_output: str | None = None) -> None:
        """`git_output` is the error output of the git command, for a reader that has no traceback to show it."""
        self.git_output = git_output
        super().__init__(
            identifier=identifier,
            message=message or f"Authentication failed for {identifier}, please validate the credentials.",
        )


class RepositoryPermissionError(RepositoryError):
    def __init__(self, identifier: str, message: str | None = None) -> None:
        super().__init__(
            identifier=identifier,
            message=message
            or (
                f"Write access to repository {identifier} was denied. The credentials can read but "
                "not push; grant the token write access to the repository."
            ),
        )


class RepositoryPushRejectedError(RepositoryError):
    """Raised when the remote refuses a pushed ref; ``remote_message`` holds the remote's own ``remote:`` lines."""

    def __init__(self, identifier: str, reason: PushRejectionReason, remote_message: str, message: str) -> None:
        super().__init__(identifier=identifier, message=message)
        self.reason = reason
        self.remote_message = remote_message


class RepositoryInvalidBranchError(RepositoryError):
    def __init__(self, identifier: str, branch_name: str, location: str, message: str | None = None) -> None:
        super().__init__(
            identifier=identifier,
            message=message
            or f"The branch {branch_name} isn't a valid branch for the repository {identifier} at {location}.",
        )


class RepositoryInvalidFileSystemError(RepositoryError):
    def __init__(
        self,
        identifier: str,
        directory: Path,
        message: str | None = None,
    ) -> None:
        super().__init__(
            identifier=identifier,
            message=message or f"Invalid file system for {identifier}, Local directory {directory} missing.",
        )
        self.directory = directory


class RepositoryBrokenLocalCopyError(RepositoryError):
    """Raised when the directories of a local copy exist but the copy cannot be opened."""


class RepositoryConfigurationError(RepositoryError):
    """Raised when repository configuration file is missing or invalid."""

    def __init__(self, identifier: str, message: str | None = None) -> None:
        super().__init__(
            identifier=identifier,
            message=message or "Repository configuration file error.",
        )


class CommitNotFoundError(Error):
    HTTP_CODE: int = 400

    def __init__(self, identifier: str, commit: str, message: str | None = None) -> None:
        self.identifier = identifier
        self.commit = commit
        self.message = message or f"Commit {commit} not found with GitRepository '{identifier}'."
        super().__init__(self.message)


class DataTypeNotFoundError(Error):
    HTTP_CODE: int = 400

    def __init__(self, name: str, message: str | None = None) -> None:
        self.name = name
        self.message = message or f"Unable to find the DataType '{name}'."
        super().__init__(self.message)


class RepositoryFileNotFoundError(Error):
    HTTP_CODE: int = 404

    def __init__(self, repository_name: str, location: str, commit: str, message: str | None = None) -> None:
        self.repository_name = repository_name
        self.location = location
        self.commit = commit
        self.message = message or f"Unable to find the file at '{repository_name}::{commit}::{location}'."
        super().__init__(self.message)


class FileOutOfRepositoryError(Error):
    HTTP_CODE: int = 403

    def __init__(self, repository_name: str, location: str, commit: str, message: str | None = None) -> None:
        self.repository_name = repository_name
        self.location = location
        self.commit = commit
        self.message = message or f"File not in repository '{repository_name}::{commit}::{location}'."
        super().__init__(self.message)


class TransformError(Error):
    def __init__(self, repository_name: str, location: str, commit: str, message: str | None = None) -> None:
        self.repository_name = repository_name
        self.location = location
        self.commit = commit
        self.message = (
            message or f"An error occurred with the transform function at '{repository_name}::{commit}::{location}'."
        )
        super().__init__(self.message)


class CheckError(Error):
    def __init__(
        self, repository_name: str, location: str, class_name: str, commit: str, message: str | None = None
    ) -> None:
        self.repository_name = repository_name
        self.location = location
        self.commit = commit
        self.class_name = class_name
        self.message = (
            message
            or f"An error occurred with the check function at '{repository_name}::{commit}::{location}::{class_name}'."
        )
        super().__init__(self.message)


class TransformNotFoundError(TransformError):
    def __init__(self, repository_name: str, location: str, commit: str, message: str | None = None) -> None:
        self.message = (
            message or f"Unable to locate the transform function at '{repository_name}::{commit}::{location}'."
        )
        super().__init__(repository_name, location, commit, self.message)


class BranchNotFoundError(Error):
    HTTP_CODE: int = 400

    def __init__(self, identifier: str, message: str | None = None) -> None:
        self.identifier = identifier
        self.message = message or f"Branch: {identifier} not found."
        super().__init__(self.message)


class NodeNotFoundError(Error):
    HTTP_CODE: int = 404

    def __init__(
        self, node_type: str, identifier: str, branch_name: str | None = None, message: str | None = None
    ) -> None:
        self.node_type = node_type
        self.identifier = identifier
        self.branch_name = branch_name
        self.message = message or f"Unable to find the node {identifier} / {node_type} in the database."
        super().__init__(self.message)

    def __str__(self) -> str:
        return f"""
        {self.message}
        {self.branch_name} | {self.node_type} | {self.identifier}
        """


class ResourceNotFoundError(Error):
    HTTP_CODE: int = 404

    def __init__(self, message: str | None = None) -> None:
        self.message = message or "The requested resource was not found"
        super().__init__(self.message)


class ResourceMultipleFoundError(Error):
    HTTP_CODE: int = 500

    def __init__(self, message: str | None = None) -> None:
        self.message = message or "Multiple matching resources were found"
        super().__init__(self.message)


class AuthorizationError(Error):
    HTTP_CODE: int = 401
    message: str = "Access to the requested resource was denied"

    def __init__(self, message: str | None = None) -> None:
        self.message = message or self.message
        super().__init__(self.message)


class ForwardableError(Error):
    """Base class for exceptions that can be forwarded to log forwarding destinations."""

    log_forwarded: bool = False


class PermissionDeniedError(ForwardableError):
    HTTP_CODE: int = 403
    message: str = "The requested operation was not authorized"

    def __init__(self, message: str | None = None) -> None:
        self.message = message or self.message
        super().__init__(self.message)


class ProcessingError(Error):
    HTTP_CODE: int = 400
    message: str = "Unable to process the request"

    def __init__(self, message: str | None = None) -> None:
        self.message = message or self.message
        super().__init__(self.message)


class ProfileRefreshError(Error):
    def __init__(self, node_ids: list[str]) -> None:
        self.node_ids = node_ids
        self.message = f"The profile refresh failed for {len(node_ids)} node(s): {', '.join(node_ids)}"
        super().__init__(self.message)


class PoolExhaustedError(Error):
    HTTP_CODE: int = 409
    message: str = "No more resources available in the pool"

    def __init__(self, message: str | None = None) -> None:
        self.message = message or self.message
        super().__init__(self.message)


class DivisionExhaustedError(PoolExhaustedError):
    """Raised when one division of a scoped pool has no free number left; `space_size` is None for unbounded ranges."""

    def __init__(self, message: str, division: Division, space_size: int | None) -> None:
        self.division = division
        self.space_size = space_size
        super().__init__(message)


class SchemaNamespaceNotFoundError(Error):
    HTTP_CODE: int = 404

    def __init__(self, namespace_messages: dict[str, str]) -> None:
        self.errors = list(namespace_messages.values())
        self.error_extensions = [{"namespace": namespace} for namespace in namespace_messages]
        self.message = "; ".join(self.errors)
        super().__init__(self.message)


class SchemaNotValidError(Error):
    HTTP_CODE = 422

    def __init__(self, message: str) -> None:
        self.message = message


class SchemaNotFoundError(Error):
    HTTP_CODE: int = 422

    def __init__(self, branch_name: str, identifier: str, message: str | None = None) -> None:
        self.branch_name = branch_name
        self.identifier = identifier
        self.message = message or f"Unable to find the schema {identifier} in the database."
        super().__init__(self.message)

    def __str__(self) -> str:
        return f"""
        {self.message}
        {self.branch_name} | {self.identifier}
        """


class SchemaOperationTargetNotFoundError(Error):
    """A schema operation names a kind, attribute or relationship that the schema it applies to does not have."""

    HTTP_CODE: int = 422

    def __init__(
        self,
        *,
        position: int,
        operation_type: SchemaOperationType,
        kind: str,
        section: SchemaOperationSection | None = None,
        element_name: str | None = None,
    ) -> None:
        """Build the error for a missing kind, or for a missing element of a kind when `element_name` is given."""
        self.position = position
        self.operation_type = operation_type
        self.kind = kind
        self.section = section
        self.element_name = element_name
        if section is not None and element_name is not None:
            target = f"'{element_name}' in the {section.value} of the kind {kind}"
        else:
            target = f"the kind {kind}"
        self.message = (
            f"Schema operation {position} ({operation_type.value}) names {target}, which the schema does not have."
        )
        super().__init__(self.message)


class SchemaOperationTargetExistsError(Error):
    """A schema operation adds a kind, attribute or relationship that the schema it applies to already has."""

    HTTP_CODE: int = 422

    def __init__(
        self,
        *,
        position: int,
        operation_type: SchemaOperationType,
        kind: str,
        section: SchemaOperationSection | None = None,
        element_name: str | None = None,
    ) -> None:
        """Build the error for an existing kind, or for an existing element of a kind when `element_name` is given."""
        self.position = position
        self.operation_type = operation_type
        self.kind = kind
        self.section = section
        self.element_name = element_name
        if section is not None and element_name is not None:
            target = f"'{element_name}' to the {section.value} of the kind {kind}"
        else:
            target = f"the kind {kind}"
        self.message = (
            f"Schema operation {position} ({operation_type.value}) adds {target}, which the schema already has."
        )
        super().__init__(self.message)


class SchemaNameReusedError(Error):
    """A schema file frees a kind, or a field name of a kind, and gives it to another in the same load."""

    HTTP_CODE: int = 422

    def __init__(self, *, kind: str, section: SchemaOperationSection | None = None, name: str | None = None) -> None:
        """Build the error for a reused kind, or for a reused field name of a kind when `section` and `name` are given."""
        self.kind = kind
        self.section = section
        self.name = name
        if section is not None and name is not None:
            field_type = section.value.removesuffix("s")
            self.message = (
                f"The schema load frees the {field_type} name '{name}' of the kind {kind} and gives it to another "
                f"{field_type}, which Infrahub cannot apply in one load. Load the changes in separate steps, so that "
                "no load both frees and reuses a name."
            )
        else:
            self.message = (
                f"The schema load frees the kind {kind} and gives it to another kind, which Infrahub cannot apply in "
                "one load. Load the changes in separate steps, so that no load both frees and reuses a kind."
            )
        super().__init__(self.message)


class SchemaAttributeRenameChainError(Error):
    """Attributes of a kind were renamed so that one takes the name that another one had, as in a swap or a chain."""

    HTTP_CODE: int = 422

    def __init__(self, *, kind: str, attributes: Sequence[str]) -> None:
        self.kind = kind
        self.attributes = list(attributes)
        self.message = (
            f"The attributes {', '.join(self.attributes)} of the kind {kind} were renamed so that one of them takes "
            "the name that another one had, which Infrahub cannot apply as one schema change."
        )
        super().__init__(self.message)


class SchemaOperationsRebuildError(Error):
    """The operations built from a schema file do not rebuild the schema of that file laid over the branch schema."""

    # Not a 5XX: clients retry those, and the same input always gives the same result.
    HTTP_CODE: int = 422

    def __init__(self, *, kinds: list[str]) -> None:
        self.kinds = kinds
        self.message = (
            "The schema change cannot be built accurately, so the request was not completed. This is an error in "
            "Infrahub, not in the schema file: the operations built from the file do not rebuild its schema for the "
            f"kinds {', '.join(kinds)}."
        )
        super().__init__(self.message)


class SchemaDerivationError(Error):
    """A reference to a schema value, a record of a value that processing derived, or a path rewrite breaks its rules.

    It is an error in Infrahub, not in the schema, so a schema load does not report it as an invalid schema.
    """

    def __init__(self, *, rule: str) -> None:
        self.message = (
            f"{rule}. This is an error in Infrahub, not in the schema. Report it together with the schema that "
            "was being processed."
        )
        super().__init__(self.message)


class SchemaChangeRecordNotFoundError(Error):
    """The records of a schema change were deleted before the schema update that created them completed."""

    HTTP_CODE: int = 422

    def __init__(self, *, schema_change_id: str) -> None:
        self.schema_change_id = schema_change_id
        self.message = (
            f"The schema change {schema_change_id}, its application or its parent was deleted before the schema update "
            "completed, so the update was rolled back. Deleting the branch deletes its schema changes."
        )
        super().__init__(self.message)


class SchemaChangeStepNotFoundError(Error):
    """A status of a step of a schema application could not be written, because no running application holds the step."""

    def __init__(self, *, step_id: str, status: str) -> None:
        self.step_id = step_id
        self.status = status
        self.message = (
            f"The step {step_id} is not a step of a running application, so its status '{status}' was not written."
        )
        super().__init__(self.message)


class SchemaChangeStepNotRunningError(Error):
    """The migrations of a step of a schema application were stopped, because the step is no longer running."""

    def __init__(self, *, step_id: str) -> None:
        self.step_id = step_id
        self.message = (
            f"The step {step_id} is no longer running or is not stored, so no further migration of the step runs. Its "
            "update ended or was recovered, or its branch was deleted."
        )
        super().__init__(self.message)


class SchemaChangeWithoutOperationError(Error):
    """Schema files change the schema of a branch, but no operation was built from their changes."""

    # Not a 5XX: clients retry those, and the same input always gives the same result.
    HTTP_CODE: int = 422

    def __init__(self, *, branch_name: str) -> None:
        self.branch_name = branch_name
        self.message = (
            f"The schema files change the schema of the branch {branch_name}, but their changes gave no operation, so "
            "nothing was staged. This is an error in Infrahub, not in the schema files: please report it."
        )
        super().__init__(self.message)


class StagedSchemaChangeNotFoundError(Error):
    """A branch holds no staged schema change."""

    HTTP_CODE: int = 404

    def __init__(self, *, branch_name: str, next_step: str | None = None) -> None:
        self.branch_name = branch_name
        self.message = f"No schema change is staged on branch '{branch_name}'."
        if next_step is not None:
            self.message = f"{self.message} {next_step}"
        super().__init__(self.message)


STAGED_SCHEMA_VIEW_NOT_FOUND_NEXT_STEP = (
    "Stage schema files on the branch with POST /api/schema/stage, or read the schema without staged=true."
)


STAGED_SCHEMA_CHANGE_INVALID_NEXT_STEP = (
    "Stage the file again against the current schema of the branch, or discard the staged schema change."
)


class StagedSchemaChangeInvalidError(Error):
    """The schema change staged on a branch no longer fits the schema of the branch, or would produce a schema that is not valid."""

    HTTP_CODE: int = 422

    def __init__(
        self,
        *,
        branch_name: str,
        invalid_operations: Sequence[StagedOperationProblem] = (),
        schema_error: str | None = None,
    ) -> None:
        """Build the error of the operations that no longer fit, or of the schema error.

        Each operation that no longer fits gives one entry of `errors`, whose extensions hold its position, its reason
        and the branch's current value.

        Raises:
            ValueError: When both or neither of `invalid_operations` and `schema_error` are given.

        """
        if bool(invalid_operations) == (schema_error is not None):
            raise ValueError("Give either the invalid operations or the schema error of a staged schema change")
        self.branch_name = branch_name
        self.invalid_operations = tuple(invalid_operations)
        self.schema_error = schema_error
        if schema_error is not None:
            self.message = (
                f"The schema change staged on branch '{branch_name}' would produce a schema that is not valid: "
                f"{schema_error.rstrip('.')}. {STAGED_SCHEMA_CHANGE_INVALID_NEXT_STEP}"
            )
        else:
            problems = [
                f"The operation at position {problem.position} of the schema change staged on branch '{branch_name}' "
                f"no longer fits the schema of the branch ({problem.reason.value})."
                for problem in self.invalid_operations
            ]
            # A client can show each entry of `errors` on its own, so each one says what to do next.
            self.errors = [f"{problem} {STAGED_SCHEMA_CHANGE_INVALID_NEXT_STEP}" for problem in problems]
            self.error_extensions = [
                {"position": problem.position, "reason": problem.reason.value, "current_value": problem.current_value}
                for problem in self.invalid_operations
            ]
            self.message = " ".join([*problems, STAGED_SCHEMA_CHANGE_INVALID_NEXT_STEP])
        super().__init__(self.message)


class StagedSchemaChangeReplacedError(Error):
    """A request named a schema change that is not the one staged on its branch, so it would act on a change its user did not review."""

    HTTP_CODE: int = 409

    def __init__(self, *, branch_name: str, schema_change_id: str) -> None:
        self.branch_name = branch_name
        self.schema_change_id = schema_change_id
        self.message = (
            f"The schema change '{schema_change_id}' is not the one staged on branch '{branch_name}'. "
            "Read the staged schema change of the branch again, and review it before you apply or discard it."
        )
        super().__init__(self.message)


class UnsubmittedImpactState(StrEnum):
    """What became of a waiting impact of a staged schema change after the submission of its calculation raised."""

    FAILED = "failed"
    """The impact was set to failed."""
    NO_LONGER_WAITING = "no_longer_waiting"
    """The impact was not waiting any more, so setting it to failed wrote nothing."""
    LEFT_WAITING = "left_waiting"
    """Setting the impact to failed raised, so it is still waiting."""


def _unsubmitted_impact_state_sentence(impact_state: UnsubmittedImpactState) -> str:
    match impact_state:
        case UnsubmittedImpactState.FAILED:
            return "The impact is marked as failed. Try again later."
        case UnsubmittedImpactState.NO_LONGER_WAITING:
            return (
                "Another request replaced or discarded this impact meanwhile. Query the staged schema change of the "
                "branch to read its current impact."
            )
        case UnsubmittedImpactState.LEFT_WAITING:
            return (
                "The impact still shows as waiting, although no calculation was submitted for it. Recalculate the "
                "impact to replace it."
            )
        case _ as unreachable:
            assert_never(unreachable)


class StagedSchemaChangeReplacedDuringRecalculationError(Error):
    """A staging replaced the schema change staged on a branch while a recalculation of its impact ran, so the recalculation replaced nothing."""

    HTTP_CODE: int = 409

    def __init__(self, *, branch_name: str) -> None:
        self.branch_name = branch_name
        self.message = (
            f"The schema change staged on branch '{branch_name}' was replaced while its impact was being recalculated, "
            "so no impact was recalculated. Recalculate again to recalculate the impact of the schema change staged now."
        )
        super().__init__(self.message)


class StagedImpactNotSubmittedError(Error):
    """The submission of the calculation of a waiting impact of a staged schema change raised."""

    HTTP_CODE: int = 503

    def __init__(self, *, branch_name: str, impact_id: str, impact_state: UnsubmittedImpactState) -> None:
        self.branch_name = branch_name
        self.impact_id = impact_id
        self.impact_state = impact_state
        self.message = (
            f"Could not submit the impact calculation of the schema change staged on the branch '{branch_name}'. "
            f"{_unsubmitted_impact_state_sentence(impact_state=impact_state)}"
        )
        super().__init__(self.message)

    @property
    def is_impact_left_waiting(self) -> bool:
        return self.impact_state is UnsubmittedImpactState.LEFT_WAITING


class QueryError(Error):
    def __init__(self, query: str, params: dict, message: str = "Unable to execute the CYPHER query.") -> None:
        self.query = query
        self.params = params

        self.message = message
        super().__init__(self.message)

    def __str__(self) -> str:
        return f"""
        {self.message}
        {self.query}
        {self.params}
        """


class QueryTimeoutError(Error):
    HTTP_CODE: int = 504

    def __init__(self, message: str = "The query exceeded its execution time budget.") -> None:
        self.message = message
        super().__init__(self.message)


class QueryValidationError(Error):
    HTTP_CODE = 400

    def __init__(self, message: str) -> None:
        self.message = message


class GatewayError(Error):
    HTTP_CODE = 502

    def __init__(self, message: str) -> None:
        self.message = message


class MigrationError(Error):
    # Not a 5XX: clients retry those, and each migration task already retries its own transient failures.
    HTTP_CODE = 422

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


class ValidationError(Error):
    HTTP_CODE = 422

    def __init__(self, input_value: str | dict | list) -> None:
        self.input_value = input_value
        self.message = ""

        if isinstance(input_value, str):
            self.message = input_value
        elif isinstance(input_value, dict):
            self.message = ", ".join([f"{message} at {location}" for location, message in input_value.items()])
        elif isinstance(input_value, list):
            if all(isinstance(item, ValidationError) for item in input_value):
                self.message = ", ".join([validation_error.message for validation_error in input_value])
            if all(isinstance(item, dict) for item in input_value):
                messages = [
                    ", ".join([f"{message} at {location}" for location, message in item.items()])
                    for item in input_value
                ]
                self.message = ", ".join(messages)

        if not self.message:
            raise ValueError("Could not build validation error message")

        super().__init__(self.message)


class RebaseSchemaChangeRecordsError(ValidationError):
    """A rebase could not build the schema changes of its branch from the schema of the branch, or write its records."""

    def __init__(self, reason: str, advice: str | None = None) -> None:
        """Build the error.

        Args:
            reason: What failed, as one or more sentences that hold no message of the database.
            advice: What the user does next; none when another rebase of the branch can succeed.

        """
        super().__init__(reason if advice is None else f"{reason} {advice}")
        self.reason = reason
        self.advice = advice


@suppress_traceback_in_logs
class RebaseRefusedError(ValidationError):
    """A rebase was refused before its first write to the graph, for a reason that the user can clear."""


class RebaseNotEndedError(ValidationError):
    """A rebase that failed or stopped could not be ended, so its branch still accepts no write."""


class StagedSchemaChangeRefusedError(ValidationError):
    """A change to the schema of a branch, or a merge of the branch, was refused because a schema change is staged on it."""


class StagedSchemaChangeApplyUnfinishedError(ValidationError):
    """A request on the schema change staged on a branch was refused because an apply of it runs, or stopped with its worker."""


@suppress_traceback_in_logs
class StagedSchemaChangeNotAppliedError(ValidationError):
    """The apply of the schema change staged on a branch was refused, or failed, before it changed the schema of the branch."""


class DiffError(Error):
    HTTP_CODE = 400

    def __init__(self, message: str) -> None:
        self.message = message


class UniquenessViolationError(ValidationError):
    """Raised when a node's values collide with an existing node on a uniqueness constraint.

    ``fields`` names the constraint members, which may be relationships as well as attributes.
    """

    def __init__(self, message: str, *, node_kind: str, fields: list[str]) -> None:
        self.node_kind = node_kind
        self.fields = fields
        super().__init__(message)


class HFIDViolatedError(UniquenessViolationError):
    matching_nodes_ids: set[str]

    def __init__(self, message: str, *, node_kind: str, fields: list[str], matching_nodes_ids: set[str]) -> None:
        self.matching_nodes_ids = matching_nodes_ids
        super().__init__(message, node_kind=node_kind, fields=fields)


class DeliveryQueueChangedError(ValidationError):
    """Raised when the pending pushes of a repository changed since the queue version the caller read."""

    def __init__(self, repository_name: str, queue_version: int) -> None:
        super().__init__(
            f"The pending pushes of repository {repository_name} changed since version {queue_version}; "
            "reload and try again."
        )


class NothingPendingError(ValidationError):
    """Raised when a repository has no pending push to act on."""

    def __init__(self, repository_name: str) -> None:
        super().__init__(f"Repository {repository_name} has nothing pending to push.")


class ReimportPendingPushesError(ValidationError):
    """Raised when a reimport of a repository would remove the objects that its pending pushes added."""

    def __init__(self, repository_name: str) -> None:
        super().__init__(
            f"Repository {repository_name} has pending pushes; a reimport now would remove the objects they added. "
            "Retry or abandon the pending pushes first."
        )


class DeliveryPendingError(ValidationError):
    """Raised when a repository with pending pushes or held regeneration would be converted, which would drop them."""

    def __init__(self, repository_name: str, *, regeneration_held: bool = False) -> None:
        if regeneration_held:
            super().__init__(
                f"Repository {repository_name} has a regeneration that waits to be released after a push; wait "
                "for the release, then convert the repository."
            )
            return
        super().__init__(
            f"Repository {repository_name} has pending pushes to its remote; retry or abandon them before you "
            "convert the repository."
        )


class DeliveryStateUnavailableError(ServiceUnavailableError):
    """Raised when the lock of the delivery state of a repository is not acquired in time."""

    def __init__(self, repository_id: str, acquire_seconds: float) -> None:
        self.repository_id = repository_id
        super().__init__(
            message=(
                f"The lock of the delivery state of repository {repository_id} "
                f"was not acquired within {acquire_seconds} seconds; try again."
            )
        )


class DeliveryStateUnreadableError(Error):
    """Raised when a stored value of the delivery state of a repository does not match its model."""

    def __init__(self, repository_name: str, attribute_name: str) -> None:
        self.repository_name = repository_name
        self.attribute_name = attribute_name
        self.message = (
            f"The stored value of {attribute_name} on repository {repository_name} does not match its expected shape."
        )
        super().__init__(self.message)


class DiffRangeValidationError(DiffError): ...


class DiffFromRequiredOnDefaultBranchError(DiffError): ...


class HTTPServerError(Error):
    """Errors raised when communicating with external HTTP servers."""

    HTTP_CODE = 502

    def __init__(self, message: str) -> None:
        self.message = message


class HTTPServerTimeoutError(HTTPServerError):
    HTTP_CODE = 504


class HTTPServerSSLError(HTTPServerError):
    HTTP_CODE = 503


@suppress_traceback_in_logs
class RepositoryNotSynchronizedError(ValidationError):
    """Raised when a branch merge would build on a Git branch whose remote head Infrahub has not imported."""


@suppress_traceback_in_logs
class RepositoryCredentialsRefusedError(ValidationError):
    """Raised when a branch merge is refused because a remote refuses the credentials its Git merge needs."""


@suppress_traceback_in_logs
class MergeRefusedError(ValidationError):
    """Raised when a branch merge is refused before the graph merge for a reason the user can clear."""


class MergeFailedError(Error):
    """Raised when a merge fails after its first write to the default branch."""

    HTTP_CODE: int = 500

    def __init__(self, branch_name: str, reason: str | None = None, advice: str | None = None) -> None:
        """Build the error.

        Args:
            reason: What failed, which the text appends; it must hold no value of a node and no message of the database.
            advice: What the user does next, which ends the text.

        """
        self.reason = reason
        self.message = f"Failed to merge branch '{branch_name}'"
        if reason is not None:
            self.message += f": {reason}"
        if advice is not None:
            self.message = f"{_with_full_stop(self.message)} {advice}"
        super().__init__(self.message)


def _with_full_stop(text: str) -> str:
    return text if text.endswith(".") else f"{text}."


def describe_schema_change(summary: str, version: int | None) -> str:
    if version is None:
        return f"'{summary}'"
    return f"'{summary}' (version {version})"


GRAPH_MERGE_FAILED_REASON = "the merge of the branch's data failed, and the task log of the merge holds its error"
MERGE_DETAILS_NOT_SAVED_ADVICE = "The details could not be saved. Run the pre-merge checks again."


@suppress_traceback_in_logs
class MergeSchemaChangesRefusedError(MergeRefusedError):
    """Raised when the schema changes of a branch refuse its merge before any write to the default branch.

    Its message lists each refusal and each validation that did not pass; it holds no value of a node and no error
    of a validation.
    """


class MergeSchemaStepFailedError(Error):
    """Raised inside a merge when a step of its schema changes, or the write that completes them, fails.

    It is not shown to a user: the merge raises its own error after its rollback, and takes its reason from this
    one. The error that the step raised is the cause of this error.
    """

    def __init__(
        self,
        schema_change_summary: str | None,
        version: int | None,
        failed_part: str,
        schema_path: SchemaPath | None,
        step_timestamps: Sequence[Timestamp],
    ) -> None:
        """Build the error.

        Args:
            schema_change_summary: The summary of the schema change of the step; none for a failure that belongs to
                no schema change.
            version: The version of that schema change.
            failed_part: What failed, as a phrase such as "the save of the schema" or "the migration
                node.attribute.add"; never the text of an error.
            schema_path: The schema path of the migration that failed.
            step_timestamps: The timestamp of each step that started, which the rollback needs.

        """
        self.schema_change_summary = schema_change_summary
        self.version = version
        self.failed_part = failed_part
        self.schema_path = schema_path
        self.step_timestamps = tuple(step_timestamps)
        if schema_change_summary is None:
            self.message = f"{failed_part} failed"
        else:
            schema_change = describe_schema_change(summary=schema_change_summary, version=version)
            self.message = f"the schema change {schema_change} failed in {failed_part}"
            if schema_path is not None:
                self.message += f" on {schema_path.get_path()}"
        super().__init__(self.message)


class MergeFinalCheckFailedError(Error):
    """Raised inside a merge or a rebase when the check that follows its last step does not pass.

    It is not shown to a user: the operation raises its own error after its rollback, and takes its reason from this
    one.
    """

    def __init__(
        self,
        outcomes: Sequence[ValidationOutcome],
        differing_kinds: Sequence[str],
        step_timestamps: Sequence[Timestamp],
    ) -> None:
        """Build the error.

        Args:
            outcomes: The validations that did not pass; empty when the check runs none.
            differing_kinds: The kinds whose stored schema is not the planned one; empty when the check compares none.
            step_timestamps: The timestamp of each step that started, which the rollback needs.

        """
        self.outcomes = tuple(outcomes)
        self.differing_kinds = tuple(differing_kinds)
        self.step_timestamps = tuple(step_timestamps)
        failures = [outcome.describe(operations=()) for outcome in self.outcomes]
        if self.differing_kinds:
            kinds = ", ".join(f"'{kind}'" for kind in self.differing_kinds)
            failures.append(f"The stored schema differs from the planned schema for: {kinds}.")
        self.message = "the final check failed. " + " ".join(failures)
        super().__init__(self.message)


@suppress_traceback_in_logs
class MergeConstraintsViolatedError(ValidationError):
    """Raised when merging a branch would violate a schema/data constraint on the destination."""

    def __init__(self, *, result_stored: bool) -> None:
        advice = (
            "See the pre-merge results on the source branch for details you have permission to view."
            if result_stored
            else MERGE_DETAILS_NOT_SAVED_ADVICE
        )
        super().__init__(f"Cannot merge because data constraints failed. {advice}")


@suppress_traceback_in_logs
class MergeConflictsUnresolvedError(ValidationError):
    """Raised when a branch cannot be merged because conflicts with the destination are unresolved."""

    def __init__(self, conflict_paths: list[str], branch_name: str) -> None:
        self.conflict_paths = conflict_paths
        self.branch_name = branch_name
        super().__init__(
            f"Unable to merge the branch '{branch_name}', conflict resolution missing: {', '.join(conflict_paths)}"
        )


@suppress_traceback_in_logs
class MergeRepositoryImportError(ValidationError):
    """Raised when a branch cannot be merged because the objects a repository registered on it may not match it."""

    def __init__(
        self,
        failed_repositories: list[str],
        incomplete_repositories: list[str],
        ref_missing_repositories: dict[str, str | None],
    ) -> None:
        """`ref_missing_repositories` maps each repository name to the ref it tracks, or None when it is not known.

        Raises:
            ValueError: When no repository is given.

        """
        if not failed_repositories and not incomplete_repositories and not ref_missing_repositories:
            raise ValueError(
                "A repository import refusal needs at least one failed, incomplete or ref-missing repository"
            )
        self.failed_repositories = failed_repositories
        self.incomplete_repositories = incomplete_repositories
        self.ref_missing_repositories = ref_missing_repositories

        reasons = ["Cannot merge."]
        if failed_repositories:
            reasons.append(
                f"The last import of {self._name_repositories(failed_repositories)} failed: push a fix, reimport the "
                f"current commit, or set the {self._label(failed_repositories)} to inactive."
            )
        if incomplete_repositories:
            verb = "has" if len(incomplete_repositories) == 1 else "have"
            reasons.append(
                f"{self._label(incomplete_repositories).title()} {self._quote(incomplete_repositories)} {verb} not "
                f"finished importing: wait for the import, or reimport the current commit if it does not finish."
            )
        if ref_missing_repositories:
            names = sorted(ref_missing_repositories)
            verb = "was" if len(names) == 1 else "were"
            tracked_refs = ", ".join(self._name_tracked_ref(name, ref_missing_repositories[name]) for name in names)
            reasons.append(
                f"The tracked {tracked_refs} {verb} missing from the remote when last checked: restore the ref or "
                f"edit the ref of the {self._label(names)}, then reimport the current commit."
            )
        super().__init__(" ".join(reasons))

    def _name_tracked_ref(self, repository_name: str, ref: str | None) -> str:
        if ref is None:
            return f"ref of repository '{repository_name}'"
        return f"ref '{ref}' of repository '{repository_name}'"

    def _label(self, names: list[str]) -> str:
        return "repository" if len(names) == 1 else "repositories"

    def _quote(self, names: list[str]) -> str:
        return ", ".join(f"'{name}'" for name in names)

    def _name_repositories(self, names: list[str]) -> str:
        return f"{self._label(names)} {self._quote(names)}"


class BranchStatusError(Error):
    HTTP_CODE: int = 400

    def __init__(self, identifier: str, message: str) -> None:
        self.identifier = identifier
        self.message = message
        super().__init__(self.message)


class BranchAlreadyMergedError(BranchStatusError): ...


class BranchNeedsRebaseError(BranchStatusError): ...


class MergeInProgressError(BranchStatusError):
    """Write rejected because a merge is in progress on `merging_branch`."""

    HTTP_CODE: int = 423

    def __init__(self, identifier: str, message: str, merging_branch: str) -> None:
        self.merging_branch = merging_branch
        super().__init__(identifier=identifier, message=message)


class MergeRecoveryRequiredError(BranchStatusError):
    """Write rejected because a failed merge needs operator recovery.

    `merging_branch` is the source branch that was being merged (the one whose merge died);
    `identifier` is the branch the rejected write targeted (the source branch itself or the
    default branch).

    Deliberately a sibling of MergeInProgressError, not a subclass: an in-progress merge is
    transient and retryable, while this indicates recovery is required.
    """

    HTTP_CODE: int = 423

    def __init__(self, identifier: str, message: str, merging_branch: str) -> None:
        self.merging_branch = merging_branch
        super().__init__(identifier=identifier, message=message)


class EnterpriseRequiredError(Error):
    """Raised when a community deployment invokes an Enterprise-gated feature.

    The `feature` attribute carries the stable, snake_case feature identifier (e.g. `"ldap_auth"`).
    """

    HTTP_CODE: int = 403
    DESCRIPTION: str = "This feature requires the Infrahub Enterprise edition."

    def __init__(self, feature: str, message: str | None = None) -> None:
        self.feature = feature
        self.message = message or self.DESCRIPTION
        super().__init__(self.message)


class LDAPAuthenticationError(Error):
    """Generic LDAP authentication failure.

    Raised for wrong password, unknown user, disabled account, and any other
    bind/search failure that should appear to the end user as a generic
    credential failure. Never discloses the underlying cause.
    """

    HTTP_CODE: int = 401
    message: str = "Authentication failed."


class LDAPLookupError(LDAPAuthenticationError):
    """LDAP user search returned multiple entries or a referral."""


class LDAPDirectoryUnavailableError(Error):
    """All configured LDAP servers timed out or refused the connection."""

    HTTP_CODE: int = 502
    message: str = "The LDAP directory is currently unavailable. Try again later."

    def __init__(self, message: str | None = None) -> None:
        self.message = message or self.message
        super().__init__(self.message)


class LDAPCollisionError(Error):
    """LDAP login attempted for a username that exists as a local-only account."""

    HTTP_CODE: int = 409
    DESCRIPTION: str = (
        "An account already exists for this username and is not attributed to LDAP. Contact your administrator."
    )

    def __init__(self, account_name: str, message: str | None = None) -> None:
        self.account_name = account_name
        self.message = message or self.DESCRIPTION
        super().__init__(self.message)


class ArtifactChecksumMismatchError(Error):
    """The stored file of an artifact does not match the checksum recorded for it, so it must not be served."""

    HTTP_CODE: int = 409

    def __init__(self, storage_id: str) -> None:
        self.storage_id = storage_id
        self.message = (
            f"The stored file of this artifact ({storage_id}) does not match its checksum, so it was not served. "
            "It may have been modified outside of Infrahub. Regenerate the artifact to restore it."
        )
        super().__init__(self.message)


class ArtifactChecksumMissingError(Error):
    """An artifact records no checksum for its stored file, so the file cannot be checked and must not be served."""

    HTTP_CODE: int = 409

    def __init__(self, storage_id: str) -> None:
        self.storage_id = storage_id
        self.message = (
            f"This artifact has no recorded checksum to check its stored file ({storage_id}) against, "
            "so it was not served. Regenerate the artifact to restore it."
        )
        super().__init__(self.message)


class StorageIntegrityError(Error):
    """A stored object failed its integrity check and must not be served."""

    HTTP_CODE: int = 409
    DESCRIPTION: str = "The stored content failed its integrity check and was not served."

    def __init__(self, identifier: str, reason: str) -> None:
        self.identifier = identifier
        self.reason = reason
        self.message = f"The stored content {identifier} failed its integrity check and was not served."
        super().__init__(self.message)


class StorageEncryptionError(Error):
    """Storage encryption is misconfigured."""

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(self.message)
