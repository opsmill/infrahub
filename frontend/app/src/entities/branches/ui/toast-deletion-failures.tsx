import { toast } from "react-toastify";

import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";

import type { FailedBranchDeletion } from "@/entities/branches/domain/model/branch-deletion";
import { getDeletionFailureMessages } from "@/entities/branches/domain/rules/get-deletion-failure-messages";

export function toastDeletionFailures(failures: FailedBranchDeletion[]) {
  for (const message of getDeletionFailureMessages(failures)) {
    toast(<Alert type={ALERT_TYPES.ERROR} message={message} />);
  }
}
