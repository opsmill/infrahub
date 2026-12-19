import {
  FIELD_LIST_SUFFIXES,
  OBJECT_LIST_FIELDS,
  type OwnerListPlace,
  type OwnerListType,
} from "@/entities/diff/domain/model/owner-list";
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
  | { shows: "object-metadata"; lists: OwnerList[] }
  // The lists of a field arrive as fields of their own, such as the owners given to an attribute.
  | { shows: "attribute"; attribute: DiffAttribute; fieldLists: OwnerList[] }
  | { shows: "relationship"; relationship: DiffRelationship; fieldLists: OwnerList[] }
  | { shows: "field-lists"; field: string; title: string; lists: OwnerList[] };

const LIST_ORDER: OwnerListType[] = ["owners", "sources", "given_owners"];

const byListOrder = (a: OwnerList, b: OwnerList) =>
  LIST_ORDER.indexOf(a.list) - LIST_ORDER.indexOf(b.list);

// Null for the name of an attribute or a relationship, which never holds a double underscore.
function ownerListPlaceOf(fieldName: string): OwnerListPlace | null {
  const objectList = Object.hasOwn(OBJECT_LIST_FIELDS, fieldName)
    ? OBJECT_LIST_FIELDS[fieldName]
    : undefined;
  if (objectList) return { on: "object", list: objectList };

  const match = FIELD_LIST_SUFFIXES.find(
    ({ suffix }) => fieldName.endsWith(suffix) && fieldName.length > suffix.length
  );
  if (!match) return null;

  return { on: "field", field: fieldName.slice(0, -match.suffix.length), list: match.list };
}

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

// A field whose only change is its lists gets a row of its own, after the other fields of its kind.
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
      ? [{ shows: "object-metadata", lists: objectLists.sort(byListOrder) }]
      : [];

  return [
    ...objectMetadataRows,
    ...attributes.map(
      (attribute): DiffCardRow => ({
        shows: "attribute",
        attribute,
        fieldLists: listsOf(attribute.name),
      })
    ),
    ...fieldsWithoutRow
      .filter((field) => !relationshipsByName.has(field))
      .map(
        (field): DiffCardRow => ({
          shows: "field-lists",
          field,
          title: field,
          lists: listsOf(field),
        })
      ),
    ...node.relationships.map(
      (relationship): DiffCardRow => ({
        shows: "relationship",
        relationship,
        fieldLists: listsOf(relationship.name),
      })
    ),
    ...fieldsWithoutRow.flatMap((field): DiffCardRow[] => {
      const schema = relationshipsByName.get(field);
      if (!schema) return [];
      return [
        { shows: "field-lists", field, title: getRelationshipLabel(schema), lists: listsOf(field) },
      ];
    }),
  ];
}
