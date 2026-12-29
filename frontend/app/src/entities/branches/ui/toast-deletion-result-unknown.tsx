import { toast } from "react-toastify";

import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";

export function toastDeletionResultUnknown(branchName: string) {
  toast(
    <Alert
      type={ALERT_TYPES.WARNING}
      message={`Infrahub could not check whether branch ${branchName} was deleted. Open the task list for details.`}
    />
  );
}
