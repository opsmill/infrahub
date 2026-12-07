SCHEMA_OPERATION_FORMAT_VERSION = 1
SCHEMA_CHANGE_NAME_VERSION_DIGITS = 5

SCHEMA_PROPERTY_PATH_SEPARATOR = "."

NO_LEFT_OUT_OPERATIONS = "[]"
"""The `left_out_operations` of a step that applies every operation of its schema change."""

SCHEMA_CHANGE_HISTORY_DEFAULT_LIMIT = 10
SCHEMA_CHANGE_HISTORY_MAX_LIMIT = 50
SCHEMA_CHANGE_OPERATIONS_DEFAULT_LIMIT = 50
SCHEMA_CHANGE_OPERATIONS_MAX_LIMIT = 500
SCHEMA_CHANGE_APPLICATIONS_DEFAULT_LIMIT = 10
SCHEMA_CHANGE_APPLICATIONS_MAX_LIMIT = 50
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

SCHEMA_CHANGE_BEFORE_MERGE_REQUEST_LOCK_TTL_SECONDS = 60
"""Ends the lock of a request for a calculation before a merge when its holder stops; the request only submits a run."""

SCHEMA_CHANGE_BEFORE_MERGE_CALCULATION_LOCK_TTL_SECONDS = 30 * 60
"""Ends the lock of a calculation before a merge when its holder stops; a longer calculation loses the lock."""
