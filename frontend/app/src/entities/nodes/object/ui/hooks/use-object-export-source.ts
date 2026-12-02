import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useColumnVisibility } from "@/entities/nodes/columns/ui/hooks/use-column-visibility";
import type { Filter } from "@/entities/nodes/filters/domain/model/filter";
import { orderExportFields } from "@/entities/nodes/object/domain/rules/order-export-fields";
import { useObjectTableContext } from "@/entities/nodes/object/ui/object-table/object-table-context";
import { useSort } from "@/entities/nodes/sort/ui/hooks/use-sort";

interface ObjectExportSourceParams {
  baseFilters?: Filter[];
  columnOrder?: ReadonlyArray<string>;
}

/** What an export reads from the list view it starts from: kind, filters, sort and visible fields. */
export function useObjectExportSource({
  baseFilters = [],
  columnOrder = [],
}: ObjectExportSourceParams = {}) {
  const { selectedSchema, filters, columnSurface, supportsColumnVisibility } =
    useObjectTableContext();
  const { isAuthenticated } = useAuth();
  const { customSort } = useSort(selectedSchema);
  const { columnVisibility, columnSchemas } = useColumnVisibility(selectedSchema, columnSurface);

  const visibleFields = columnSchemas.filter((field) => columnVisibility[field.name] !== false);

  return {
    // The export reads the visible columns from the column-visibility params, so a table that
    // ignores them would get a file whose columns differ from the screen.
    canExport: isAuthenticated && supportsColumnVisibility,
    kind: selectedSchema.kind,
    filters: [...baseFilters, ...filters],
    sort: customSort,
    fields: orderExportFields(visibleFields, columnOrder),
  };
}
