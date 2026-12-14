import ErrorScreen from "@/shared/components/errors/error-screen";
import Content from "@/shared/components/layout/content";
import { DataTable } from "@/shared/components/table/data-table";
import { InfiniteScroll } from "@/shared/components/utils/infinite-scroll";

import { useColumnVisibility } from "@/entities/nodes/columns/ui/hooks/use-column-visibility";
import { ObjectItemsHeader } from "@/entities/nodes/object/ui/object-items-header";
import {
  ObjectTableProvider,
  useObjectTableContext,
} from "@/entities/nodes/object/ui/object-table/object-table-context";
import { ObjectTableEmpty } from "@/entities/nodes/object/ui/object-table/object-table-empty";
import { getObjectActionsColumn } from "@/entities/nodes/object/ui/object-table/utils/get-object-actions-column";
import { getObjectTableColumns } from "@/entities/nodes/object/ui/object-table/utils/get-object-table-columns";
import { ObjectsManagerToolbar } from "@/entities/nodes/object/ui/objects-manager-toolbar";
import { useObjects } from "@/entities/nodes/object/ui/queries/get-objects.query";
import { useObjectsCount } from "@/entities/nodes/object/ui/queries/get-objects-count.query";
import { useSort } from "@/entities/nodes/sort/ui/hooks/use-sort";
import { useGetObjectPermissions } from "@/entities/permission/ui/queries/get-object-permissions.query";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

import { OBJECT_KIND } from "./bulk-shared";
import { EditWithLineageAction } from "./variant-form";

/** Children of the real toolbar: 1 "N selected", 2 divider, 3 Edit, 4–6 group and delete actions, 7 the slot's divider, 8 the prototype's Edit. */
const TOOLBAR_ORDER = `
[data-testid="object-table-toolbar"] > :nth-child(3),
[data-testid="object-table-toolbar"] > :nth-child(7) { display: none; }
[data-testid="object-table-toolbar"] > :nth-child(n+4) { order: 2; }
[data-testid="object-table-toolbar"] > :nth-child(8) { order: 1; }
`;

/** The real object table, with the prototype's Edit in the selection toolbar. */
function ProtoObjectTable() {
  const { filters, selectedSchema, permission, columnSurface } = useObjectTableContext();
  const { customSort } = useSort(selectedSchema);
  const { columnVisibility, revealedFields, columnSchemas } = useColumnVisibility(
    selectedSchema,
    columnSurface
  );
  const { data: count } = useObjectsCount({ objectKind: selectedSchema.kind!, filters });
  const { data, fetchNextPage, error, hasNextPage, isPending, isFetchingNextPage } = useObjects({
    schema: selectedSchema,
    filters,
    sort: customSort,
    revealedFields,
  });

  if (error) return <ErrorScreen message={error.message} />;

  const columns = [
    ...getObjectTableColumns(selectedSchema, { fields: columnSchemas }),
    getObjectActionsColumn(permission),
  ];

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
        data={data?.pages.flat() ?? []}
        isLoading={isPending || isFetchingNextPage}
        renderEmpty={() => <ObjectTableEmpty schema={selectedSchema} />}
        // The toolbar calls this slot as a plain function, so the action must be its own component to keep its state.
        toolbarActions={({ selectedRows }) => <EditWithLineageAction selectedRows={selectedRows} />}
        data-testid="object-items"
      />
    </InfiniteScroll>
  );
}

function BulkOwnersSourcesProto() {
  const { schema } = useSchema(OBJECT_KIND, { throwIfNotFound: true });
  const { data: permission } = useGetObjectPermissions(OBJECT_KIND);

  return (
    <>
      {/* The toolbar's own slot only appends, so its children are reordered: the prototype's Edit takes the real Edit's place. */}
      <style>{TOOLBAR_ORDER}</style>
      <Content.Card>
        <ObjectItemsHeader schema={schema} />
        {permission && (
          <ObjectTableProvider schema={schema} supportsColumnVisibility>
            <ObjectsManagerToolbar />
            <ProtoObjectTable />
          </ObjectTableProvider>
        )}
      </Content.Card>
    </>
  );
}

export const Component = BulkOwnersSourcesProto;
