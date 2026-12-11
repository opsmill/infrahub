import React from "react";
import { createPortal } from "react-dom";

import ErrorScreen from "@/shared/components/errors/error-screen";
import Content from "@/shared/components/layout/content";
import { DataTable } from "@/shared/components/table/data-table";
import { InfiniteScroll } from "@/shared/components/utils/infinite-scroll";

import { useColumnVisibility } from "@/entities/nodes/columns/ui/hooks/use-column-visibility";
import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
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
import { OwnersSourcesAction } from "./variant-action";
import { EditWithLineageAction } from "./variant-form";

/** Children of the real toolbar: 1 "N selected", 2 divider, 3 Edit, 4–6 group and delete actions, 7 the slot's divider, 8 the version's action. */
const TOOLBAR_ORDER = `
[data-testid="object-table-toolbar"] > :nth-child(n+3) { order: 3; }
[data-testid="object-table-toolbar"] > :nth-child(3) { order: 1; }
[data-testid="object-table-toolbar"] > :nth-child(7) { display: none; }
[data-testid="object-table-toolbar"] > :nth-child(8) { order: 2; }
`;

type ToolbarAction = (props: { selectedRows: Array<NodeCore> }) => React.ReactNode;

const VARIANTS: Array<{ name: string; Action: ToolbarAction; replacesEdit?: boolean }> = [
  { name: "In the Edit form", Action: EditWithLineageAction, replacesEdit: true },
  { name: "Owners and sources action", Action: OwnersSourcesAction },
];

const PICKER_CSS = `
.proto-picker {
  position: fixed;
  bottom: 24px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 2147483647;
  display: flex;
  align-items: center;
  gap: 2px;
  padding: 4px;
  border-radius: 999px;
  background: rgba(10, 10, 10, 0.82);
  -webkit-backdrop-filter: blur(12px) saturate(1.4);
  backdrop-filter: blur(12px) saturate(1.4);
  box-shadow:
    0 0 0 1px rgba(255, 255, 255, 0.08) inset,
    0 8px 24px rgba(0, 0, 0, 0.24),
    0 2px 6px rgba(0, 0, 0, 0.12);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  font-size: 13px;
  line-height: 1;
  -webkit-font-smoothing: antialiased;
  user-select: none;
  -webkit-user-select: none;
}
.proto-picker-highlight {
  position: absolute;
  top: 4px;
  left: 0;
  height: 28px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.12);
  will-change: transform;
}
.proto-picker[data-ready] .proto-picker-highlight {
  transition:
    transform 250ms cubic-bezier(0.23, 1, 0.32, 1),
    width 250ms cubic-bezier(0.23, 1, 0.32, 1);
}
@media (prefers-reduced-motion: reduce) {
  .proto-picker[data-ready] .proto-picker-highlight { transition: none; }
}
.proto-picker-item {
  position: relative;
  display: flex;
  align-items: center;
  height: 28px;
  padding: 0 12px;
  border: 0;
  border-radius: 999px;
  background: transparent;
  color: rgba(255, 255, 255, 0.55);
  font: inherit;
  cursor: pointer;
  transition: color 150ms ease-out;
}
.proto-picker-item:hover { color: rgba(255, 255, 255, 0.85); }
.proto-picker-item:active { transform: scale(0.97); }
.proto-picker-item:focus-visible {
  outline: 2px solid rgba(255, 255, 255, 0.4);
  outline-offset: 2px;
}
.proto-picker-item[data-active] { color: #fff; }
`;

function initialIndex() {
  const v = Number.parseInt(new URLSearchParams(window.location.search).get("v") ?? "", 10);
  return v >= 1 && v <= VARIANTS.length ? v - 1 : 0;
}

function Picker({ current, onChange }: { current: number; onChange: (i: number) => void }) {
  const navRef = React.useRef<HTMLElement>(null);
  const highlightRef = React.useRef<HTMLSpanElement>(null);
  const itemRefs = React.useRef<Array<HTMLButtonElement | null>>([]);

  React.useLayoutEffect(() => {
    const move = () => {
      const el = itemRefs.current[current];
      const hl = highlightRef.current;
      if (!el || !hl) return;
      hl.style.width = `${el.offsetWidth}px`;
      hl.style.transform = `translateX(${el.offsetLeft}px)`;
    };
    move();
    window.addEventListener("resize", move);
    return () => window.removeEventListener("resize", move);
  }, [current]);

  React.useEffect(() => {
    const id = requestAnimationFrame(() =>
      requestAnimationFrame(() => navRef.current?.setAttribute("data-ready", ""))
    );
    return () => cancelAnimationFrame(id);
  }, []);

  return createPortal(
    <nav
      ref={navRef}
      className="proto-picker"
      aria-label="Prototype variants"
      data-react-aria-top-layer="true"
    >
      <style>{PICKER_CSS}</style>
      <span ref={highlightRef} className="proto-picker-highlight" aria-hidden="true" />
      {VARIANTS.map((variant, i) => (
        <button
          key={variant.name}
          type="button"
          ref={(el) => {
            itemRefs.current[i] = el;
          }}
          className="proto-picker-item"
          data-active={i === current ? "" : undefined}
          aria-current={i === current ? "true" : undefined}
          onClick={() => onChange(i)}
        >
          {variant.name}
        </button>
      ))}
    </nav>,
    document.body
  );
}

/** The real object table, passing the version's action into the selection toolbar. */
function ProtoObjectTable({ action: Action }: { action: ToolbarAction }) {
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
        toolbarActions={({ selectedRows }) => <Action selectedRows={selectedRows} />}
        data-testid="object-items"
      />
    </InfiniteScroll>
  );
}

function BulkOwnersSourcesProto() {
  const [current, setCurrent] = React.useState(initialIndex);
  const { schema } = useSchema(OBJECT_KIND, { throwIfNotFound: true });
  const { data: permission } = useGetObjectPermissions(OBJECT_KIND);

  const select = (i: number) => {
    if (i < 0 || i >= VARIANTS.length) return;
    setCurrent(i);
    const url = new URL(window.location.href);
    url.searchParams.set("v", String(i + 1));
    window.history.replaceState(window.history.state, "", url);
  };

  React.useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement;
      if (e.defaultPrevented) return;
      if (
        target.closest?.(
          '[role="listbox"],[role="grid"],[role="radiogroup"],[role="group"],[role="combobox"],[role="tablist"],[role="menu"],[role="dialog"]'
        )
      )
        return;
      if (/^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName) || target.isContentEditable) return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const num = Number.parseInt(e.key, 10);
      if (num >= 1 && num <= VARIANTS.length) select(num - 1);
      else if (e.key === "ArrowRight") select((current + 1) % VARIANTS.length);
      else if (e.key === "ArrowLeft") select((current - 1 + VARIANTS.length) % VARIANTS.length);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  });

  const variant = VARIANTS[current] ?? VARIANTS[0]!;

  return (
    <>
      {/* The selection toolbar sits at the bottom centre, so the picker moves to the top. */}
      <style>{"nav.proto-picker { top: 12px; bottom: auto; }"}</style>
      {/* The toolbar's own slot only appends, so its children are reordered: the version's action comes right after the real Edit. */}
      <style>{TOOLBAR_ORDER}</style>
      {/* The version that brings its own Edit hides the real one, so its Edit keeps the same place. */}
      {variant.replacesEdit && (
        <style>{'[data-testid="object-table-toolbar"] > :nth-child(3) { display: none; }'}</style>
      )}
      <Content.Card>
        <ObjectItemsHeader schema={schema} />
        {permission && (
          <ObjectTableProvider key={current} schema={schema} supportsColumnVisibility>
            <ObjectsManagerToolbar />
            <ProtoObjectTable action={variant.Action} />
          </ObjectTableProvider>
        )}
      </Content.Card>
      <Picker current={current} onChange={select} />
    </>
  );
}

export const Component = BulkOwnersSourcesProto;
