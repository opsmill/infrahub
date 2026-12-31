import { ArrowUpRightIcon } from "lucide-react";
import type React from "react";
import { useParams } from "react-router";
import { toast } from "react-toastify";

import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { Link } from "@/shared/components/ui/link";

import { useObjectUrls } from "@/entities/nodes/object/ui/routing/object-urls";
import { getTaskPath, useTaskUrls } from "@/entities/tasks/ui/routing/task-urls";

interface RunStartedAlertProps {
  message: React.ReactNode;
  taskUrl: string;
  taskLinkLabel: React.ReactNode;
}

function RunStartedAlert({ message, taskUrl, taskLinkLabel }: RunStartedAlertProps) {
  return (
    <Alert
      type={ALERT_TYPES.SUCCESS}
      message={
        <>
          <span>{message}</span>
          <br />
          <Link to={taskUrl} className="inline-flex items-center gap-1 underline">
            {taskLinkLabel}
          </Link>
        </>
      }
    />
  );
}

// The toast renders outside the page's route, so the task URL is resolved from the caller's route.
export function useShowDefinitionRunStartedAlert() {
  const objectUrls = useObjectUrls();
  const taskUrls = useTaskUrls();

  const { objectKind, objectId } = useParams<{ objectKind: string; objectId: string }>();

  return (message: React.ReactNode, taskId: string) => {
    const taskUrl =
      objectKind && objectId
        ? objectUrls.details(objectKind, objectId, { tab: getTaskPath(taskId, "tasks") })
        : taskUrls.details(taskId);

    toast(
      <RunStartedAlert message={message} taskUrl={taskUrl} taskLinkLabel="View task details" />
    );
  };
}

export function useShowRunForNodeStartedAlert() {
  const taskUrls = useTaskUrls();
  return (message: React.ReactNode, taskId: string) => {
    toast(
      <RunStartedAlert
        message={message}
        taskUrl={taskUrls.details(taskId)}
        taskLinkLabel={
          <>
            View task <ArrowUpRightIcon className="size-3.5" />
          </>
        }
      />
    );
  };
}
