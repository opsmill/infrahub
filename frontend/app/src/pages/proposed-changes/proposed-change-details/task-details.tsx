import { getProposedChangeDetailsUrl } from "@/entities/proposed-changes/ui/routing/proposed-change-urls";
import { useProposedChangeOutlet } from "@/entities/proposed-changes/ui/routing/use-proposed-change-outlet";
import { TaskDetailsHeader } from "@/entities/tasks/ui/task-details-header";
import { TaskItemDetails } from "@/entities/tasks/ui/task-item-details";

export function Component() {
  const { proposedChangeData } = useProposedChangeOutlet();

  return (
    <div>
      <TaskDetailsHeader
        allTasksUrl={getProposedChangeDetailsUrl(proposedChangeData.id, "tasks")}
      />

      <TaskItemDetails />
    </div>
  );
}
