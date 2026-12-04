import { Outlet } from "react-router";

import Content from "@/shared/components/layout/content";

import { TasksTabs } from "@/entities/tasks/ui/tasks-tabs";

const DESCRIPTION = "Workflow runs and scheduled flows, with their state and progress";

export function Component() {
  return (
    <Content.Card>
      <Content.CardTitle title="Task Overview" description={DESCRIPTION} />
      <TasksTabs />
      <Outlet />
    </Content.Card>
  );
}
