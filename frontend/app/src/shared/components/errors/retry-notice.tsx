import { Button } from "@infrahub/ui";

import { Row } from "@/shared/components/container";
import { classNames } from "@/shared/utils/common";

export interface RetryNoticeProps {
  message: string;
  isRetrying: boolean;
  onRetry: () => void;
  /** The button label, "Retry" by default. */
  label?: string;
  className?: string;
}

export function RetryNotice({
  message,
  isRetrying,
  onRetry,
  label = "Retry",
  className,
}: RetryNoticeProps) {
  return (
    <Row
      role="alert"
      className={classNames("justify-between gap-3 border-t px-3 py-2 text-sm", className)}
    >
      <p className="text-foreground-muted">{message}</p>
      <Button variant="outline" size="sm" isPending={isRetrying} onPress={onRetry}>
        {label}
      </Button>
    </Row>
  );
}
