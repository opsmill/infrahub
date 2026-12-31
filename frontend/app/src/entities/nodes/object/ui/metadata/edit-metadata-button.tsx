import { Button, Tooltip } from "@infrahub/ui";

import type { PermissionDecision } from "@/entities/permission/domain/model/permission";

interface EditMetadataButtonProps {
  onPress: () => void;
  permission: PermissionDecision;
  isPending?: boolean;
}

export function EditMetadataButton({
  onPress,
  permission,
  isPending = false,
}: EditMetadataButtonProps) {
  return (
    <Tooltip message={permission.message}>
      <Button
        variant="ghost"
        size="xxs"
        className="text-accent"
        isDisabledAndFocusable={!permission.isAllowed}
        onPress={onPress}
        isPending={isPending}
        aria-label="Edit metadata"
      >
        Edit
      </Button>
    </Tooltip>
  );
}
