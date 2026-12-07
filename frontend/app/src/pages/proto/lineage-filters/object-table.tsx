import { Popover, PopoverTrigger, Button as UIButton } from "@infrahub/ui";
import type { ColumnDef } from "@tanstack/react-table";
import { EllipsisVerticalIcon, ListFilterIcon } from "lucide-react";
import { Button } from "react-aria-components";

import type { Dropdown } from "@/shared/api/graphql/generated/types";
import { Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";
import { DataTable } from "@/shared/components/table/data-table";
import {
  cellHeaderInteractiveStyle,
  cellHeaderStyle,
  cellsStyle,
} from "@/shared/components/table/style";
import { TableCell } from "@/shared/components/table/table-cell";
import { LinkPill } from "@/shared/components/ui/link-pill";
import { InfiniteScroll } from "@/shared/components/utils/infinite-scroll";
import { classNames } from "@/shared/utils/common";

import { ActionsHeaderCell } from "@/entities/nodes/object/ui/object-table/cells/actions-header-cell";
import { DropdownCell } from "@/entities/nodes/object/ui/object-table/cells/dropdown-cell";
import { StickyRightCell } from "@/entities/nodes/object/ui/object-table/cells/style";
import { TableIdentifierCell } from "@/entities/nodes/object/ui/object-table/cells/table-identifier-cell";
import { TableIdentifierHeader } from "@/entities/nodes/object/ui/object-table/cells/table-identifier-header";
import { getToggleSelectedRowHandler } from "@/entities/nodes/object/ui/object-table/utils/get-toggle-selected-row-handler";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";

import {
  CHOICES,
  type Device,
  FIELD_ICONS,
  fieldLabel,
  type LineageField,
  type ProtoFilters,
} from "./data";

////////////////////////////////////////////////////////////////////////////////////////////////////
// The object list table as /objects/:kind renders it, fed with the sample devices

export const DEVICE_KIND = "InfraDevice";

export const DEVICE_SCHEMA = {
  id: "proto-device",
  kind: DEVICE_KIND,
  name: "Device",
  namespace: "Infra",
  label: "Device",
  description: "Generic Device object",
  icon: "mdi:server",
} as unknown as ModelSchema;

/** Relationship columns, with the peer kind the demo schema gives them. */
const PEER_KINDS: Record<RelationshipColumn, string> = {
  site: "LocationSite",
  asn: "InfraAutonomousSystem",
  tags: "BuiltinTag",
  primary_address: "IpamIPAddress",
  platform: "InfraPlatform",
  mlag_domain: "InfraMlagDomain",
};

type RelationshipColumn = "site" | "asn" | "tags" | "primary_address" | "platform" | "mlag_domain";

type DeviceRow = Device & { __typename: string };

interface ColumnHeaderProps {
  icon: string;
  label: string;
  isFiltered: boolean;
}

/** Same trigger as the real column header; its menu is out of scope for this prototype. */
function ColumnHeader({ icon, label, isFiltered }: ColumnHeaderProps) {
  return (
    <PopoverTrigger>
      <Button className={classNames(cellsStyle, cellHeaderStyle, cellHeaderInteractiveStyle)}>
        <Icon icon={icon} />
        <span className="mr-2 truncate">{label}</span>
        <Row className="ml-auto min-w-4 justify-end">
          {isFiltered && (
            <>
              <ListFilterIcon className="size-4 text-active" />
              <span className="sr-only">filtered</span>
            </>
          )}
        </Row>
      </Button>
      <Popover placement="bottom start">
        <div className="max-w-60 p-3 text-sm text-subtle-muted">
          Column options work as they do today. This prototype changes only the filters.
        </div>
      </Popover>
    </PopoverTrigger>
  );
}

function RelationshipCell({ peer, labels }: { peer: RelationshipColumn; labels: string[] }) {
  const icon = FIELD_ICONS[peer];
  return (
    <TableCell>
      {labels.length === 0 && "-"}
      {labels.map((label) => (
        <LinkPill
          key={label}
          href={getObjectDetailsUrl(PEER_KINDS[peer], label)}
          className="min-w-0 shrink"
        >
          <Icon icon={icon} className="shrink-0 text-accent" />
          <span className="truncate">{label}</span>
        </LinkPill>
      ))}
    </TableCell>
  );
}

function TextCell({ value }: { value: string }) {
  return <TableCell>{value ? <span className="truncate">{value}</span> : "-"}</TableCell>;
}

function DropdownValueCell({ field, value }: { field: "status" | "role"; value: string }) {
  const choice = CHOICES[field][value];
  if (!choice) return <TextCell value={value} />;
  return (
    <TableCell>
      <DropdownCell dropdown={{ value, label: choice.label, color: choice.color } as Dropdown} />
    </TableCell>
  );
}

function isFieldFiltered(filters: ProtoFilters, field: string) {
  return (
    !!filters.fields[field as LineageField] ||
    filters.lineage.some((f) => f.scope.type === "field" && f.scope.field === field)
  );
}

function getColumns(filters: ProtoFilters): ColumnDef<DeviceRow>[] {
  const header = (field: LineageField) => () => (
    <ColumnHeader
      icon={FIELD_ICONS[field]}
      label={fieldLabel(field)}
      isFiltered={isFieldFiltered(filters, field)}
    />
  );

  const attribute = (field: "name" | "description" | "computed_description" | "type") => ({
    id: field,
    header: header(field),
    cell: ({ row }: { row: { original: DeviceRow } }) => <TextCell value={row.original[field]} />,
  });
  const dropdown = (field: "status" | "role") => ({
    id: field,
    header: header(field),
    cell: ({ row }: { row: { original: DeviceRow } }) => (
      <DropdownValueCell field={field} value={row.original[field]} />
    ),
  });
  const relationship = (field: RelationshipColumn) => ({
    id: field,
    header: header(field),
    cell: ({ row }: { row: { original: DeviceRow } }) => {
      const value = row.original[field];
      return (
        <RelationshipCell
          peer={field}
          labels={(Array.isArray(value) ? value : [value]).filter(Boolean)}
        />
      );
    },
  });

  return [
    {
      id: "id",
      accessorFn: (row) => row.name,
      header: ({ table }) => (
        <TableIdentifierHeader
          schema={DEVICE_SCHEMA}
          isSelected={table.getIsAllRowsSelected()}
          isIndeterminate={table.getIsSomePageRowsSelected()}
          onChange={table.toggleAllRowsSelected}
        />
      ),
      cell: ({ row, table }) => (
        <TableIdentifierCell
          objectKind={DEVICE_KIND}
          objectId={row.original.id}
          label={row.original.name}
          isSelected={row.getIsSelected()}
          onClickCheckbox={getToggleSelectedRowHandler({ row, table })}
        />
      ),
    },
    relationship("site"),
    attribute("name"),
    attribute("description"),
    attribute("computed_description"),
    attribute("type"),
    dropdown("status"),
    dropdown("role"),
    relationship("asn"),
    relationship("tags"),
    relationship("primary_address"),
    relationship("platform"),
    relationship("mlag_domain"),
    {
      id: "actions",
      header: () => <ActionsHeaderCell />,
      cell: () => (
        <StickyRightCell>
          <PopoverTrigger>
            <UIButton size="sm" shape="square" variant="ghost" aria-label="Object actions">
              <EllipsisVerticalIcon className="text-foreground-muted" />
            </UIButton>
            <Popover placement="bottom end">
              <div className="max-w-60 p-3 text-sm text-subtle-muted">
                Row actions work as they do today.
              </div>
            </Popover>
          </PopoverTrigger>
        </StickyRightCell>
      ),
    },
  ];
}

/** The real empty state, with "Clear filters" wired to the prototype's own filters. */
function ObjectTableEmpty({ onClearFilters }: { onClearFilters: () => void }) {
  return (
    <div className="col-span-full flex flex-col items-center justify-center py-12 text-foreground-muted">
      <Icon icon="mdi:table-off" className="mb-2 text-3xl" />
      <div className="font-medium text-lg">No Device found</div>
      <div className="text-sm">No Device matches the current filters</div>
      <UIButton size="sm" variant="outline" className="mt-4" onPress={onClearFilters}>
        <Icon icon="mdi:filter-variant-remove" />
        Clear filters
      </UIButton>
    </div>
  );
}

interface ObjectTableProps {
  devices: Device[];
  filters: ProtoFilters;
  onClearFilters: () => void;
}

export function ObjectTable({ devices, filters, onClearFilters }: ObjectTableProps) {
  const data = devices.map((device) => ({ ...device, __typename: DEVICE_KIND }));

  return (
    <InfiniteScroll scrollX hasNextPage={false} onLoadMore={() => {}} className="bg-table-frame">
      <DataTable
        columns={getColumns(filters)}
        count={data.length}
        data={data}
        renderEmpty={() => <ObjectTableEmpty onClearFilters={onClearFilters} />}
      />
    </InfiniteScroll>
  );
}
