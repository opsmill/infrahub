import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useColumnVisibility } from "@/entities/nodes/columns/ui/hooks/use-column-visibility";
import type { Filter } from "@/entities/nodes/filters/domain/model/filter";
import { useObjectTableContext } from "@/entities/nodes/object/ui/object-table/object-table-context";
import { useSort } from "@/entities/nodes/sort/ui/hooks/use-sort";

/** What an export reads from the list view it starts from: kind, filters, sort and visible fields. */
export function useObjectExportSource(baseFilters: Filter[] = []) {
  const { selectedSchema, filters, columnSurface, supportsColumnVisibility } =
    useObjectTableContext();
  const { isAuthenticated } = useAuth();
  const { customSort } = useSort(selectedSchema);
  const { columnCandidates, columnVisibility, columnSchemas } = useColumnVisibility(
    selectedSchema,
    columnSurface
  );

  // A list that ignores the column-visibility params always shows its default fields.
  const fields = supportsColumnVisibility
    ? columnSchemas.filter((field) => columnVisibility[field.name] !== false)
    : columnCandidates
        .filter((candidate) => candidate.isDefaultVisible)
        .map((candidate) => candidate.fieldSchema);

  return {
    isAuthenticated,
    kind: selectedSchema.kind,
    filters: [...baseFilters, ...filters],
    sort: customSort,
    fields,
    columnSurface,
  };
}
