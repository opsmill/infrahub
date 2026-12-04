import type { ResultOf } from "@/shared/api/graphql/client";

import type { GET_SCHEDULED_WORKFLOWS } from "@/entities/tasks/api/get-scheduled-workflows-from-api";
import type {
  ScheduledWorkflow,
  ScheduledWorkflowRun,
} from "@/entities/tasks/domain/model/scheduled-workflow";

export type ScheduledWorkflowsWire = ResultOf<
  typeof GET_SCHEDULED_WORKFLOWS
>["InfrahubTaskScheduledWorkflows"];

type ScheduledWorkflowEdgeWire = ScheduledWorkflowsWire["edges"][number];

export const SCHEDULED_WINDOW_START = "2026-11-30T12:00:00+00:00";
export const SCHEDULED_WINDOW_END = "2026-12-01T12:00:00+00:00";

export const generateScheduledWorkflowRun = (
  overrides: Partial<ScheduledWorkflowRun> = {}
): ScheduledWorkflowRun => ({
  id: "run-1",
  state: "COMPLETED",
  expectedStartTime: "2026-12-01T11:59:00+00:00",
  startTime: "2026-12-01T11:59:01+00:00",
  ...overrides,
});

export const generateScheduledWorkflow = (
  overrides: Partial<ScheduledWorkflow> = {}
): ScheduledWorkflow => ({
  name: "clean-up-deadlocks",
  schedules: ["* * * * *"],
  paused: false,
  failedCount: 0,
  cancelledCount: 0,
  windowStart: SCHEDULED_WINDOW_START,
  windowEnd: SCHEDULED_WINDOW_END,
  latestRun: generateScheduledWorkflowRun(),
  ...overrides,
});

export const generateScheduledWorkflowEdge = (
  overrides: Partial<ScheduledWorkflowEdgeWire> = {}
): ScheduledWorkflowEdgeWire => ({
  name: "clean-up-deadlocks",
  schedules: ["* * * * *"],
  paused: false,
  failed_count: 0,
  cancelled_count: 0,
  window_start: SCHEDULED_WINDOW_START,
  window_end: SCHEDULED_WINDOW_END,
  latest_run: {
    id: "run-1",
    state: "COMPLETED",
    expected_start_time: "2026-12-01T11:59:00+00:00",
    start_time: "2026-12-01T11:59:01+00:00",
  },
  ...overrides,
});
