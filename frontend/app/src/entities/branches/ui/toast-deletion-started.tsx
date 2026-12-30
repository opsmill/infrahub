import { toast } from "react-toastify";

import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";

import type { AcceptedBranchDeletion } from "@/entities/branches/domain/model/branch-deletion";
import { toastTaskStarted } from "@/entities/tasks/ui/toast-task-started";

export function toastDeletionStarted(accepted: AcceptedBranchDeletion[]) {
  const [deletion] = accepted;
  if (deletion && accepted.length === 1) {
    toastTaskStarted(`Deletion of branch ${deletion.name} started.`, deletion.taskId ?? undefined);
    return;
  }

  toast(
    <Alert
      type={ALERT_TYPES.SUCCESS}
      message={`Deletion of ${accepted.length} branches started. Open the task list to view the tasks.`}
    />
  );
}
