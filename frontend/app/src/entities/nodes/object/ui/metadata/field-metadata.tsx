import { notifyManager, useQueryClient } from "@tanstack/react-query";
import { useAtomValue } from "jotai";
import React from "react";

import { datetimeAtom } from "@/shared/stores/time.atom";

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
import { objectQueryKeys } from "@/entities/nodes/object/ui/queries/object.query-keys";
import { getFieldEditDecision } from "@/entities/permission/domain/rules/can-edit-field";
import type { AttributeSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";

interface FieldMetadataProps {
  objectData: NodeObjectWithMetadata;
  fieldSchema: AttributeSchema | RelationshipSchema;
  fieldData: NodeAttributeWithMetadata | NodeRelationshipWithMetadata;
}

export function FieldMetadata({ objectData, fieldSchema, fieldData }: FieldMetadataProps) {
  const queryClient = useQueryClient();
  const [editor, setEditor] = React.useState<"closed" | "loading" | "open">("closed");
  const { currentBranch, mergeProtection } = useCurrentBranch();
  const atDate = useAtomValue(datetimeAtom);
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

  const openEditor = async () => {
    setEditor("loading");
    // The form saves the complete lists of owners and sources, so older lists would remove what others added.
    await queryClient.refetchQueries({
      queryKey: objectQueryKeys.allWithContext({ branchName: currentBranch.name, atDate }),
      type: "active",
      predicate: (query) => query.queryKey.includes(objectData.id),
    });
    // The page receives the loaded data through this queue, so the form opens after it.
    notifyManager.schedule(() =>
      setEditor((current) => (current === "loading" ? "open" : current))
    );
  };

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
        if (!isOpen) setEditor("closed");
      }}
      action={
        editor !== "open" && (
          <EditMetadataButton
            onPress={openEditor}
            isPending={editor === "loading"}
            permission={editPermission}
          />
        )
      }
    >
      {editor === "open" && editPermission.isAllowed ? (
        <FieldMetadataForm
          objectKind={objectData.__typename}
          objectId={objectData.id}
          fieldName={fieldSchema.name}
          fieldData={fieldData}
          onCancel={() => setEditor("closed")}
          onSuccess={() => setEditor("closed")}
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
