import { differenceInHours } from "date-fns";

import type { TaskState } from "@/entities/tasks/domain/model/task";

export type ScheduledWorkflowRun = {
  id: string;
  state: TaskState | null;
  expectedStartTime: string | null;
  startTime: string | null;
};

export type ScheduledWorkflow = {
  name: string;
  schedules: string[];
  paused: boolean;
  failedCount: number;
  cancelledCount: number;
  windowStart: string;
  windowEnd: string;
  latestRun: ScheduledWorkflowRun | null;
};

export function getSummaryWindowHours({ windowStart, windowEnd }: ScheduledWorkflow): number {
  return differenceInHours(new Date(windowEnd), new Date(windowStart));
}
