import { getRelationshipsForForm } from "@/entities/nodes/object/domain/rules/get-relationships-for-form";
import type { ModelSchema, NodeSchema, ProfileSchema } from "@/entities/schema/domain/model/schema";
import { isProfileOrTemplateSchema } from "@/entities/schema/domain/rules/is-profile-or-template-schema";

interface EditSelectionParams {
  schema: NodeSchema | ProfileSchema;
  templateTarget?: ModelSchema | null;
  extraRelationshipNames?: string[];
}

export function getEditSelection({
  schema,
  templateTarget,
  extraRelationshipNames = [],
}: EditSelectionParams) {
  const formRelationships = getRelationshipsForForm(schema, true);
  const extraRelationships = (schema.relationships ?? []).filter(
    (r) =>
      extraRelationshipNames.includes(r.name) && !formRelationships.some((fr) => fr.name === r.name)
  );
  return {
    relationships: [...formRelationships, ...extraRelationships],
    includeProfiles: ((templateTarget ?? schema).relationships ?? []).some(
      (rel) => rel.name === "profiles"
    ),
    includeTargetMetadata: isProfileOrTemplateSchema(schema),
  };
}
