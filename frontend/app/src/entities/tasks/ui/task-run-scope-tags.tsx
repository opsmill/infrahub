import usePagination from "@/shared/hooks/usePagination";

import type { Filter } from "@/entities/nodes/filters/domain/model/filter";
import { ActiveFilterTags } from "@/entities/nodes/filters/ui/active-filter-tags";
import { useFilters } from "@/entities/nodes/filters/ui/hooks/use-filters";
import type { FilterDefinition } from "@/entities/nodes/object/domain/model/filter-definition";
import { FilterTag } from "@/entities/nodes/object/ui/filters/filter-tag";
import {
  EXPECTED_START_FIELD,
  RUN_SCOPE_FILTERS,
  WORKFLOW_FILTER,
} from "@/entities/tasks/domain/model/task";

const RUN_SCOPE_FILTER_DEFINITIONS: Record<string, FilterDefinition> = {
  [EXPECTED_START_FIELD]: {
    type: "metadata-date",
    name: EXPECTED_START_FIELD,
    label: "Expected start",
  },
};

const isRunScopeFilter = (filter: Filter) => RUN_SCOPE_FILTERS.includes(filter.name);

export function TaskRunScopeTags() {
  const [filters, setFilters] = useFilters();
  const [pagination, setPagination] = usePagination();
  const runScopeFilters = filters.filter(isRunScopeFilter);
  const workflow = runScopeFilters.find((filter) => filter.name === WORKFLOW_FILTER)?.value;

  const setRunScopeFilters = (remaining: Filter[]) => {
    // The current offset belongs to the previous set of rows, so the changed list opens on its first page.
    setPagination({ ...pagination, offset: 0 });
    setFilters([...filters.filter((filter) => !isRunScopeFilter(filter)), ...remaining]);
  };

  return (
    <ActiveFilterTags
      filters={runScopeFilters}
      setFilters={setRunScopeFilters}
      filterDefinitions={RUN_SCOPE_FILTER_DEFINITIONS}
      // Editing a period could leave the list's page past its new end, so the tags only remove.
      selectionMode="none"
      onReset={() => setRunScopeFilters([])}
      additionalTags={
        workflow ? (
          <FilterTag id={WORKFLOW_FILTER} label="Flow" condition="is" value={String(workflow)} />
        ) : undefined
      }
    />
  );
}
