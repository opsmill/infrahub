import { Button, type ButtonProps, Tooltip } from "@infrahub/ui";

import { RunButtonLabel } from "@/entities/definition-runs/ui/run-button-label";

interface DisabledRunButtonProps {
  reason: string;
  size?: ButtonProps["size"];
  variant?: ButtonProps["variant"];
}

export function DisabledRunButton({ reason, size, variant }: DisabledRunButtonProps) {
  return (
    <Tooltip message={reason}>
      <Button variant={variant} size={size} isDisabledAndFocusable>
        <RunButtonLabel />
      </Button>
    </Tooltip>
  );
}
