import type { DiffTreeFilters } from "@/entities/diff/api/get-diff-tree-from-api";
import { DIFF_STATUS, type DiffProperty } from "@/entities/diff/domain/model/diff-node";

export const formatValue = (value: string | null) => {
  if (value === "NULL") return "-";

  return value;
};

export const formatPropertyName = (name: DiffProperty["property_type"]) => {
  switch (name) {
    case "HAS_OWNER":
      return "owner";
    case "HAS_SOURCE":
      return "source";
    case "HAS_VALUE":
      return "value";
    case "IS_PROTECTED":
      return "protected";
    case "IS_RELATED":
      return "ID";
    default: {
      return name;
    }
  }
};

// Handle QSP to filter from the status
export const buildFilters = (filters?: DiffTreeFilters, qsp?: string | null): DiffTreeFilters => {
  const statusFilter = {
    ...filters?.status,
    includes: Array.from(
      // CONFLICT should not be part of the status filters
      new Set([...(filters?.status?.includes ?? []), qsp !== DIFF_STATUS.CONFLICT && qsp])
    ).filter((value) => !!value),
  };

  return {
    ...filters,
    status: statusFilter,
  } as DiffTreeFilters;
};
