import { Select, SelectItem, SelectList } from "@infrahub/ui";
import React from "react";
import { Header, ListBoxSection } from "react-aria-components";

import { keyLabel, NODE_SCOPE, OWNERS, SOURCES, scopeId } from "./data";
import { InlineSelectTrigger, SentenceForm } from "./form-parts";
import { type LineageFormProps, LineagePage } from "./lineage-page";
import { SCOPE_GROUPS, scopeFromId } from "./scope-options";
import { LineageList } from "./shared";

function LevelInForm({ lineageKey, initial, onApply }: LineageFormProps) {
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
            <SelectList width="content">
              {SCOPE_GROUPS.map((group) => (
                <ListBoxSection key={group.title ?? "levels"}>
                  {group.title && (
                    <Header className="px-2 pt-2 pb-1 font-medium text-subtle-muted text-xs">
                      {group.title}
                    </Header>
                  )}
                  {group.options.map((option) => (
                    <SelectItem key={option.id} id={option.id} textValue={option.label}>
                      {option.label}
                    </SelectItem>
                  ))}
                </ListBoxSection>
              ))}
            </SelectList>
          </Select>
          <span className="text-subtle-muted">is</span>
        </>
      }
    >
      <LineageList
        nodes={lineageKey === "owner" ? OWNERS : SOURCES}
        noun={lineageKey === "owner" ? "owners" : "sources"}
        selected={initial?.value ?? null}
        onPick={(value) => onApply({ key: lineageKey, scope, value })}
      />
    </SentenceForm>
  );
}

export function VariantLevelForm() {
  return <LineagePage Form={LevelInForm} />;
}
