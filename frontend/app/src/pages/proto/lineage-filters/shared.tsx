import { Autocomplete, Button, ListBox, ListBoxItem, Popover, PopoverTrigger } from "@infrahub/ui";
import type { ColumnDef } from "@tanstack/react-table";
import {
  ArrowUpDownIcon,
  CheckIcon,
  ChevronRightIcon,
  Columns3Icon,
  FolderGit2Icon,
  HashIcon,
  LayersIcon,
  LayoutTemplateIcon,
  NetworkIcon,
  UserIcon,
  UsersIcon,
} from "lucide-react";
import React from "react";
import { Header, type Key, ListBoxSection, TagGroup, TagList } from "react-aria-components";
import { createPortal } from "react-dom";

import { CountBadge } from "@/shared/components/buttons/count-badge";
import { Col, Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";
import { SearchInput } from "@/shared/components/inputs/search-input";
import Content from "@/shared/components/layout/content";
import { HeaderContainer } from "@/shared/components/layout/header-container";
import { DataTable } from "@/shared/components/table/data-table";
import { cellFooterStyle, cellHeaderStyle, cellsStyle } from "@/shared/components/table/style";
import { TableCell } from "@/shared/components/table/table-cell";
import { Badge } from "@/shared/components/ui/badge";
import { Input } from "@/shared/components/ui/input";
import { classNames } from "@/shared/utils/common";

import { FilterTag } from "@/entities/nodes/object/ui/filters/filter-tag";

import {
  applyFilters,
  DEVICES,
  type Device,
  IS_EMPTY,
  IS_NOT_EMPTY,
  KIND_LABEL,
  KIND_SINGULAR,
  type LineageKind,
  type LineageNode,
  type ProtoFilters,
  toApiFilter,
} from "./data";

////////////////////////////////////////////////////////////////////////////////////////////////////
// Icons

export function KindIcon({ kind, className }: { kind: LineageKind | "none"; className?: string }) {
  const cls = classNames("size-3.5 shrink-0 text-subtle-muted", className);
  switch (kind) {
    case "account":
      return <UserIcon className={cls} />;
    case "group":
      return <UsersIcon className={cls} />;
    case "repository":
      return <FolderGit2Icon className={cls} />;
    case "number-pool":
      return <HashIcon className={cls} />;
    case "ip-pool":
      return <NetworkIcon className={cls} />;
    case "profile":
      return <LayersIcon className={cls} />;
    case "template":
      return <LayoutTemplateIcon className={cls} />;
    default:
      return <span className={classNames(cls, "inline-block rounded-full border border-dashed")} />;
  }
}

////////////////////////////////////////////////////////////////////////////////////////////////////
// Page shell

const statusVariant: Record<Device["status"], "green" | "yellow" | "blue" | "gray"> = {
  Active: "green",
  Provisioning: "blue",
  Maintenance: "yellow",
  Decommissioning: "gray",
};

function HeaderCell({ children }: { children: React.ReactNode }) {
  return <div className={classNames(cellsStyle, cellHeaderStyle)}>{children}</div>;
}

const columns: ColumnDef<Device>[] = [
  {
    id: "name",
    header: () => <HeaderCell key="name">Name</HeaderCell>,
    cell: ({ row }) => (
      <TableCell key="name" className="font-medium">
        <span className="truncate text-custom-blue-700 dark:text-custom-blue-300">
          {row.original.name}
        </span>
      </TableCell>
    ),
  },
  {
    id: "description",
    header: () => <HeaderCell key="description">Description</HeaderCell>,
    cell: ({ row }) => (
      <TableCell key="description">
        <span className="truncate">{row.original.description || "-"}</span>
      </TableCell>
    ),
  },
  {
    id: "status",
    header: () => <HeaderCell key="status">Status</HeaderCell>,
    cell: ({ row }) => (
      <TableCell key="status">
        <Badge variant={statusVariant[row.original.status]}>{row.original.status}</Badge>
      </TableCell>
    ),
  },
  {
    id: "role",
    header: () => <HeaderCell key="role">Role</HeaderCell>,
    cell: ({ row }) => <TableCell key="role">{row.original.role}</TableCell>,
  },
  {
    id: "asn",
    header: () => <HeaderCell key="asn">ASN</HeaderCell>,
    cell: ({ row }) => (
      <TableCell key="asn" className="tabular-nums">
        {row.original.asn}
      </TableCell>
    ),
  },
  {
    id: "site",
    header: () => <HeaderCell key="site">Site</HeaderCell>,
    cell: ({ row }) => <TableCell key="site">{row.original.site}</TableCell>,
  },
  {
    id: "platform",
    header: () => <HeaderCell key="platform">Platform</HeaderCell>,
    cell: ({ row }) => <TableCell key="platform">{row.original.platform}</TableCell>,
  },
];

interface ProtoPageProps {
  filters: ProtoFilters;
  toolbar: React.ReactNode;
  below?: React.ReactNode;
}

export function ProtoPage({ filters, toolbar, below }: ProtoPageProps) {
  const rows = applyFilters(DEVICES, filters);

  return (
    <Content.Card>
      <HeaderContainer className="items-start">
        <div>
          <h1 className="truncate font-bold text-xl">Device</h1>
          <div className="text-sm">A physical or virtual network device</div>
        </div>
      </HeaderContainer>

      <Col className="shrink-0 gap-0">{toolbar}</Col>
      {below}

      <div className="min-h-0 flex-1 overflow-auto border-t">
        <DataTable
          columns={columns}
          data={rows}
          getRowId={(row) => row.id}
          gridTemplateColumns={(n) => `repeat(${n - 1}, fit-content(20rem)) 1fr`}
          renderEmpty={() => (
            <div className="col-span-full p-8 text-center text-sm text-subtle-muted">
              No devices match these filters.
            </div>
          )}
        />
      </div>
      <div className={classNames(cellFooterStyle, "flex items-center text-sm text-subtle-muted")}>
        <span className="tabular-nums">
          {rows.length === DEVICES.length
            ? `${DEVICES.length} devices`
            : `${rows.length} of ${DEVICES.length} devices`}
        </span>
      </div>
      <ApiPanel filters={filters} />
    </Content.Card>
  );
}

/** Presentation aid, not product UI: the GraphQL list-query filters the active filters map to. */
function ApiPanel({ filters }: { filters: ProtoFilters }) {
  return createPortal(
    <aside
      data-react-aria-top-layer="true"
      aria-label="GraphQL filters"
      style={{
        position: "fixed",
        right: 24,
        bottom: 24,
        zIndex: 2_147_483_646,
        maxWidth: 380,
        padding: "10px 12px",
        borderRadius: 12,
        background: "rgba(10, 10, 10, 0.82)",
        backdropFilter: "blur(12px) saturate(1.4)",
        boxShadow: "0 0 0 1px rgba(255,255,255,0.08) inset, 0 8px 24px rgba(0,0,0,0.24)",
        color: "rgba(255,255,255,0.85)",
        fontFamily: "-apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
        fontSize: 12,
        lineHeight: 1.45,
      }}
    >
      <div style={{ color: "rgba(255,255,255,0.55)", marginBottom: 6 }}>GraphQL list filters</div>
      {filters.lineage.length === 0 && (
        <div style={{ color: "rgba(255,255,255,0.55)" }}>
          Add an owner or source filter to view the filter it sends.
        </div>
      )}
      {filters.lineage.map((filter) => {
        const api = toApiFilter(filter);
        return (
          <div key={`${api.name}`} style={{ marginTop: 4 }}>
            <div style={{ display: "flex", gap: 8, alignItems: "baseline" }}>
              <code style={{ fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace" }}>
                {api.name}: "{filter.value}"
              </code>
              <span
                style={{
                  marginLeft: "auto",
                  flexShrink: 0,
                  color: api.existsToday ? "#86efac" : "#fcd34d",
                }}
              >
                {api.existsToday ? "exists today" : "new"}
              </span>
            </div>
            {api.note && <div style={{ color: "rgba(255,255,255,0.55)" }}>{api.note}</div>}
          </div>
        );
      })}
    </aside>,
    document.body
  );
}

////////////////////////////////////////////////////////////////////////////////////////////////////
// Toolbar pieces that stay as they are today

function UnchangedPopover({ label }: { label: string }) {
  return (
    <Popover placement="bottom start">
      <div className="max-w-60 p-3 text-sm text-subtle-muted">
        {label} works as it does today. This prototype changes only the filters.
      </div>
    </Popover>
  );
}

export function SearchBox({
  filters,
  setFilters,
}: {
  filters: ProtoFilters;
  setFilters: (f: ProtoFilters) => void;
}) {
  return (
    <SearchInput
      className="h-8 max-w-xs rounded-xl"
      placeholder="Search devices"
      aria-label="Search devices"
      value={filters.search}
      onChange={(search) => setFilters({ ...filters, search })}
    />
  );
}

export function SortButton() {
  return (
    <PopoverTrigger>
      <Button variant="input" size="sm">
        <ArrowUpDownIcon /> Sort
      </Button>
      <UnchangedPopover label="Sort" />
    </PopoverTrigger>
  );
}

export function ColumnsButton() {
  return (
    <PopoverTrigger>
      <Button variant="input" size="sm">
        <Columns3Icon /> Columns
      </Button>
      <UnchangedPopover label="Column visibility" />
    </PopoverTrigger>
  );
}

export function CreateButton() {
  return (
    <PopoverTrigger>
      <Button size="sm" className="ml-auto">
        <Icon icon="mdi:plus" />
        Add Device
      </Button>
      <UnchangedPopover label="Creating a device" />
    </PopoverTrigger>
  );
}

////////////////////////////////////////////////////////////////////////////////////////////////////
// Filter menu, as it is today, with room for extra entries

const TEXT_FIELDS = [
  { id: "name", label: "Name", icon: "mdi:format-text" },
  { id: "description", label: "Description", icon: "mdi:format-text" },
  { id: "status", label: "Status", icon: "mdi:form-dropdown" },
  { id: "role", label: "Role", icon: "mdi:form-dropdown" },
  { id: "asn", label: "ASN", icon: "mdi:numeric" },
  { id: "site", label: "Site", icon: "mdi:arrow-top-right" },
  { id: "platform", label: "Platform", icon: "mdi:arrow-top-right" },
];

const METADATA_FIELDS = [
  { id: "created_at", label: "Created at", icon: "mdi:calendar-clock" },
  { id: "updated_at", label: "Updated at", icon: "mdi:calendar-clock" },
  { id: "created_by", label: "Created by", icon: "mdi:account-outline" },
  { id: "updated_by", label: "Updated by", icon: "mdi:account-outline" },
];

export type ExtraFilterItem = {
  id: string;
  label: string;
  icon: React.ReactNode;
  isActive: boolean;
  renderForm: (close: () => void) => React.ReactNode;
};

interface FilterMenuProps {
  filters: ProtoFilters;
  setFilters: (f: ProtoFilters) => void;
  extraItems?: ExtraFilterItem[];
  activeCount: number;
  /** Replaces the default "contains" form of attribute and relationship fields. */
  renderFieldForm?: (field: { id: string; label: string }, close: () => void) => React.ReactNode;
  isFieldActive?: (id: string) => boolean;
}

export function FilterMenu({
  filters,
  setFilters,
  extraItems = [],
  activeCount,
  renderFieldForm,
  isFieldActive,
}: FilterMenuProps) {
  const [open, setOpen] = React.useState(false);
  const [selected, setSelected] = React.useState<string | null>(null);
  const itemElements = React.useRef(new Map<string, Element>());
  const formTrigger = React.useRef<Element | null>(null);

  const close = () => {
    setOpen(false);
    setSelected(null);
  };

  const handleAction = (key: Key) => {
    formTrigger.current = itemElements.current.get(String(key)) ?? null;
    setSelected(String(key));
  };

  const setRef = (id: string) => (el: HTMLDivElement | null) => {
    if (el) itemElements.current.set(id, el);
  };

  const extra = extraItems.find((item) => item.id === selected);
  const textField = TEXT_FIELDS.find((f) => f.id === selected);
  const metadataField = METADATA_FIELDS.find((f) => f.id === selected);

  return (
    <>
      <PopoverTrigger
        isOpen={open}
        onOpenChange={(isOpen) => {
          setOpen(isOpen);
          if (!isOpen) setSelected(null);
        }}
      >
        <Button variant="input" size="sm">
          <Icon icon="mdi:filter-variant" className="text-base" />
          Filter
          {activeCount > 0 && <CountBadge count={activeCount} />}
        </Button>

        <Popover
          placement="bottom start"
          shouldCloseOnInteractOutside={(element) => !element.closest(".filter-form-popover")}
        >
          <Autocomplete>
            <ListBox
              aria-label="Filter fields"
              selectionMode="single"
              selectionIndicator="highlight"
              selectedKeys={selected ? [selected] : []}
              onAction={handleAction}
              className="max-h-80"
            >
              {TEXT_FIELDS.map((field) => (
                <ListBoxItem
                  key={field.id}
                  id={field.id}
                  textValue={field.label}
                  ref={setRef(field.id)}
                >
                  <Icon icon={field.icon} />
                  <span className="mr-auto">{field.label}</span>
                  {(filters.text[field.id] || isFieldActive?.(field.id)) && <ActiveDot />}
                  <ChevronRightIcon className="size-3.5" />
                </ListBoxItem>
              ))}
              {METADATA_FIELDS.map((field) => (
                <ListBoxItem
                  key={field.id}
                  id={field.id}
                  textValue={field.label}
                  ref={setRef(field.id)}
                >
                  <Icon icon={field.icon} />
                  <span className="mr-auto">{field.label}</span>
                  <ChevronRightIcon className="size-3.5" />
                </ListBoxItem>
              ))}
              {extraItems.map((item) => (
                <ListBoxItem
                  key={item.id}
                  id={item.id}
                  textValue={item.label}
                  ref={setRef(item.id)}
                >
                  {item.icon}
                  <span className="mr-auto">{item.label}</span>
                  {item.isActive && <ActiveDot />}
                  <ChevronRightIcon className="size-3.5" />
                </ListBoxItem>
              ))}
            </ListBox>
          </Autocomplete>
        </Popover>
      </PopoverTrigger>

      {selected && (
        <Popover
          className="filter-form-popover"
          triggerRef={formTrigger}
          offset={8}
          isOpen
          onOpenChange={(isOpen) => {
            if (!isOpen) setSelected(null);
          }}
          placement="end top"
        >
          {extra?.renderForm(close)}
          {textField && renderFieldForm?.(textField, close)}
          {textField && !renderFieldForm && (
            <TextFilterForm
              label={textField.label}
              initial={filters.text[textField.id] ?? ""}
              onApply={(value) => {
                setFilters({ ...filters, text: { ...filters.text, [textField.id]: value } });
                close();
              }}
            />
          )}
          {metadataField && (
            <div className="max-w-60 p-3 text-sm text-subtle-muted">
              {metadataField.label} works as it does today. This prototype changes only the owner
              and source filters.
            </div>
          )}
        </Popover>
      )}
    </>
  );
}

function ActiveDot() {
  return <span className="size-1 rounded-full bg-accent" />;
}

function TextFilterForm({
  label,
  initial,
  onApply,
}: {
  label: string;
  initial: string;
  onApply: (value: string) => void;
}) {
  const [value, setValue] = React.useState(initial);
  return (
    <div className="flex w-84 flex-col gap-2 p-2">
      <div className="flex items-center gap-1 text-sm">
        <span className="font-medium">{label}</span>
        <span className="text-subtle-muted">contains</span>
      </div>
      <form
        className="flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (value.trim()) onApply(value.trim());
        }}
      >
        <Input
          autoFocus
          aria-label={`${label} contains`}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          className="h-8 flex-1"
        />
        <Button type="submit" size="sm" isDisabled={!value.trim()}>
          Apply
        </Button>
      </form>
    </div>
  );
}

////////////////////////////////////////////////////////////////////////////////////////////////////
// Owners or sources to pick from; picking one applies the filter, as today's filters take one ID

interface LineageListProps {
  nodes: LineageNode[];
  selected: string | null;
  onPick: (id: string) => void;
  noun: "owners" | "sources";
  /** Without group headings, each row names its kind instead. */
  flat?: boolean;
}

export function LineageList({ nodes, selected, onPick, noun, flat }: LineageListProps) {
  const groups = (Object.keys(KIND_LABEL) as LineageKind[])
    .map((kind) => ({ kind, nodes: nodes.filter((n) => n.kind === kind) }))
    .filter((g) => g.nodes.length > 0);

  const item = (node: LineageNode) => (
    <ListBoxItem key={node.id} id={node.id} textValue={node.label}>
      <KindIcon kind={node.kind} />
      <span className="min-w-0 flex-1 truncate" title={node.label}>
        {node.label}
      </span>
      {flat && (
        <span className="shrink-0 text-subtle-muted text-xs">{KIND_SINGULAR[node.kind]}</span>
      )}
      {node.id === selected && (
        <CheckIcon aria-label="Current value" className="size-3.5 shrink-0" />
      )}
    </ListBoxItem>
  );

  return (
    <div className="overflow-hidden rounded-md border border-border-strong bg-input">
      <Autocomplete placeholder={`Search ${noun}`}>
        <ListBox
          aria-label={`Pick from ${noun}`}
          onAction={(key) => onPick(String(key))}
          emptyMessage={`No ${noun} match`}
          className="max-h-72"
        >
          {flat && nodes.map(item)}
          {!flat &&
            groups.map((group) => (
              <ListBoxSection key={group.kind}>
                <Header className="px-2 pt-2 pb-1 font-medium text-subtle-muted text-xs">
                  {KIND_LABEL[group.kind]}
                </Header>
                {group.nodes.map(item)}
              </ListBoxSection>
            ))}
        </ListBox>
      </Autocomplete>
    </div>
  );
}

////////////////////////////////////////////////////////////////////////////////////////////////////
// Active filter tags

export type TagItem = {
  id: string;
  label: React.ReactNode;
  condition: string;
  value: React.ReactNode;
  textValue: string;
};

interface ActiveTagsProps {
  tags: TagItem[];
  onRemove: (id: string) => void;
  onClear: () => void;
  onEdit?: (id: string, element: Element) => void;
}

export function ActiveTags({ tags, onRemove, onClear, onEdit }: ActiveTagsProps) {
  const elements = React.useRef(new Map<string, Element>());
  if (tags.length === 0) return null;

  return (
    <Row className="flex-wrap p-2 pt-0">
      <TagGroup
        aria-label="Active filters"
        selectionMode={onEdit ? "single" : "none"}
        selectedKeys={[]}
        onSelectionChange={(keys) => {
          if (keys === "all") return;
          const id = [...keys][0];
          const el = id ? elements.current.get(String(id)) : null;
          if (id && el) onEdit?.(String(id), el);
        }}
        onRemove={(keys) => {
          const id = [...keys][0];
          if (id) onRemove(String(id));
        }}
      >
        <TagList className="flex flex-wrap items-center gap-2">
          {tags.map((tag) => (
            <FilterTag
              key={tag.id}
              id={tag.id}
              ref={(el: HTMLDivElement | null) => {
                if (el) elements.current.set(tag.id, el);
              }}
              label={tag.label}
              condition={tag.condition}
              value={tag.value}
              textValue={tag.textValue}
            />
          ))}
        </TagList>
      </TagGroup>
      <Button variant="input" size="xs" className="h-auto rounded-full py-0.5" onPress={onClear}>
        <Icon icon="mdi:filter-variant-remove" className="text-base" />
        Clear filters
      </Button>
    </Row>
  );
}

export function textTags(filters: ProtoFilters): TagItem[] {
  return Object.entries(filters.text)
    .filter(([, value]) => value)
    .map(([field, value]) => {
      const label = TEXT_FIELDS.find((f) => f.id === field)?.label ?? field;
      const condition =
        value === IS_EMPTY ? "is empty" : value === IS_NOT_EMPTY ? "is not empty" : "contains";
      const shown = value === IS_EMPTY || value === IS_NOT_EMPTY ? "" : value;
      return {
        id: `text:${field}`,
        label,
        condition,
        value: shown,
        textValue: `${label} ${condition} ${shown}`,
      };
    });
}

export function removeTextTag(filters: ProtoFilters, id: string): ProtoFilters {
  const field = id.replace("text:", "");
  const { [field]: _, ...text } = filters.text;
  return { ...filters, text };
}

/** Joins selected values for a tag, keeping it short. */
export function summarize(labels: string[]) {
  if (labels.length <= 2) return labels.join(", ");
  return `${labels.slice(0, 2).join(", ")} +${labels.length - 2}`;
}
