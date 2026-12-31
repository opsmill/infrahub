import { ArrowUpRightIcon } from "lucide-react";
import { toast } from "react-toastify";

import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { Link } from "@/shared/components/ui/link";

import { useTaskUrls } from "@/entities/tasks/ui/routing/task-urls";

export function useToastTaskStarted() {
  const taskUrls = useTaskUrls();
  return (startedMessage: string, taskId?: string) => {
    showTaskStartedToast(startedMessage, taskId ? taskUrls.details(taskId) : undefined);
  };
}

export function showTaskStartedToast(startedMessage: string, taskUrl?: string) {
  const message = taskUrl ? (
    <>
      {startedMessage}
      <br />
      <Link to={taskUrl} className="inline-flex items-center gap-1 underline">
        View task <ArrowUpRightIcon className="size-3.5" />
      </Link>
    </>
  ) : (
    `${startedMessage} You can view its status on the "Tasks" tab.`
  );
  toast(<Alert type={ALERT_TYPES.SUCCESS} message={message} />);
}
