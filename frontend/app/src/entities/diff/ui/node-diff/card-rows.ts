import type { OwnerListType } from "@/entities/diff/domain/model/owner-list";
import { ownerListPlaceOf } from "@/entities/diff/domain/rules/owner-list";
import type {
  DiffAttribute,
  DiffNode,
  DiffProperty,
  DiffRelationship,
} from "@/entities/diff/ui/node-diff/types";
import type { RelationshipSchema } from "@/entities/schema/domain/model/schema";
import { getRelationshipLabel } from "@/entities/schema/domain/rules/get-relationship-label";

export interface OwnerList {
  list: OwnerListType;
  property: DiffProperty;
}

export type DiffCardRow =
  | { row: "object-metadata"; lists: OwnerList[] }
  // The lists of a field arrive as fields of their own, such as the owners given to an attribute.
  | { row: "attribute"; attribute: DiffAttribute; fieldLists: OwnerList[] }
  | { row: "relationship"; relationship: DiffRelationship; fieldLists: OwnerList[] }
  | { row: "field-lists"; field: string; title: string; lists: OwnerList[] };

const LIST_ORDER: OwnerListType[] = ["owners", "sources", "given_owners"];

const byListOrder = (a: OwnerList, b: OwnerList) =>
  LIST_ORDER.indexOf(a.list) - LIST_ORDER.indexOf(b.list);

const isChanged = (property: DiffProperty) => property.status !== "UNCHANGED";

export const hasListConflict = (lists: OwnerList[]) =>
  lists.some(({ property }) => !!property.conflict);

export const isOwnerListProperty = (property: DiffProperty) =>
  property.property_type === "HAS_OWNER" || property.property_type === "HAS_SOURCE";

// The owners and the sources of an attribute are properties of the attribute itself.
export function attributeListsOf(attribute: Pick<DiffAttribute, "properties">): OwnerList[] {
  return attribute.properties
    .filter(isChanged)
    .flatMap((property): OwnerList[] => {
      if (property.property_type === "HAS_OWNER") return [{ list: "owners", property }];
      if (property.property_type === "HAS_SOURCE") return [{ list: "sources", property }];
      return [];
    })
    .sort(byListOrder);
}

/**
 * The rows of a diff card, in display order: the object's own lists, the attributes, then the relationships. A field
 * whose only change is its lists gets a row of its own after the fields of its kind.
 */
export function diffCardRows({
  node,
  relationshipSchemas,
}: {
  node: Pick<DiffNode, "attributes" | "relationships">;
  relationshipSchemas: RelationshipSchema[];
}): DiffCardRow[] {
  const objectLists: OwnerList[] = [];
  const fieldLists = new Map<string, OwnerList[]>();
  const attributes: DiffAttribute[] = [];

  for (const attribute of node.attributes) {
    const place = ownerListPlaceOf(attribute.name);
    if (!place) {
      attributes.push(attribute);
      continue;
    }

    const lists = attribute.properties
      .filter(isChanged)
      .map((property) => ({ list: place.list, property }));
    if (place.on === "object") {
      objectLists.push(...lists);
      continue;
    }
    if (lists.length > 0) {
      fieldLists.set(place.field, [...(fieldLists.get(place.field) ?? []), ...lists]);
    }
  }

  const listsOf = (field: string) => (fieldLists.get(field) ?? []).sort(byListOrder);
  const fieldsWithRow = new Set([
    ...attributes.map(({ name }) => name),
    ...node.relationships.map(({ name }) => name),
  ]);
  const relationshipsByName = new Map(relationshipSchemas.map((schema) => [schema.name, schema]));
  const fieldsWithoutRow = [...fieldLists.keys()].filter((field) => !fieldsWithRow.has(field));

  const objectMetadataRows: DiffCardRow[] =
    objectLists.length > 0
      ? [{ row: "object-metadata", lists: objectLists.sort(byListOrder) }]
      : [];

  return [
    ...objectMetadataRows,
    ...attributes.map(
      (attribute): DiffCardRow => ({
        row: "attribute",
        attribute,
        fieldLists: listsOf(attribute.name),
      })
    ),
    ...fieldsWithoutRow
      .filter((field) => !relationshipsByName.has(field))
      .map(
        (field): DiffCardRow => ({ row: "field-lists", field, title: field, lists: listsOf(field) })
      ),
    ...node.relationships.map(
      (relationship): DiffCardRow => ({
        row: "relationship",
        relationship,
        fieldLists: listsOf(relationship.name),
      })
    ),
    ...fieldsWithoutRow.flatMap((field): DiffCardRow[] => {
      const schema = relationshipsByName.get(field);
      if (!schema) return [];
      return [
        { row: "field-lists", field, title: getRelationshipLabel(schema), lists: listsOf(field) },
      ];
    }),
  ];
}
