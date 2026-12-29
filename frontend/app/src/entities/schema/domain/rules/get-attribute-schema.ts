import type { AttributeSchema, ModelSchema } from "@/entities/schema/domain/model/schema";

interface GetAttributeSchemaParams {
  schema: ModelSchema;
  attributeName: string;
}

export function getAttributeSchema({
  schema,
  attributeName,
}: GetAttributeSchemaParams): AttributeSchema | null {
  return schema.attributes?.find((attribute) => attribute.name === attributeName) ?? null;
}
