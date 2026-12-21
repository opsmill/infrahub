import type { AttributeSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";

export function hasExtraFields(fields: Array<AttributeSchema | RelationshipSchema>): boolean {
  return fields.some((field) => field.display === "extra");
}
