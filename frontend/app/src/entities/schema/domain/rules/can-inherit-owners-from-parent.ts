import type { ModelSchema } from "@/entities/schema/domain/model/schema";

export function canInheritOwnersFromParent(schema: ModelSchema): boolean {
  return (schema.relationships ?? []).some(
    (relationship) =>
      relationship.kind === "Parent" ||
      (relationship.kind === "Hierarchy" && relationship.name === "parent")
  );
}
