import type { Filter } from "@/entities/nodes/filters/domain/model/filter";
import { parseFilterName } from "@/entities/nodes/filters/domain/rules/filter-name";
import {
  FILTER_CONDITION,
  type FilterCondition,
  LINEAGE_FILTER_CONDITIONS,
} from "@/entities/nodes/object/ui/filters/filter-condition-select";

/**
 * Determines the current filter condition based on the filter name and value.
 *
 * @param filter - The filter object to analyze
 * @returns The corresponding filter condition or undefined if no filter is provided
 */
export function getCurrentFilterCondition(filter?: Filter): FilterCondition | undefined {
  if (!filter) return;

  const parsedName = parseFilterName(filter.name);
  if (!parsedName) return;

  if (parsedName.lineageMetadataKey)
    return LINEAGE_FILTER_CONDITIONS[parsedName.lineageMetadataKey];

  switch (parsedName.operator) {
    case "value":
      return FILTER_CONDITION.CONTAINS;
    case "ids":
    case "values":
      return FILTER_CONDITION.IS_ANY_OF;
    case "isnull":
      return filter.value ? FILTER_CONDITION.IS_EMPTY : FILTER_CONDITION.IS_NOT_EMPTY;
    case "before":
      return FILTER_CONDITION.BEFORE;
    case "after":
      return FILTER_CONDITION.AFTER;
    default:
      return;
  }
}
