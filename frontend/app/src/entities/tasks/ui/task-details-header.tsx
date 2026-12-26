import { Link } from "react-router";

import { Icon } from "@/shared/components/display/icon";
import { useRequiredParams } from "@/shared/hooks/use-required-params";

import { useGetTaskDetailsTitle } from "@/entities/tasks/ui/queries/get-task-details-title.query";
import { TaskActions } from "@/entities/tasks/ui/task-actions";

export function TaskDetailsHeader({ allTasksUrl }: { allTasksUrl: string }) {
  const { taskId } = useRequiredParams("taskId");
  const { data: taskData } = useGetTaskDetailsTitle({ ids: [taskId] });

  return (
    <div className="flex items-center bg-content text-sm">
      <Link to={allTasksUrl} className="flex items-center p-2">
        <Icon icon="mdi:chevron-left" />
        All tasks
      </Link>

      {taskData && <TaskActions task={taskData} className="ml-auto p-2" />}
    </div>
  );
}
