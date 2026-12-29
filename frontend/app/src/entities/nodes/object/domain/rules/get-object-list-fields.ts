import { getAttributesVisibleInListView } from "@/entities/nodes/object/domain/rules/get-attributes-visible-in-list-view";
import { getRelationshipsVisibleInListView } from "@/entities/nodes/object/domain/rules/get-relationships-visible-in-list-view";
import type {
  AttributeSchema,
  ModelSchema,
  RelationshipSchema,
} from "@/entities/schema/domain/model/schema";

export interface ObjectListFieldsParams {
  schema: ModelSchema;
  /**
   * Names of fields the user turned on that the default list-view rules exclude, so they must be
   * opted back into the GraphQL selection set or their columns would render empty cells.
   */
  revealedFields?: readonly string[];
  getAttributesVisible?: (
    attributes: AttributeSchema[],
    revealedNames?: ReadonlySet<string>
  ) => AttributeSchema[];
  getRelationshipsVisible?: (
    relationships: RelationshipSchema[],
    revealedNames?: ReadonlySet<string>
  ) => RelationshipSchema[];
}

/** The attributes and relationships that a list requests for each object. */
export function getObjectListFields({
  schema,
  revealedFields,
  getAttributesVisible = getAttributesVisibleInListView,
  getRelationshipsVisible = getRelationshipsVisibleInListView,
}: ObjectListFieldsParams) {
  // `new Set(undefined)` is the empty set, which is exactly "reveal nothing" — no need to branch.
  const revealedNames = new Set(revealedFields);
  return {
    attributes: getAttributesVisible(schema.attributes ?? [], revealedNames),
    relationships: getRelationshipsVisible(schema.relationships ?? [], revealedNames),
  };
}
