import React from "react";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import type {
  NodeAttributeWithMetadata,
  NodeObjectWithMetadata,
  NodeRelationshipWithMetadata,
} from "@/entities/nodes/object/domain/model/node";
import { isNodeRelationshipMany } from "@/entities/nodes/object/domain/rules/is-node-relationship-many";
import { isNodeRelationshipOne } from "@/entities/nodes/object/domain/rules/is-node-relationship-one";
import { AttributeMetadataList } from "@/entities/nodes/object/ui/metadata/attribute-metadata-list";
import { EditMetadataButton } from "@/entities/nodes/object/ui/metadata/edit-metadata-button";
import { FieldMetadataForm } from "@/entities/nodes/object/ui/metadata/field-metadata-form";
import { FieldMetadataPopover } from "@/entities/nodes/object/ui/metadata/field-metadata-popover";
import { FieldWriteRestriction } from "@/entities/nodes/object/ui/metadata/field-write-restriction";
import { RelationshipMetadataList } from "@/entities/nodes/object/ui/metadata/relationship-metadata-list";
import { getFieldEditDecision } from "@/entities/permission/domain/rules/can-edit-field";
import type { AttributeSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";

interface FieldMetadataProps {
  objectData: NodeObjectWithMetadata;
  fieldSchema: AttributeSchema | RelationshipSchema;
  fieldData: NodeAttributeWithMetadata | NodeRelationshipWithMetadata;
}

export function FieldMetadata({ objectData, fieldSchema, fieldData }: FieldMetadataProps) {
  const [isEditingMetadata, setIsEditingMetadata] = React.useState(false);
  const { currentBranch, mergeProtection } = useCurrentBranch();
  const restriction = React.use(FieldWriteRestriction);
  const fieldPermission = getFieldEditDecision({
    fieldSchema,
    fieldData,
    operation: "metadata",
    isDefaultBranch: !!currentBranch.is_default,
    branchStatus: mergeProtection ?? currentBranch.status,
  });
  const editPermission =
    fieldPermission.isAllowed && restriction
      ? { isAllowed: false as const, message: restriction }
      : fieldPermission;

  if (fieldSchema.read_only) {
    return (
      <FieldMetadataPopover fieldSchema={fieldSchema} revealOnHover>
        <FieldMetadataList fieldData={fieldData} />
      </FieldMetadataPopover>
    );
  }

  return (
    <FieldMetadataPopover
      revealOnHover
      fieldSchema={fieldSchema}
      onOpenChange={(isOpen) => {
        if (!isOpen) setIsEditingMetadata(false);
      }}
      action={
        !isEditingMetadata && (
          <EditMetadataButton
            onPress={() => setIsEditingMetadata(true)}
            permission={editPermission}
          />
        )
      }
    >
      {isEditingMetadata && editPermission.isAllowed ? (
        <FieldMetadataForm
          objectKind={objectData.__typename}
          objectId={objectData.id}
          fieldName={fieldSchema.name}
          fieldData={fieldData}
          onCancel={() => setIsEditingMetadata(false)}
          onSuccess={() => setIsEditingMetadata(false)}
        />
      ) : (
        <FieldMetadataList fieldData={fieldData} />
      )}
    </FieldMetadataPopover>
  );
}

function FieldMetadataList({
  fieldData,
}: {
  fieldData: NodeAttributeWithMetadata | NodeRelationshipWithMetadata;
}) {
  if (isNodeRelationshipOne(fieldData) || isNodeRelationshipMany(fieldData)) {
    return <RelationshipMetadataList lineageMetadata={fieldData} />;
  }

  return <AttributeMetadataList attribute={fieldData} />;
}
