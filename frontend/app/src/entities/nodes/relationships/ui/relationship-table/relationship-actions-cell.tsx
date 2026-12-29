import { Popover as AriaPopover, Button, Menu, MenuItem, MenuTrigger } from "@infrahub/ui";
import { EllipsisVerticalIcon, PencilLineIcon } from "lucide-react";
import { useState } from "react";

import { Icon } from "@/shared/components/display/icon";
import ErrorScreen from "@/shared/components/errors/error-screen";
import { Popover, PopoverAnchor, PopoverContent } from "@/shared/components/ui/popover";

import { ObjectEditSheet } from "@/entities/nodes/object/ui/object-edit/object-edit-sheet";
import { StickyRightCell } from "@/entities/nodes/object/ui/object-table/cells/style";
import { isDissociableRelationship } from "@/entities/nodes/relationships/domain/rules/is-dissociable-relationship";
import { DissociateRelationshipsModal } from "@/entities/nodes/relationships/ui/dissociate-relationships-modal";
import { RelationshipProperties } from "@/entities/nodes/relationships/ui/relationship-properties";
import type { Permission } from "@/entities/permission/domain/model/permission";
import { getFieldDecision } from "@/entities/permission/domain/rules/get-field-decision";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

export interface ActionsCellProps {
  parentId: string;
  parentKind: string;
  permission: Permission;
  relationshipId: string;
  relationshipKind: string;
  relationshipLabel: string;
  relationshipName: string;
  relationshipsCount: number;
}

export function RelationshipActionsCell({
  parentId,
  parentKind,
  permission,
  relationshipId,
  relationshipLabel,
  relationshipKind,
  relationshipName,
  relationshipsCount,
}: ActionsCellProps) {
  const [showPropertiesModal, setShowPropertiesModal] = useState(false);
  const [showEditForm, setShowEditForm] = useState(false);
  const [showDissociateModal, setShowDissociateModal] = useState(false);

  const { schema: parentSchema } = useSchema(parentKind);

  if (!parentSchema) {
    return <ErrorScreen message={`Schema not found for ${relationshipKind}`} />;
  }

  const { isAllowed: isEditAllowed, message: editTooltipMessage } = permission.update;
  const dissociateDecision = getFieldDecision({ permission, fieldName: relationshipName });
  const isDissociable = isDissociableRelationship({
    parentSchema,
    relationshipName,
    relationshipsCount,
  });

  return (
    <Popover open={showPropertiesModal} onOpenChange={setShowPropertiesModal}>
      <StickyRightCell>
        <MenuTrigger>
          <PopoverAnchor>
            <Button
              size="sm"
              shape="square"
              variant="ghost"
              data-testid={`actions-cell-${relationshipLabel}`}
            >
              <EllipsisVerticalIcon className="text-foreground-muted" />
            </Button>
          </PopoverAnchor>

          <AriaPopover placement="bottom end">
            <Menu aria-label="Relationship actions">
              <MenuItem onAction={() => setShowPropertiesModal(true)}>
                <Icon icon="mdi:info-outline" className="text-base" />
                View properties
              </MenuItem>

              <MenuItem
                isDisabled={!isEditAllowed}
                tooltip={editTooltipMessage}
                onAction={() => setShowEditForm(true)}
              >
                <PencilLineIcon />
                <span>Edit</span>
              </MenuItem>

              {isDissociable && (
                <MenuItem
                  isDisabled={!dissociateDecision.isAllowed}
                  tooltip={dissociateDecision.message}
                  onAction={() => setShowDissociateModal(true)}
                >
                  <Icon icon="mdi:link-variant-remove" />
                  <span>Dissociate</span>
                </MenuItem>
              )}
            </Menu>
          </AriaPopover>
        </MenuTrigger>
      </StickyRightCell>

      <PopoverContent>
        <RelationshipProperties
          parentKind={parentKind}
          parentId={parentId}
          relationshipName={relationshipName}
          relationshipId={relationshipId}
        />
      </PopoverContent>

      <ObjectEditSheet
        isOpen={showEditForm}
        onOpenChange={() => setShowEditForm(false)}
        schema={parentSchema}
        objectId={relationshipId}
        objectKind={relationshipKind}
        objectLabel={relationshipLabel}
      />

      {showDissociateModal && (
        <DissociateRelationshipsModal
          objectId={parentId}
          relationshipLabel={relationshipLabel}
          relationshipIds={[relationshipId]}
          relationshipName={relationshipName}
          isOpen={true}
          onOpenChange={setShowDissociateModal}
        />
      )}
    </Popover>
  );
}
