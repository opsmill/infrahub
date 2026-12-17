import { Link, useParams } from "react-router";
import { toast } from "react-toastify";

import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";

import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import { getTaskDetailsUrl } from "@/entities/tasks/ui/routing/task-urls";

interface DefinitionRunStartedAlertProps {
  message: string;
  taskUrl: string;
}

function DefinitionRunStartedAlert({ message, taskUrl }: DefinitionRunStartedAlertProps) {
  return (
    <Alert
      type={ALERT_TYPES.SUCCESS}
      message={
        <>
          {message}
          <br />
          <Link to={taskUrl} className="flex items-center gap-1 underline">
            View task details
          </Link>
        </>
      }
    />
  );
}

// The toast renders outside the page's route, so the task URL is resolved from the caller's route.
export function useShowDefinitionRunStartedAlert() {
  const { objectKind, objectId } = useParams<{ objectKind: string; objectId: string }>();

  return (message: string, taskId: string) => {
    const taskUrl =
      objectKind && objectId
        ? getObjectDetailsUrl(objectKind, objectId, undefined, `tasks/${taskId}`)
        : getTaskDetailsUrl(taskId);

    toast(<DefinitionRunStartedAlert message={message} taskUrl={taskUrl} />);
  };
}
