import {
  EXPORT_CORE_COLUMNS,
  EXPORT_METADATA_COLUMNS,
  type ExportColumn,
  NON_EXPORTABLE_ATTRIBUTE_KINDS,
} from "@/entities/nodes/object/domain/model/object-export";
import type { FieldSchema } from "@/entities/schema/domain/model/schema";
import { isRelationshipSchema } from "@/entities/schema/domain/rules/is-relationship-schema";

type GetExportColumnsParams = {
  fields: FieldSchema[];
  includeMetadata: boolean;
};

const getFieldColumns = (field: FieldSchema): ExportColumn[] => {
  if (isRelationshipSchema(field)) {
    return [{ name: field.name, source: "relationship", cardinality: field.cardinality }];
  }

  if (NON_EXPORTABLE_ATTRIBUTE_KINDS.has(field.kind)) {
    return [];
  }

  return [{ name: field.name, source: "attribute", attributeKind: field.kind }];
};

export const getExportColumns = ({
  fields,
  includeMetadata,
}: GetExportColumnsParams): ExportColumn[] => {
  const coreColumns = EXPORT_CORE_COLUMNS.map((name): ExportColumn => ({ name, source: "core" }));
  const fieldColumns = fields.flatMap(getFieldColumns);
  const metadataColumns = includeMetadata
    ? EXPORT_METADATA_COLUMNS.map((name): ExportColumn => ({ name, source: "metadata" }))
    : [];

  return [...coreColumns, ...fieldColumns, ...metadataColumns];
};
