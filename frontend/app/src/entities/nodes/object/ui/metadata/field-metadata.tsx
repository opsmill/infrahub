import React from "react";

import { BranchStatus } from "@/shared/api/graphql/generated/types";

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
import { RelationshipMetadataList } from "@/entities/nodes/object/ui/metadata/relationship-metadata-list";
import type { PermissionDecision } from "@/entities/permission/domain/model/permission";
import { canEditField } from "@/entities/permission/domain/rules/can-edit-field";
import type { AttributeSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";

interface FieldMetadataProps {
  objectData: NodeObjectWithMetadata;
  fieldSchema: AttributeSchema | RelationshipSchema;
  fieldData: NodeAttributeWithMetadata | NodeRelationshipWithMetadata;
}

export function FieldMetadata({ objectData, fieldSchema, fieldData }: FieldMetadataProps) {
  const [isEditingMetadata, setIsEditingMetadata] = React.useState(false);
  const editPermission = useEditPermission({ fieldSchema, fieldData });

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
      {isEditingMetadata ? (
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
    return <RelationshipMetadataList lineage={fieldData} />;
  }

  return <AttributeMetadataList attribute={fieldData} />;
}

interface UseEditPermissionParams {
  fieldSchema: AttributeSchema | RelationshipSchema;
  fieldData: NodeAttributeWithMetadata | NodeRelationshipWithMetadata;
}

function useEditPermission({
  fieldSchema,
  fieldData,
}: UseEditPermissionParams): PermissionDecision {
  const { currentBranch } = useCurrentBranch();

  if (currentBranch.status === BranchStatus.MERGED) {
    return { isAllowed: false, message: "Cannot edit objects on a merged branch" };
  }

  // No permissions in the data means no logged-in session, which cannot save.
  if (!fieldData.permissions) {
    return { isAllowed: false, message: "Unable to determine permission to edit this field." };
  }

  if (!canEditField({ fieldSchema, fieldData, isDefaultBranch: !!currentBranch.is_default })) {
    return { isAllowed: false, message: "You don't have permission to edit this field." };
  }

  return { isAllowed: true };
}
