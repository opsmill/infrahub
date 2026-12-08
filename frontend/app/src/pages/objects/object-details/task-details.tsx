import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import { useObjectDetailsOutlet } from "@/entities/nodes/object/ui/routing/use-object-details-outlet";
import { TaskDetailsHeader } from "@/entities/tasks/ui/task-details-header";
import { TaskItemDetails } from "@/entities/tasks/ui/task-item-details";

export function Component() {
  const { objectData } = useObjectDetailsOutlet();

  return (
    <>
      <TaskDetailsHeader
        allTasksUrl={getObjectDetailsUrl(objectData.__typename, objectData.id, undefined, "tasks")}
      />

      <TaskItemDetails />
    </>
  );
}
