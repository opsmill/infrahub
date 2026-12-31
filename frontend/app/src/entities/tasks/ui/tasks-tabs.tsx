import { Spinner } from "@infrahub/ui";
import { keepPreviousData } from "@tanstack/react-query";

import { Row } from "@/shared/components/container";
import { Badge } from "@/shared/components/ui/badge";
import { LinkTab } from "@/shared/components/ui/link";

import { useGetTaskCount } from "@/entities/tasks/ui/queries/get-task-count.query";
import { useTaskUrls } from "@/entities/tasks/ui/routing/task-urls";
import { useTaskListFilters } from "@/entities/tasks/ui/use-task-list-filters";

export function TasksTabs() {
  const taskUrls = useTaskUrls();

  return (
    <nav aria-label="Tabs">
      <Row className="gap-4 border-b px-4">
        <TaskListTab />
        <LinkTab to={taskUrls.scheduled()}>Scheduled tasks</LinkTab>
      </Row>
    </nav>
  );
}

function TaskListTab() {
  const taskUrls = useTaskUrls();

  const { requestFilters } = useTaskListFilters();
  const {
    data: count,
    isPending,
    isPlaceholderData,
  } = useGetTaskCount(requestFilters, { placeholderData: keepPreviousData });

  return (
    <LinkTab to={taskUrls.list()}>
      Tasks
      {/* The previous filters' count stays as placeholder data until the new count loads. */}
      {isPending || isPlaceholderData ? (
        <Spinner />
      ) : (
        count !== undefined && (
          <Badge className="rounded-full font-medium text-subtle">{count}</Badge>
        )
      )}
    </LinkTab>
  );
}
