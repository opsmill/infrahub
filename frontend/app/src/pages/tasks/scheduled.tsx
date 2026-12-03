import ErrorScreen from "@/shared/components/errors/error-screen";
import NoDataFound from "@/shared/components/errors/no-data-found";
import Content from "@/shared/components/layout/content";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";

import {
  getSummaryWindowHours,
  type ScheduledWorkflow,
} from "@/entities/tasks/domain/model/scheduled-workflow";
import { useGetScheduledWorkflows } from "@/entities/tasks/ui/queries/get-scheduled-workflows.query";
import { ScheduledWorkflowsTable } from "@/entities/tasks/ui/scheduled-workflows-table";
import { TasksTabs } from "@/entities/tasks/ui/tasks-tabs";

const DESCRIPTION = "Background flows that Infrahub runs on a schedule";

function getDescription(workflows: ScheduledWorkflow[] | undefined) {
  const firstWorkflow = workflows?.[0];
  if (!firstWorkflow) return DESCRIPTION;

  return `${DESCRIPTION}, with their runs of the last ${getSummaryWindowHours(firstWorkflow)} hours`;
}

export function Component() {
  const { data, isPending, error } = useGetScheduledWorkflows();

  return (
    <Content.Card>
      <Content.CardTitle title="Scheduled flows" description={getDescription(data)} />
      <TasksTabs />

      {isPending && <LoadingIndicator className="p-4" />}
      {error && (
        <ErrorScreen
          message={
            <div className="flex flex-col items-center gap-1 text-center">
              <span>The scheduled flows could not be loaded.</span>
              <span>
                Reload the page. If the error stays, check that the task manager is running.
              </span>
              <span className="text-foreground-muted text-sm">{error.message}</span>
            </div>
          }
        />
      )}
      {data && data.length === 0 && (
        <NoDataFound
          title="No scheduled flows"
          message="This tab lists the internal flows that have a schedule and a deployment in the task manager. None was found."
        />
      )}
      {data && data.length > 0 && <ScheduledWorkflowsTable workflows={data} />}
    </Content.Card>
  );
}
