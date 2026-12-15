import type { ResultOf } from "@/shared/api/graphql/client";
import { toDateTime, toDateTimeOrNull } from "@/shared/api/graphql/date-time.mappers";

import type { GET_SCHEDULED_WORKFLOWS } from "@/entities/tasks/api/get-scheduled-workflows-from-api";
import type { ScheduledWorkflow } from "@/entities/tasks/domain/model/scheduled-workflow";

type ScheduledWorkflowConnection = ResultOf<
  typeof GET_SCHEDULED_WORKFLOWS
>["InfrahubTaskScheduledWorkflows"];

export function toScheduledWorkflows(connection: ScheduledWorkflowConnection): ScheduledWorkflow[] {
  return connection.edges.map((edge) => ({
    name: edge.name,
    schedules: edge.schedules,
    paused: edge.paused,
    failedCount: edge.failed_count,
    cancelledCount: edge.cancelled_count,
    windowStart: toDateTime(edge.window_start),
    windowEnd: toDateTime(edge.window_end),
    latestRun: edge.latest_run
      ? {
          id: edge.latest_run.id,
          state: edge.latest_run.state,
          expectedStartTime: toDateTimeOrNull(edge.latest_run.expected_start_time),
          startTime: toDateTimeOrNull(edge.latest_run.start_time),
        }
      : null,
  }));
}
