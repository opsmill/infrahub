import type {
  DiffTreeFields,
  DiffTreeRelationship,
} from "@/entities/diff/domain/model/diff-lineage-metadata";
import {
  type DiffLineageMetadataChange,
  LINEAGE_METADATA_PROPERTIES,
} from "@/entities/diff/domain/model/diff-lineage-metadata";
import type { DiffAttribute, DiffProperty } from "@/entities/diff/domain/model/diff-node";
import type { RelationshipSchema } from "@/entities/schema/domain/model/schema";
import { getRelationshipLabel } from "@/entities/schema/domain/rules/get-relationship-label";

type MetadataRow = {
  kind: "metadata";
  name: string;
  title: string;
  metadata: DiffLineageMetadataChange[];
};
export type DiffCardRow =
  | MetadataRow
  | {
      kind: "field";
      name: string;
      title: string;
      metadata: DiffLineageMetadataChange[];
      properties: DiffProperty[];
      conflict: DiffAttribute["conflict"];
      containsConflict: boolean;
      path: string | null;
      value?: Pick<DiffProperty, "previous_value" | "new_value" | "conflict">;
    }
  | {
      kind: "relationship";
      name: string;
      relationship: DiffTreeRelationship;
      metadata: DiffLineageMetadataChange[];
    };

function ordered(metadata: DiffLineageMetadataChange[]) {
  return [...metadata].sort(
    (a, b) =>
      LINEAGE_METADATA_PROPERTIES.indexOf(a.lineageMetadataProperty) -
      LINEAGE_METADATA_PROPERTIES.indexOf(b.lineageMetadataProperty)
  );
}

export function buildDiffCardRows({
  node,
  relationshipSchemas,
}: {
  node: DiffTreeFields;
  relationshipSchemas: RelationshipSchema[];
}): DiffCardRow[] {
  const fields = new Map(node.fieldMetadata.map(({ name, metadata }) => [name, metadata]));
  const rows: DiffCardRow[] = [];
  if (node.metadata.length)
    rows.push({
      kind: "metadata",
      name: "",
      title: "Object metadata",
      metadata: ordered(node.metadata),
    });
  for (const attribute of node.attributes) {
    const { name, properties, conflict } = attribute;
    const value = properties.find((property) => property.property_type === "HAS_VALUE");
    rows.push({
      kind: "field",
      name,
      title: name,
      properties,
      conflict,
      containsConflict: attribute.contains_conflict,
      path: attribute.path_identifier,
      value: value && { ...value, conflict },
      metadata: ordered([...attribute.metadata, ...(fields.get(name) ?? [])]),
    });
    fields.delete(name);
  }
  const relationships: DiffCardRow[] = [];
  for (const relationship of node.relationships) {
    const { name } = relationship;
    const metadata = fields.get(name) ?? [];
    fields.delete(name);
    const element = relationship.elements[0];
    if (relationship.cardinality === "ONE" && element) {
      const removed = element.status === "REMOVED";
      relationships.push({
        kind: "field",
        name,
        title: relationship.label || name,
        properties: element.properties,
        path: element.path_identifier,
        conflict: element.conflict,
        containsConflict: relationship.contains_conflict,
        value: {
          previous_value: removed
            ? element.peer_label
            : (element.conflict?.base_branch_label ?? null),
          new_value: removed ? null : element.peer_label,
          conflict: element.conflict,
        },
        metadata: ordered([...element.metadata, ...metadata]),
      });
    } else {
      relationships.push({ kind: "relationship", name, relationship, metadata: ordered(metadata) });
    }
  }
  const schemas = new Map(relationshipSchemas.map((schema) => [schema.name, schema]));
  for (const [name, metadata] of fields) {
    const schema = schemas.get(name);
    const group: MetadataRow = {
      kind: "metadata",
      name,
      title: schema ? getRelationshipLabel(schema) : name,
      metadata: ordered(metadata),
    };
    if (schema) relationships.push(group);
    else rows.push(group);
  }
  return [...rows, ...relationships];
}
