import { Button, Checkbox, Popover } from "@infrahub/ui";
import { ChevronDownIcon, UsersRoundIcon } from "lucide-react";
import React from "react";
import { Button as AriaButton, DialogTrigger } from "react-aria-components";

import { inputStyle } from "@/shared/components/ui/style";
import { classNames } from "@/shared/utils/common";
import { pluralize } from "@/shared/utils/string";

import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import {
  GroupCard,
  GroupPanelBody,
  GroupPanelHeader,
} from "@/entities/nodes/object/ui/object-table/toolbar/actions/groups/group-panel";

import { notifyPrototype, SelectedObjects, useBulkParts } from "./bulk-shared";
import {
  FIELD_STATES,
  INHERIT,
  type LineageKind,
  LineagePicker,
  type LineageValue,
  LineageValueText,
} from "./lineage";

const OBJECT_ITSELF = "__object";

/** A toolbar action of its own: check what to change, then set one owner and one source for all of it. */
export function OwnersSourcesAction({ selectedRows }: { selectedRows: Array<NodeCore> }) {
  return (
    <DialogTrigger>
      <Button variant="outline" size="xs">
        <UsersRoundIcon className="size-3" />
        Owners and sources
      </Button>
      <Popover placement="top start" className="border-transparent bg-transparent shadow-none">
        <ActionPanels selectedRows={selectedRows} />
      </Popover>
    </DialogTrigger>
  );
}

function ActionPanels({ selectedRows }: { selectedRows: Array<NodeCore> }) {
  const { parts } = useBulkParts();
  const [targets, setTargets] = React.useState<string[]>([OBJECT_ITSELF]);
  const [owners, setOwners] = React.useState<LineageValue>(INHERIT);
  const [sources, setSources] = React.useState<LineageValue>(INHERIT);
  const choices = [
    { id: OBJECT_ITSELF, label: "The object itself" },
    ...parts.map((part) => ({ id: part.name, label: part.label })),
  ];
  const hasChange = owners.state !== "inherit" || sources.state !== "inherit";
  const canApply = targets.length > 0 && hasChange;

  const toggleTarget = (id: string, isSelected: boolean) =>
    setTargets((current) =>
      isSelected ? [...current, id] : current.filter((target) => target !== id)
    );

  return (
    <div className="relative">
      <SelectedObjects selectedRows={selectedRows} />

      {/* biome-ignore lint/nursery/noTailwindArbitraryValue: calc: positions the panel relative to its own parent's width, as the real bulk edit does */}
      <GroupCard className="absolute bottom-0 left-[calc(100%+0.5rem)] flex w-100 flex-col">
        <GroupPanelHeader>Set owners and sources</GroupPanelHeader>
        <GroupPanelBody className="flex flex-col gap-5 p-4">
          <fieldset className="flex flex-col gap-2">
            <legend className="mb-2 font-medium text-sm">Apply to</legend>
            {choices.map((choice) => (
              <Checkbox
                key={choice.id}
                isSelected={targets.includes(choice.id)}
                onChange={(isSelected) => toggleTarget(choice.id, isSelected)}
              >
                <span className="text-sm">{choice.label}</span>
              </Checkbox>
            ))}
          </fieldset>

          <PickerField kind="owners" label="Owners" value={owners} onChange={setOwners} />
          <PickerField kind="sources" label="Sources" value={sources} onChange={setSources} />
        </GroupPanelBody>
        <div className="flex shrink-0 justify-end border-t p-3">
          <Button
            isDisabled={!canApply}
            onPress={() =>
              notifyPrototype(
                `${pluralize(targets.length, "part")} of ${pluralize(selectedRows.length, "device")} would change.`
              )
            }
          >
            Apply
          </Button>
        </div>
      </GroupCard>
    </div>
  );
}

function PickerField({
  kind,
  label,
  value,
  onChange,
}: {
  kind: LineageKind;
  label: string;
  value: LineageValue;
  onChange: (value: LineageValue) => void;
}) {
  const stateOptions = FIELD_STATES[kind];
  return (
    <div className="flex flex-col gap-2">
      <span className="font-medium text-sm">{label}</span>
      <LineagePicker kind={kind} value={value} onChange={onChange} stateOptions={stateOptions}>
        <AriaButton
          aria-label={label}
          className={classNames(inputStyle, "cursor-pointer justify-between gap-2 px-3 text-left")}
        >
          <LineageValueText
            value={value}
            stateOptions={stateOptions}
            placeholder={stateOptions[0]?.label ?? ""}
          />
          <ChevronDownIcon aria-hidden="true" className="size-4 shrink-0 text-foreground-muted" />
        </AriaButton>
      </LineagePicker>
    </div>
  );
}
