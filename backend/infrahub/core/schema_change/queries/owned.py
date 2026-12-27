"""The Cypher parts for the schema changes that an application owns."""

from infrahub.core.schema_change.cypher_names import CYPHER_NAMES
from infrahub.core.schema_change.enums import SchemaChangeStepDirection


def branch_of_schema_change(schema_change: str, step: str, application: str) -> str:
    """Return the expression for the branch whose schema a schema change changed, read through one of its steps.

    A schema change that an application owns stores no branch: a step applies either a change of the branch that the
    application reads or a change of the branch that it writes.

    Args:
        schema_change: The Cypher variable of the schema change.
        step: The Cypher variable of the step.
        application: The Cypher variable of the application of the step; it can be null when the schema change stores
            its branch.

    """
    return (
        f'coalesce({schema_change}.branch, CASE {step}.direction WHEN "{SchemaChangeStepDirection.DEFAULT_ON_BRANCH.value}" '
        f"THEN {application}.source_branch ELSE {application}.target_branch END)"
    )


def delete_owned_schema_changes(match_applications: str) -> str:
    """Return the clauses that delete the schema changes that some applications own, with their operations.

    Each part commits in batches of `$batch_size`, and the operations are deleted first, so a deletion that stops part
    way leaves no record that the next run does not reach. The clauses end with a `WITH` that keeps no earlier variable.

    Args:
        match_applications: The clauses that return each application as `application`.

    """
    return """
        %(match_applications)s
        MATCH (application)-[:%(application_has_schema_change)s]->(:%(schema_change_label)s)
            -[:%(has_operation)s]->(owned_operation:%(operation_label)s)
        CALL (owned_operation) {
            DETACH DELETE owned_operation
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_owned_operations
        %(match_applications)s
        MATCH (application)-[:%(application_has_schema_change)s]->(owned_schema_change:%(schema_change_label)s)
        CALL (owned_schema_change) {
            DETACH DELETE owned_schema_change
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_owned_schema_changes
    """ % {**CYPHER_NAMES, "match_applications": match_applications}
