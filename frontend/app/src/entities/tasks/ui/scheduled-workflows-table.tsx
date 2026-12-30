import { Col } from "@/shared/components/container";
import { DateDisplay } from "@/shared/components/display/date-display";
import { Table } from "@/shared/components/table/table";
import { Badge } from "@/shared/components/ui/badge";

import type { ScheduledWorkflow } from "@/entities/tasks/domain/model/scheduled-workflow";
import type { TaskState } from "@/entities/tasks/domain/model/task";
import { describeCronSchedule } from "@/entities/tasks/domain/rules/describe-cron-schedule";
import { getCronFields, getCronFieldWidth } from "@/entities/tasks/domain/rules/get-cron-fields";
import {
  getScheduledWorkflowRunsUrl,
  getTaskDetailsUrl,
} from "@/entities/tasks/ui/routing/task-urls";
import { getStateBadge } from "@/entities/tasks/ui/task-item-details";

function getColumns(windowHours: number | undefined) {
  const windowLabel = windowHours === undefined ? "" : ` (${windowHours}h)`;

  return [
    { name: "name", label: "Task" },
    { name: "schedule", label: "Schedule" },
    { name: "latest_state", label: "Latest run" },
    { name: "latest_time", label: "Latest run time" },
    { name: "failed", label: `Failed${windowLabel}` },
    { name: "cancelled", label: `Cancelled${windowLabel}` },
  ];
}

interface ScheduledWorkflowsTableProps {
  workflows: ScheduledWorkflow[];
  windowHours?: number;
}

export function ScheduledWorkflowsTable({ workflows, windowHours }: ScheduledWorkflowsTableProps) {
  const cronFieldWidth = getCronFieldWidth(workflows.flatMap((workflow) => workflow.schedules));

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
                <Col className="gap-0.5">
                  {workflow.schedules.map((cron) => (
                    <CronScheduleDisplay key={cron} cron={cron} fieldWidth={cronFieldWidth} />
                  ))}
                </Col>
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

  return <Table columns={getColumns(windowHours)} rows={rows} className="border-none" />;
}

interface CronScheduleDisplayProps {
  cron: string;
  /** The width of every field in characters, the same for every row so that the fields line up evenly. */
  fieldWidth: number;
}

function CronScheduleDisplay({ cron, fieldWidth }: CronScheduleDisplayProps) {
  const description = describeCronSchedule(cron);
  const fields = getCronFields(cron);

  return (
    <span className="flex items-center gap-2 whitespace-nowrap">
      <Badge className="font-normal tabular-nums">
        {fields ? (
          <>
            <span className="sr-only">{cron}</span>
            <span
              aria-hidden="true"
              className="grid justify-items-center gap-x-1.5"
              style={{ gridTemplateColumns: `repeat(${fields.length}, ${fieldWidth}ch)` }}
            >
              {fields.map((field) => (
                <span key={field.name}>{field.value}</span>
              ))}
            </span>
          </>
        ) : (
          cron
        )}
      </Badge>
      {description && <span>{description}</span>}
    </span>
  );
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
