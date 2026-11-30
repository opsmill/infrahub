import { Button, ListBox, ListBoxItem } from "@infrahub/ui";
import { ChevronLeftIcon, ChevronRightIcon } from "lucide-react";
import React from "react";
import { Header, ListBoxSection } from "react-aria-components";

import { keyLabel, type LineageScope, lineageFilterLabel, OWNERS, SOURCES } from "./data";
import { SentenceForm } from "./form-parts";
import { type LineageFormProps, LineagePage } from "./lineage-page";
import { SCOPE_GROUPS, scopeFromId } from "./scope-options";
import { LineageList } from "./shared";

function LevelInMenu({ lineageKey, initial, onApply }: LineageFormProps) {
  const [scope, setScope] = React.useState<LineageScope | null>(initial?.scope ?? null);

  if (!scope) {
    return (
      <div className="flex w-64 flex-col p-1">
        <div className="px-2 pt-1 pb-1 font-medium text-sm">{keyLabel(lineageKey)} of</div>
        <ListBox
          aria-label={`${keyLabel(lineageKey)} of`}
          onAction={(key) => setScope(scopeFromId(String(key)))}
          className="max-h-80 p-0"
        >
          {SCOPE_GROUPS.map((group) => (
            <ListBoxSection key={group.title ?? "levels"}>
              {group.title && (
                <Header className="px-2 pt-2 pb-1 font-medium text-subtle-muted text-xs">
                  {group.title}
                </Header>
              )}
              {group.options.map((option) => (
                <ListBoxItem key={option.id} id={option.id} textValue={option.label}>
                  <span className="mr-auto">{option.label}</span>
                  <ChevronRightIcon className="size-3.5 text-subtle-muted" />
                </ListBoxItem>
              ))}
            </ListBoxSection>
          ))}
        </ListBox>
      </div>
    );
  }

  return (
    <SentenceForm
      sentence={
        <>
          <Button
            variant="ghost"
            size="xxs"
            shape="square"
            aria-label="Choose another level"
            className="-ml-1.5"
            onPress={() => setScope(null)}
          >
            <ChevronLeftIcon />
          </Button>
          <span className="font-medium">{lineageFilterLabel({ key: lineageKey, scope })}</span>
          <span className="ml-0.5 text-subtle-muted">is</span>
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

export function VariantLevelMenu() {
  return <LineagePage Form={LevelInMenu} />;
}
