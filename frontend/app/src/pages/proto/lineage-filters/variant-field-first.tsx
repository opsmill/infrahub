import { Button, Select, SelectItem, SelectList } from "@infrahub/ui";
import React from "react";

import { Input } from "@/shared/components/ui/input";

import {
  IS_EMPTY,
  IS_NOT_EMPTY,
  keyLabel,
  type LineageField,
  type LineageKey,
  type LineageScope,
  lineageFilterId,
  NODE_SCOPE,
  OWNERS,
  type ProtoFilters,
  SOURCES,
  scopeId,
  upsertLineage,
} from "./data";
import { InlineSelectTrigger, SentenceForm } from "./form-parts";
import { type FieldFormProps, type LineageFormProps, LineagePage } from "./lineage-page";
import { BROAD_SCOPES, scopeFromId } from "./scope-options";
import { LineageList } from "./shared";

////////////////////////////////////////////////////////////////////////////////////////////////////
// Attribute or relationship first: owner and source sit next to the value conditions

const CONDITIONS = [
  { id: "contains", label: "contains" },
  { id: "empty", label: "is empty" },
  { id: "not-empty", label: "is not empty" },
  { id: "owner", label: "owner is" },
  { id: "source", label: "source is" },
];

function initialCondition(field: string, filters: ProtoFilters) {
  const lineage = filters.lineage.find((f) => f.scope.type === "field" && f.scope.field === field);
  if (lineage) return lineage.key;
  const text = filters.text[field];
  if (text === IS_EMPTY) return "empty";
  if (text === IS_NOT_EMPTY) return "not-empty";
  return "contains";
}

function FieldFirstForm({ field, filters, onApply }: FieldFormProps) {
  const [condition, setCondition] = React.useState(() => initialCondition(field.id, filters));
  const currentText = filters.text[field.id];
  const [text, setText] = React.useState(
    currentText && currentText !== IS_EMPTY && currentText !== IS_NOT_EMPTY ? currentText : ""
  );
  const scope: LineageScope = { type: "field", field: field.id as LineageField };
  const lineageKey: LineageKey | null =
    condition === "owner" || condition === "source" ? condition : null;
  const current = lineageKey
    ? filters.lineage.find(
        (f) => lineageFilterId(f) === lineageFilterId({ key: lineageKey, scope })
      )
    : undefined;

  const applyText = (value: string) =>
    onApply({ ...filters, text: { ...filters.text, [field.id]: value } });

  return (
    <SentenceForm
      sentence={
        <>
          <span className="font-medium">{field.label}</span>
          <Select
            aria-label="Condition"
            selectedKey={condition}
            onSelectionChange={(key) => setCondition(String(key))}
          >
            <InlineSelectTrigger />
            <SelectList items={CONDITIONS} width="content">
              {(item) => <SelectItem>{item.label}</SelectItem>}
            </SelectList>
          </Select>
        </>
      }
    >
      {lineageKey && (
        <LineageList
          flat
          nodes={lineageKey === "owner" ? OWNERS : SOURCES}
          noun={lineageKey === "owner" ? "owners" : "sources"}
          selected={current?.value ?? null}
          onPick={(value) => onApply(upsertLineage(filters, { key: lineageKey, scope, value }))}
        />
      )}

      {condition === "contains" && (
        <form
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (text.trim()) applyText(text.trim());
          }}
        >
          <Input
            autoFocus
            aria-label={`${field.label} contains`}
            value={text}
            onChange={(e) => setText(e.target.value)}
            className="h-8 flex-1"
          />
          <Button type="submit" size="sm" isDisabled={!text.trim()}>
            Apply
          </Button>
        </form>
      )}

      {(condition === "empty" || condition === "not-empty") && (
        <div className="flex justify-end">
          <Button
            size="sm"
            autoFocus
            onPress={() => applyText(condition === "empty" ? IS_EMPTY : IS_NOT_EMPTY)}
          >
            Apply
          </Button>
        </div>
      )}
    </SentenceForm>
  );
}

////////////////////////////////////////////////////////////////////////////////////////////////////
// Owner and Source entries keep the levels a single field can't express

function BroadLineageForm({ lineageKey, initial, onApply }: LineageFormProps) {
  const [scope, setScope] = React.useState(initial?.scope ?? NODE_SCOPE);

  return (
    <SentenceForm
      sentence={
        <>
          <span className="font-medium">{keyLabel(lineageKey)} of</span>
          <Select
            aria-label="Level"
            selectedKey={scopeId(scope)}
            onSelectionChange={(key) => setScope(scopeFromId(String(key)))}
          >
            <InlineSelectTrigger />
            <SelectList items={BROAD_SCOPES} width="content">
              {(item) => <SelectItem>{item.label}</SelectItem>}
            </SelectList>
          </Select>
          <span className="text-subtle-muted">is</span>
        </>
      }
    >
      <LineageList
        flat
        nodes={lineageKey === "owner" ? OWNERS : SOURCES}
        noun={lineageKey === "owner" ? "owners" : "sources"}
        selected={initial?.value ?? null}
        onPick={(value) => onApply({ key: lineageKey, scope, value })}
      />
    </SentenceForm>
  );
}

export function VariantFieldFirst() {
  return <LineagePage Form={BroadLineageForm} FieldForm={FieldFirstForm} />;
}
