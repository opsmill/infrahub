import { Row } from "@/shared/components/container";
import { LinkTab } from "@/shared/components/ui/link";

import { getScheduledWorkflowsUrl, getTasksListUrl } from "@/entities/tasks/ui/routing/task-urls";

export function TasksTabs() {
  return (
    <nav aria-label="Tabs">
      <Row className="gap-4 border-b px-4">
        <LinkTab to={getTasksListUrl()}>Tasks</LinkTab>
        <LinkTab to={getScheduledWorkflowsUrl()}>Scheduled flows</LinkTab>
      </Row>
    </nav>
  );
}
