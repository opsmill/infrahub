import { differenceInHours } from "date-fns";

import type { ScheduledWorkflow } from "@/entities/tasks/domain/model/scheduled-workflow";

// Every flow is counted over the same window, so the first one gives its length.
export function getSummaryWindowHours(workflows: ScheduledWorkflow[]): number | undefined {
  const [firstWorkflow] = workflows;
  if (!firstWorkflow) return undefined;

  return differenceInHours(new Date(firstWorkflow.windowEnd), new Date(firstWorkflow.windowStart), {
    roundingMethod: "round",
  });
}
