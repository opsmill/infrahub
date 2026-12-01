import { useLocation } from "react-router";

import { constructPath } from "@/shared/api/rest/fetch";
import { RefreshButton } from "@/shared/components/buttons/refresh-button";
import { Col, Row } from "@/shared/components/container";
import { DateDisplay } from "@/shared/components/display/date-display";
import { InlineDisplay } from "@/shared/components/display/inline-display";
import ErrorScreen from "@/shared/components/errors/error-screen";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { Table, type tColumn } from "@/shared/components/table/table";
import { Id } from "@/shared/components/ui/id";
import { Link } from "@/shared/components/ui/link";
import { Pagination } from "@/shared/components/ui/pagination";
import { QSP } from "@/shared/config/qsp";

import { SEARCH_ANY_FILTER } from "@/entities/nodes/filters/domain/model/filter";
import { useFilters } from "@/entities/nodes/filters/ui/hooks/use-filters";
import { FilterSearchInput } from "@/entities/nodes/object/ui/filters/filter-search-input";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import {
  EXPECTED_START_AFTER_FILTER,
  WORKFLOW_FILTER,
  WORKFLOW_TYPE_FILTER,
  WORKFLOW_TYPE_LABELS,
} from "@/entities/tasks/domain/model/task";
import { useGetTaskCount } from "@/entities/tasks/ui/queries/get-task-count.query";
import { useGetTaskList } from "@/entities/tasks/ui/queries/get-task-list.query";
import { tasksQueryKeys } from "@/entities/tasks/ui/queries/tasks.query-keys";
import { getTaskDetailsUrl } from "@/entities/tasks/ui/routing/task-urls";
import { TaskFilters } from "@/entities/tasks/ui/task-filters";
import { getStateBadge } from "@/entities/tasks/ui/task-item-details";
import { TaskRunScopeNotice } from "@/entities/tasks/ui/task-run-scope-notice";

const REFRESHED_QUERY_KEYS = [tasksQueryKeys.all];

interface TaskItemsProps {
  relatedNodeId?: string;
}

export function TaskItems({ relatedNodeId }: TaskItemsProps) {
  const location = useLocation();
  const [filters, setFilters] = useFilters();

  const search = filters.find((filter) => filter.name === SEARCH_ANY_FILTER)?.value;
  const branchName = filters.find((filter) => filter.name === "branch__value")?.value;
  const state = filters.find((filter) => filter.name === "state__value")?.value;
  const node = filters.find((filter) => filter.name === "node__value")?.value;
  const workflowType = filters.find((filter) => filter.name === WORKFLOW_TYPE_FILTER)?.value;
  const workflow = filters.find((filter) => filter.name === WORKFLOW_FILTER)?.value;
  const expectedStartAfter = filters.find(
    (filter) => filter.name === EXPECTED_START_AFTER_FILTER
  )?.value;

  const { pathname } = location;

  const relatedNode = relatedNodeId || node;

  const requestFilters = {
    search,
    branchName,
    state,
    relatedNodeIds: relatedNode ? [relatedNode] : undefined,
    workflowType: workflowType ? [workflowType] : undefined,
    workflow: workflow ? [workflow] : undefined,
    expectedStartAfter,
  };

  const clearRunScope = () => {
    setFilters(
      filters.filter(
        (filter) => filter.name !== WORKFLOW_FILTER && filter.name !== EXPECTED_START_AFTER_FILTER
      )
    );
  };

  const {
    data: count,
    isPending: isPendingCount,
    error: errorCount,
  } = useGetTaskCount(requestFilters);

  const { data, error, isPending: loading } = useGetTaskList(requestFilters);

  if (isPendingCount) {
    return <LoadingIndicator className="h-full p-4" />;
  }

  if (error || errorCount) {
    return <ErrorScreen message="Something went wrong when fetching list." />;
  }

  const columns = [
    {
      name: "title",
      label: "Title",
    },
    {
      name: "branch",
      label: "Branch",
    },
    {
      name: "state",
      label: "State",
    },
    !relatedNodeId && {
      name: "related_nodes",
      label: "Related nodes",
    },
    {
      name: "progress",
      label: "Progress",
    },
    {
      name: "workflow",
      label: "Workflow",
    },
    {
      name: "workflow_type",
      label: "Type",
    },
    {
      name: "updated_at",
      label: "Updated at",
    },
  ].filter((v): v is tColumn => !!v);

  const getUrl = (id: string) => {
    if (!relatedNodeId) {
      return getTaskDetailsUrl(id);
    }

    // pathname already ends in /tasks (parent route is the tasks tab); append /:taskId
    return constructPath(`${pathname.replace(/\/$/, "")}/${id}`);
  };

  const rows = data?.map((task) => {
    return {
      link: getUrl(task.id),
      values: {
        title: {
          display: task.title,
        },
        branch: {
          display: task.branch,
        },
        state: {
          display: task.state ? getStateBadge[task.state] : null,
        },
        related_nodes: {
          display: (
            <InlineDisplay
              items={task.related_nodes?.filter((n) => !!n) ?? []}
              render={(item) => {
                if (typeof item === "string") return null;

                if (!item.id || !item.kind) return null;

                return (
                  <Link
                    key={item.id}
                    to={getObjectDetailsUrl(item.kind, item.id, [
                      { name: QSP.BRANCH, value: task.branch },
                    ])}
                  >
                    <Id
                      id={item.id}
                      kind={item.kind}
                      branch={task.branch}
                      date={new Date(task.updated_at)}
                      preventCopy
                    />
                  </Link>
                );
              }}
            />
          ),
        },
        progress: {
          display: task.progress,
        },
        workflow: {
          display: task.workflow,
        },
        workflow_type: {
          display: task.workflow_type ? WORKFLOW_TYPE_LABELS[task.workflow_type] : null,
        },
        updated_at: {
          display: <DateDisplay date={task.updated_at} />,
        },
      },
    };
  });

  return (
    <Col className="gap-0">
      <Row className="p-2">
        <RefreshButton
          className="rounded-md border-border-strong"
          queryKeys={REFRESHED_QUERY_KEYS}
        />
        <FilterSearchInput placeholder="Filter tasks..." />
        <TaskFilters />
      </Row>

      <TaskRunScopeNotice workflow={workflow} since={expectedStartAfter} onClear={clearRunScope} />

      {loading && !rows && <LoadingIndicator className="p-4" />}

      {rows && (
        <div>
          <Table columns={columns} rows={rows} className="border-none" />

          <Pagination count={count} />
        </div>
      )}
    </Col>
  );
}
