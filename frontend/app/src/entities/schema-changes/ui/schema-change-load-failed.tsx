import { Button } from "@infrahub/ui";

import { Icon } from "@/shared/components/display/icon";
import { classNames } from "@/shared/utils/common";

interface SchemaChangeLoadFailedProps {
  message: string;
  onRetry: () => unknown;
  className?: string;
}

export function SchemaChangeLoadFailed({
  message,
  onRetry,
  className,
}: SchemaChangeLoadFailedProps) {
  return (
    <div
      role="alert"
      className={classNames("flex flex-wrap items-center gap-x-3 gap-y-2 text-sm", className)}
    >
      <span className="flex items-start gap-1.5 text-danger">
        <Icon icon="mdi:alert-circle-outline" className="mt-0.5 shrink-0" aria-hidden="true" />
        {message}
      </span>
      <Button variant="outline" size="xs" onPress={() => onRetry()}>
        Try again
      </Button>
    </div>
  );
}
