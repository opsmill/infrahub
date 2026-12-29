import type { RelationshipKind } from "@/entities/nodes/object/domain/model/node";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";
import { isProfileSchema } from "@/entities/schema/domain/rules/is-profile-schema";

const PROFILE_SET_RELATIONSHIP_KINDS: Array<RelationshipKind> = ["Attribute", "Generic"];
const TEMPLATE_COPIED_RELATIONSHIP_KINDS: Array<RelationshipKind> = [
  "Attribute",
  "Generic",
  "Profile",
];

interface IsFieldSetOnObjectsParams {
  schema: ModelSchema;
  objectSchema: ModelSchema;
  fieldName: string;
}

export function isFieldSetOnObjects({
  schema,
  objectSchema,
  fieldName,
}: IsFieldSetOnObjectsParams): boolean {
  if (objectSchema.attributes?.some(({ name }) => name === fieldName)) return true;

  const objectRelationship = objectSchema.relationships?.find(({ name }) => name === fieldName);
  if (!objectRelationship) return false;

  if (isProfileSchema(schema)) {
    return (
      !objectRelationship.read_only &&
      PROFILE_SET_RELATIONSHIP_KINDS.includes(objectRelationship.kind)
    );
  }

  const relationship = schema.relationships?.find(({ name }) => name === fieldName);
  return !!relationship && TEMPLATE_COPIED_RELATIONSHIP_KINDS.includes(relationship.kind);
}
