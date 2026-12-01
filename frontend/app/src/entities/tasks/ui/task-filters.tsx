import { Button, Sheet, Tooltip } from "@infrahub/ui";
import { useState } from "react";

import { Icon } from "@/shared/components/display/icon";
import type { FormFieldValue } from "@/shared/components/form/type";
import usePagination from "@/shared/hooks/usePagination";

import { SEARCH_FILTERS } from "@/entities/nodes/filters/domain/model/filter";
import { getFiltersFromFormData } from "@/entities/nodes/filters/domain/rules/getFiltersFromFormData";
import { useFilters } from "@/entities/nodes/filters/ui/hooks/use-filters";
import {
  RUN_SCOPE_FILTERS,
  WORKFLOW_TYPE_FILTER,
  WORKFLOW_TYPE_INTERNAL,
} from "@/entities/tasks/domain/model/task";
import { TasksFilterForm } from "@/entities/tasks/ui/tasks-filter-form";

export const TaskFilters = () => {
  const [filters, setFilters] = useFilters();
  const [pagination, setPagination] = usePagination();
  const [showFilters, setShowFilters] = useState(false);

  const removeFilters = () => {
    const newFilters = filters.filter((filter) => SEARCH_FILTERS.includes(filter.name));

    setPagination({
      ...pagination,
      offset: 0,
    });

    setFilters(newFilters);
  };

  const handleSubmit = (formData: Record<string, FormFieldValue>) => {
    const formFilters = getFiltersFromFormData(formData);
    // Scheduled flows are internal, so their limits would leave any other type with an empty list.
    const keepsInternalType = formFilters.some(
      (filter) => filter.name === WORKFLOW_TYPE_FILTER && filter.value === WORKFLOW_TYPE_INTERNAL
    );
    const runScopeFilters = keepsInternalType
      ? filters.filter((filter) => RUN_SCOPE_FILTERS.includes(filter.name))
      : [];
    const newFilters = [...formFilters, ...runScopeFilters];

    setPagination({
      ...pagination,
      offset: 0,
    });

    setFilters(newFilters);

    setShowFilters(false);
  };

  const currentFilters = filters.filter((filter) => !SEARCH_FILTERS.includes(filter.name));

  return (
    <>
      <div className="flex items-center gap-1">
        <Tooltip message="Apply filters">
          <Button
            variant="ghost"
            size="xs"
            shape="circle"
            data-testid="apply-filters"
            onPress={() => setShowFilters(true)}
          >
            <Icon icon={"mdi:filter-outline"} className="text-custom-blue-100" />
          </Button>
        </Tooltip>

        <span className="text-xs">Filters: {currentFilters.length}</span>

        {!!currentFilters.length && (
          <Button
            onPress={removeFilters}
            variant="ghost"
            size="xs"
            shape="circle"
            data-testid="remove-filters"
          >
            <Icon icon="mdi:close" className="text-subtle-muted" />
          </Button>
        )}
      </div>

      <Sheet isOpen={showFilters} onOpenChange={setShowFilters} aria-label="Apply filters">
        <h3 className="mb-4 font-semibold text-lg">Apply filters</h3>
        <TasksFilterForm
          filters={filters}
          onSubmit={handleSubmit}
          onCancel={() => setShowFilters(false)}
        />
      </Sheet>
    </>
  );
};
