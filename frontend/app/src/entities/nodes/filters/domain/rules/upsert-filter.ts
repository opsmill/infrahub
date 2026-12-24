import type { Filter } from "@/entities/nodes/filters/domain/model/filter";

/** Puts the filter where the first filter it replaces was, or at the end when it replaces none. */
export function upsertFilter(
  filters: Filter[],
  newFilter: Filter,
  isReplaced: (filter: Filter) => boolean
): Filter[] {
  const firstReplacedIndex = filters.findIndex(isReplaced);
  if (firstReplacedIndex === -1) return [...filters, newFilter];

  return filters.flatMap((filter, index) => {
    if (index === firstReplacedIndex) return [newFilter];
    return isReplaced(filter) ? [] : [filter];
  });
}
