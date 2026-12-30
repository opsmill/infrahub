import { Button, Tooltip } from "@infrahub/ui";
import React from "react";

import { Icon } from "@/shared/components/display/icon";

import {
  type DissociateRelationshipModalProps,
  DissociateRelationshipsModal,
} from "@/entities/nodes/relationships/ui/dissociate-relationships-modal";
import { getFieldDecision } from "@/entities/permission/domain/rules/get-field-decision";
import { useGetObjectPermissions } from "@/entities/permission/ui/queries/get-object-permissions.query";

export interface ToolBarRemoveFromGroupActionProps
  extends Omit<DissociateRelationshipModalProps, "isOpen" | "onOpenChange"> {
  parentKind: string;
}

export function ToolbarDissociateAction({
  objectId,
  relationshipLabel,
  relationshipName,
  relationshipIds,
  parentKind,
}: ToolBarRemoveFromGroupActionProps) {
  const [isOpen, setIsOpen] = React.useState(false);
  const { data: permission } = useGetObjectPermissions({ objectKind: parentKind, objectId });
  const { isAllowed, message } = permission
    ? getFieldDecision({ permission, fieldName: relationshipName })
    : { isAllowed: false };

  if (!isAllowed) {
    return (
      <Tooltip message={message}>
        <Button variant="danger-outline" size="xs" isDisabledAndFocusable>
          <Icon icon="mdi:link-variant-remove" />
          Dissociate
        </Button>
      </Tooltip>
    );
  }

  return (
    <>
      <Button variant="danger-outline" size="xs" onPress={() => setIsOpen((prev) => !prev)}>
        <Icon icon="mdi:link-variant-remove" />
        Dissociate
      </Button>

      <DissociateRelationshipsModal
        objectId={objectId}
        relationshipIds={relationshipIds}
        relationshipLabel={relationshipLabel}
        relationshipName={relationshipName}
        isOpen={isOpen}
        onOpenChange={setIsOpen}
      />
    </>
  );
}
