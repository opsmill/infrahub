import usePagination from "@/shared/hooks/usePagination";

import { useFilters } from "@/entities/nodes/filters/ui/hooks/use-filters";
import { RUN_SCOPE_FILTERS } from "@/entities/tasks/domain/model/task";

export function useClearTaskRunScope() {
  const [filters, setFilters] = useFilters();
  const [pagination, setPagination] = usePagination();

  return () => {
    // The list behind the limits is a different list, so it opens on its first page.
    setPagination({ ...pagination, offset: 0 });
    setFilters(filters.filter((filter) => !RUN_SCOPE_FILTERS.includes(filter.name)));
  };
}
