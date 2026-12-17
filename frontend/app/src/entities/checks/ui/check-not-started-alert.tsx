import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";

export interface CheckNotStartedAlertProps {
  checkLabel: string;
  reason: string;
}

export function CheckNotStartedAlert({ checkLabel, reason }: CheckNotStartedAlertProps) {
  return (
    <Alert type={ALERT_TYPES.ERROR} message={`Could not start check ${checkLabel}: ${reason}`} />
  );
}
