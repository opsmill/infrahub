SCHEMA_OPERATION_FORMAT_VERSION = 1
SCHEMA_CHANGE_NAME_VERSION_DIGITS = 5

SCHEMA_PROPERTY_PATH_SEPARATOR = "."

SCHEMA_CHANGE_HISTORY_DEFAULT_LIMIT = 10
SCHEMA_CHANGE_HISTORY_MAX_LIMIT = 50
SCHEMA_CHANGE_OPERATIONS_DEFAULT_LIMIT = 50
SCHEMA_CHANGE_OPERATIONS_MAX_LIMIT = 500
SCHEMA_CHANGE_MIGRATIONS_DEFAULT_LIMIT = 50
SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT = 500
SCHEMA_CHANGE_STEPS_DEFAULT_LIMIT = 10
SCHEMA_CHANGE_STEPS_MAX_LIMIT = 50
SCHEMA_CHANGE_VALIDATIONS_DEFAULT_LIMIT = 50
SCHEMA_CHANGE_VALIDATIONS_MAX_LIMIT = 500
SCHEMA_CHANGE_FAILING_NODES_DEFAULT_LIMIT = 10
SCHEMA_CHANGE_FAILING_NODES_MAX_LIMIT = 100

SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES = 1000
"""How many failing nodes one validation record stores; its total counts the nodes beyond this number too."""

SCHEMA_CHANGE_RENAMED_FIELD_REFUSAL_MAX_LISTED_NODES = 10
"""How many nodes the refusal of a merge over a renamed field lists before it gives their total."""

SCHEMA_CHANGE_UNAPPLIED_MERGE_DELETE_BATCH_SIZE = 500
"""How many records one transaction deletes when a merge deletes the application of the previous merge of its branch."""

SCHEMA_CHANGE_STEP_VALIDATION_CONCURRENCY = 2
"""How many steps have their validations running at the same time in the check before a merge."""

SCHEMA_VERTEX_METADATA_COPY_BATCH_SIZE = 500
"""How many schema vertices one transaction of the metadata copy of a merge writes."""

SCHEMA_CHANGE_RECORDS_GRAPH_VERSION = 85
"""The graph version below which the rebase of a branch replaces the stored schema changes of the branch."""

SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE = "schema-change-staged-impact"
"""The namespace of the lock that lets one impact calculation run on a branch at a time."""

SCHEMA_CHANGE_STAGED_IMPACT_LOCK_TTL_SECONDS = 30 * 60
"""How long the lock of an impact calculation is held when its worker stops before it releases the lock."""

SCHEMA_CHANGE_STAGED_IMPACT_COUNT_CONCURRENCY = 4
"""How many migrations of a staged schema change have their nodes counted at the same time."""

SCHEMA_CHANGE_STAGED_DATA_CHANGE_EDGE_LIMIT = 200_000
"""How many edges that changed after the calculation of an impact, of every branch, the check for data changes reads at most."""

SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE = "schema-change-staged-apply"
"""The namespace of the lock that the apply of a staged schema change holds on its branch until it ends."""

SCHEMA_CHANGE_STAGED_APPLY_RUNNING_BLOCK_ERROR = (
    "An apply of the schema change staged on branch '{branch}' is running, so the branch accepts no change. "
    "Wait until the task 'Apply the staged schema change' of the branch ends, then retry."
)
"""The refusal of a change to a branch while the apply of its staged schema change runs."""

SCHEMA_CHANGE_STAGED_APPLY_FAILED_BLOCK_ERROR = (
    "An apply of the schema change staged on branch '{branch}' did not end, so the branch accepts no change. "
    "An administrator must run 'infrahub recover apply {branch}' to roll the apply back."
)
"""The refusal of a change to a branch whose apply failed without a complete rollback, or whose worker stopped."""

SCHEMA_CHANGE_STAGED_REFUSED_ERROR = (
    "A schema change is staged on branch '{branch}'. Apply it with SchemaChangeStagedApply or discard it with "
    "SchemaChangeStagedDiscard, or retry with force set to true."
)
"""The refusal of a schema load or a dropdown or enum change of a branch that holds a staged schema change.

It names no detail of the staged schema change, which the refused user may not be allowed to view.
"""

SCHEMA_CHANGE_STAGED_BRANCH_MERGE_REFUSED_ERROR = (
    "A schema change is staged on branch '{branch}'. Apply it with SchemaChangeStagedApply or discard it with "
    "SchemaChangeStagedDiscard before you merge the branch."
)
"""The refusal of a merge of a branch that holds a staged schema change."""

SCHEMA_CHANGE_STAGED_PROPOSED_CHANGE_MERGE_REFUSED_ERROR = (
    "A schema change is staged on branch '{branch}'. Apply it with SchemaChangeStagedApply or discard it with "
    "SchemaChangeStagedDiscard before you merge the proposed change."
)
"""The refusal of a merge of a proposed change whose source branch holds a staged schema change."""

SCHEMA_CHANGE_STAGED_APPLY_ENDED_DURING_REQUEST_ERROR = (
    "An apply of the schema change staged on branch '{branch}' was running when this request ran, and has ended since. "
    "Retry the request."
)
"""The refusal of a request whose write found a running apply of the staged schema change that no longer runs."""

SCHEMA_CHANGE_STAGED_APPLY_STOPPED_ERROR = "The worker that ran the apply stopped before the apply ended."
SCHEMA_APPLY_MIGRATIONS_FLOW_RUN_NAME = "Apply schema migrations"
SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_MIGRATION_RUNNING_ERROR = (
    "A migration of the apply is recorded as running, so a task worker may still write for the apply. "
    f"Check in the task list that every task '{SCHEMA_APPLY_MIGRATIONS_FLOW_RUN_NAME}' of the branch is "
    "COMPLETED, FAILED, CANCELLED or CRASHED, then recover the apply with --force: a worker that stops during a "
    "migration leaves its record running."
)
"""The refusal of an unforced recovery of an apply with a running migration record; a waiting record refuses nothing."""

SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_LOCK_ABSENT_ERROR = (
    "No worker holds the lock of the apply, so the apply may still run. "
    "Check in the task list that the task 'Apply the staged schema change' of the branch is COMPLETED, FAILED, "
    "CANCELLED or CRASHED, then recover the apply with --force."
)
SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_STEP_FAILED_ERROR = (
    'The {step} failed with the error "{error}". Review the logs, then run the recovery again.'
)
"""The error of a recovery step; the branch stays blocked, so the next run finds it again."""

SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_ALREADY_ENDED_ERROR = (
    "The apply ended before the recovery rolled back its writes, because another run of the recovery or the worker "
    "of the apply ended it, so the recovery rolled back nothing. Run the recovery again: it reopens the branch "
    "unless another run of the recovery does."
)
"""The refusal of the recovery of an apply that ended before its rollback."""

SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_ENDED_DURING_ROLLBACK_ERROR = (
    "The apply ended while the recovery rolled back its writes, because another run of the recovery or the worker of "
    "the apply ended it, so its records were not changed. Check the schema of the branch and the status of the schema "
    "change in the history of the branch, then run the recovery again."
)
"""The failure of the recovery of an apply that ended after its rollback started; the branch stays blocked."""

SCHEMA_CHANGE_STAGED_APPLY_CANCELLED_ERROR = "The apply was cancelled before it changed the schema of the branch."
SCHEMA_CHANGE_STAGED_APPLY_NOT_CALCULATED_ERROR = "The impact of the staged schema change could not be calculated."
SCHEMA_CHANGE_STAGED_APPLY_ENDED_ERROR = (
    "The records of the apply were ended or deleted before its update started, so the schema of the branch was not "
    "changed."
)

SCHEMA_CHANGE_STAGED_IMPACT_CHECK_INTERVAL_SECONDS = 5
"""How long a calculation runs its validations and counts between two reads of whether its impact is still running."""

SCHEMA_CHANGE_BRANCH_SCHEMA_RELOAD_ATTEMPTS = 3
"""How many times a read of a branch and its schema reloads the schema before it gives up on a schema that keeps changing."""

SCHEMA_CHANGE_STAGED_IMPACT_NOT_STARTED_ERROR = "The calculation could not be started."
SCHEMA_CHANGE_STAGED_IMPACT_LOCK_ERROR = (
    "The calculation failed while taking the lock of the branch. The log of its task holds the details."
)
SCHEMA_CHANGE_STAGED_IMPACT_READ_ERROR = (
    "The calculation failed while reading the branch and its schema. The log of its task holds the details."
)
SCHEMA_CHANGE_STAGED_IMPACT_OPERATION_CHECK_ERROR = (
    "The calculation failed while checking the operations. The log of its task holds the details."
)
SCHEMA_CHANGE_STAGED_IMPACT_PLANNING_ERROR = (
    "The calculation failed while planning the schema change. The log of its task holds the details."
)
SCHEMA_CHANGE_STAGED_IMPACT_VALIDATION_ERROR = (
    "The calculation failed while running the validations. The log of its task holds the details."
)
SCHEMA_CHANGE_STAGED_IMPACT_MIGRATION_COUNT_ERROR = (
    "The calculation failed while counting the migrations. The log of its task holds the details."
)
SCHEMA_CHANGE_STAGED_IMPACT_STORE_ERROR = (
    "The calculation failed while storing the impact. The log of its task holds the details."
)
SCHEMA_CHANGE_STAGED_IMPACT_CANCELLED_ERROR = "The calculation was cancelled before it ended."
