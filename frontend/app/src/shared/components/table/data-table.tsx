import {
  type ColumnDef,
  type ColumnOrderState,
  flexRender,
  getCoreRowModel,
  type RowSelectionOptions,
  useReactTable,
  type VisibilityState,
} from "@tanstack/react-table";
import React from "react";

import { Row } from "@/shared/components/container";
import { StickyCellShadow } from "@/shared/components/table/sticky-cell-shadow";
import { COLUMN_MAX_WIDTH, cellFooterStyle, cellsStyle } from "@/shared/components/table/style";
import { classNames } from "@/shared/utils/common";
import { formatNumberDisplay } from "@/shared/utils/number";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import { ObjectTableSkeleton } from "@/entities/nodes/object/ui/object-table/object-table-skeleton";
import {
  type ObjectTableSelectionToolbarProps,
  ObjectTableToolbar,
} from "@/entities/nodes/object/ui/object-table/toolbar/object-table-toolbar";

interface DataTableBaseProps<T> extends React.HTMLAttributes<HTMLDivElement> {
  columnOrder?: ColumnOrderState;
  columns: ColumnDef<T>[];
  columnVisibility?: VisibilityState;
  count?: number;
  data: Array<T>;
  isLoading?: boolean;
  renderEmpty?: () => React.ReactNode;
  gridTemplateColumns?: (columnCount: number) => string;
  skeletonRowCount?: number;
  skeletonShowSelection?: boolean;
  // Requires every rendered header and cell to carry `role="columnheader"` / `role="cell"`.
  semanticTable?: boolean;
}

interface NodeDataTableProps<T extends NodeCore> extends DataTableBaseProps<T> {
  getRowId?: never;
  toolbarActions?: ObjectTableSelectionToolbarProps["renderMore"];
  enableRowSelection?: RowSelectionOptions<T>["enableRowSelection"];
}

/** Rows that are not nodes have no `id` to key on and no node toolbar to select into. */
interface PlainDataTableProps<T> extends DataTableBaseProps<T> {
  getRowId: (row: T) => string;
  toolbarActions?: never;
  enableRowSelection?: never;
}

interface DataTableGridProps<T> extends DataTableBaseProps<T> {
  getRowId: (row: T) => string;
  enableRowSelection: RowSelectionOptions<T>["enableRowSelection"];
  renderSelectionToolbar?: (selectedRows: T[], onClose: () => void) => React.ReactNode;
}

/**
 * `fit-content` keeps short columns shrink-to-fit while capping long ones. A bare `auto` track has
 * no ceiling, so a single long value grows the column past the viewport — and because the first
 * column is sticky, it then paints over the row action menu and the horizontal scrollbar.
 *
 * The last two tracks belong to the identity and actions columns, so only the columns in between get
 * a capped track. `repeat()` requires a positive integer: with nothing in between, `repeat(0, …)`
 * makes the CSSOM reject the whole declaration — collapsing the grid to one implicit column and
 * splitting every row in two. Column visibility clamps to at least one field column, so this arm is
 * unreachable from the picker; it stays for any surface that builds its own column set.
 */
const defaultGridTemplateColumns = (columnCount: number) =>
  columnCount <= 2
    ? "1fr 2.5rem"
    : `repeat(${columnCount - 2}, fit-content(${COLUMN_MAX_WIDTH})) 1fr 2.5rem`;

const getNodeId = (row: NodeCore) => row.id;

export function DataTable<T extends NodeCore>(props: NodeDataTableProps<T>): React.ReactNode;
export function DataTable<T>(props: PlainDataTableProps<T>): React.ReactNode;
export function DataTable<T>(props: NodeDataTableProps<T & NodeCore> | PlainDataTableProps<T>) {
  if (props.getRowId) {
    return <DataTableGrid {...props} getRowId={props.getRowId} enableRowSelection={false} />;
  }

  const { toolbarActions, enableRowSelection = true, ...nodeProps } = props;
  return (
    <DataTableGrid
      {...nodeProps}
      getRowId={getNodeId}
      enableRowSelection={enableRowSelection}
      renderSelectionToolbar={(selectedRows, onClose) => (
        <ObjectTableToolbar
          selectedRows={selectedRows}
          onClose={onClose}
          renderMore={toolbarActions}
        />
      )}
    />
  );
}

function DataTableGrid<T>({
  columnOrder,
  columns,
  columnVisibility,
  count,
  data,
  isLoading,
  renderEmpty,
  renderSelectionToolbar,
  enableRowSelection,
  getRowId,
  gridTemplateColumns = defaultGridTemplateColumns,
  skeletonRowCount,
  skeletonShowSelection,
  semanticTable = false,
  ...props
}: DataTableGridProps<T>) {
  const { isAuthenticated } = useAuth();

  const table = useReactTable({
    columns,
    data,
    enableRowSelection,
    getCoreRowModel: getCoreRowModel(),
    manualSorting: true,
    getRowId,
    state: {
      columnOrder,
      columnVisibility,
    },
  });

  React.useEffect(() => {
    if (!isAuthenticated) {
      table.toggleAllRowsSelected(false);
    }
  }, [isAuthenticated]);

  const allHeaders = table.getFlatHeaders();
  const allRows = table.getRowModel().rows;
  const style = React.useMemo<React.CSSProperties>(
    () => ({
      gridTemplateColumns: gridTemplateColumns(allHeaders.length),
    }),
    [allHeaders.length, gridTemplateColumns]
  );

  const selectedRows = table.getSelectedRowModel().flatRows.map((row) => row.original);

  // An ARIA table groups its cells into rows, while a plain grid needs them as direct children.
  const wrapAsRow = (cells: React.ReactNode) =>
    semanticTable ? (
      // biome-ignore lint/a11y/useFocusableInteractive: rows are focusable only inside a grid or treegrid; this is a static table, so they stay out of the tab order.
      <div className="contents" role="row">
        {cells}
      </div>
    ) : (
      cells
    );

  const headerCells = allHeaders.map((header) => {
    return flexRender(header.column.columnDef.header, {
      ...header.getContext(),
      key: header.id,
    });
  });

  // `min-w-max` stops the grid from being squeezed into its scroll container.
  // Without it the tracks compress until columns are unreadably narrow instead of
  // keeping their width and letting the table scroll horizontally.
  return (
    <div
      role={semanticTable ? "table" : undefined}
      className="grid min-w-max content-start"
      style={style}
      {...props}
    >
      {wrapAsRow(headerCells)}

      {allRows.map((row) => {
        return (
          <div
            key={row.id}
            role={semanticTable ? "row" : undefined}
            className="group contents"
            data-testid="data-table-row"
          >
            {row.getVisibleCells().map((cell) => {
              return flexRender(cell.column.columnDef.cell, {
                ...cell.getContext(),
                key: cell.id,
              });
            })}
          </div>
        );
      })}

      {!isLoading &&
        allRows.length === 0 &&
        renderEmpty &&
        wrapAsRow(
          semanticTable ? (
            <div aria-colspan={allHeaders.length} className="contents" role="cell">
              {renderEmpty()}
            </div>
          ) : (
            renderEmpty()
          )
        )}

      {isLoading && (
        <ObjectTableSkeleton
          headerCount={allHeaders.length}
          rowCount={skeletonRowCount}
          semantic={semanticTable}
          showSelection={skeletonShowSelection}
        />
      )}

      {count !== undefined &&
        wrapAsRow(
          Array.from({ length: allHeaders.length }).map((_, index) => {
            const isFirst = index === 0;
            const isLast = index > 0 && index === allHeaders.length - 1;

            return (
              <div
                key={index}
                // Like the header row, only the corners outrank the pinned body columns; a
                // z-index on every footer cell would let the cells scrolling under the count
                // paint over it.
                className={classNames(
                  cellsStyle,
                  cellFooterStyle,
                  isFirst && "left-0 z-10",
                  isLast && "right-0 z-10 -ml-px w-10 border-l"
                )}
                role={semanticTable ? "cell" : undefined}
              >
                {isFirst && (
                  <>
                    <Row className="gap-1">
                      <span className="font-medium">{formatNumberDisplay(count)}</span>
                      <span className="text-foreground-muted">count{count !== 1 && "s"}</span>
                    </Row>
                    <StickyCellShadow side="left" />
                  </>
                )}
                {isLast && <StickyCellShadow side="right" />}
              </div>
            );
          })
        )}

      {selectedRows.length > 0 && renderSelectionToolbar?.(selectedRows, table.resetRowSelection)}
    </div>
  );
}
