import { QSP } from "@/shared/config/qsp";
import { type AppHrefOptions, useAppHref } from "@/shared/routing/use-app-href";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import {
  EXPECTED_START_AFTER_FILTER,
  EXPECTED_START_BEFORE_FILTER,
  WORKFLOW_FILTER,
  WORKFLOW_TYPE_FILTER,
  WORKFLOW_TYPE_INTERNAL,
} from "@/entities/tasks/domain/model/task";

type TaskFilter = { name: string; value: string };

export function getTaskPath(id: string) {
  return `/tasks/${id}`;
}

export function useTaskUrls() {
  const href = useAppHref();
  const { currentBranch } = useCurrentBranch();
  const list = (options?: AppHrefOptions) => href("/tasks", options);
  return {
    list,
    details: (id: string) => href(getTaskPath(id)),
    scheduled: () => href("/tasks/scheduled"),
    forBranch(branchName: string, filters: TaskFilter[] = []) {
      return list({
        branch: branchName === currentBranch.name ? undefined : branchName,
        query: {
          [QSP.FILTER]: JSON.stringify([{ name: "branch__value", value: branchName }, ...filters]),
        },
      });
    },
    scheduledRuns(workflowName: string, since: string, until: string) {
      return list({
        query: {
          [QSP.FILTER]: JSON.stringify([
            { name: WORKFLOW_FILTER, value: workflowName },
            { name: WORKFLOW_TYPE_FILTER, value: WORKFLOW_TYPE_INTERNAL },
            { name: EXPECTED_START_AFTER_FILTER, value: since },
            { name: EXPECTED_START_BEFORE_FILTER, value: until },
          ]),
        },
      });
    },
  };
}
