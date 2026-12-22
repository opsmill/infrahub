import { Select, SelectItem, SelectList, SelectTrigger } from "@infrahub/ui";

import {
  LINEAGE_METADATA_FILTER_KEYS,
  type LineageMetadataFilterKey,
} from "@/entities/nodes/filters/domain/model/lineage-metadata-filter";
import type { FilterDefinition } from "@/entities/nodes/object/domain/model/filter-definition";

////////////////////////////////////////////////////////////////////////////////////////////////////

export const FILTER_CONDITION = {
  CONTAINS: "contains",
  IS_ANY_OF: "is any of",
  IS_EMPTY: "is empty",
  IS_NOT_EMPTY: "is not empty",
  BEFORE: "before",
  AFTER: "after",
  BETWEEN: "between",
  OWNER_IS: "owner is",
  SOURCE_IS: "source is",
} as const;

export type FilterCondition = (typeof FILTER_CONDITION)[keyof typeof FILTER_CONDITION];

export type FilterConditionOption = { key: FilterCondition; label: string };

/** The conditions the request of a caller can honour, when it cannot honour them all. */
export type SupportedFilterConditions = readonly FilterCondition[];

export const RELATIONSHIP_FILTER_CONDITION_OPTIONS: FilterConditionOption[] = [
  { key: FILTER_CONDITION.IS_ANY_OF, label: "is any of" },
  { key: FILTER_CONDITION.IS_EMPTY, label: "is empty" },
  { key: FILTER_CONDITION.IS_NOT_EMPTY, label: "is not empty" },
];

export const ATTRIBUTE_FILTER_CONDITION_OPTIONS: FilterConditionOption[] = [
  { key: FILTER_CONDITION.CONTAINS, label: "contains" },
  { key: FILTER_CONDITION.IS_EMPTY, label: "is empty" },
  { key: FILTER_CONDITION.IS_NOT_EMPTY, label: "is not empty" },
];

export const EXACT_MATCH_FILTER_CONDITION_OPTIONS: FilterConditionOption[] = [
  { key: FILTER_CONDITION.CONTAINS, label: "is" },
  { key: FILTER_CONDITION.IS_EMPTY, label: "is empty" },
  { key: FILTER_CONDITION.IS_NOT_EMPTY, label: "is not empty" },
];

export const DATETIME_FILTER_CONDITION_OPTIONS: FilterConditionOption[] = [
  { key: FILTER_CONDITION.IS_EMPTY, label: "is empty" },
  { key: FILTER_CONDITION.IS_NOT_EMPTY, label: "is not empty" },
];

export const METADATA_DATE_FILTER_CONDITION_OPTIONS: FilterConditionOption[] = [
  { key: FILTER_CONDITION.BEFORE, label: "before" },
  { key: FILTER_CONDITION.AFTER, label: "after" },
  { key: FILTER_CONDITION.BETWEEN, label: "between" },
];

export const METADATA_USER_FILTER_CONDITION_OPTIONS: FilterConditionOption[] = [
  { key: FILTER_CONDITION.IS_ANY_OF, label: "is any of" },
];

export const LINEAGE_FILTER_CONDITIONS: Record<LineageMetadataFilterKey, FilterCondition> = {
  owner: FILTER_CONDITION.OWNER_IS,
  source: FILTER_CONDITION.SOURCE_IS,
};

const FIELD_LINEAGE_FILTER_CONDITION_OPTIONS: FilterConditionOption[] =
  LINEAGE_METADATA_FILTER_KEYS.map((lineageMetadataKey) => ({
    key: LINEAGE_FILTER_CONDITIONS[lineageMetadataKey],
    label: LINEAGE_FILTER_CONDITIONS[lineageMetadataKey],
  }));

export function getConditionLineageMetadataKey(
  condition: FilterCondition
): LineageMetadataFilterKey | null {
  return (
    LINEAGE_METADATA_FILTER_KEYS.find(
      (lineageMetadataKey) => LINEAGE_FILTER_CONDITIONS[lineageMetadataKey] === condition
    ) ?? null
  );
}

////////////////////////////////////////////////////////////////////////////////////////////////////

export type FilterConditionType =
  | Exclude<FilterDefinition["type"], "lineage-metadata">
  | "datetime"
  | "exact-attribute"
  | "field-lineage";

function getFilterConditionOptions(filterType: FilterConditionType) {
  switch (filterType) {
    case "relationship":
      return RELATIONSHIP_FILTER_CONDITION_OPTIONS;
    case "permission-decision":
    case "permission-applies-to":
    case "exact-attribute":
      return EXACT_MATCH_FILTER_CONDITION_OPTIONS;
    case "datetime":
      return DATETIME_FILTER_CONDITION_OPTIONS;
    case "metadata-date":
      return METADATA_DATE_FILTER_CONDITION_OPTIONS;
    case "metadata-user":
      return METADATA_USER_FILTER_CONDITION_OPTIONS;
    case "field-lineage":
      return FIELD_LINEAGE_FILTER_CONDITION_OPTIONS;
    default:
      return ATTRIBUTE_FILTER_CONDITION_OPTIONS;
  }
}

export function getAvailableFilterConditions(
  filterType: FilterConditionType,
  supportedConditions?: SupportedFilterConditions
) {
  const options = getFilterConditionOptions(filterType);

  return supportedConditions
    ? options.filter((option) => supportedConditions.includes(option.key))
    : options;
}

export interface FilterConditionSelectProps {
  options: FilterConditionOption[];
  value: FilterCondition;
  onChange: (condition: FilterCondition) => void;
}

export function FilterConditionSelect({ options, value, onChange }: FilterConditionSelectProps) {
  return (
    <Select
      placeholder="Filter by"
      aria-label="select a condition"
      isRequired
      value={value}
      onChange={(key) => {
        const option = options.find((item) => item.key === key);
        if (option) onChange(option.key);
      }}
    >
      <SelectTrigger className="h-auto min-h-auto border-transparent bg-transparent px-1 py-0 shadow-none" />

      <SelectList items={options} width="content">
        {(item) => <SelectItem>{item.label}</SelectItem>}
      </SelectList>
    </Select>
  );
}
