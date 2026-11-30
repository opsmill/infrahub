import { Popover } from "@infrahub/ui";
import React from "react";

import { Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";

import {
  EMPTY_FILTERS,
  fieldLabel,
  type LineageField,
  type LineageFilter,
  type LineageKey,
  lineageFilterId,
  lineageFilterLabel,
  NODE_BY_ID,
  type ProtoFilters,
  removeLineage,
  upsertLineage,
} from "./data";
import {
  ActiveTags,
  ColumnsButton,
  CreateButton,
  FilterMenu,
  ProtoPage,
  removeTextTag,
  SearchBox,
  SortButton,
  type TagItem,
  textTags,
} from "./shared";

export type LineageFormProps = {
  lineageKey: LineageKey;
  /** The filter being edited from its tag, if any. */
  initial?: LineageFilter;
  onApply: (filter: LineageFilter) => void;
};

export type FieldFormProps = {
  field: { id: string; label: string };
  filters: ProtoFilters;
  /** Receives the whole new filter set, so the form can swap a value filter for a metadata one. */
  onApply: (filters: ProtoFilters) => void;
};

function lineageTags(filters: ProtoFilters, fieldFirst: boolean): TagItem[] {
  return filters.lineage.map((filter) => {
    const value = NODE_BY_ID[filter.value]?.label ?? filter.value;
    const id = `lineage:${lineageFilterId(filter)}`;
    if (fieldFirst && filter.scope.type === "field") {
      const label = fieldLabel(filter.scope.field);
      const condition = `${filter.key} is`;
      return { id, label, condition, value, textValue: `${label} ${condition} ${value}` };
    }
    const label = lineageFilterLabel(filter);
    return { id, label, condition: "is", value, textValue: `${label} is ${value}` };
  });
}

type Editing = { type: "lineage"; filter: LineageFilter } | { type: "field"; field: LineageField };

export function LineagePage({
  Form,
  FieldForm,
}: {
  Form: (props: LineageFormProps) => React.ReactNode;
  /** When set, attribute and relationship entries open this form, with owner and source as conditions. */
  FieldForm?: (props: FieldFormProps) => React.ReactNode;
}) {
  const [filters, setFilters] = React.useState<ProtoFilters>(EMPTY_FILTERS);
  const [editing, setEditing] = React.useState<Editing | null>(null);
  const editRef = React.useRef<Element | null>(null);

  const tags = [...textTags(filters), ...lineageTags(filters, !!FieldForm)];

  const menuItem = (key: LineageKey) => ({
    id: key,
    label: key === "owner" ? "Owner" : "Source",
    icon: <Icon icon={key === "owner" ? "mdi:account-key-outline" : "mdi:import"} />,
    isActive: filters.lineage.some(
      (f) => f.key === key && (!FieldForm || f.scope.type !== "field")
    ),
    renderForm: (close: () => void) => (
      <Form
        lineageKey={key}
        onApply={(filter) => {
          setFilters(upsertLineage(filters, filter));
          close();
        }}
      />
    ),
  });

  const fieldForm = (field: { id: string; label: string }, close: () => void) =>
    FieldForm ? (
      <FieldForm
        field={field}
        filters={filters}
        onApply={(next) => {
          setFilters(next);
          close();
        }}
      />
    ) : null;

  const startEdit = (id: string, el: Element) => {
    editRef.current = el;
    if (FieldForm && id.startsWith("text:")) {
      setEditing({ type: "field", field: id.replace("text:", "") as LineageField });
      return;
    }
    const filter = filters.lineage.find((f) => `lineage:${lineageFilterId(f)}` === id);
    if (!filter) return;
    if (FieldForm && filter.scope.type === "field") {
      setEditing({ type: "field", field: filter.scope.field });
    } else {
      setEditing({ type: "lineage", filter });
    }
  };

  return (
    <ProtoPage
      filters={filters}
      toolbar={
        <>
          <Row className="p-2">
            <SearchBox filters={filters} setFilters={setFilters} />
            <SortButton />
            <ColumnsButton />
            <FilterMenu
              filters={filters}
              setFilters={setFilters}
              activeCount={tags.length}
              extraItems={[menuItem("owner"), menuItem("source")]}
              renderFieldForm={FieldForm ? fieldForm : undefined}
              isFieldActive={(id) =>
                filters.lineage.some((f) => f.scope.type === "field" && f.scope.field === id)
              }
            />
            <CreateButton />
          </Row>
          <ActiveTags
            tags={tags}
            onClear={() => setFilters(EMPTY_FILTERS)}
            onRemove={(id) => {
              if (id.startsWith("lineage:")) {
                setFilters(removeLineage(filters, id.replace("lineage:", "")));
              } else {
                setFilters(removeTextTag(filters, id));
              }
            }}
            onEdit={startEdit}
          />
          {editing && (
            <Popover
              triggerRef={editRef}
              isOpen
              onOpenChange={(isOpen) => !isOpen && setEditing(null)}
              placement="bottom start"
            >
              {editing.type === "lineage" && (
                <Form
                  lineageKey={editing.filter.key}
                  initial={editing.filter}
                  onApply={(filter) => {
                    setFilters(upsertLineage(filters, filter, lineageFilterId(editing.filter)));
                    setEditing(null);
                  }}
                />
              )}
              {editing.type === "field" &&
                fieldForm({ id: editing.field, label: fieldLabel(editing.field) }, () =>
                  setEditing(null)
                )}
            </Popover>
          )}
        </>
      }
    />
  );
}
