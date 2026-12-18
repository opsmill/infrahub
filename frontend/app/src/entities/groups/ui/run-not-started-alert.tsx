import { toast } from "react-toastify";

import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";

export function showRunNotStartedAlert(runLabel: string, reason: string) {
  toast(<Alert type={ALERT_TYPES.ERROR} message={`Could not start ${runLabel}: ${reason}`} />);
}
