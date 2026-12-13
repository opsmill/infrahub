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
