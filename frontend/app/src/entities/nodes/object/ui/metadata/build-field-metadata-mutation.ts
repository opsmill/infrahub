import type { NodeObjectWithMetadata } from "@/entities/nodes/object/domain/model/node";
import type { AttributeSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";
import { isRelationshipSchema } from "@/entities/schema/domain/rules/is-relationship-schema";

interface BuildFieldMetadataMutationParams {
  objectData: NodeObjectWithMetadata;
  fieldSchema: AttributeSchema | RelationshipSchema;
  formValues: Record<string, unknown>;
}

export function buildFieldMetadataMutation({
  objectData,
  fieldSchema,
  formValues,
}: BuildFieldMetadataMutationParams) {
  const owner = getIdOrValue(formValues.owner);
  const source = getIdOrValue(formValues.source);

  if (isRelationshipSchema(fieldSchema)) {
    return {
      id: objectData.id,
      [fieldSchema.name]: {
        ...(isSet(owner) && { owners: owner === null ? null : [{ id: owner }] }),
        // The backend refuses null sources, so an empty list removes them.
        ...(isSet(source) && { sources: source === null ? [] : [{ id: source }] }),
      },
    };
  }

  return {
    id: objectData.id,
    [fieldSchema.name]: {
      ...(isSet(owner) && { owner }),
      ...(isSet(source) && { source }),
    },
  };
}

function getIdOrValue(value: unknown) {
  return typeof value === "object" && value !== null && "id" in value ? value.id : value;
}

function isSet(value: unknown) {
  return value !== undefined && value !== "";
}
