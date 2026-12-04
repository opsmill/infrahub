import { keepPreviousData } from "@tanstack/react-query";

import Content from "@/shared/components/layout/content";

import { useGetTaskCount } from "@/entities/tasks/ui/queries/get-task-count.query";
import { TaskItems } from "@/entities/tasks/ui/task-items";
import { TasksTabs } from "@/entities/tasks/ui/tasks-tabs";
import { useTaskListFilters } from "@/entities/tasks/ui/use-task-list-filters";

const DESCRIPTION = "Workflow runs with their state and progress";

export function Component() {
  const { requestFilters } = useTaskListFilters();
  const { data: count, isPlaceholderData } = useGetTaskCount(requestFilters, {
    placeholderData: keepPreviousData,
  });

  return (
    <Content.Card>
      {/* The previous filters' count stays as placeholder data until the new count loads. */}
      <Content.CardTitle
        title="Task Overview"
        description={DESCRIPTION}
        badgeContent={isPlaceholderData ? undefined : count}
      />
      <TasksTabs />
      <TaskItems />
    </Content.Card>
  );
}
