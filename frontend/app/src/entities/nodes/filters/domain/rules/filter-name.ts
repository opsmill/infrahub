import {
  LINEAGE_METADATA_FILTER_KEYS,
  type LineageMetadataFilterKey,
} from "@/entities/nodes/filters/domain/model/lineage-metadata-filter";

export interface ParsedFilterName {
  fieldName: string;
  /** The last segment of the name, or the last two for the owner or the source of a field. */
  operator: string;
  /** Set when the filter is on the owner or on the source of the field. */
  lineageMetadataKey: LineageMetadataFilterKey | null;
}

function getLineageMetadataOperator(lineageMetadataKey: LineageMetadataFilterKey): string {
  return `${lineageMetadataKey}__id`;
}

export function getFieldLineageMetadataFilterName(
  fieldName: string,
  lineageMetadataKey: LineageMetadataFilterKey
): string {
  return `${fieldName}__${getLineageMetadataOperator(lineageMetadataKey)}`;
}

/** Null when the name has no field or no operator. */
export function parseFilterName(name: string): ParsedFilterName | null {
  for (const lineageMetadataKey of LINEAGE_METADATA_FILTER_KEYS) {
    const operator = getLineageMetadataOperator(lineageMetadataKey);
    const suffix = `__${operator}`;

    if (name.endsWith(suffix)) {
      const fieldName = name.slice(0, -suffix.length);
      return fieldName ? { fieldName, operator, lineageMetadataKey } : null;
    }
  }

  const separatorIndex = name.lastIndexOf("__");
  if (separatorIndex <= 0) return null;

  const operator = name.slice(separatorIndex + 2);
  if (!operator) return null;

  return { fieldName: name.slice(0, separatorIndex), operator, lineageMetadataKey: null };
}
