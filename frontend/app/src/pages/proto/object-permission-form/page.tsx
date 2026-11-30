import { Button, Menu, MenuItem, MenuTrigger, Popover, Sheet } from "@infrahub/ui";
import { type ColumnDef, createColumnHelper } from "@tanstack/react-table";
import { EllipsisVerticalIcon, PencilLineIcon } from "lucide-react";
import React from "react";
import { Radio, RadioGroup } from "react-aria-components";
import { toast } from "react-toastify";

import { Col, Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";
import { SlideOverTitle } from "@/shared/components/display/slide-over";
import ErrorScreen from "@/shared/components/errors/error-screen";
import Content from "@/shared/components/layout/content";
import { DataTable } from "@/shared/components/table/data-table";
import { TableCell } from "@/shared/components/table/table-cell";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { InfiniteScroll } from "@/shared/components/utils/infinite-scroll";
import { classNames } from "@/shared/utils/common";

import type { NodeObject } from "@/entities/nodes/object/domain/model/node";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { ActiveObjectFilterTags } from "@/entities/nodes/object/ui/filters/active-object-filter-tags";
import { FilterPicker } from "@/entities/nodes/object/ui/filters/filter-picker";
import { FilterSearchInput } from "@/entities/nodes/object/ui/filters/filter-search-input";
import { getFilterDefinitions } from "@/entities/nodes/object/ui/filters/get-filter-definitions";
import { ActionsHeaderCell } from "@/entities/nodes/object/ui/object-table/cells/actions-header-cell";
import { StickyRightCell } from "@/entities/nodes/object/ui/object-table/cells/style";
import { TableColumnHeaderSimple } from "@/entities/nodes/object/ui/object-table/cells/table-column-header-simple";
import {
  ObjectTableProvider,
  useObjectTableContext,
} from "@/entities/nodes/object/ui/object-table/object-table-context";
import { ObjectTableEmpty } from "@/entities/nodes/object/ui/object-table/object-table-empty";
import { useObjects } from "@/entities/nodes/object/ui/queries/get-objects.query";
import { useObjectsCount } from "@/entities/nodes/object/ui/queries/get-objects-count.query";
import { SortPicker } from "@/entities/nodes/sort/ui/sort-picker";
import { OBJECT_PERMISSION_OBJECT } from "@/entities/permission/domain/model/permission";
import {
  getObjectPermissionTableColumns,
  OBJECT_PERMISSION_TABLE_RELATIONSHIPS,
} from "@/entities/role-manager/ui/get-object-permission-table-columns";
import { resolveObjectPermissionFilters } from "@/entities/role-manager/ui/object-permission-table";
import { RoleManagementTabs } from "@/entities/role-manager/ui/role-management-tabs";
import type { AttributeSchema } from "@/entities/schema/domain/model/schema";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

import { APPLIES_TO_OPTIONS, type AppliesTo, type Edition, type VariantProps } from "./shared";

const columnHelper = createColumnHelper<NodeObject>();

const APPLIES_TO_SCHEMA = {
  name: "applies_to",
  label: "Applies to",
  kind: "Dropdown",
} as AttributeSchema;

/** The backend has no "Applies to" yet; the first rows get each value so the table shows all three. */
const SAMPLE_APPLIES_TO: AppliesTo[] = ["all", "owned", "unowned"];

const appliesToLabel = (value: AppliesTo) =>
  APPLIES_TO_OPTIONS.find((option) => option.value === value)?.label ?? value;

function ProtoActionsCell({ onEdit }: { onEdit: () => void }) {
  return (
    <StickyRightCell>
      <MenuTrigger>
        <Button size="sm" shape="square" variant="ghost" aria-label="Object actions">
          <EllipsisVerticalIcon className="text-foreground-muted" />
        </Button>
        <Popover placement="bottom end">
          <Menu aria-label="Object actions">
            <MenuItem onAction={onEdit}>
              <PencilLineIcon />
              <span>Edit</span>
            </MenuItem>
          </Menu>
        </Popover>
      </MenuTrigger>
    </StickyRightCell>
  );
}

function ProtoPermissionTable({
  edition,
  appliesTo,
  onEdit,
}: {
  edition: Edition;
  appliesTo: Record<string, AppliesTo>;
  onEdit: (node: NodeObject, appliesTo: AppliesTo) => void;
}) {
  const { filters: rawFilters, selectedSchema } = useObjectTableContext();
  const filters = resolveObjectPermissionFilters(rawFilters);
  const { data: count } = useObjectsCount({ objectKind: selectedSchema.kind!, filters });
  const { data, fetchNextPage, hasNextPage, isPending, isFetchingNextPage, error } = useObjects({
    schema: selectedSchema,
    filters,
    // namespace and name are fetched too, so Edit can prefill the form from the row.
    getAttributesVisible: (attributes) =>
      attributes.filter((a) => ["action", "decision", "namespace", "name"].includes(a.name)),
    getRelationshipsVisible: (relationships) =>
      relationships.filter((r) => OBJECT_PERMISSION_TABLE_RELATIONSHIPS.includes(r.name)),
  });

  if (error) return <ErrorScreen message={error.message} />;

  const [identifier, action, ...rest] = getObjectPermissionTableColumns(selectedSchema);
  const appliesToColumn = columnHelper.display({
    id: "applies_to",
    header: () => <TableColumnHeaderSimple columnSchema={APPLIES_TO_SCHEMA} />,
    cell: ({ row }) => {
      const value = appliesTo[row.original.id] ?? SAMPLE_APPLIES_TO[row.index] ?? "all";
      return (
        <TableCell className={value === "all" ? "text-foreground-muted" : undefined}>
          {appliesToLabel(value)}
        </TableCell>
      );
    },
  }) as ColumnDef<NodeObject>;
  const actionsColumn = columnHelper.display({
    id: "actions",
    header: () => <ActionsHeaderCell />,
    cell: ({ row }) => (
      <ProtoActionsCell
        onEdit={() =>
          onEdit(row.original, appliesTo[row.original.id] ?? SAMPLE_APPLIES_TO[row.index] ?? "all")
        }
      />
    ),
  }) as ColumnDef<NodeObject>;

  const columns = [
    identifier,
    action,
    ...(edition === "enterprise" ? [appliesToColumn] : []),
    ...rest,
    actionsColumn,
  ].filter((column): column is ColumnDef<NodeObject> => !!column);

  return (
    <InfiniteScroll
      scrollX
      className="bg-table-frame"
      hasNextPage={hasNextPage}
      onLoadMore={fetchNextPage}
    >
      <DataTable
        columns={columns}
        data={data?.pages.flat() ?? []}
        count={count}
        isLoading={isPending || isFetchingNextPage}
        renderEmpty={() => <ObjectTableEmpty schema={selectedSchema} />}
      />
    </InfiniteScroll>
  );
}

function EditionSwitch({
  edition,
  onChange,
}: {
  edition: Edition;
  onChange: (e: Edition) => void;
}) {
  return (
    <RadioGroup
      aria-label="Edition (prototype only)"
      orientation="horizontal"
      value={edition}
      onChange={(value) => onChange(value as Edition)}
      className="flex items-center gap-2 text-foreground-muted text-xs"
    >
      <span aria-hidden="true">Prototype edition</span>
      <div className="flex gap-0.5 rounded-lg border border-border-strong bg-input p-0.5">
        {(["community", "enterprise"] as const).map((value) => (
          <Radio
            key={value}
            value={value}
            className={({ isSelected, isFocusVisible }) =>
              classNames(
                "cursor-pointer rounded-md px-2 py-1 capitalize transition-[background-color,color] duration-150 ease-out",
                isSelected ? "bg-content-strong text-foreground" : "hover:text-foreground",
                isFocusVisible && "ring-2 ring-ring-halo"
              )
            }
          >
            {value}
          </Radio>
        ))}
      </div>
    </RadioGroup>
  );
}

function Toolbar({ end }: { end: React.ReactNode }) {
  const { selectedSchema, filters } = useObjectTableContext();

  return (
    <Col className="shrink-0 gap-0">
      <Row className="p-2">
        <FilterSearchInput schema={selectedSchema} />
        <SortPicker schema={selectedSchema} />
        <FilterPicker filterDefinitions={getFilterDefinitions(selectedSchema)} filters={filters} />
        <Row className="ml-auto gap-3">{end}</Row>
      </Row>
      <ActiveObjectFilterTags schema={selectedSchema} />
    </Col>
  );
}

/** The Object permissions tab, rebuilt from the same parts, with the form swapped for a variant. */
export function ObjectPermissionsPage({
  Variant,
  width,
}: {
  Variant: (props: VariantProps) => React.ReactNode;
  width?: number;
}) {
  const { schema } = useSchema(OBJECT_PERMISSION_OBJECT, { throwIfNotFound: true });
  const [edition, setEdition] = React.useState<Edition>("enterprise");
  const [appliesTo, setAppliesTo] = React.useState<Record<string, AppliesTo>>({});
  const [sheet, setSheet] = React.useState<{
    isOpen: boolean;
    editing: NodeObject | null;
    editingAppliesTo: AppliesTo;
    session: number;
  }>({ isOpen: true, editing: null, editingAppliesTo: "all", session: 0 });

  const open = (editing: NodeObject | null, editingAppliesTo: AppliesTo = "all") =>
    setSheet({ isOpen: true, editing, editingAppliesTo, session: sheet.session + 1 });
  const close = () => setSheet({ ...sheet, isOpen: false });
  const editing = sheet.editing;
  const editingLabel = editing ? getNodeLabel(editing) : null;

  return (
    <Content.Card>
      <Content.CardTitle
        title="Users & Permissions"
        description="Accounts, groups, roles and permissions management"
        className="border-none p-4 pb-0"
      />
      <RoleManagementTabs />

      <ObjectTableProvider schema={schema}>
        <Toolbar
          end={
            <>
              <EditionSwitch edition={edition} onChange={setEdition} />
              <Button size="sm" onPress={() => open(null)}>
                <Icon icon="mdi:plus" />
                Add {schema.label}
              </Button>
            </>
          }
        />
        <ProtoPermissionTable edition={edition} appliesTo={appliesTo} onEdit={open} />
      </ObjectTableProvider>

      <Sheet
        isOpen={sheet.isOpen}
        onOpenChange={(isOpen) => !isOpen && close()}
        style={width ? { width } : undefined}
      >
        <SlideOverTitle
          schema={schema}
          currentObjectLabel={editingLabel ?? "New"}
          title={editingLabel ? `Edit ${editingLabel}` : `Create ${schema.label}`}
          subtitle={schema.description}
        />
        <Variant
          key={`${edition}-${sheet.session}`}
          currentObject={editing ?? undefined}
          appliesTo={sheet.editingAppliesTo}
          edition={edition}
          onCancel={close}
          onSaved={(values) => {
            if (editing) setAppliesTo({ ...appliesTo, [editing.id]: values.appliesTo });
            close();
            toast(
              <Alert
                type={ALERT_TYPES.SUCCESS}
                message={
                  editing
                    ? `Prototype: "Applies to" set to ${appliesToLabel(values.appliesTo)} in the table only. Nothing is sent to the server.`
                    : "Prototype: nothing is sent to the server."
                }
              />,
              { toastId: "proto-object-permission" }
            );
          }}
        />
      </Sheet>
    </Content.Card>
  );
}
