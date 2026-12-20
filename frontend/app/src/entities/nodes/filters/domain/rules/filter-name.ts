import {
  LINEAGE_FILTER_KEYS,
  type LineageFilterKey,
} from "@/entities/nodes/filters/domain/model/lineage-filter";

export interface ParsedFilterName {
  fieldName: string;
  /** The last segment of the name, or the last two for the owner or the source of a field. */
  operator: string;
  /** Set when the filter is on the owner or on the source of the field. */
  lineageKey: LineageFilterKey | null;
}

function getLineageOperator(lineageKey: LineageFilterKey): string {
  return `${lineageKey}__id`;
}

export function getFieldLineageFilterName(fieldName: string, lineageKey: LineageFilterKey): string {
  return `${fieldName}__${getLineageOperator(lineageKey)}`;
}

/** Null when the name has no field or no operator. */
export function parseFilterName(name: string): ParsedFilterName | null {
  for (const lineageKey of LINEAGE_FILTER_KEYS) {
    const operator = getLineageOperator(lineageKey);
    const suffix = `__${operator}`;

    if (name.endsWith(suffix)) {
      const fieldName = name.slice(0, -suffix.length);
      return fieldName ? { fieldName, operator, lineageKey } : null;
    }
  }

  const separatorIndex = name.lastIndexOf("__");
  if (separatorIndex <= 0) return null;

  const operator = name.slice(separatorIndex + 2);
  if (!operator) return null;

  return { fieldName: name.slice(0, separatorIndex), operator, lineageKey: null };
}
