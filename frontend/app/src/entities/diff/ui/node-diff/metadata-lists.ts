import type { MetadataListType } from "@/entities/diff/domain/model/metadata-list";
import { metadataListPlaceOf } from "@/entities/diff/domain/rules/metadata-list";
import type { DiffAttribute, DiffNode, DiffProperty } from "@/entities/diff/ui/node-diff/types";

export interface DiffMetadataList {
  list: MetadataListType;
  property: DiffProperty;
}

const LIST_ORDER: MetadataListType[] = ["owners", "sources", "given_owners"];

const byListOrder = (a: DiffMetadataList, b: DiffMetadataList) =>
  LIST_ORDER.indexOf(a.list) - LIST_ORDER.indexOf(b.list);

const isChanged = (property: DiffProperty) => property.status !== "UNCHANGED";

export const isMetadataListProperty = (property: DiffProperty) =>
  property.property_type === "HAS_OWNER" || property.property_type === "HAS_SOURCE";

/** The owners and the sources of an attribute are properties of the attribute itself. */
export function attributeListsOf(attribute: Pick<DiffAttribute, "properties">): DiffMetadataList[] {
  return attribute.properties
    .filter(isChanged)
    .flatMap((property): DiffMetadataList[] => {
      if (property.property_type === "HAS_OWNER") return [{ list: "owners", property }];
      if (property.property_type === "HAS_SOURCE") return [{ list: "sources", property }];
      return [];
    })
    .sort(byListOrder);
}

export interface NodeMetadataLists {
  objectLists: DiffMetadataList[];
  /** The lists of a relationship, and the owners given to a field, which the diff sends as fields of their own. */
  fieldLists: Map<string, DiffMetadataList[]>;
  /** The attributes of the schema, without the fields that hold lists. */
  attributes: DiffAttribute[];
}

export function nodeMetadataListsOf(node: Pick<DiffNode, "attributes">): NodeMetadataLists {
  const objectLists: DiffMetadataList[] = [];
  const fieldLists = new Map<string, DiffMetadataList[]>();
  const attributes: DiffAttribute[] = [];

  for (const attribute of node.attributes) {
    const place = metadataListPlaceOf(attribute.name);
    if (!place) {
      attributes.push(attribute);
      continue;
    }

    const lists = attribute.properties
      .filter(isChanged)
      .map((property) => ({ list: place.list, property }));
    if (lists.length === 0) continue;
    if (place.on === "object") {
      objectLists.push(...lists);
      continue;
    }
    fieldLists.set(place.field, [...(fieldLists.get(place.field) ?? []), ...lists]);
  }

  for (const lists of fieldLists.values()) lists.sort(byListOrder);

  return { objectLists: objectLists.sort(byListOrder), fieldLists, attributes };
}
