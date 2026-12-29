import type { Filter } from "@/entities/nodes/filters/domain/model/filter";
import { LINEAGE_METADATA_FILTER_KEYS } from "@/entities/nodes/filters/domain/model/lineage-metadata-filter";
import { getFieldLineageMetadataFilterName } from "@/entities/nodes/filters/domain/rules/filter-name";

export function isFieldFiltered(filter: Filter, fieldName: string): boolean {
  return filter.name === fieldName || filter.name.startsWith(fieldName + "__");
}

/** A filter on the owner or on the source of the field is a separate filter, so it does not count. */
export function isFieldValueFilter(filter: Filter, fieldName: string): boolean {
  return (
    isFieldFiltered(filter, fieldName) &&
    !LINEAGE_METADATA_FILTER_KEYS.some(
      (lineageMetadataKey) =>
        filter.name === getFieldLineageMetadataFilterName(fieldName, lineageMetadataKey)
    )
  );
}
