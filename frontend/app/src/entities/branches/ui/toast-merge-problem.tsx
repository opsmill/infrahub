import { toast } from "react-toastify";

import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";

export function toastMergeProblem(branchName: string, result: "failed" | "unknown") {
  const message =
    result === "failed"
      ? `The merge of branch ${branchName} failed. Open the task list for details.`
      : `Infrahub could not check whether branch ${branchName} was merged. Open the task list for details.`;
  toast(
    <Alert type={result === "failed" ? ALERT_TYPES.ERROR : ALERT_TYPES.WARNING} message={message} />
  );
}
