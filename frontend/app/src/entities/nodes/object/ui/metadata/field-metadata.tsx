import { LockIcon } from "lucide-react";
import React from "react";

import type {
  NodeAttributeMetadata,
  NodeObjectWithMetadata,
  NodeRelationshipMetadata,
} from "@/entities/nodes/object/domain/model/node";
import { EditMetadataButton } from "@/entities/nodes/object/ui/metadata/edit-metadata-button";
import { FieldMetadataEditSheet } from "@/entities/nodes/object/ui/metadata/field-metadata-edit-sheet";
import { FieldMetadataPopover } from "@/entities/nodes/object/ui/metadata/field-metadata-popover";
import type { Permission } from "@/entities/permission/domain/model/permission";
import type { AttributeSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";
import { useFieldLabel } from "@/entities/schema/ui/hooks/use-field-label";

interface FieldMetadataProps {
  objectData: NodeObjectWithMetadata;
  fieldSchema: AttributeSchema | RelationshipSchema;
  metadata: NodeAttributeMetadata | NodeRelationshipMetadata;
  permission: Permission;
}

export function FieldMetadata({
  objectData,
  fieldSchema,
  metadata,
  permission,
}: FieldMetadataProps) {
  const [isEditSheetOpen, setIsEditSheetOpen] = React.useState(false);
  const fieldLabel = useFieldLabel(fieldSchema);
  const lockIcon = metadata.is_protected && <LockIcon className="size-3.5 text-foreground-muted" />;

  if (fieldSchema.read_only) {
    return (
      <>
        {lockIcon}
        <FieldMetadataPopover metadata={metadata} revealOnHover />
      </>
    );
  }

  return (
    <>
      {lockIcon}
      <FieldMetadataPopover
        metadata={metadata}
        revealOnHover
        title={fieldLabel}
        action={
          <EditMetadataButton
            onPress={() => setIsEditSheetOpen(true)}
            permission={permission.update}
          />
        }
      />
      <FieldMetadataEditSheet
        isOpen={isEditSheetOpen}
        onOpenChange={setIsEditSheetOpen}
        objectData={objectData}
        fieldSchema={fieldSchema}
        fieldLabel={fieldLabel}
        metadata={metadata}
      />
    </>
  );
}
