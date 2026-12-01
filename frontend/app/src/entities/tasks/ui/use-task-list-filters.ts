import { SEARCH_ANY_FILTER } from "@/entities/nodes/filters/domain/model/filter";
import { useFilters } from "@/entities/nodes/filters/ui/hooks/use-filters";
import {
  EXPECTED_START_AFTER_FILTER,
  EXPECTED_START_BEFORE_FILTER,
  WORKFLOW_FILTER,
  WORKFLOW_TYPE_FILTER,
} from "@/entities/tasks/domain/model/task";

export function useTaskListFilters(relatedNodeId?: string) {
  const [filters] = useFilters();

  const findValue = (name: string) => filters.find((filter) => filter.name === name)?.value;

  const workflowType = findValue(WORKFLOW_TYPE_FILTER);
  const workflow = findValue(WORKFLOW_FILTER);
  const expectedStartAfter = findValue(EXPECTED_START_AFTER_FILTER);
  const relatedNode = relatedNodeId || findValue("node__value");

  return {
    workflow,
    expectedStartAfter,
    requestFilters: {
      search: findValue(SEARCH_ANY_FILTER),
      branchName: findValue("branch__value"),
      state: findValue("state__value"),
      relatedNodeIds: relatedNode ? [relatedNode] : undefined,
      workflowType: workflowType ? [workflowType] : undefined,
      workflow: workflow ? [workflow] : undefined,
      expectedStartAfter,
      expectedStartBefore: findValue(EXPECTED_START_BEFORE_FILTER),
    },
  };
}
