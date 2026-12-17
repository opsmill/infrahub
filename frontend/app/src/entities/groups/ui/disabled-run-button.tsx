import { Button, type ButtonProps, Tooltip } from "@infrahub/ui";
import { PlayIcon } from "lucide-react";

interface DisabledRunButtonProps {
  reason: string;
  size?: ButtonProps["size"];
  variant?: ButtonProps["variant"];
}

export function DisabledRunButton({ reason, size, variant }: DisabledRunButtonProps) {
  return (
    <Tooltip message={reason}>
      <Button variant={variant} size={size} isDisabledAndFocusable>
        <PlayIcon className="size-4" />
        Run
      </Button>
    </Tooltip>
  );
}
