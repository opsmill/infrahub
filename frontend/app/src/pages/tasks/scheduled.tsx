import { Col } from "@/shared/components/container";
import { LoadFailedScreen } from "@/shared/components/errors/load-failed-screen";
import NoDataFound from "@/shared/components/errors/no-data-found";
import { RetryNotice } from "@/shared/components/errors/retry-notice";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";

import { getSummaryWindowHours } from "@/entities/tasks/domain/rules/get-summary-window-hours";
import { useGetScheduledWorkflows } from "@/entities/tasks/ui/queries/get-scheduled-workflows.query";
import { ScheduledWorkflowsTable } from "@/entities/tasks/ui/scheduled-workflows-table";

export function Component() {
  const { data, error, isRefetchError, isRefetching, refetch } = useGetScheduledWorkflows();
  const windowHours = data ? getSummaryWindowHours(data) : undefined;

  return (
    <ScheduledWorkflowsBody
      data={data}
      error={error}
      windowHours={windowHours}
      isRefetchError={isRefetchError}
      isRefetching={isRefetching}
      onRetry={() => refetch()}
    />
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
      <LoadFailedScreen
        message={
          <Col className="items-center gap-1 text-center">
            <span>The scheduled flows could not be loaded.</span>
            <span>Try again. If the error stays, check that the task manager is running.</span>
            <span className="text-foreground-muted">{error?.message}</span>
          </Col>
        }
        action={{ label: "Try again", onPress: onRetry, isPending: isRefetching }}
      />
    );
  }

  return (
    <>
      {data.length === 0 ? (
        <NoDataFound
          title="No scheduled flows"
          message="The task manager has no deployment for the scheduled flows. The API server creates the deployments when it starts, so restart the API server to create them."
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
