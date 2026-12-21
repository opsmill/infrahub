import { sortByOrderWeight } from "@/shared/utils/common";

import { getAttributesVisibleInDetailedView } from "@/entities/nodes/object/domain/rules/get-attributes-visible-in-detailed-view";
import { isRelationshipVisibleInSummary } from "@/entities/nodes/object/domain/rules/is-relationship-visible-in-summary";
import type {
  AttributeSchema,
  ModelSchema,
  RelationshipSchema,
} from "@/entities/schema/domain/model/schema";

interface GetDataDisplayFieldsParams {
  objectSchema: ModelSchema;
  excludeRelationships?: string[];
  fieldNames?: string[];
}

function getRelationshipsVisibleInDataDisplay(
  relationships: RelationshipSchema[],
  excludeRelationships?: string[]
): RelationshipSchema[] {
  return relationships.filter(
    (relationship) =>
      isRelationshipVisibleInSummary(relationship) &&
      !excludeRelationships?.includes(relationship.name)
  );
}

/** Return the attributes and relationships that the detail view shows as rows, by order weight. */
export function getDataDisplayFields({
  objectSchema,
  excludeRelationships,
  fieldNames,
}: GetDataDisplayFieldsParams): Array<AttributeSchema | RelationshipSchema> {
  const fields = sortByOrderWeight([
    ...getAttributesVisibleInDetailedView(objectSchema.attributes ?? []),
    ...getRelationshipsVisibleInDataDisplay(objectSchema.relationships ?? [], excludeRelationships),
  ]);

  return fieldNames ? fields.filter((field) => fieldNames.includes(field.name)) : fields;
}
