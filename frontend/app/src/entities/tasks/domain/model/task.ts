export const TASK_OBJECT = "InfrahubTask";
export const TASK_TARGET = "CoreTaskTarget";

export const TASK_STATE_COMPLETED = "COMPLETED" as const;
export const TASK_STATE_RUNNING = "RUNNING" as const;
export const TASK_STATE_PENDING = "PENDING" as const;
export const TASK_STATE_FAILED = "FAILED" as const;

export const TASK_STATE_SCHEDULED = "SCHEDULED" as const;
export const TASK_STATE_CANCELING = "CANCELLING" as const;
export const TASK_STATE_CANCELLED = "CANCELLED" as const;
export const TASK_STATE_CRASHED = "CRASHED" as const;
export const TASK_STATE_PAUSED = "PAUSED" as const;

export const TASK_STATES = [
  TASK_STATE_SCHEDULED,
  TASK_STATE_PENDING,
  TASK_STATE_RUNNING,
  TASK_STATE_COMPLETED,
  TASK_STATE_FAILED,
  TASK_STATE_CANCELLED,
  TASK_STATE_CRASHED,
  TASK_STATE_PAUSED,
  TASK_STATE_CANCELING,
];

export type TaskState = (typeof TASK_STATES)[number];

export const WORKFLOW_TYPE_INTERNAL = "INTERNAL" as const;
export const WORKFLOW_TYPE_CORE = "CORE" as const;
export const WORKFLOW_TYPE_USER = "USER" as const;

export const WORKFLOW_TYPES = [WORKFLOW_TYPE_CORE, WORKFLOW_TYPE_USER, WORKFLOW_TYPE_INTERNAL];

export type WorkflowType = (typeof WORKFLOW_TYPES)[number];

export const WORKFLOW_TYPE_LABELS: Record<WorkflowType, string> = {
  [WORKFLOW_TYPE_CORE]: "Core",
  [WORKFLOW_TYPE_USER]: "User",
  [WORKFLOW_TYPE_INTERNAL]: "Internal",
};

/** The Type filter value that requests every workflow type, which the API answers with every run. */
export const WORKFLOW_TYPE_FILTER_ALL = "ALL";

export const WORKFLOW_TYPE_FIELD = "workflow_type";
export const WORKFLOW_TYPE_FILTER = `${WORKFLOW_TYPE_FIELD}__value`;
export const WORKFLOW_FIELD = "workflow";
export const WORKFLOW_FILTER = `${WORKFLOW_FIELD}__value`;
export const EXPECTED_START_FIELD = "expected_start";
export const EXPECTED_START_AFTER_FILTER = `${EXPECTED_START_FIELD}__after`;
export const EXPECTED_START_BEFORE_FILTER = `${EXPECTED_START_FIELD}__before`;

export const TASK_ONGOING_STATES = [
  TASK_STATE_SCHEDULED,
  TASK_STATE_PENDING,
  TASK_STATE_RUNNING,
  TASK_STATE_CANCELING,
];

export const TASK_FINAL_STATES = [
  TASK_STATE_COMPLETED,
  TASK_STATE_FAILED,
  TASK_STATE_CANCELLED,
  TASK_STATE_CRASHED,
];

export const MORE_TASKS_STATES = [
  TASK_STATE_SCHEDULED,
  TASK_STATE_CANCELING,
  TASK_STATE_CANCELLED,
  TASK_STATE_CRASHED,
  TASK_STATE_PAUSED,
];

export const CHECK_DEFINITION_RUN_WORKFLOW = "request-check-definition-run";
export const BRANCH_VALIDATE_WORKFLOW = "branch-validate";
export const BRANCH_REBASE_WORKFLOW = "branch-rebase";
export const BRANCH_MERGE_WORKFLOW = "merge-branch-mutation";
export const PROPOSED_CHANGE_MERGE_WORKFLOW = "proposed-change-merge";

export const ARTIFACT_TARGET_CHECK_WORKFLOW = "git-repository-check-artifact-create";
export const ARTIFACT_DEFINITION_CHECK_WORKFLOW = "artifacts-generation-validation";

export const ARTIFACT_CHECK_WORKFLOWS: string[] = [
  ARTIFACT_TARGET_CHECK_WORKFLOW,
  ARTIFACT_DEFINITION_CHECK_WORKFLOW,
];
