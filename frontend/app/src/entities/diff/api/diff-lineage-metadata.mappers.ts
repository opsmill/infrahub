import {
  type DiffLineageMetadataChange,
  type DiffLineageMetadataValue,
  type DiffTreeFields,
  LINEAGE_METADATA_PROPERTIES,
  type LineageMetadataProperty,
} from "@/entities/diff/domain/model/diff-lineage-metadata";
import type { DiffNode, DiffProperty } from "@/entities/diff/domain/model/diff-node";

const LABEL_SEPARATOR = ", ";
const FIELD_SEPARATOR = "__";
const OBJECT_METADATA = "node_metadata";

function parseLineageMetadataFieldName(name: string) {
  const [field, suffix, extra] = name.split(FIELD_SEPARATOR);
  if (!field || extra !== undefined) return null;
  const lineageMetadataProperty = LINEAGE_METADATA_PROPERTIES.find(
    (candidate) => candidate === suffix
  );
  return lineageMetadataProperty
    ? { field: field === OBJECT_METADATA ? null : field, lineageMetadataProperty }
    : null;
}

function readIds(value: string): string[] | null {
  // Diffs saved before owners became lists store a single ID without brackets.
  if (!value.startsWith("[")) return [value];
  try {
    const ids: unknown = JSON.parse(value);
    if (
      !Array.isArray(ids) ||
      !ids.every((id) => typeof id === "string" && id.length > 0) ||
      new Set(ids).size !== ids.length
    )
      return null;
    return ids;
  } catch {
    return null;
  }
}

export function decodeLineageMetadataValue(
  lineageMetadataProperty: LineageMetadataProperty,
  value: string | null | undefined,
  label?: string | null
): DiffLineageMetadataValue {
  if (value == null || value === "NULL") return { state: "unset" };
  const ids = readIds(value.trim());
  if (!ids || ids.includes("")) return { state: "unavailable", label: label || null };
  const labels = label && ids.length > 1 ? label.split(LABEL_SEPARATOR) : [label];
  if (label && ids.length && labels.length !== ids.length)
    return { state: "unmatched-labels", ids, labels: label };
  const deleted =
    lineageMetadataProperty === "sources" || lineageMetadataProperty === "target_sources"
      ? "deleted source"
      : "deleted owner";
  return {
    state: "items",
    items: ids.map((id, index) => {
      const name = labels[index] || deleted;
      return { id, label: name, isDeleted: name === deleted };
    }),
  };
}

function mapChange(
  lineageMetadataProperty: LineageMetadataProperty,
  property: DiffProperty,
  attributePath: string | null = null
): DiffLineageMetadataChange {
  const { conflict } = property;
  return {
    lineageMetadataProperty,
    attributePath,
    propertyPath: property.path_identifier,
    previous: decodeLineageMetadataValue(
      lineageMetadataProperty,
      property.previous_value,
      property.previous_label
    ),
    next: decodeLineageMetadataValue(
      lineageMetadataProperty,
      property.new_value,
      property.new_label
    ),
    conflict: conflict && {
      uuid: conflict.uuid,
      selected_branch: conflict.selected_branch,
      base: decodeLineageMetadataValue(
        lineageMetadataProperty,
        conflict.base_branch_value,
        conflict.base_branch_label
      ),
    },
  };
}

function splitProperties(properties: DiffProperty[]) {
  const metadata: DiffLineageMetadataChange[] = [];
  const other: DiffProperty[] = [];
  for (const property of properties) {
    if (property.property_type !== "HAS_OWNER" && property.property_type !== "HAS_SOURCE") {
      other.push(property);
    } else if (property.status !== "UNCHANGED") {
      metadata.push(
        mapChange(property.property_type === "HAS_OWNER" ? "owners" : "sources", property)
      );
    }
  }
  return { properties: other, metadata };
}

export function mapDiffLineageMetadata(
  node: Pick<DiffNode, "attributes" | "relationships">
): DiffTreeFields {
  const metadata: DiffLineageMetadataChange[] = [];
  const fields = new Map<string, DiffLineageMetadataChange[]>();
  const attributes = node.attributes.flatMap((attribute) => {
    const target = parseLineageMetadataFieldName(attribute.name);
    if (!target) return [{ ...attribute, ...splitProperties(attribute.properties ?? []) }];
    const changes = (attribute.properties ?? [])
      .filter((property) => property.status !== "UNCHANGED")
      .map((property) =>
        mapChange(target.lineageMetadataProperty, property, attribute.path_identifier)
      );
    if (target.field === null) metadata.push(...changes);
    else if (changes.length)
      fields.set(target.field, [...(fields.get(target.field) ?? []), ...changes]);
    return [];
  });
  const relationships = node.relationships.map((relationship) => ({
    ...relationship,
    elements: relationship.elements.map((element) => ({
      ...element,
      ...splitProperties(element.properties ?? []),
    })),
  }));
  return {
    attributes,
    relationships,
    metadata,
    fieldMetadata: Array.from(fields, ([name, metadata]) => ({ name, metadata })),
  };
}
