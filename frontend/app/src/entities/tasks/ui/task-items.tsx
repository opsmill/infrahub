import { useAtomValue } from "jotai";
import { useLocation } from "react-router";

import { constructPath } from "@/shared/api/rest/fetch";
import { RefreshButton } from "@/shared/components/buttons/refresh-button";
import { Col, Row } from "@/shared/components/container";
import { LoadFailedScreen } from "@/shared/components/errors/load-failed-screen";
import NoDataFound from "@/shared/components/errors/no-data-found";
import { RetryNotice } from "@/shared/components/errors/retry-notice";
import { DataTable } from "@/shared/components/table/data-table";
import { InfiniteScroll } from "@/shared/components/utils/infinite-scroll";

import { branchesState } from "@/entities/branches/stores";
import { ActiveFilterTags } from "@/entities/nodes/filters/ui/active-filter-tags";
import { useFilters } from "@/entities/nodes/filters/ui/hooks/use-filters";
import { FilterPicker } from "@/entities/nodes/object/ui/filters/filter-picker";
import { FilterSearchInput } from "@/entities/nodes/object/ui/filters/filter-search-input";
import { useGetTaskList } from "@/entities/tasks/ui/queries/get-task-list.query";
import { tasksQueryKeys } from "@/entities/tasks/ui/queries/tasks.query-keys";
import { getTaskDetailsUrl } from "@/entities/tasks/ui/routing/task-urls";
import {
  getTaskTableColumns,
  taskGridTemplateColumns,
} from "@/entities/tasks/ui/task-table/get-task-table-columns";
import {
  getTaskFieldSchemas,
  getTaskFilterDefinitions,
  TASK_FILTER_CONDITIONS,
} from "@/entities/tasks/ui/task-table/task-table-fields";
import { useTaskListFilters } from "@/entities/tasks/ui/use-task-list-filters";

const REFRESHED_QUERY_KEYS = [tasksQueryKeys.all];

interface TaskItemsProps {
  relatedNodeId?: string;
}

export function TaskItems({ relatedNodeId }: TaskItemsProps) {
  const { pathname } = useLocation();
  const branches = useAtomValue(branchesState);
  const [filters, setFilters] = useFilters();
  const { requestFilters } = useTaskListFilters(relatedNodeId);

  const fields = getTaskFieldSchemas(branches.map((branch) => branch.name));
  const filterDefinitions = getTaskFilterDefinitions(fields);

  const getTaskUrl = (id: string) => {
    if (!relatedNodeId) {
      return getTaskDetailsUrl(id);
    }

    // pathname already ends in /tasks (parent route is the tasks tab); append /:taskId
    return constructPath(`${pathname.replace(/\/$/, "")}/${id}`);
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
          <FilterPicker
            filterDefinitions={filterDefinitions.list}
            filterConditions={TASK_FILTER_CONDITIONS}
            filters={filters}
          />
        </Row>

        <ActiveFilterTags
          filters={filters}
          setFilters={setFilters}
          filterDefinitions={filterDefinitions.byName}
          filterConditions={TASK_FILTER_CONDITIONS}
        />
      </Col>

      <TaskTable
        requestFilters={requestFilters}
        columns={getTaskTableColumns({
          fields,
          getTaskUrl,
          showRelatedNodes: !relatedNodeId,
        })}
        hasFilters={filters.length > 0}
      />
    </>
  );
}

interface TaskTableProps {
  requestFilters: ReturnType<typeof useTaskListFilters>["requestFilters"];
  columns: ReturnType<typeof getTaskTableColumns>;
  hasFilters: boolean;
}

function TaskTable({ requestFilters, columns, hasFilters }: TaskTableProps) {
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
          <>
            <span>The tasks could not be loaded.</span>
            <span className="text-foreground-muted">{error.message}</span>
          </>
        }
        action={{ label: "Try again", onPress: () => refetch() }}
      />
    );
  }

  return (
    <InfiniteScroll
      scrollX
      className="bg-table-frame"
      hasNextPage={hasNextPage && !isFetchNextPageError}
      onLoadMore={fetchNextPage}
    >
      <DataTable
        columns={columns}
        data={data?.pages.flat() ?? []}
        getRowId={(task) => task.id}
        gridTemplateColumns={taskGridTemplateColumns}
        isLoading={isPending || isFetchingNextPage}
        renderEmpty={() => (
          <NoDataFound
            title="No tasks"
            message={hasFilters ? "No task matches the filters." : "No task has run yet."}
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
