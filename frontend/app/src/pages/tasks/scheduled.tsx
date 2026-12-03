import { Button } from "@infrahub/ui";

import { Col } from "@/shared/components/container";
import ErrorScreen from "@/shared/components/errors/error-screen";
import NoDataFound from "@/shared/components/errors/no-data-found";
import { RetryNotice } from "@/shared/components/errors/retry-notice";
import Content from "@/shared/components/layout/content";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";

import { getSummaryWindowHours } from "@/entities/tasks/domain/rules/get-summary-window-hours";
import { useGetScheduledWorkflows } from "@/entities/tasks/ui/queries/get-scheduled-workflows.query";
import { ScheduledWorkflowsTable } from "@/entities/tasks/ui/scheduled-workflows-table";
import { TasksTabs } from "@/entities/tasks/ui/tasks-tabs";

const DESCRIPTION = "Background flows that Infrahub runs on a schedule";

function getDescription(windowHours: number | undefined) {
  if (windowHours === undefined) return DESCRIPTION;

  return `${DESCRIPTION}, with their runs of the last ${windowHours} hours`;
}

export function Component() {
  const { data, error, isRefetchError, isRefetching, refetch } = useGetScheduledWorkflows();
  const windowHours = data ? getSummaryWindowHours(data) : undefined;

  return (
    <Content.Card>
      <Content.CardTitle title="Scheduled flows" description={getDescription(windowHours)} />
      <TasksTabs />
      <ScheduledWorkflowsBody
        data={data}
        error={error}
        windowHours={windowHours}
        isRefetchError={isRefetchError}
        isRefetching={isRefetching}
        onRetry={() => refetch()}
      />
    </Content.Card>
  );
}

interface ScheduledWorkflowsBodyProps {
  data: ReturnType<typeof useGetScheduledWorkflows>["data"];
  error: Error | null;
  windowHours: number | undefined;
  isRefetchError: boolean;
  isRefetching: boolean;
  onRetry: () => void;
}

function ScheduledWorkflowsBody({
  data,
  error,
  windowHours,
  isRefetchError,
  isRefetching,
  onRetry,
}: ScheduledWorkflowsBodyProps) {
  if (!data && !error) return <LoadingIndicator className="p-4" />;

  if (!data) {
    return (
      <ErrorScreen
        message={
          <Col className="items-center gap-1 text-center">
            <span>The scheduled flows could not be loaded.</span>
            <span>Try again. If the error stays, check that the task manager is running.</span>
            <span className="text-foreground-muted text-sm">{error?.message}</span>
            <Button variant="outline" size="xs" isPending={isRefetching} onPress={onRetry}>
              Try again
            </Button>
          </Col>
        }
      />
    );
  }

  return (
    <>
      {data.length === 0 ? (
        <NoDataFound
          title="No scheduled flows"
          message="The task manager has no deployment for the scheduled flows. A task worker creates the deployments when it starts, so check that at least one task worker is running."
        />
      ) : (
        <ScheduledWorkflowsTable workflows={data} windowHours={windowHours} />
      )}
      {isRefetchError && (
        <RetryNotice
          message="The scheduled flows could not be refreshed."
          isRetrying={isRefetching}
          onRetry={onRetry}
        />
      )}
    </>
  );
}
