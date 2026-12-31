import { useAtomValue } from "jotai";
import React from "react";
import { resolvePath } from "react-router";

import { QSP } from "@/shared/config/qsp";
import { SelectionNavigationContext } from "@/shared/routing/navigation";
import { type AppHrefOptions, useAppHref } from "@/shared/routing/use-app-href";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { defaultBranchNameAtom } from "@/entities/branches/ui/stores/listed-branches.atom";
import {
  EXPECTED_START_AFTER_FILTER,
  EXPECTED_START_BEFORE_FILTER,
  WORKFLOW_FILTER,
  WORKFLOW_TYPE_FILTER,
  WORKFLOW_TYPE_INTERNAL,
} from "@/entities/tasks/domain/model/task";

type TaskFilter = { name: string; value: string };

export const TASK_LIST_PATH = "/tasks";

export function getTaskPath(id: string, listPath = TASK_LIST_PATH) {
  return resolvePath(id, listPath).pathname;
}

export function useTaskUrls() {
  const href = useAppHref();
  const list = (options?: AppHrefOptions) => href(TASK_LIST_PATH, options);
  return {
    list,
    details: (id: string, listPath?: string) => href(getTaskPath(id, listPath)),
    scheduled: () => href(`${TASK_LIST_PATH}/scheduled`),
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

export function useBranchTaskUrls(viewedBranch?: string) {
  const { list } = useTaskUrls();
  const { currentBranch } = useCurrentBranch();
  const defaultName = useAtomValue(defaultBranchNameAtom);
  const selected = React.use(SelectionNavigationContext)?.edits?.[QSP.BRANCH];
  const branchName =
    viewedBranch ?? (selected === null ? defaultName : (selected ?? currentBranch.name));

  return {
    branchName,
    list(filters: TaskFilter[] = []) {
      return list({
        branch: viewedBranch && viewedBranch === defaultName ? null : viewedBranch,
        query: {
          [QSP.FILTER]: branchName
            ? JSON.stringify([{ name: "branch__value", value: branchName }, ...filters])
            : undefined,
        },
      });
    },
  };
}
