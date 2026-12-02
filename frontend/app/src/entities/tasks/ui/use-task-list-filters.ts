import { SEARCH_ANY_FILTER } from "@/entities/nodes/filters/domain/model/filter";
import { useFilters } from "@/entities/nodes/filters/ui/hooks/use-filters";
import {
  EXPECTED_START_AFTER_FILTER,
  EXPECTED_START_BEFORE_FILTER,
  WORKFLOW_FILTER,
  WORKFLOW_TYPE_FILTER,
  WORKFLOW_TYPES,
  type WorkflowType,
} from "@/entities/tasks/domain/model/task";

// The API rejects a time without a timezone, so such a value is left out like any other invalid one.
const TIME_WITH_TIMEZONE = /(Z|[+-]\d{2}:\d{2})$/;

const isWorkflowType = (value: string): value is WorkflowType =>
  (WORKFLOW_TYPES as readonly string[]).includes(value);

const toTimeWithTimezone = (value: string | undefined) =>
  value && TIME_WITH_TIMEZONE.test(value) && !Number.isNaN(Date.parse(value)) ? value : undefined;

export function useTaskListFilters(relatedNodeId?: string) {
  const [filters] = useFilters();

  const findValue = (name: string) => filters.find((filter) => filter.name === name)?.value;

  const workflowTypeValue = findValue(WORKFLOW_TYPE_FILTER);
  const workflowType =
    workflowTypeValue && isWorkflowType(workflowTypeValue) ? workflowTypeValue : undefined;
  const workflow = findValue(WORKFLOW_FILTER);
  const expectedStartAfter = toTimeWithTimezone(findValue(EXPECTED_START_AFTER_FILTER));
  const expectedStartBefore = toTimeWithTimezone(findValue(EXPECTED_START_BEFORE_FILTER));
  const relatedNode = relatedNodeId || findValue("node__value");

  return {
    workflow,
    expectedStartAfter,
    expectedStartBefore,
    requestFilters: {
      search: findValue(SEARCH_ANY_FILTER),
      branchName: findValue("branch__value"),
      state: findValue("state__value"),
      relatedNodeIds: relatedNode ? [relatedNode] : undefined,
      workflowType: workflowType ? [workflowType] : undefined,
      workflow: workflow ? [workflow] : undefined,
      expectedStartAfter,
      expectedStartBefore,
    },
  };
}
