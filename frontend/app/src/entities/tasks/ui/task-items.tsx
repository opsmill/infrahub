import { Button, Tooltip } from "@infrahub/ui";
import { useAtomValue } from "jotai";
import { InfoIcon } from "lucide-react";
import { useLocation } from "react-router";

import { RefreshButton } from "@/shared/components/buttons/refresh-button";
import { Col, Row } from "@/shared/components/container";
import { LoadFailedScreen } from "@/shared/components/errors/load-failed-screen";
import NoDataFound from "@/shared/components/errors/no-data-found";
import { RetryNotice } from "@/shared/components/errors/retry-notice";
import { DataTable } from "@/shared/components/table/data-table";
import { InfiniteScroll } from "@/shared/components/utils/infinite-scroll";

import { listedBranchesState } from "@/entities/branches/ui/stores/listed-branches.atom";
import { useAppHref } from "@/entities/navigation/ui/routing/use-app-href";
import { ColumnsChecklist } from "@/entities/nodes/columns/ui/columns-editor";
import { ColumnsPickerTrigger } from "@/entities/nodes/columns/ui/columns-picker";
import {
  type ColumnVisibility,
  useCandidateColumnVisibility,
} from "@/entities/nodes/columns/ui/hooks/use-column-visibility";
import { ActiveFilterTags } from "@/entities/nodes/filters/ui/active-filter-tags";
import { useFilters } from "@/entities/nodes/filters/ui/hooks/use-filters";
import { FilterPicker } from "@/entities/nodes/object/ui/filters/filter-picker";
import { FilterSearchInput } from "@/entities/nodes/object/ui/filters/filter-search-input";
import { useGetTaskList } from "@/entities/tasks/ui/queries/get-task-list.query";
import { tasksQueryKeys } from "@/entities/tasks/ui/queries/tasks.query-keys";
import { useTaskUrls } from "@/entities/tasks/ui/routing/task-urls";
import {
  getTaskListColumns,
  taskListGridTemplateColumns,
} from "@/entities/tasks/ui/task-list-table/get-task-list-columns";
import {
  getTaskColumnCandidates,
  getTaskFieldSchemas,
  getTaskFilterDefinitions,
  TASK_FILTER_CONDITIONS,
} from "@/entities/tasks/ui/task-list-table/task-list-fields";
import { useTaskListFilters } from "@/entities/tasks/ui/use-task-list-filters";

const REFRESHED_QUERY_KEYS = [tasksQueryKeys.all];

const HIDDEN_INTERNAL_RUNS_DETAILS =
  "The runs of scheduled tasks and of most other internal tasks are hidden. Set Type to Internal or All to view them.";

interface TaskItemsProps {
  relatedNodeId?: string;
}

export function TaskItems({ relatedNodeId }: TaskItemsProps) {
  const taskUrls = useTaskUrls();
  const appHref = useAppHref();

  const { pathname } = useLocation();
  const branches = useAtomValue(listedBranchesState);
  const [filters, setFilters] = useFilters();
  const { requestFilters } = useTaskListFilters(relatedNodeId);

  const fields = getTaskFieldSchemas(branches.map((branch) => branch.name));
  const filterDefinitions = getTaskFilterDefinitions(fields);
  const showRelatedNodes = !relatedNodeId;
  const columns = useCandidateColumnVisibility(
    getTaskColumnCandidates(fields, { showRelatedNodes })
  );

  const getTaskUrl = (id: string) => {
    if (!relatedNodeId) {
      return taskUrls.details(id);
    }

    // pathname already ends in /tasks (parent route is the tasks tab); append /:taskId
    return appHref(`${pathname.replace(/\/$/, "")}/${id}`);
  };

  return (
    <>
      <Col className="shrink-0 gap-0">
        <Row className="p-2">
          <RefreshButton
            className="rounded-md border-border-strong"
            queryKeys={REFRESHED_QUERY_KEYS}
          />
          <FilterSearchInput placeholder="Filter tasks..." />
          <ColumnsPickerTrigger customizedColumnCount={columns.customizedColumnCount}>
            <ColumnsChecklist columns={columns} />
          </ColumnsPickerTrigger>
          <FilterPicker
            filterDefinitions={filterDefinitions.list}
            filterConditions={TASK_FILTER_CONDITIONS}
            filters={filters}
          />
          {!requestFilters.workflowType && <HiddenInternalRunsNote />}
        </Row>

        <ActiveFilterTags
          filters={filters}
          setFilters={setFilters}
          filterDefinitions={filterDefinitions.byName}
          filterConditions={TASK_FILTER_CONDITIONS}
        />
      </Col>

      <TaskListTable
        requestFilters={requestFilters}
        columns={getTaskListColumns({
          fields,
          getTaskUrl,
          showRelatedNodes,
          hideColumn: columns.hideColumn,
        })}
        columnVisibility={columns.columnVisibility}
        hasFilters={filters.length > 0}
      />
    </>
  );
}

// With no type selected, the task request leaves out the runs that do not carry the Infrahub tag.
function HiddenInternalRunsNote() {
  return (
    <Tooltip message={HIDDEN_INTERNAL_RUNS_DETAILS}>
      <Button
        variant="ghost"
        size="sm"
        shape="square"
        aria-label="Most internal runs are hidden"
        isDisabledAndFocusable
        className="shrink-0"
      >
        <InfoIcon />
      </Button>
    </Tooltip>
  );
}

interface TaskListTableProps {
  requestFilters: ReturnType<typeof useTaskListFilters>["requestFilters"];
  columns: ReturnType<typeof getTaskListColumns>;
  columnVisibility: ColumnVisibility["columnVisibility"];
  hasFilters: boolean;
}

function TaskListTable({
  requestFilters,
  columns,
  columnVisibility,
  hasFilters,
}: TaskListTableProps) {
  const {
    data,
    error,
    fetchNextPage,
    hasNextPage,
    isPending,
    isFetchingNextPage,
    isFetchNextPageError,
    isRefetchError,
    isRefetching,
    refetch,
  } = useGetTaskList(requestFilters);

  if (!data && error) {
    return (
      <LoadFailedScreen
        message={
          <Col className="items-center gap-1 text-center">
            <span>The tasks could not be loaded.</span>
            <span>Try again. If the error stays, check that the task manager is running.</span>
            <span className="text-foreground-muted">{error.message}</span>
          </Col>
        }
        action={{ label: "Try again", onPress: () => refetch(), isPending: isRefetching }}
      />
    );
  }

  // A run that starts between two page loads shifts the offsets, so a later page can repeat a task.
  const tasks = [...new Map((data?.pages.flat() ?? []).map((task) => [task.id, task])).values()];

  return (
    <InfiniteScroll
      scrollX
      className="bg-table-frame"
      hasNextPage={hasNextPage && !isFetchNextPageError}
      onLoadMore={fetchNextPage}
    >
      <DataTable
        columns={columns}
        columnVisibility={columnVisibility}
        data={tasks}
        getRowId={(task) => task.id}
        gridTemplateColumns={taskListGridTemplateColumns}
        isLoading={isPending || isFetchingNextPage}
        renderEmpty={() => (
          <NoDataFound
            title="No tasks"
            message={
              hasFilters
                ? "No task matches the filters. Change or remove a filter."
                : "No task has run yet."
            }
          />
        )}
        semanticTable
        skeletonShowSelection={false}
        data-testid="task-table"
      />

      {isFetchNextPageError && (
        <RetryNotice
          message="The next tasks could not be loaded."
          isRetrying={isFetchingNextPage}
          onRetry={() => fetchNextPage()}
        />
      )}

      {isRefetchError && (
        <RetryNotice
          message="The tasks could not be refreshed."
          isRetrying={isRefetching}
          onRetry={() => refetch()}
        />
      )}
    </InfiniteScroll>
  );
}
