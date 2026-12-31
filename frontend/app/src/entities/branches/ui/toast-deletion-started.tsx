import { toast } from "react-toastify";

import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { QSP } from "@/shared/config/qsp";
import { buildHref } from "@/shared/routing/build-href";

import type { AcceptedBranchDeletion } from "@/entities/branches/domain/model/branch-deletion";
import { getTaskPath } from "@/entities/tasks/ui/routing/task-urls";
import { showTaskStartedToast } from "@/entities/tasks/ui/toast-task-started";

export function toastDeletionStarted(accepted: AcceptedBranchDeletion[]) {
  const [deletion] = accepted;
  if (deletion && accepted.length === 1) {
    // Navigation has finished, so the task link cannot point back to the deleted branch.
    const params = new URLSearchParams(window.location.search);
    const taskUrl = deletion.taskId
      ? buildHref(getTaskPath(deletion.taskId), {
          [QSP.BRANCH]: params.get(QSP.BRANCH),
          [QSP.DATETIME]: params.get(QSP.DATETIME),
        })
      : undefined;
    showTaskStartedToast(`Deletion of branch ${deletion.name} started.`, taskUrl);
    return;
  }

  toast(
    <Alert
      type={ALERT_TYPES.SUCCESS}
      message={`Deletion of ${accepted.length} branches started. Open the task list to view the tasks.`}
    />
  );
}
