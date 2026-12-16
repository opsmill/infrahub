from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub.core.query import Query, QueryType
from infrahub.core.schema_change.cypher_names import CYPHER_NAMES
from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationStatus,
    SchemaChangeApplicationType,
    SchemaChangeMigrationStatus,
    SchemaChangeStatus,
    SchemaChangeStepStatus,
)
from infrahub.core.schema_change.queries.migration import CLOSE_MIGRATION_RECORDS_SUBQUERY, MIGRATION_CLOSING_PARAMS
from infrahub.core.schema_change.queries.staged import DELETE_IMPACT_SUBQUERY

if TYPE_CHECKING:
    from collections.abc import Generator

    from infrahub.core.schema_change.record_serializer import RecordProperties


class SchemaChangeStagedApplyStartQuery(Query):
    """Create the running application of an apply of a staged schema change, with its one running step.

    The step is linked to the schema change and takes its summary. A schema change that is not stored, that is not
    staged on the branch, or that has a running application of an apply gives no row, and then nothing is created.
    """

    name = "schema-change-staged-apply-start"
    type = QueryType.WRITE
    insert_return = False
    raise_error_if_empty = False

    def __init__(
        self,
        schema_change_id: str,
        branch_name: str,
        application_properties: RecordProperties,
        step_properties: RecordProperties,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.params["schema_change_id"] = schema_change_id
        self.params["branch_name"] = branch_name
        self.params["staged_status"] = SchemaChangeStatus.STAGED.value
        self.params["apply_type"] = SchemaChangeApplicationType.APPLY.value
        self.params["running_application_status"] = SchemaChangeApplicationStatus.RUNNING.value
        self.params["application"] = application_properties
        self.params["step"] = step_properties
        # The schema change is matched again after its lock, because only a new match reads the status and the steps
        # that the statement before this one committed.
        query = (
            """
        MATCH (candidate:%(schema_change_label)s {uuid: $schema_change_id})
        SET candidate._write_lock = true
        REMOVE candidate._write_lock
        WITH candidate.uuid AS locked_id
        MATCH (schema_change:%(schema_change_label)s {uuid: locked_id})
        WHERE schema_change.status = $staged_status
        AND schema_change.branch = $branch_name
        AND NOT EXISTS {
            MATCH (schema_change)-[:%(schema_change_has_step)s]->(:%(step_label)s)
                <-[:%(application_has_step)s]-(running_apply:%(application_label)s)
            WHERE running_apply.application_type = $apply_type
            AND running_apply.status = $running_application_status
        }
        CREATE (application:%(application_label)s $application)
        CREATE (step:%(step_label)s $step)
        SET step.summary = schema_change.summary
        CREATE (schema_change)-[:%(schema_change_has_step)s]->(step)
        CREATE (application)-[:%(application_has_step)s]->(step)
        RETURN schema_change.uuid AS schema_change_id
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["schema_change_id"]

    def get_data(self) -> bool:
        """Return whether the application and its step were created."""
        return self.get_result() is not None


_LOCKED_RUNNING_APPLY_MATCH = (
    """
        MATCH (:%(application_label)s {uuid: $application_id})-[:%(application_has_step)s]->(:%(step_label)s)
            <-[:%(schema_change_has_step)s]-(candidate:%(schema_change_label)s)
        SET candidate._write_lock = true
        REMOVE candidate._write_lock
        WITH DISTINCT candidate.uuid AS locked_id
        MATCH (schema_change:%(schema_change_label)s {uuid: locked_id})
            -[:%(schema_change_has_step)s]->(step:%(step_label)s)
            <-[:%(application_has_step)s]-(application:%(application_label)s {uuid: $application_id})
        WHERE schema_change.status = $staged_status
        AND application.application_type = $apply_type
        AND application.status = $running_application_status
        """
    % CYPHER_NAMES
)
"""Matches the running application of an apply by `$application_id`, with its step and its staged schema change.

The schema change is written first and matched again, because a statement that changes it or deletes it holds its lock
until it commits, and only a match after that wait reads the statuses then committed.
"""


def _locked_running_apply_params(application_id: str) -> dict[str, str]:
    return {
        "application_id": application_id,
        "staged_status": SchemaChangeStatus.STAGED.value,
        "apply_type": SchemaChangeApplicationType.APPLY.value,
        "running_application_status": SchemaChangeApplicationStatus.RUNNING.value,
    }


class SchemaChangeStagedApplyUpdateStartQuery(Query):
    """Set the timestamp of the step of the running application of an apply of a staged schema change.

    An application that is not stored, or that is not the running application of an apply of a staged schema change,
    gives no row, and then nothing is written.
    """

    name = "schema-change-staged-apply-update-start"
    type = QueryType.WRITE
    insert_return = False
    raise_error_if_empty = False

    def __init__(self, application_id: str, at: str, updated_at: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params.update(_locked_running_apply_params(application_id=application_id))
        self.params["at"] = at
        self.params["updated_at"] = updated_at
        self.add_to_query(_LOCKED_RUNNING_APPLY_MATCH)
        self.add_to_query(
            """
        SET step.at = $at,
            step.updated_at = $updated_at
        RETURN application.uuid AS application_id
            """
        )
        self.return_labels = ["application_id"]

    def get_data(self) -> bool:
        """Return whether the timestamp of the step was set."""
        return self.get_result() is not None


class SchemaChangeStagedApplyMarkAppliedQuery(Query):
    """Set a staged schema change, the step of its running apply and the application to applied, and delete its impact.

    The schema change gets the version, the time and the parent. The impact is deleted with its steps and their
    migration and validation records. An application that is not stored, that is not the running application of an
    apply of a staged schema change, or a parent that is not stored, gives no row, and then nothing is written.
    """

    name = "schema-change-staged-apply-mark-applied"
    type = QueryType.WRITE
    insert_return = False
    raise_error_if_empty = False

    def __init__(
        self,
        application_id: str,
        version: int,
        parent_id: str | None,
        applied_at: str,
        updated_at: str,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.params.update(_locked_running_apply_params(application_id=application_id))
        self.params["parent_id"] = parent_id
        self.params["version"] = version
        self.params["applied_at"] = applied_at
        self.params["updated_at"] = updated_at
        self.params["updated_by"] = self.user_id
        self.params["schema_change_status"] = SchemaChangeStatus.APPLIED.value
        self.params["application_status"] = SchemaChangeApplicationStatus.APPLIED.value
        self.params["step_status"] = SchemaChangeStepStatus.APPLIED.value
        self.add_to_query(_LOCKED_RUNNING_APPLY_MATCH)
        if parent_id is not None:
            self.add_to_query("MATCH (parent:%(schema_change_label)s {uuid: $parent_id})" % CYPHER_NAMES)
        self.add_to_query(DELETE_IMPACT_SUBQUERY)
        self.add_to_query(
            """
        SET schema_change.status = $schema_change_status,
            schema_change.version = $version,
            schema_change.applied_at = $applied_at,
            schema_change.updated_at = $updated_at,
            schema_change.updated_by = $updated_by,
            application.status = $application_status,
            application.updated_at = $updated_at,
            application.updated_by = $updated_by,
            step.status = $step_status,
            step.updated_at = $updated_at
            """
        )
        if parent_id is not None:
            self.add_to_query("CREATE (schema_change)-[:%(has_parent)s]->(parent)" % CYPHER_NAMES)
        self.add_to_query("RETURN application.uuid AS application_id")
        self.return_labels = ["application_id"]

    def get_data(self) -> bool:
        """Return whether the schema change was set to applied."""
        return self.get_result() is not None


class SchemaChangeStagedApplyEndQuery(Query):
    """Set the running application of an apply of a staged schema change to refused or to failed, with the error.

    A refused application has its step set to not reached. A failed one has its step set to failed with the error, and
    the migration records of the step closed: an applied one becomes rolled back, a waiting one cancelled, and a
    running one failed with the error added to its errors. The schema change stays staged. An application that is not
    stored, or that is not the running application of an apply of a staged schema change, gives no row.
    """

    name = "schema-change-staged-apply-end"
    type = QueryType.WRITE
    insert_return = False
    raise_error_if_empty = False

    def __init__(
        self,
        application_id: str,
        status: SchemaChangeApplicationStatus,
        error: str,
        updated_at: str,
        **kwargs: Any,
    ) -> None:
        """Build the query.

        Raises:
            ValueError: When the status is neither refused nor failed.

        """
        super().__init__(**kwargs)
        match status:
            case SchemaChangeApplicationStatus.REFUSED:
                step_status = SchemaChangeStepStatus.NOT_REACHED
            case SchemaChangeApplicationStatus.FAILED:
                step_status = SchemaChangeStepStatus.FAILED
            case _:
                raise ValueError(f"An apply of a staged schema change cannot end with the status {status.value}")
        failed = status == SchemaChangeApplicationStatus.FAILED
        self.params.update(_locked_running_apply_params(application_id=application_id))
        self.params["application_status"] = status.value
        self.params["step_status"] = step_status.value
        self.params["error"] = error
        self.params["updated_at"] = updated_at
        self.params["updated_by"] = self.user_id
        self.add_to_query(_LOCKED_RUNNING_APPLY_MATCH)
        self.add_to_query(
            """
        SET application.status = $application_status,
            application.error = $error,
            application.updated_at = $updated_at,
            application.updated_by = $updated_by,
            step.status = $step_status,
            step.updated_at = $updated_at
            """
        )
        if failed:
            self.params.update(MIGRATION_CLOSING_PARAMS)
            self.add_to_query("SET step.error = $error")
            self.add_to_query("WITH application, step")
            self.add_to_query(CLOSE_MIGRATION_RECORDS_SUBQUERY)
        self.add_to_query("RETURN application.uuid AS application_id")
        self.return_labels = ["application_id"]

    def get_data(self) -> bool:
        """Return whether the application was set to the status."""
        return self.get_result() is not None


class SchemaChangeStoppedApplyStepFailQuery(Query):
    """Set the step of the running application of an apply to failed with the error, unless a migration record of the step is running.

    With `fail_running_migrations`, a running migration record does not stop the write: the step and each running
    record are set to failed, with the error added to the errors of the record. The application stays running, so a
    recovery that stops before it ends the application finds the apply again. An application that is not stored, or
    that is not the running application of an apply of a staged schema change, gives no row, and then nothing is
    written.
    """

    name = "schema-change-stopped-apply-step-fail"
    type = QueryType.WRITE
    insert_return = False
    raise_error_if_empty = False

    def __init__(
        self, application_id: str, error: str, updated_at: str, fail_running_migrations: bool, **kwargs: Any
    ) -> None:
        super().__init__(**kwargs)
        self.params.update(_locked_running_apply_params(application_id=application_id))
        self.params["error"] = error
        self.params["updated_at"] = updated_at
        self.params["fail_running_migrations"] = fail_running_migrations
        self.params["failed_step_status"] = SchemaChangeStepStatus.FAILED.value
        self.params["running_migration_status"] = SchemaChangeMigrationStatus.RUNNING.value
        self.params["failed_migration_status"] = SchemaChangeMigrationStatus.FAILED.value
        self.add_to_query(_LOCKED_RUNNING_APPLY_MATCH)
        # A migration sets its record to running under the lock of the step, while the step is running, so the records
        # are read once this statement holds that lock.
        self.add_to_query(
            """
        SET step._write_lock = true
        REMOVE step._write_lock
        WITH application, step, EXISTS {
            MATCH (step)-[:%(step_has_migration)s]->(record:%(migration_label)s)
            WHERE record.status = $running_migration_status
        } AS has_running_migration
        CALL (step, has_running_migration) {
            WITH * WHERE NOT has_running_migration OR $fail_running_migrations
            SET step.status = $failed_step_status,
                step.error = $error,
                step.updated_at = $updated_at
            WITH step
            MATCH (step)-[:%(step_has_migration)s]->(record:%(migration_label)s)
            WHERE record.status = $running_migration_status
            SET record.status = $failed_migration_status,
                record.errors = coalesce(record.errors, []) + $error,
                record.updated_at = $updated_at
        }
        RETURN application.uuid AS application_id, has_running_migration
            """
            % CYPHER_NAMES
        )
        self.return_labels = ["application_id", "has_running_migration"]

    def get_data(self) -> bool | None:
        """Return whether a migration record of the step was running before the write, or none when the application is not running."""
        result = self.get_result()
        if result is None:
            return None
        return result.get_as_type(label="has_running_migration", return_type=bool)


@dataclass(frozen=True)
class SchemaChangeRunningStagedApplyQueryResult:
    branch: str
    schema_change_id: str
    application_id: str
    step_id: str
    started_at: str
    at: str
    branch_schema_changed_at: str | None
    has_running_migration: bool


class SchemaChangeRunningStagedApplyListQuery(Query):
    """Return the running applications of an apply of a staged schema change, of one branch or of every branch.

    Each row holds the start of the application, its step with its time, the time the schema of the branch last changed
    before the apply, and whether a migration record of the step is running. The rows are in the order of
    the branch, then of the application.
    """

    name = "schema-change-running-staged-apply-list"
    type = QueryType.READ
    insert_return = False
    insert_limit = False

    def __init__(self, branch_name: str | None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["staged_status"] = SchemaChangeStatus.STAGED.value
        self.params["apply_type"] = SchemaChangeApplicationType.APPLY.value
        self.params["running_application_status"] = SchemaChangeApplicationStatus.RUNNING.value
        self.params["running_migration_status"] = SchemaChangeMigrationStatus.RUNNING.value
        if branch_name is not None:
            self.params["branch_name"] = branch_name
            self.add_to_query(
                "MATCH (schema_change:%(schema_change_label)s {branch: $branch_name, status: $staged_status})"
                % CYPHER_NAMES
            )
        else:
            # No index holds the status alone, so the read of every branch scans every schema change of the database.
            self.add_to_query("MATCH (schema_change:%(schema_change_label)s {status: $staged_status})" % CYPHER_NAMES)
        query = (
            """
        MATCH (schema_change)-[:%(schema_change_has_step)s]->(step:%(step_label)s)
            <-[:%(application_has_step)s]-(application:%(application_label)s)
        WHERE application.application_type = $apply_type AND application.status = $running_application_status
        RETURN schema_change.branch AS branch,
            schema_change.uuid AS schema_change_id,
            application.uuid AS application_id,
            step.uuid AS step_id,
            application.at AS started_at,
            step.at AS at,
            application.branch_schema_changed_at AS branch_schema_changed_at,
            EXISTS {
                MATCH (step)-[:%(step_has_migration)s]->(record:%(migration_label)s)
                WHERE record.status = $running_migration_status
            } AS has_running_migration
        ORDER BY branch, application_id
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = [
            "branch",
            "schema_change_id",
            "application_id",
            "step_id",
            "started_at",
            "at",
            "branch_schema_changed_at",
            "has_running_migration",
        ]

    def get_data(self) -> Generator[SchemaChangeRunningStagedApplyQueryResult]:
        for result in self.get_results():
            yield SchemaChangeRunningStagedApplyQueryResult(
                branch=result.get_as_type(label="branch", return_type=str),
                schema_change_id=result.get_as_type(label="schema_change_id", return_type=str),
                application_id=result.get_as_type(label="application_id", return_type=str),
                step_id=result.get_as_type(label="step_id", return_type=str),
                started_at=result.get_as_type(label="started_at", return_type=str),
                at=result.get_as_type(label="at", return_type=str),
                branch_schema_changed_at=result.get_as_optional_type(label="branch_schema_changed_at", return_type=str),
                has_running_migration=result.get_as_type(label="has_running_migration", return_type=bool),
            )
