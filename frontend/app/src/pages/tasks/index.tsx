import { keepPreviousData } from "@tanstack/react-query";

import ErrorScreen from "@/shared/components/errors/error-screen";
import Content from "@/shared/components/layout/content";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";

import { useGetTaskCount } from "@/entities/tasks/ui/queries/get-task-count.query";
import { TaskItems } from "@/entities/tasks/ui/task-items";
import { TasksTabs } from "@/entities/tasks/ui/tasks-tabs";
import { useTaskListFilters } from "@/entities/tasks/ui/use-task-list-filters";

export function Component() {
  const { requestFilters } = useTaskListFilters();
  const {
    data: count,
    isPending,
    error,
  } = useGetTaskCount(requestFilters, {
    placeholderData: keepPreviousData,
  });

  if (isPending) {
    return (
      <Content.Card className="h-full">
        <LoadingIndicator className="h-full" />
      </Content.Card>
    );
  }

  if (error) {
    return (
      <Content.Card className="h-full">
        <ErrorScreen message={error.message} />
      </Content.Card>
    );
  }

  return (
    <Content.Card>
      <Content.CardTitle title="Task Overview" badgeContent={count} />
      <TasksTabs />
      <TaskItems />
    </Content.Card>
  );
}
