import { Tooltip } from "@infrahub/ui";
import { ChevronDownIcon } from "lucide-react";
import { Button as AriaButton } from "react-aria-components";
import { useWatch } from "react-hook-form";
import { toast } from "react-toastify";

import { getFormFieldsFromSchema } from "@/shared/components/form/utils/getFormFieldsFromSchema";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { classNames } from "@/shared/utils/common";
import { pluralize } from "@/shared/utils/string";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import {
  GroupCard,
  GroupPanelBody,
  GroupPanelHeader,
} from "@/entities/nodes/object/ui/object-table/toolbar/actions/groups/group-panel";
import { NodeCard } from "@/entities/nodes/object/ui/object-table/toolbar/actions/objects/processing-mutate-object";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

import { LOCKED_HINT, useAdvancedDisclosure } from "./field-card";
import { FIELD_STATES, INHERIT, type LineageKind, type LineageValue, QuietRow } from "./lineage";

export const OBJECT_KIND = "InfraDevice";

/** The fields of the bulk edit form, built the way the real bulk form builds them. */
export function useBulkFields() {
  const { schema } = useSchema(OBJECT_KIND);
  const auth = useAuth();
  const { currentBranch } = useCurrentBranch();
  if (!schema) return { schema, fields: [] };

  const fields = getFormFieldsFromSchema({
    schema,
    auth,
    isDefaultBranch: !!currentBranch.is_default,
    isBulkUpdate: true,
  });
  return { schema, fields };
}

/** The parts of a device whose owners and sources can change: one per attribute or relationship, without the bulk form's add and remove split. */
export function useBulkParts() {
  const { schema, fields } = useBulkFields();
  const parts = new Map<string, string>();
  for (const field of fields) {
    const relationship = "relationship" in field ? field.relationship : undefined;
    const name = relationship?.name ?? field.name;
    if (!parts.has(name)) parts.set(name, relationship?.label ?? field.label ?? name);
  }
  return { schema, parts: [...parts].map(([name, label]) => ({ name, label })) };
}

/** The left card of the bulk panels: every selected object, as the real bulk edit lists them. */
export function SelectedObjects({ selectedRows }: { selectedRows: Array<NodeCore> }) {
  return (
    <GroupCard>
      <GroupPanelHeader>
        {pluralize(selectedRows.length, "object")} selected for editing
      </GroupPanelHeader>
      <GroupPanelBody className="flex flex-col gap-2 p-2">
        {selectedRows.map((row) => (
          <NodeCard key={row.id} node={row}>
            Waiting for changes...
          </NodeCard>
        ))}
      </GroupPanelBody>
    </GroupCard>
  );
}

export function notifyPrototype(message: string) {
  toast(<Alert type={ALERT_TYPES.SUCCESS} message={`Prototype, nothing is sent: ${message}`} />, {
    toastId: "proto-bulk-owners-sources",
  });
}

function useHasObjectLineage() {
  const owners: LineageValue = useWatch({ name: "device_owners" }) ?? INHERIT;
  const sources: LineageValue = useWatch({ name: "device_sources" }) ?? INHERIT;
  return owners.state !== "inherit" || sources.state !== "inherit";
}

/** The "Device metadata" line of the decided form, here for every selected device at once. */
export function ObjectLineage() {
  const isSet = useHasObjectLineage();
  const { isOpen, isLocked, panelId, toggle } = useAdvancedDisclosure(isSet);

  return (
    <div className="mb-4 flex flex-col">
      <div className="flex items-center justify-between gap-2">
        <h4 className="font-medium text-foreground-muted text-xs">Device metadata</h4>
        <Tooltip message={isLocked ? LOCKED_HINT : null}>
          <AriaButton
            aria-expanded={isOpen}
            aria-controls={panelId}
            aria-disabled={isLocked || undefined}
            onPress={toggle}
            className={classNames(
              "-mr-1.5 flex h-7 items-center gap-1.5 rounded-md px-1.5 font-medium text-xs outline-hidden transition-colors duration-150 ease-out data-focus-visible:ring-2 data-focus-visible:ring-ring-halo",
              isLocked
                ? "cursor-default"
                : "cursor-pointer data-hovered:bg-border data-hovered:text-foreground",
              isOpen ? "bg-border text-foreground" : "text-foreground-muted"
            )}
          >
            Device owners and sources
            <ChevronDownIcon
              aria-hidden="true"
              className={classNames(
                "size-3.5 transition-transform duration-150 ease-out",
                isOpen && "rotate-180"
              )}
            />
          </AriaButton>
        </Tooltip>
      </div>
      {isOpen && (
        <div
          id={panelId}
          className="motion-safe:fade-in-0 mt-1 flex flex-col motion-safe:animate-in motion-safe:duration-150"
        >
          {(["owners", "sources"] as LineageKind[]).map((kind) => (
            <QuietRow
              key={kind}
              name={kind === "owners" ? "device_owners" : "device_sources"}
              kind={kind}
              label={kind === "owners" ? "Device owners" : "Device sources"}
              ariaLabel={kind === "owners" ? "Device owners" : "Device sources"}
              stateOptions={FIELD_STATES[kind]}
              labelClassName="w-24"
            />
          ))}
        </div>
      )}
    </div>
  );
}
