import random

from fast_depends import Depends, inject
from prefect.client.schemas.objects import ConcurrencyLimitStrategy

from .constants import WorkflowPriority, WorkflowTag, WorkflowType
from .models import WorkerPoolDefinition, WorkflowDefinition

INFRAHUB_WORKER_POOL = WorkerPoolDefinition(name="infrahub-worker", description="Default Pool for internal tasks")


ACTION_ADD_NODE_TO_GROUP = WorkflowDefinition(
    name="action-add-node-to-group",
    type=WorkflowType.CORE,
    module="infrahub.actions.tasks",
    function="add_node_to_group",
)

ACTION_RUN_GENERATOR = WorkflowDefinition(
    name="action-run-generator",
    type=WorkflowType.INTERNAL,
    module="infrahub.actions.tasks",
    function="run_generator",
)

ACTION_RUN_GENERATOR_GROUP_EVENT = WorkflowDefinition(
    name="action-run-generator-group-event",
    type=WorkflowType.INTERNAL,
    module="infrahub.actions.tasks",
    function="run_generator_group_event",
)

CONFIGURE_ACTION_RULES = WorkflowDefinition(
    name="configure-action-rules",
    type=WorkflowType.CORE,
    module="infrahub.actions.tasks",
    function="configure_action_rules",
)

TRANSFORM_JINJA2_RENDER = WorkflowDefinition(
    name="transform_render_jinja2_template",
    type=WorkflowType.USER,
    module="infrahub.transformations.tasks",
    function="transform_render_jinja2_template",
)

TRANSFORM_PYTHON_RENDER = WorkflowDefinition(
    name="transform_render_python",
    type=WorkflowType.USER,
    module="infrahub.transformations.tasks",
    function="transform_python",
)

ANONYMOUS_TELEMETRY_SEND = WorkflowDefinition(
    name="anonymous_telemetry_send",
    type=WorkflowType.INTERNAL,
    cron=f"{random.randint(0, 59)} 2 * * *",
    module="infrahub.telemetry.tasks",
    function="send_telemetry_push",
    default_priority=WorkflowPriority.LOW,
)

SCHEMA_APPLY_MIGRATION = WorkflowDefinition(
    name="schema_apply_migrations",
    type=WorkflowType.CORE,
    module="infrahub.core.migrations.schema.tasks",
    function="schema_apply_migrations",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

SCHEMA_CHANGE_BEFORE_MERGE_RESULT_CALCULATE = WorkflowDefinition(
    name="schema-change-before-merge-result-calculate",
    type=WorkflowType.CORE,
    module="infrahub.core.schema_change.before_merge.tasks",
    function="calculate_before_merge_result",
)

SCHEMA_CHANGE_STAGED_IMPACT_CALCULATE = WorkflowDefinition(
    name="schema-change-staged-impact-calculate",
    type=WorkflowType.CORE,
    module="infrahub.core.schema_change.staging.tasks",
    function="calculate_staged_impact",
)

SCHEMA_CHANGE_STAGED_APPLY = WorkflowDefinition(
    name="schema-change-staged-apply",
    type=WorkflowType.CORE,
    module="infrahub.core.schema_change.staging.tasks",
    function="apply_staged_schema_change",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

SCHEMA_VALIDATE_MIGRATION = WorkflowDefinition(
    name="schema_validate_migrations",
    type=WorkflowType.CORE,
    module="infrahub.core.validators.tasks",
    function="schema_validate_migrations",
)

TRIGGER_ARTIFACT_DEFINITION_GENERATE = WorkflowDefinition(
    name="artifact-definition-generate",
    type=WorkflowType.CORE,
    module="infrahub.git.tasks",
    function="generate_artifact_definition",
)

TRIGGER_GENERATOR_DEFINITION_RUN = WorkflowDefinition(
    name="generator-definition-run",
    type=WorkflowType.INTERNAL,
    module="infrahub.generators.tasks",
    function="run_generator_definition",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

IPAM_RECONCILIATION = WorkflowDefinition(
    name="ipam_reconciliation",
    type=WorkflowType.CORE,
    module="infrahub.core.ipam.tasks",
    function="ipam_reconciliation",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

REMOVE_ADD_NODE_FROM_GROUP = WorkflowDefinition(
    name="action-remove-node-from-group",
    type=WorkflowType.CORE,
    module="infrahub.actions.tasks",
    function="remove_node_from_group",
)

REQUEST_GENERATOR_RUN = WorkflowDefinition(
    name="generator-run",
    type=WorkflowType.USER,
    module="infrahub.generators.tasks",
    function="run_generator",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

RUN_GENERATOR_AS_CHECK = WorkflowDefinition(
    name="run-generator-as-check",
    type=WorkflowType.USER,
    module="infrahub.proposed_change.tasks",
    function="run_generator_as_check",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

REQUEST_CHECK_DEFINITION_RUN = WorkflowDefinition(
    name="request-check-definition-run",
    type=WorkflowType.CORE,
    module="infrahub.checks.tasks",
    function="request_check_definition_run",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

TRIGGER_CHECK_DEFINITION_RUN = WorkflowDefinition(
    name="trigger-check-definition-run",
    type=WorkflowType.CORE,
    module="infrahub.checks.tasks",
    function="run_check_definitions",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

REQUEST_GENERATOR_DEFINITION_RUN = WorkflowDefinition(
    name="request-generator-definition-run",
    type=WorkflowType.CORE,
    module="infrahub.generators.tasks",
    function="request_generator_definition_run",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

REQUEST_GENERATOR_DEFINITION_CHECK = WorkflowDefinition(
    name="request-generator-definition-check",
    type=WorkflowType.CORE,
    module="infrahub.proposed_change.tasks",
    function="request_generator_definition_check",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

REQUEST_ARTIFACT_GENERATE = WorkflowDefinition(
    name="artifact-generate",
    type=WorkflowType.CORE,  # NOTE need to check
    module="infrahub.git.tasks",
    function="generate_artifact",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

REQUEST_ARTIFACT_DEFINITION_GENERATE = WorkflowDefinition(
    name="request_artifact_definitions_generate",
    type=WorkflowType.CORE,
    module="infrahub.git.tasks",
    function="generate_request_artifact_definition",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

DIFF_UPDATE = WorkflowDefinition(
    name="diff-update",
    type=WorkflowType.CORE,
    module="infrahub.core.diff.tasks",
    function="update_diff",
)

DIFF_REFRESH = WorkflowDefinition(
    name="diff-refresh",
    type=WorkflowType.CORE,
    module="infrahub.core.diff.tasks",
    function="refresh_diff",
)

DIFF_REFRESH_ALL = WorkflowDefinition(
    name="diff-refresh-all",
    type=WorkflowType.INTERNAL,
    module="infrahub.core.diff.tasks",
    function="refresh_diff_all",
)

GIT_REPOSITORIES_SYNC = WorkflowDefinition(
    name="git_repositories_sync",
    type=WorkflowType.INTERNAL,
    cron="* * * * *",
    module="infrahub.git.tasks",
    function="sync_remote_repositories",
    concurrency_limit=1,
    concurrency_limit_strategy=ConcurrencyLimitStrategy.CANCEL_NEW,
)

GIT_REPOSITORIES_CREATE_BRANCH = WorkflowDefinition(
    name="git-repositories-create-branch",
    type=WorkflowType.CORE,
    module="infrahub.git.tasks",
    function="create_branch",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

GIT_REPOSITORIES_DELETE_BRANCH = WorkflowDefinition(
    name="git-repositories-delete-branch",
    type=WorkflowType.CORE,
    module="infrahub.git.tasks",
    function="delete_git_branch",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

GIT_REPOSITORY_ADD = WorkflowDefinition(
    name="git-repository-add-read-write",
    type=WorkflowType.CORE,
    module="infrahub.git.tasks",
    function="add_git_repository",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

GIT_REPOSITORY_ADD_READ_ONLY = WorkflowDefinition(
    name="git-repository-add-read-only",
    type=WorkflowType.CORE,
    module="infrahub.git.tasks",
    function="add_git_repository_read_only",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

GIT_REPOSITORIES_PULL_READ_ONLY = WorkflowDefinition(
    name="git-repository-pull-read-only",
    type=WorkflowType.CORE,
    module="infrahub.git.tasks",
    function="pull_read_only",
)

GIT_REPOSITORIES_MERGE = WorkflowDefinition(
    name="git-repository-merge",
    type=WorkflowType.CORE,
    module="infrahub.git.tasks",
    function="merge_git_repository",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

GIT_REPOSITORY_DELIVERY_RETRY = WorkflowDefinition(
    name="git-repository-delivery-retry",
    type=WorkflowType.CORE,
    module="infrahub.git.tasks",
    function="retry_repository_delivery",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

GIT_REPOSITORY_DELIVERY_ABANDON = WorkflowDefinition(
    name="git-repository-delivery-abandon",
    type=WorkflowType.CORE,
    module="infrahub.git.tasks",
    function="abandon_repository_delivery",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

GIT_REPOSITORY_WARM_UP = WorkflowDefinition(
    name="git-repository-warm-up",
    type=WorkflowType.INTERNAL,
    module="infrahub.git.tasks",
    function="warm_up_git_repository",
)

BRANCH_REBASE = WorkflowDefinition(
    name="branch-rebase",
    type=WorkflowType.CORE,
    module="infrahub.core.branch.tasks",
    function="rebase_branch",
    tags=[WorkflowTag.DATABASE_CHANGE],
)
BRANCH_REBASE_END_STOPPED = WorkflowDefinition(
    name="branch-rebase-end-stopped",
    type=WorkflowType.CORE,
    module="infrahub.core.branch.tasks",
    function="end_stopped_rebase",
    tags=[WorkflowTag.DATABASE_CHANGE],
)
BRANCH_MIGRATE = WorkflowDefinition(
    name="branch-migrate",
    type=WorkflowType.CORE,
    module="infrahub.core.branch.tasks",
    function="migrate_branch",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

BRANCH_CREATE = WorkflowDefinition(
    name="create-branch",
    type=WorkflowType.CORE,
    module="infrahub.core.branch.tasks",
    function="create_branch",
    tags=[WorkflowTag.DATABASE_CHANGE],
    default_priority=WorkflowPriority.HIGH,
)

BRANCH_MERGE = WorkflowDefinition(
    name="branch-merge",
    type=WorkflowType.CORE,
    module="infrahub.core.branch.tasks",
    function="merge_branch",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

BRANCH_MERGED = WorkflowDefinition(
    name="branch-merged",
    type=WorkflowType.CORE,
    module="infrahub.branch.tasks",
    function="branch_merged",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

BRANCH_PURGE_TASKS = WorkflowDefinition(
    name="branch-purge-tasks",
    type=WorkflowType.INTERNAL,
    module="infrahub.branch.tasks",
    function="purge_deleted_branch_tasks",
    default_priority=WorkflowPriority.LOW,
)

BRANCH_MERGE_POST_PROCESS = WorkflowDefinition(
    name="branch-merge-post-process",
    type=WorkflowType.CORE,
    module="infrahub.core.branch.tasks",
    function="post_process_branch_merge",
    tags=[WorkflowTag.DATABASE_CHANGE],
    default_priority=WorkflowPriority.LOW,
)

BRANCH_MERGE_MUTATION = WorkflowDefinition(
    name="merge-branch-mutation",
    type=WorkflowType.CORE,
    module="infrahub.graphql.mutations.tasks",
    function="merge_branch_mutation",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

BRANCH_DELETE = WorkflowDefinition(
    name="branch-delete",
    type=WorkflowType.CORE,
    module="infrahub.core.branch.tasks",
    function="delete_branch",
)

BRANCH_VALIDATE = WorkflowDefinition(
    name="branch-validate",
    type=WorkflowType.CORE,
    module="infrahub.core.branch.tasks",
    function="validate_branch",
)

BRANCH_CANCEL_PROPOSED_CHANGES = WorkflowDefinition(
    name="proposed-changes-cancel-branch",
    type=WorkflowType.CORE,
    module="infrahub.proposed_change.tasks",
    function="cancel_proposed_changes_branch",
)

PROPOSED_CHANGE_MERGE = WorkflowDefinition(
    name="proposed-change-merge",
    type=WorkflowType.CORE,
    module="infrahub.proposed_change.tasks",
    function="merge_proposed_change",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

GRAPHQL_QUERY_GROUP_UPDATE = WorkflowDefinition(
    name="graphql-query-group-update",
    type=WorkflowType.INTERNAL,
    module="infrahub.groups.tasks",
    function="update_graphql_query_group",
    default_priority=WorkflowPriority.LOW,
)

COMPUTED_ATTRIBUTE_PROCESS_JINJA2 = WorkflowDefinition(
    name="computed_attribute_process_jinja2",
    type=WorkflowType.CORE,
    module="infrahub.computed_attribute.tasks",
    function="process_jinja2",
    tags=[WorkflowTag.DATABASE_CHANGE],
    default_priority=WorkflowPriority.LOW,
)

DISPLAY_LABELS_PROCESS_JINJA2 = WorkflowDefinition(
    name="display-label-process-jinja2",
    type=WorkflowType.CORE,
    module="infrahub.display_labels.tasks",
    function="process_display_label",
    tags=[WorkflowTag.DATABASE_CHANGE],
    default_priority=WorkflowPriority.LOW,
)

HFID_PROCESS = WorkflowDefinition(
    name="hfid-process",
    type=WorkflowType.CORE,
    module="infrahub.hfid.tasks",
    function="process_hfid",
    tags=[WorkflowTag.DATABASE_CHANGE],
    default_priority=WorkflowPriority.LOW,
)

HFID_SETUP = WorkflowDefinition(
    name="hfid-setup",
    type=WorkflowType.CORE,
    module="infrahub.hfid.tasks",
    function="hfid_setup",
    default_priority=WorkflowPriority.LOW,
)


TRIGGER_UPDATE_DISPLAY_LABELS = WorkflowDefinition(
    name="trigger-update-display-labels",
    type=WorkflowType.CORE,
    module="infrahub.display_labels.tasks",
    function="trigger_update_display_labels",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

TRIGGER_UPDATE_HFID = WorkflowDefinition(
    name="trigger-update-hfid",
    type=WorkflowType.CORE,
    module="infrahub.hfid.tasks",
    function="trigger_update_hfid",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

TRIGGER_UPDATE_JINJA_COMPUTED_ATTRIBUTES = WorkflowDefinition(
    name="trigger_update_jinja2_computed_attributes",
    type=WorkflowType.CORE,
    module="infrahub.computed_attribute.tasks",
    function="trigger_update_jinja2_computed_attributes",
)

TRIGGER_UPDATE_PYTHON_COMPUTED_ATTRIBUTES = WorkflowDefinition(
    name="trigger_update_python_computed_attributes",
    type=WorkflowType.CORE,
    module="infrahub.computed_attribute.tasks",
    function="trigger_update_python_computed_attributes",
)

COMPUTED_ATTRIBUTE_SETUP_JINJA2 = WorkflowDefinition(
    name="computed-attribute-setup-jinja2",
    type=WorkflowType.CORE,
    module="infrahub.computed_attribute.tasks",
    function="computed_attribute_setup_jinja2",
)

COMPUTED_ATTRIBUTE_SETUP_PYTHON = WorkflowDefinition(
    name="computed-attribute-setup-python",
    type=WorkflowType.CORE,
    module="infrahub.computed_attribute.tasks",
    function="computed_attribute_setup_python",
)

COMPUTED_ATTRIBUTE_PROCESS_TRANSFORM = WorkflowDefinition(
    name="computed_attribute_process_transform",
    type=WorkflowType.USER,
    module="infrahub.computed_attribute.tasks",
    function="process_transform",
    tags=[WorkflowTag.DATABASE_CHANGE],
    default_priority=WorkflowPriority.LOW,
)

COMPUTED_ATTRIBUTE_PROCESS_TRANSFORM_LIFECYCLE = WorkflowDefinition(
    name="computed-attribute-process-transform-lifecycle",
    type=WorkflowType.CORE,
    module="infrahub.computed_attribute.tasks",
    function="process_transform_lifecycle",
)

DISPLAY_LABELS_SETUP_JINJA2 = WorkflowDefinition(
    name="display-labels-setup-jinja2",
    type=WorkflowType.CORE,
    module="infrahub.display_labels.tasks",
    function="display_labels_setup_jinja2",
)


QUERY_COMPUTED_ATTRIBUTE_TRANSFORM_TARGETS = WorkflowDefinition(
    name="query-computed-attribute-transform-targets",
    type=WorkflowType.CORE,
    module="infrahub.computed_attribute.tasks",
    function="query_transform_targets",
)

REQUEST_PROPOSED_CHANGE_DATA_INTEGRITY = WorkflowDefinition(
    name="proposed-changed-data-integrity",
    type=WorkflowType.CORE,
    module="infrahub.proposed_change.tasks",
    function="run_proposed_change_data_integrity_check",
)

REQUEST_PROPOSED_CHANGE_USER_TESTS = WorkflowDefinition(
    name="proposed-changed-user-tests",
    type=WorkflowType.USER,
    module="infrahub.proposed_change.tasks",
    function="run_proposed_change_user_tests",
)

GIT_REPOSITORIES_DIFF_NAMES_ONLY = WorkflowDefinition(
    name="git-repository-diff-names-only",
    type=WorkflowType.INTERNAL,
    module="infrahub.git.tasks",
    function="git_repository_diff_names_only",
)

GIT_REPOSITORIES_IMPORT_OBJECTS = WorkflowDefinition(
    name="git-repository-import-object",
    type=WorkflowType.USER,
    module="infrahub.git.tasks",
    function="import_objects_from_git_repository",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

GIT_READ_ONLY_REPOSITORIES_CHECK_REFS = WorkflowDefinition(
    name="git-read-only-repositories-check-refs",
    type=WorkflowType.INTERNAL,
    module="infrahub.git.tasks",
    function="check_read_only_repositories_refs",
    cron="* * * * *",
    concurrency_limit=1,
    concurrency_limit_strategy=ConcurrencyLimitStrategy.CANCEL_NEW,
)

GIT_READ_ONLY_REPOSITORY_CHECK_REFS = WorkflowDefinition(
    name="git-read-only-repository-check-refs",
    type=WorkflowType.USER,
    module="infrahub.git.tasks",
    function="check_read_only_repository_refs",
)

GIT_READ_ONLY_REPOSITORY_IMPORT_LAST_COMMIT = WorkflowDefinition(
    name="git-read-only-repository-import-last-commit",
    type=WorkflowType.USER,
    module="infrahub.git.tasks",
    function="import_read_only_repository_last_commit",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

REQUEST_PROPOSED_CHANGE_PIPELINE = WorkflowDefinition(
    name="proposed-changed-pipeline",
    type=WorkflowType.INTERNAL,
    module="infrahub.proposed_change.tasks",
    function="run_proposed_change_pipeline",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

REQUEST_PROPOSED_CHANGE_REFRESH_ARTIFACTS = WorkflowDefinition(
    name="proposed-changed-refresh-artifacts",
    type=WorkflowType.INTERNAL,
    module="infrahub.proposed_change.tasks",
    function="refresh_artifacts",
)

REQUEST_PROPOSED_CHANGE_RUN_GENERATORS = WorkflowDefinition(
    name="proposed-changed-run-generator",
    type=WorkflowType.INTERNAL,
    module="infrahub.proposed_change.tasks",
    function="run_generators",
    tags=[WorkflowTag.DATABASE_CHANGE],
)

REQUEST_PROPOSED_CHANGE_REPOSITORY_CHECKS = WorkflowDefinition(
    name="proposed-changed-repository-checks",
    type=WorkflowType.INTERNAL,
    module="infrahub.proposed_change.tasks",
    function="repository_checks",
)

REQUEST_PROPOSED_CHANGE_USER_CHECKS = WorkflowDefinition(
    name="proposed-changed-user-checks",
    type=WorkflowType.INTERNAL,
    module="infrahub.proposed_change.tasks",
    function="request_proposed_change_user_checks",
)

REQUEST_USER_CHECK_DEFINITION_CHECK = WorkflowDefinition(
    name="user-check-definition-validation",
    type=WorkflowType.INTERNAL,
    module="infrahub.proposed_change.tasks",
    function="validate_user_check_definition",
)

REQUEST_ARTIFACT_DEFINITION_CHECK = WorkflowDefinition(
    name="artifacts-generation-validation",
    type=WorkflowType.INTERNAL,
    module="infrahub.proposed_change.tasks",
    function="validate_artifacts_generation",
)

WEBHOOK_PROCESS = WorkflowDefinition(
    name="webhook-process",
    type=WorkflowType.INTERNAL,
    module="infrahub.webhook.tasks.process",
    function="webhook_process",
)

WEBHOOK_SEND = WorkflowDefinition(
    name="webhook-send",
    type=WorkflowType.CORE,
    module="infrahub.webhook.tasks.process",
    function="webhook_send",
)

WEBHOOK_INVALIDATE_HEADERS = WorkflowDefinition(
    name="webhook-invalidate-headers",
    type=WorkflowType.INTERNAL,
    module="infrahub.webhook.tasks.invalidate",
    function="invalidate_webhook_headers",
)

WEBHOOK_CONFIGURE = WorkflowDefinition(
    name="webhook-configure",
    type=WorkflowType.INTERNAL,
    cron=f"{random.randint(0, 59)} 3 * * *",
    module="infrahub.webhook.tasks.configure",
    function="configure_webhook",
    concurrency_limit=1,
    concurrency_limit_strategy=ConcurrencyLimitStrategy.ENQUEUE,
)

GIT_REPOSITORIES_CHECK_ARTIFACT_CREATE = WorkflowDefinition(
    name="git-repository-check-artifact-create",
    type=WorkflowType.USER,
    module="infrahub.artifacts.tasks",
    function="create",
)

GIT_REPOSITORY_USER_CHECK_RUN = WorkflowDefinition(
    name="git-repository-run-user-check",
    type=WorkflowType.USER,
    module="infrahub.git.tasks",
    function="run_user_check",
)

GIT_REPOSITORY_IMPORT_STATUS_CHECKS_RUN = WorkflowDefinition(
    name="git-repository-check-import-status",
    type=WorkflowType.USER,
    module="infrahub.git.tasks",
    function="run_check_repository_import_status",
)

GIT_REPOSITORY_INTERNAL_CHECKS_TRIGGER = WorkflowDefinition(
    name="git-repository-trigger-internal-checks",
    type=WorkflowType.USER,
    module="infrahub.git.tasks",
    function="trigger_internal_checks",
)

GIT_REPOSITORY_MERGE_CONFLICTS_CHECKS_RUN = WorkflowDefinition(
    name="git-repository-check-merge-conflict",
    type=WorkflowType.USER,
    module="infrahub.git.tasks",
    function="run_check_merge_conflicts",
)

SCHEMA_UPDATED = WorkflowDefinition(
    name="schema-updated",
    type=WorkflowType.CORE,
    module="infrahub.schema.tasks",
    function="schema_updated",
)


TRIGGER_CONFIGURE_ALL = WorkflowDefinition(
    name="trigger-configure-all",
    type=WorkflowType.CORE,
    module="infrahub.trigger.tasks",
    function="trigger_configure_all",
)


VALIDATE_SCHEMA_NUMBER_POOLS = WorkflowDefinition(
    name="validate-schema-number-pools",
    type=WorkflowType.CORE,
    module="infrahub.pools.tasks",
    function="validate_schema_number_pools",
)


PROFILE_REFRESH_MULTIPLE = WorkflowDefinition(
    name="objects-profiles-refresh-multiple",
    type=WorkflowType.CORE,
    module="infrahub.profiles.tasks",
    function="objects_profiles_refresh_multiple",
    tags=[WorkflowTag.DATABASE_CHANGE],
    default_priority=WorkflowPriority.LOW,
)


PROFILE_REFRESH = WorkflowDefinition(
    name="object-profiles-refresh",
    type=WorkflowType.CORE,
    module="infrahub.profiles.tasks",
    function="object_profiles_refresh",
    tags=[WorkflowTag.DATABASE_CHANGE],
    default_priority=WorkflowPriority.LOW,
)


PROFILE_REFRESH_SETUP = WorkflowDefinition(
    name="profile-refresh-setup",
    type=WorkflowType.CORE,
    module="infrahub.profiles.tasks",
    function="profile_refresh_setup",
)


PROFILE_REFRESH_PROCESS = WorkflowDefinition(
    name="profile-refresh-process",
    type=WorkflowType.CORE,
    module="infrahub.profiles.tasks",
    function="profile_refresh_process",
    tags=[WorkflowTag.DATABASE_CHANGE],
    default_priority=WorkflowPriority.LOW,
)


CLEAN_UP_DEADLOCKS = WorkflowDefinition(
    name="clean-up-deadlocks",
    type=WorkflowType.INTERNAL,
    cron="* * * * *",
    module="infrahub.locks.tasks",
    function="clean_up_deadlocks",
    default_priority=WorkflowPriority.HIGH,
)

CRASH_ZOMBIE_FLOW_RUNS = WorkflowDefinition(
    name="crash-zombie-flow-runs",
    type=WorkflowType.INTERNAL,
    cron="*/5 * * * *",
    module="infrahub.tasks.zombie_flow_runs",
    function="crash_zombie_flow_runs",
    default_priority=WorkflowPriority.HIGH,
)

MERGE_WATCHER = WorkflowDefinition(
    name="merge-watcher",
    type=WorkflowType.INTERNAL,
    cron="* * * * *",
    module="infrahub.tasks.merge_watcher",
    function="detect_failed_merges",
    concurrency_limit=1,
    concurrency_limit_strategy=ConcurrencyLimitStrategy.CANCEL_NEW,
)


WORKER_POOLS = [INFRAHUB_WORKER_POOL]

WORKFLOWS = [
    ACTION_ADD_NODE_TO_GROUP,
    ACTION_RUN_GENERATOR,
    ACTION_RUN_GENERATOR_GROUP_EVENT,
    ANONYMOUS_TELEMETRY_SEND,
    BRANCH_CANCEL_PROPOSED_CHANGES,
    BRANCH_CREATE,
    BRANCH_DELETE,
    BRANCH_MERGE,
    BRANCH_MERGED,
    BRANCH_MERGE_MUTATION,
    BRANCH_MERGE_POST_PROCESS,
    BRANCH_MIGRATE,
    BRANCH_PURGE_TASKS,
    BRANCH_REBASE,
    BRANCH_REBASE_END_STOPPED,
    BRANCH_VALIDATE,
    CLEAN_UP_DEADLOCKS,
    COMPUTED_ATTRIBUTE_PROCESS_JINJA2,
    COMPUTED_ATTRIBUTE_PROCESS_TRANSFORM,
    COMPUTED_ATTRIBUTE_PROCESS_TRANSFORM_LIFECYCLE,
    COMPUTED_ATTRIBUTE_SETUP_JINJA2,
    COMPUTED_ATTRIBUTE_SETUP_PYTHON,
    CONFIGURE_ACTION_RULES,
    CRASH_ZOMBIE_FLOW_RUNS,
    DIFF_REFRESH,
    DIFF_REFRESH_ALL,
    DIFF_UPDATE,
    DISPLAY_LABELS_PROCESS_JINJA2,
    DISPLAY_LABELS_SETUP_JINJA2,
    GIT_READ_ONLY_REPOSITORIES_CHECK_REFS,
    GIT_READ_ONLY_REPOSITORY_CHECK_REFS,
    GIT_READ_ONLY_REPOSITORY_IMPORT_LAST_COMMIT,
    GIT_REPOSITORIES_CHECK_ARTIFACT_CREATE,
    GIT_REPOSITORIES_CREATE_BRANCH,
    GIT_REPOSITORIES_DELETE_BRANCH,
    GIT_REPOSITORIES_DIFF_NAMES_ONLY,
    GIT_REPOSITORIES_IMPORT_OBJECTS,
    GIT_REPOSITORIES_MERGE,
    GIT_REPOSITORIES_PULL_READ_ONLY,
    GIT_REPOSITORIES_SYNC,
    GIT_REPOSITORY_ADD,
    GIT_REPOSITORY_ADD_READ_ONLY,
    GIT_REPOSITORY_DELIVERY_ABANDON,
    GIT_REPOSITORY_DELIVERY_RETRY,
    GIT_REPOSITORY_IMPORT_STATUS_CHECKS_RUN,
    GIT_REPOSITORY_INTERNAL_CHECKS_TRIGGER,
    GIT_REPOSITORY_MERGE_CONFLICTS_CHECKS_RUN,
    GIT_REPOSITORY_USER_CHECK_RUN,
    GIT_REPOSITORY_WARM_UP,
    GRAPHQL_QUERY_GROUP_UPDATE,
    HFID_PROCESS,
    HFID_SETUP,
    IPAM_RECONCILIATION,
    MERGE_WATCHER,
    PROFILE_REFRESH,
    PROFILE_REFRESH_MULTIPLE,
    PROFILE_REFRESH_PROCESS,
    PROFILE_REFRESH_SETUP,
    PROPOSED_CHANGE_MERGE,
    QUERY_COMPUTED_ATTRIBUTE_TRANSFORM_TARGETS,
    REMOVE_ADD_NODE_FROM_GROUP,
    REQUEST_ARTIFACT_DEFINITION_CHECK,
    REQUEST_ARTIFACT_DEFINITION_GENERATE,
    REQUEST_ARTIFACT_GENERATE,
    REQUEST_CHECK_DEFINITION_RUN,
    REQUEST_GENERATOR_DEFINITION_CHECK,
    REQUEST_GENERATOR_DEFINITION_RUN,
    REQUEST_GENERATOR_RUN,
    REQUEST_PROPOSED_CHANGE_DATA_INTEGRITY,
    REQUEST_PROPOSED_CHANGE_PIPELINE,
    REQUEST_PROPOSED_CHANGE_REFRESH_ARTIFACTS,
    REQUEST_PROPOSED_CHANGE_REPOSITORY_CHECKS,
    REQUEST_PROPOSED_CHANGE_RUN_GENERATORS,
    REQUEST_PROPOSED_CHANGE_USER_CHECKS,
    REQUEST_PROPOSED_CHANGE_USER_TESTS,
    REQUEST_USER_CHECK_DEFINITION_CHECK,
    RUN_GENERATOR_AS_CHECK,
    SCHEMA_APPLY_MIGRATION,
    SCHEMA_CHANGE_BEFORE_MERGE_RESULT_CALCULATE,
    SCHEMA_CHANGE_STAGED_APPLY,
    SCHEMA_CHANGE_STAGED_IMPACT_CALCULATE,
    SCHEMA_UPDATED,
    SCHEMA_VALIDATE_MIGRATION,
    TRANSFORM_JINJA2_RENDER,
    TRANSFORM_PYTHON_RENDER,
    TRIGGER_ARTIFACT_DEFINITION_GENERATE,
    TRIGGER_CHECK_DEFINITION_RUN,
    TRIGGER_CONFIGURE_ALL,
    TRIGGER_GENERATOR_DEFINITION_RUN,
    TRIGGER_UPDATE_DISPLAY_LABELS,
    TRIGGER_UPDATE_HFID,
    TRIGGER_UPDATE_JINJA_COMPUTED_ATTRIBUTES,
    TRIGGER_UPDATE_PYTHON_COMPUTED_ATTRIBUTES,
    VALIDATE_SCHEMA_NUMBER_POOLS,
    WEBHOOK_CONFIGURE,
    WEBHOOK_INVALIDATE_HEADERS,
    WEBHOOK_PROCESS,
    WEBHOOK_SEND,
]


# Use this dependency injection mechanism to easily add new workflows within infrahub-enterprise
def build_workflows_definitions() -> list[WorkflowDefinition]:
    return WORKFLOWS


@inject
def get_workflows(
    workflows: list[WorkflowDefinition] = Depends(build_workflows_definitions),  # noqa: B008
) -> list[WorkflowDefinition]:
    return workflows
