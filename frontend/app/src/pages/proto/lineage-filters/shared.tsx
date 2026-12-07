import {
  Autocomplete,
  Button,
  ListBox,
  ListBoxItem,
  Popover,
  PopoverTrigger,
  ScrollArea,
} from "@infrahub/ui";
import {
  ArrowUpDownIcon,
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
import { type Key, TagGroup, TagList } from "react-aria-components";
import { createPortal } from "react-dom";

import { Col, Row } from "@/shared/components/container";
import { CountBadge } from "@/shared/components/display/count-badge";
import { Icon } from "@/shared/components/display/icon";
import { SearchInput } from "@/shared/components/inputs/search-input";
import Content from "@/shared/components/layout/content";
import { classNames } from "@/shared/utils/common";

import { FilterTag } from "@/entities/nodes/object/ui/filters/filter-tag";
import { ObjectItemsHeader } from "@/entities/nodes/object/ui/object-items-header";

import {
  applyFilters,
  DEVICES,
  displayValue,
  FIELD_ICONS,
  FIELD_ORDER,
  type FieldFilter,
  fieldLabel,
  type LineageField,
  type LineageKind,
  type LineageNode,
  type ProtoFilters,
  toApiFilter,
} from "./data";
import { DEVICE_SCHEMA, ObjectTable } from "./object-table";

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

interface ProtoPageProps {
  filters: ProtoFilters;
  toolbar: React.ReactNode;
  onClearFilters: () => void;
}

export function ProtoPage({ filters, toolbar, onClearFilters }: ProtoPageProps) {
  return (
    <Content.Card>
      <ObjectItemsHeader schema={DEVICE_SCHEMA} />

      <Col className="shrink-0 gap-0">{toolbar}</Col>

      <ObjectTable
        devices={applyFilters(DEVICES, filters)}
        filters={filters}
        onClearFilters={onClearFilters}
      />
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

const MENU_FIELDS = FIELD_ORDER.map((id) => ({
  id,
  label: fieldLabel(id),
  icon: FIELD_ICONS[id],
}));

const METADATA_FIELDS = [
  { id: "created_at", label: "Created at", icon: "mdi:calendar-clock" },
  { id: "updated_at", label: "Updated at", icon: "mdi:calendar-clock" },
  { id: "created_by", label: "Created by", icon: "mdi:account" },
  { id: "updated_by", label: "Updated by", icon: "mdi:account" },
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
  extraItems?: ExtraFilterItem[];
  activeCount: number;
  renderFieldForm: (field: { id: string; label: string }, close: () => void) => React.ReactNode;
  isFieldActive: (id: string) => boolean;
}

export function FilterMenu({
  filters,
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
  const menuField = MENU_FIELDS.find((f) => f.id === selected);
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
              className="max-h-72"
            >
              {MENU_FIELDS.map((field) => (
                <ListBoxItem
                  key={field.id}
                  id={field.id}
                  textValue={field.label}
                  ref={setRef(field.id)}
                >
                  <Icon icon={field.icon} />
                  <span className="mr-auto">{field.label}</span>
                  {(filters.fields[field.id] || isFieldActive(field.id)) && <ActiveDot />}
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
          {menuField && renderFieldForm(menuField, close)}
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

////////////////////////////////////////////////////////////////////////////////////////////////////
// Owners or sources to pick from; one value, as today's filters take one ID

interface LineageListProps {
  nodes: LineageNode[];
  selected: string | null;
  onSelect: (id: string) => void;
  noun: "owners" | "sources";
}

export function LineageList({ nodes, selected, onSelect, noun }: LineageListProps) {
  return (
    <div className="min-h-0 w-80 overflow-hidden rounded-md border border-border-strong bg-input">
      <Autocomplete>
        <ListBox
          aria-label={`Pick from ${noun}`}
          selectionMode="single"
          disallowEmptySelection
          selectedKeys={selected ? [selected] : []}
          onSelectionChange={(keys) => {
            if (keys === "all") return;
            const id = [...keys][0];
            if (id) onSelect(String(id));
          }}
          emptyMessage={`No ${noun} match`}
          className="max-h-72"
        >
          {nodes.map((node) => (
            <ListBoxItem key={node.id} id={node.id} textValue={node.label}>
              <KindIcon kind={node.kind} />
              <span className="min-w-0 flex-1 truncate" title={node.label}>
                {node.label}
              </span>
            </ListBoxItem>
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
  onEdit: (id: string, element: Element) => void;
}

export function ActiveTags({ tags, onRemove, onClear, onEdit }: ActiveTagsProps) {
  const elements = React.useRef(new Map<string, Element>());
  if (tags.length === 0) return null;

  return (
    <ScrollArea scrollX scrollBarClassName="hidden">
      <Row className="p-2 pt-0">
        <TagGroup
          aria-label="Active filters"
          selectionMode="single"
          selectedKeys={[]}
          onSelectionChange={(keys) => {
            if (keys === "all") return;
            const id = [...keys][0];
            const el = id ? elements.current.get(String(id)) : null;
            if (id && el) onEdit(String(id), el);
          }}
          onRemove={(keys) => {
            const id = [...keys][0];
            if (id) onRemove(String(id));
          }}
        >
          <TagList className="flex items-center gap-2">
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

        <Button
          variant="input"
          size="xs"
          className="sticky right-0 z-10 h-auto rounded-full py-0.5"
          onPress={onClear}
        >
          <Icon icon="mdi:filter-variant-remove" className="text-base" />
          Clear filters
        </Button>
      </Row>
    </ScrollArea>
  );
}

/** Tags of the value filters, worded as the production tags word them. */
export function fieldTags(filters: ProtoFilters): TagItem[] {
  return (Object.entries(filters.fields) as Array<[LineageField, FieldFilter]>).map(
    ([field, filter]) => {
      const label = fieldLabel(field);
      const value =
        filter.condition === "contains"
          ? displayValue(field, filter.value)
          : filter.condition === "is any of"
            ? filter.value.map((peer) => peer.display_label).join(", ")
            : "";
      return {
        id: `field:${field}`,
        label,
        condition: filter.condition,
        value,
        textValue: `${label} ${filter.condition} ${value}`,
      };
    }
  );
}
