import { BreadcrumbItem, Breadcrumbs } from "@infrahub/ui";

import { useTaskUrls } from "@/entities/tasks/ui/routing/task-urls";

export function BreadcrumbTasks() {
  const taskUrls = useTaskUrls();
  return (
    <Breadcrumbs data-testid="breadcrumb-tasks">
      <BreadcrumbItem href={taskUrls.list()}>Tasks</BreadcrumbItem>
    </Breadcrumbs>
  );
}
