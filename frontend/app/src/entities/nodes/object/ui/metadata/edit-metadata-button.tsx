import { Button, Tooltip } from "@infrahub/ui";

import type { PermissionDecision } from "@/entities/permission/domain/model/permission";

interface EditMetadataButtonProps {
  onPress: () => void;
  permission: PermissionDecision;
}

export function EditMetadataButton({ onPress, permission }: EditMetadataButtonProps) {
  return (
    <Tooltip message={permission.message}>
      <Button
        variant="ghost"
        size="xxs"
        className="text-accent"
        isDisabledAndFocusable={!permission.isAllowed}
        onPress={onPress}
        aria-label="Edit metadata"
      >
        Edit
      </Button>
    </Tooltip>
  );
}
