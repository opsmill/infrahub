import ErrorScreen from "@/shared/components/errors/error-screen";
import { DataTable } from "@/shared/components/table/data-table";
import { InfiniteScroll } from "@/shared/components/utils/infinite-scroll";

import { useColumnVisibility } from "@/entities/nodes/columns/ui/hooks/use-column-visibility";
import { useObjectTableContext } from "@/entities/nodes/object/ui/object-table/object-table-context";
import { ObjectTableEmpty } from "@/entities/nodes/object/ui/object-table/object-table-empty";
import { getObjectActionsColumn } from "@/entities/nodes/object/ui/object-table/utils/get-object-actions-column";
import { getObjectTableColumns } from "@/entities/nodes/object/ui/object-table/utils/get-object-table-columns";
import { getObjectListStaleTime } from "@/entities/nodes/object/ui/queries/get-object-list-stale-time";
import { useObjects } from "@/entities/nodes/object/ui/queries/get-objects.query";
import { useObjectsCount } from "@/entities/nodes/object/ui/queries/get-objects-count.query";
import { useSort } from "@/entities/nodes/sort/ui/hooks/use-sort";

export const ObjectTable = () => {
  const { filters, selectedSchema, permission, columnSurface } = useObjectTableContext();
  const { customSort } = useSort(selectedSchema);
  const { columnVisibility, revealedFields, columnSchemas } = useColumnVisibility(
    selectedSchema,
    columnSurface
  );

  const staleTime = getObjectListStaleTime(selectedSchema);
  const { data: count } = useObjectsCount(
    {
      objectKind: selectedSchema.kind!,
      filters,
    },
    { staleTime }
  );

  const { data, fetchNextPage, error, hasNextPage, isPending, isFetchingNextPage } = useObjects(
    {
      schema: selectedSchema,
      filters,
      sort: customSort,
      revealedFields,
    },
    { staleTime }
  );

  if (error) {
    return <ErrorScreen message={error.message} />;
  }

  const columns = [
    ...getObjectTableColumns(selectedSchema, { fields: columnSchemas }),
    getObjectActionsColumn(permission),
  ];
  const flatData = data?.pages.flat() ?? [];

  return (
    <InfiniteScroll
      scrollX
      hasNextPage={hasNextPage}
      onLoadMore={fetchNextPage}
      className="bg-table-frame"
    >
      <DataTable
        columns={columns}
        columnVisibility={columnVisibility}
        count={count}
        data={flatData}
        isLoading={isPending || isFetchingNextPage}
        renderEmpty={() => <ObjectTableEmpty schema={selectedSchema} />}
        data-testid="object-items"
      />
    </InfiniteScroll>
  );
};
