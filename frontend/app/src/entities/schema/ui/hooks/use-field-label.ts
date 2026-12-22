import type { AttributeSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";
import { getRelationshipLabel } from "@/entities/schema/domain/rules/get-relationship-label";
import { isRelationshipSchema } from "@/entities/schema/domain/rules/is-relationship-schema";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

export function useFieldLabel(fieldSchema: AttributeSchema | RelationshipSchema): string {
  const isRelationship = isRelationshipSchema(fieldSchema);
  const { schema: peerSchema } = useSchema(isRelationship ? fieldSchema.peer : undefined);

  if (isRelationship) return getRelationshipLabel(fieldSchema, peerSchema);

  return fieldSchema.label ?? fieldSchema.name;
}
