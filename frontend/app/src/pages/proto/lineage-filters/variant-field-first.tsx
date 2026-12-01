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
  upsertLineage,
} from "./data";
import { InlineSelectTrigger, SentenceForm } from "./form-parts";
import { type FieldFormProps, type LineageFormProps, LineagePage } from "./lineage-page";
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

function ApplyButton({ isDisabled, onPress }: { isDisabled?: boolean; onPress: () => void }) {
  return (
    <div className="flex justify-end">
      <Button size="sm" isDisabled={isDisabled} onPress={onPress}>
        Apply
      </Button>
    </div>
  );
}

function FieldFirstForm({ field, filters, onApply }: FieldFormProps) {
  const scope: LineageScope = { type: "field", field: field.id as LineageField };
  const currentValue = (key: LineageKey) =>
    filters.lineage.find((f) => lineageFilterId(f) === lineageFilterId({ key, scope }))?.value ??
    null;

  const [condition, setCondition] = React.useState(() => initialCondition(field.id, filters));
  const [picked, setPicked] = React.useState({
    owner: currentValue("owner"),
    source: currentValue("source"),
  });
  const currentText = filters.text[field.id];
  const [text, setText] = React.useState(
    currentText && currentText !== IS_EMPTY && currentText !== IS_NOT_EMPTY ? currentText : ""
  );
  const lineageKey: LineageKey | null =
    condition === "owner" || condition === "source" ? condition : null;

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
        <>
          <LineageList
            key={lineageKey}
            nodes={lineageKey === "owner" ? OWNERS : SOURCES}
            noun={lineageKey === "owner" ? "owners" : "sources"}
            selected={picked[lineageKey]}
            onSelect={(value) => setPicked({ ...picked, [lineageKey]: value })}
          />
          <ApplyButton
            isDisabled={!picked[lineageKey]}
            onPress={() => {
              const value = picked[lineageKey];
              if (value) onApply(upsertLineage(filters, { key: lineageKey, scope, value }));
            }}
          />
        </>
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
        <ApplyButton onPress={() => applyText(condition === "empty" ? IS_EMPTY : IS_NOT_EMPTY)} />
      )}
    </SentenceForm>
  );
}

////////////////////////////////////////////////////////////////////////////////////////////////////
// Owner and Source entries filter on the node itself

function NodeLineageForm({ lineageKey, initial, onApply }: LineageFormProps) {
  const [value, setValue] = React.useState(initial?.value ?? null);

  return (
    <SentenceForm
      sentence={
        <span>
          <span className="font-medium">{keyLabel(lineageKey)}</span>{" "}
          <span className="text-subtle-muted">is</span>
        </span>
      }
    >
      <LineageList
        nodes={lineageKey === "owner" ? OWNERS : SOURCES}
        noun={lineageKey === "owner" ? "owners" : "sources"}
        selected={value}
        onSelect={setValue}
      />
      <ApplyButton
        isDisabled={!value}
        onPress={() => value && onApply({ key: lineageKey, scope: NODE_SCOPE, value })}
      />
    </SentenceForm>
  );
}

export function VariantFieldFirst() {
  return <LineagePage Form={NodeLineageForm} FieldForm={FieldFirstForm} />;
}
