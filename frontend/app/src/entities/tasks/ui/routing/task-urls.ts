import { constructPath } from "@/shared/api/rest/fetch";
import { QSP } from "@/shared/config/qsp";

import { getBranchQsp } from "@/entities/branches/ui/routing/branch-urls";
import {
  EXPECTED_START_AFTER_FILTER,
  EXPECTED_START_BEFORE_FILTER,
  WORKFLOW_FILTER,
  WORKFLOW_TYPE_FILTER,
  WORKFLOW_TYPE_INTERNAL,
} from "@/entities/tasks/domain/model/task";

export function getTaskDetailsUrl(taskId: string): string {
  return constructPath(`/tasks/${taskId}`);
}

export function getTasksPageUrl(
  branchName: string,
  filters: { name: string; value: string }[]
): string {
  return constructPath("/tasks", [
    getBranchQsp(branchName),
    {
      name: QSP.FILTER,
      value: JSON.stringify([{ name: "branch__value", value: branchName }, ...filters]),
    },
  ]);
}

export function getTasksListUrl(): string {
  return constructPath("/tasks");
}

export function getScheduledWorkflowsUrl(): string {
  return constructPath("/tasks/scheduled");
}

export function getScheduledWorkflowRunsUrl(
  workflowName: string,
  since: string,
  until: string
): string {
  return constructPath("/tasks", [
    {
      name: QSP.FILTER,
      value: JSON.stringify([
        { name: WORKFLOW_FILTER, value: workflowName },
        { name: WORKFLOW_TYPE_FILTER, value: WORKFLOW_TYPE_INTERNAL },
        { name: EXPECTED_START_AFTER_FILTER, value: since },
        { name: EXPECTED_START_BEFORE_FILTER, value: until },
      ]),
    },
  ]);
}
