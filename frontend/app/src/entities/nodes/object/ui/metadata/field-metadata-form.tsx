import { toast } from "react-toastify";
import * as R from "remeda";

import DynamicForm from "@/shared/components/form/dynamic-form";
import { getRelationshipDefaultValue } from "@/shared/components/form/utils/getRelationshipDefaultValue";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";

import type {
  NodeAttributeMetadata,
  NodeObjectWithMetadata,
  NodeRelationshipMetadata,
} from "@/entities/nodes/object/domain/model/node";
import { buildFieldMetadataMutation } from "@/entities/nodes/object/ui/metadata/build-field-metadata-mutation";
import { useUpdateObjectMutation } from "@/entities/nodes/object/ui/queries/update-object.mutation";
import type { AttributeSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";

export interface FieldMetadataFormProps {
  objectData: NodeObjectWithMetadata;
  fieldSchema: AttributeSchema | RelationshipSchema;
  metadata: NodeAttributeMetadata | NodeRelationshipMetadata;
  onSuccess: () => void;
  onCancel: () => void;
}

export function FieldMetadataForm({
  objectData,
  fieldSchema,
  metadata,
  onSuccess,
  onCancel,
}: FieldMetadataFormProps) {
  const { mutateAsync: updateObject } = useUpdateObjectMutation();

  async function onSubmit(formValues: Record<string, unknown>) {
    try {
      await updateObject({
        objectKind: objectData.__typename,
        data: buildFieldMetadataMutation({ objectData, fieldSchema, formValues }),
      });
      toast(<Alert type={ALERT_TYPES.SUCCESS} message="Metadata updated" />);
      onSuccess();
    } catch (e) {
      console.error("Something went wrong while updating the metadata", e);
    }
  }

  return (
    <div className="flex flex-1 bg-content">
      <DynamicForm
        fields={[
          {
            name: "owner",
            label: "Owner",
            type: "relationship",
            relationship: { cardinality: "one", inherited: true, peer: "LineageOwner" } as any,
            defaultValue: getRelationshipDefaultValue({
              objectData: { owner: { node: metadata.owner } },
              relationshipName: "owner",
            }),
            parent: metadata.owner?.__typename,
          },
          {
            name: "source",
            label: "Source",
            type: "relationship",
            relationship: { cardinality: "one", inherited: true, peer: "LineageSource" } as any,
            defaultValue: getRelationshipDefaultValue({
              objectData: { source: { node: metadata.source } },
              relationshipName: "source",
            }),
            parent: metadata.source?.__typename,
          },
          {
            attribute: undefined,
            name: "is_protected",
            label: "is protected",
            type: "Checkbox",
            defaultValue: {
              source: { type: "user" },
              value: metadata.is_protected,
            },
            rules: {
              required: true,
            },
          },
        ]}
        onCancel={onCancel}
        onSubmit={async (data) => {
          await onSubmit(R.mapValues(data, (fieldData) => fieldData?.value));
        }}
        className="w-full p-4"
      />
    </div>
  );
}
