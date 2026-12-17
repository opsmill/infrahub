import type { NodeObjectWithMetadata } from "@/entities/nodes/object/domain/model/node";
import { isNodeRelationshipOne } from "@/entities/nodes/object/domain/rules/is-node-relationship-one";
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
  const isRelationship = isRelationshipSchema(fieldSchema);
  const metadata = Object.fromEntries(
    Object.entries(formValues)
      .map(([name, value]) => [isRelationship ? `_relation__${name}` : name, getIdOrValue(value)])
      .filter(([, value]) => value !== undefined && value !== "")
  );

  if (!isRelationship) return { id: objectData.id, [fieldSchema.name]: metadata };

  const relationship = objectData[fieldSchema.name];
  const peerId = isNodeRelationshipOne(relationship) ? relationship.node?.id : undefined;

  return { id: objectData.id, [fieldSchema.name]: { id: peerId, ...metadata } };
}

function getIdOrValue(value: unknown) {
  return typeof value === "object" && value !== null && "id" in value ? value.id : value;
}
