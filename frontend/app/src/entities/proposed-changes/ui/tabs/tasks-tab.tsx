import { useProposedChangeUrls } from "@/entities/proposed-changes/ui/routing/proposed-change-urls";
import { ProposedChangeTab } from "@/entities/proposed-changes/ui/tabs/proposed-change-tab";
import { useGetTaskCount } from "@/entities/tasks/ui/queries/get-task-count.query";

export interface TasksTabProps {
  proposedChangeId: string;
}

export function TasksTab({ proposedChangeId }: TasksTabProps) {
  const proposedChangeUrls = useProposedChangeUrls();

  const { isPending, data: count } = useGetTaskCount({ relatedNodeIds: [proposedChangeId] });

  return (
    <ProposedChangeTab
      to={proposedChangeUrls.details(proposedChangeId, "tasks")}
      label="Tasks"
      count={count}
      isCountLoading={isPending}
    />
  );
}
