import { Popover } from "@infrahub/ui";
import React from "react";

import { Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";

import {
  EMPTY_FILTERS,
  fieldLabel,
  keyLabel,
  type LineageField,
  type LineageFilter,
  type LineageKey,
  lineageFilterId,
  NODE_BY_ID,
  type ProtoFilters,
  removeLineage,
  setFieldFilter,
  upsertLineage,
} from "./data";
import {
  ActiveTags,
  ColumnsButton,
  CreateButton,
  FilterMenu,
  fieldTags,
  ProtoPage,
  SearchBox,
  SortButton,
  type TagItem,
} from "./shared";

export type LineageFormProps = {
  lineageKey: LineageKey;
  /** The filter being edited from its tag, if any. */
  initial?: LineageFilter;
  /** Receives null when Apply is pressed with no value picked, which removes the filter. */
  onApply: (filter: LineageFilter | null) => void;
};

export type FieldFormProps = {
  field: { id: string; label: string };
  filters: ProtoFilters;
  /** Receives the whole new filter set, so the form can swap a value filter for a metadata one. */
  onApply: (filters: ProtoFilters) => void;
};

function lineageTags(filters: ProtoFilters): TagItem[] {
  return filters.lineage.map((filter) => {
    const value = NODE_BY_ID[filter.value]?.label ?? filter.value;
    const id = `lineage:${lineageFilterId(filter)}`;
    const [label, condition] =
      filter.scope.type === "field"
        ? [fieldLabel(filter.scope.field), `${filter.key} is`]
        : [keyLabel(filter.key), "is"];
    return { id, label, condition, value, textValue: `${label} ${condition} ${value}` };
  });
}

type Editing = { type: "lineage"; filter: LineageFilter } | { type: "field"; field: LineageField };

export function LineagePage({
  Form,
  FieldForm,
}: {
  Form: (props: LineageFormProps) => React.ReactNode;
  /** Attribute and relationship entries open this form, with owner and source as conditions. */
  FieldForm: (props: FieldFormProps) => React.ReactNode;
}) {
  const [filters, setFilters] = React.useState<ProtoFilters>(EMPTY_FILTERS);
  const [editing, setEditing] = React.useState<Editing | null>(null);
  const editRef = React.useRef<Element | null>(null);

  const tags = [...fieldTags(filters), ...lineageTags(filters)];

  const menuItem = (key: LineageKey) => ({
    id: key,
    label: key === "owner" ? "Owner" : "Source",
    icon: <Icon icon={key === "owner" ? "mdi:account-key-outline" : "mdi:import"} />,
    isActive: filters.lineage.some((f) => f.key === key && f.scope.type === "node"),
    renderForm: (close: () => void) => (
      <Form
        lineageKey={key}
        onApply={(filter) => {
          setFilters(
            filter
              ? upsertLineage(filters, filter)
              : removeLineage(filters, lineageFilterId({ key, scope: { type: "node" } }))
          );
          close();
        }}
      />
    ),
  });

  const fieldForm = (field: { id: string; label: string }, close: () => void) => (
    <FieldForm
      field={field}
      filters={filters}
      onApply={(next) => {
        setFilters(next);
        close();
      }}
    />
  );

  const startEdit = (id: string, el: Element) => {
    editRef.current = el;
    if (id.startsWith("field:")) {
      setEditing({ type: "field", field: id.replace("field:", "") as LineageField });
      return;
    }
    const filter = filters.lineage.find((f) => `lineage:${lineageFilterId(f)}` === id);
    if (!filter) return;
    if (filter.scope.type === "field") {
      setEditing({ type: "field", field: filter.scope.field });
    } else {
      setEditing({ type: "lineage", filter });
    }
  };

  return (
    <ProtoPage
      filters={filters}
      onClearFilters={() => setFilters(EMPTY_FILTERS)}
      toolbar={
        <>
          <Row className="p-2">
            <SearchBox filters={filters} setFilters={setFilters} />
            <SortButton />
            <ColumnsButton />
            <FilterMenu
              filters={filters}
              activeCount={tags.length}
              extraItems={[menuItem("owner"), menuItem("source")]}
              renderFieldForm={fieldForm}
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
                setFilters(setFieldFilter(filters, id.replace("field:", "") as LineageField, null));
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
                    const editedId = lineageFilterId(editing.filter);
                    setFilters(
                      filter
                        ? upsertLineage(filters, filter, editedId)
                        : removeLineage(filters, editedId)
                    );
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
