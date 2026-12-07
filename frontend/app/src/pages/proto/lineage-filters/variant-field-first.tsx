import React from "react";

import { FormField } from "@/shared/components/ui/form";
import { Input } from "@/shared/components/ui/input";

import { DynamicFilterInput } from "@/entities/nodes/object/ui/filters/dynamic-filter-input";
import { RelationshipFilterCombobox } from "@/entities/nodes/object/ui/filters/relationship-filter-combobox";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

import {
  type FieldFilter,
  isRelationshipField,
  keyLabel,
  type LineageField,
  type LineageKey,
  type LineageScope,
  lineageFilterId,
  NODE_SCOPE,
  OWNERS,
  type PeerValue,
  type ProtoFilters,
  removeLineage,
  SOURCES,
  setFieldFilter,
  upsertLineage,
} from "./data";
import { type ConditionOption, FilterFormShell } from "./form-parts";
import { type FieldFormProps, type LineageFormProps, LineagePage } from "./lineage-page";
import { DEVICE_KIND } from "./object-table";
import { LineageList } from "./shared";

////////////////////////////////////////////////////////////////////////////////////////////////////
// Attribute or relationship first: owner and source sit next to the value conditions

const LINEAGE_CONDITIONS: ConditionOption[] = [
  { id: "owner", label: "owner is" },
  { id: "source", label: "source is" },
];

const ATTRIBUTE_CONDITIONS: ConditionOption[] = [
  { id: "contains", label: "contains" },
  { id: "is empty", label: "is empty" },
  { id: "is not empty", label: "is not empty" },
  ...LINEAGE_CONDITIONS,
];

const RELATIONSHIP_CONDITIONS: ConditionOption[] = [
  { id: "is any of", label: "is any of" },
  { id: "is empty", label: "is empty" },
  { id: "is not empty", label: "is not empty" },
  ...LINEAGE_CONDITIONS,
];

function initialCondition(field: LineageField, filters: ProtoFilters) {
  const lineage = filters.lineage.find((f) => f.scope.type === "field" && f.scope.field === field);
  if (lineage) return lineage.key;
  const current = filters.fields[field];
  if (current) return current.condition;
  return isRelationshipField(field) ? "is any of" : "contains";
}

function useFieldSchema(field: LineageField) {
  const { schema } = useSchema(DEVICE_KIND);
  return [...(schema?.attributes ?? []), ...(schema?.relationships ?? [])].find(
    (f) => f.name === field
  );
}

function FieldFirstForm({ field, filters, onApply }: FieldFormProps) {
  const name = field.id as LineageField;
  const fieldSchema = useFieldSchema(name);
  const scope: LineageScope = { type: "field", field: name };
  const current = filters.fields[name];
  const [condition, setCondition] = React.useState<string>(() => initialCondition(name, filters));
  const lineageKey: LineageKey | null =
    condition === "owner" || condition === "source" ? condition : null;
  const currentLineage = (key: LineageKey) =>
    filters.lineage.find((f) => lineageFilterId(f) === lineageFilterId({ key, scope }))?.value;

  const submit = (formData: Record<string, unknown>) => {
    if (lineageKey) {
      const value = formData.lineage as string | undefined;
      onApply(
        value
          ? upsertLineage(filters, { key: lineageKey, scope, value })
          : removeLineage(filters, lineageFilterId({ key: lineageKey, scope }))
      );
      return;
    }

    let next: FieldFilter | null = null;
    if (condition === "is empty" || condition === "is not empty") next = { condition };
    if (condition === "contains") {
      const value = formData.value;
      next = value || value === 0 ? { condition, value: String(value) } : null;
    }
    if (condition === "is any of") {
      const peers = (formData.peers as PeerValue[] | undefined) ?? [];
      next = peers.length ? { condition, value: peers } : null;
    }
    onApply(setFieldFilter(filters, name, next));
  };

  return (
    <FilterFormShell
      label={field.label}
      conditions={isRelationshipField(name) ? RELATIONSHIP_CONDITIONS : ATTRIBUTE_CONDITIONS}
      condition={condition}
      onConditionChange={setCondition}
      onSubmit={submit}
    >
      {condition === "contains" && (
        <FormField
          name="value"
          defaultValue={current?.condition === "contains" ? current.value : undefined}
          render={({ field: input }) =>
            fieldSchema ? (
              <DynamicFilterInput {...input} fieldSchema={fieldSchema} />
            ) : (
              <Input autoFocus {...input} />
            )
          }
        />
      )}

      {condition === "is any of" && fieldSchema && "peer" in fieldSchema && (
        <FormField
          name="peers"
          defaultValue={current?.condition === "is any of" ? current.value : undefined}
          render={({ field: input }) => (
            <RelationshipFilterCombobox
              peer={fieldSchema.peer}
              value={input.value}
              onChange={input.onChange}
            />
          )}
        />
      )}

      {lineageKey && (
        <FormField
          key={lineageKey}
          name="lineage"
          defaultValue={currentLineage(lineageKey)}
          render={({ field: input }) => (
            <LineageList
              nodes={lineageKey === "owner" ? OWNERS : SOURCES}
              noun={lineageKey === "owner" ? "owners" : "sources"}
              selected={input.value ?? null}
              onSelect={input.onChange}
            />
          )}
        />
      )}
    </FilterFormShell>
  );
}

////////////////////////////////////////////////////////////////////////////////////////////////////
// Owner and Source entries filter on the node itself

const NODE_CONDITIONS: ConditionOption[] = [{ id: "is", label: "is" }];

function NodeLineageForm({ lineageKey, initial, onApply }: LineageFormProps) {
  return (
    <FilterFormShell
      label={keyLabel(lineageKey)}
      conditions={NODE_CONDITIONS}
      condition="is"
      onConditionChange={() => {}}
      onSubmit={(formData) => {
        const value = formData.lineage as string | undefined;
        onApply(value ? { key: lineageKey, scope: NODE_SCOPE, value } : null);
      }}
    >
      <FormField
        name="lineage"
        defaultValue={initial?.value}
        render={({ field: input }) => (
          <LineageList
            nodes={lineageKey === "owner" ? OWNERS : SOURCES}
            noun={lineageKey === "owner" ? "owners" : "sources"}
            selected={input.value ?? null}
            onSelect={input.onChange}
          />
        )}
      />
    </FilterFormShell>
  );
}

export function VariantFieldFirst() {
  return <LineagePage Form={NodeLineageForm} FieldForm={FieldFirstForm} />;
}
