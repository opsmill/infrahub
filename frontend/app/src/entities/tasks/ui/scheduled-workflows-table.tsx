import { DateDisplay } from "@/shared/components/display/date-display";
import { Table } from "@/shared/components/table/table";
import { Badge } from "@/shared/components/ui/badge";

import {
  getSummaryWindowHours,
  type ScheduledWorkflow,
} from "@/entities/tasks/domain/model/scheduled-workflow";
import type { TaskState } from "@/entities/tasks/domain/model/task";
import {
  getScheduledWorkflowRunsUrl,
  getTaskDetailsUrl,
} from "@/entities/tasks/ui/routing/task-urls";
import { getStateBadge } from "@/entities/tasks/ui/task-item-details";

// Every row is counted over the same window, so the first row gives its length.
function getColumns(workflows: ScheduledWorkflow[]) {
  const windowLabel = workflows[0] ? ` (${getSummaryWindowHours(workflows[0])}h)` : "";

  return [
    { name: "name", label: "Flow" },
    { name: "schedule", label: "Schedule" },
    { name: "latest_state", label: "Latest run" },
    { name: "latest_time", label: "Latest run time" },
    { name: "failed", label: `Failed${windowLabel}` },
    { name: "cancelled", label: `Cancelled${windowLabel}` },
  ];
}

interface ScheduledWorkflowsTableProps {
  workflows: ScheduledWorkflow[];
}

export function ScheduledWorkflowsTable({ workflows }: ScheduledWorkflowsTableProps) {
  const rows = workflows.map((workflow) => {
    const latestRunTime = workflow.latestRun?.startTime ?? workflow.latestRun?.expectedStartTime;

    return {
      link: getScheduledWorkflowRunsUrl(workflow.name, workflow.windowStart, workflow.windowEnd),
      values: {
        name: {
          value: workflow.name,
          display: <span data-testid="scheduled-workflow-name">{workflow.name}</span>,
        },
        schedule: {
          value: workflow.schedules.join(", "),
          display: (
            <span className="flex items-center gap-2">
              {workflow.schedules.length > 0 ? (
                <code>{workflow.schedules.join(", ")}</code>
              ) : (
                <span>No active schedule</span>
              )}
              {workflow.paused && <Badge variant="yellow">Paused</Badge>}
            </span>
          ),
        },
        latest_state: {
          value: workflow.latestRun?.state ?? null,
          link: workflow.latestRun ? getTaskDetailsUrl(workflow.latestRun.id) : undefined,
          display: workflow.latestRun ? (
            <LatestRunState state={workflow.latestRun.state} />
          ) : (
            "No run yet"
          ),
        },
        latest_time: {
          value: latestRunTime ?? null,
          display: latestRunTime ? <DateDisplay date={latestRunTime} /> : null,
        },
        failed: {
          value: workflow.failedCount,
          display: <FailureCount count={workflow.failedCount} />,
        },
        cancelled: {
          value: workflow.cancelledCount,
          display: <FailureCount count={workflow.cancelledCount} />,
        },
      },
    };
  });

  return <Table columns={getColumns(workflows)} rows={rows} className="border-none" />;
}

function LatestRunState({ state }: { state: TaskState | null }) {
  return state ? getStateBadge[state] : <span>Unknown</span>;
}

function FailureCount({ count }: { count: number }) {
  if (count === 0) return <span>0</span>;

  return (
    <Badge variant="red" data-testid="scheduled-workflow-failures">
      {count}
    </Badge>
  );
}
