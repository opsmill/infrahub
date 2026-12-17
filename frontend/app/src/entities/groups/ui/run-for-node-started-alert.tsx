import { ArrowUpRightIcon } from "lucide-react";

import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { Link } from "@/shared/components/ui/link";

import { getTaskDetailsUrl } from "@/entities/tasks/ui/routing/task-urls";

export interface RunForNodeStartedAlertProps {
  message: string;
  taskId: string;
}

export function RunForNodeStartedAlert({ message, taskId }: RunForNodeStartedAlertProps) {
  return (
    <Alert
      type={ALERT_TYPES.SUCCESS}
      message={
        <>
          <span>{message}</span>
          <br />
          <Link to={getTaskDetailsUrl(taskId)} className="inline-flex items-center gap-1 underline">
            View task <ArrowUpRightIcon className="size-3.5" />
          </Link>
        </>
      }
    />
  );
}
