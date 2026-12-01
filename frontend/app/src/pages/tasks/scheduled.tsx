import ErrorScreen from "@/shared/components/errors/error-screen";
import Content from "@/shared/components/layout/content";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";

import { useGetScheduledWorkflows } from "@/entities/tasks/ui/queries/get-scheduled-workflows.query";
import { ScheduledWorkflowsTable } from "@/entities/tasks/ui/scheduled-workflows-table";
import { TasksTabs } from "@/entities/tasks/ui/tasks-tabs";

export function Component() {
  const { data, isPending, error } = useGetScheduledWorkflows();

  return (
    <Content.Card>
      <Content.CardTitle
        title="Scheduled flows"
        description="Background flows that Infrahub runs on a schedule, with their runs of the last 24 hours"
      />
      <TasksTabs />

      {isPending && <LoadingIndicator className="p-4" />}
      {error && <ErrorScreen message={error.message} />}
      {data && <ScheduledWorkflowsTable workflows={data} />}
    </Content.Card>
  );
}
