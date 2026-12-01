import { toDateTime, toDateTimeOrNull } from "@/entities/repository/api/date-time.mappers";
import { getScheduledWorkflowsFromApi } from "@/entities/tasks/api/get-scheduled-workflows-from-api";
import type { ScheduledWorkflow } from "@/entities/tasks/domain/model/scheduled-workflow";

export const getScheduledWorkflows = async (): Promise<ScheduledWorkflow[]> => {
  const { data, errors } = await getScheduledWorkflowsFromApi();

  if (errors) {
    throw new Error(errors.map((e) => e.message).join("; "));
  }

  return data.InfrahubTaskScheduledWorkflows.edges.map((edge) => ({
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
};
