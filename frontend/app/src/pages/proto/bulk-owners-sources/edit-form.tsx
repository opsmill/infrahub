import { Button, Popover, Tooltip } from "@infrahub/ui";
import { ChevronDownIcon, PencilIcon } from "lucide-react";
import { Button as AriaButton, DialogTrigger } from "react-aria-components";
import { type FieldValues, useForm } from "react-hook-form";
import { toast } from "react-toastify";

import { getFormFieldsFromSchema } from "@/shared/components/form/utils/getFormFieldsFromSchema";
import { ALERT_TYPES, Alert } from "@/shared/components/ui/alert";
import { Form, FormSubmit } from "@/shared/components/ui/form";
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

import { FieldCard, LOCKED_HINT, useAdvancedDisclosure } from "./field-card";
import { type LineageKind, LineageRow, useHasLineage } from "./lineage";

export const OBJECT_KIND = "InfraDevice";

const DEVICE_LINEAGE: Record<LineageKind, string> = {
  owners: "device_owners",
  sources: "device_sources",
};

/** The real bulk Edit, whose form gets the decided owners and sources: the ⋮ on each field and the Device metadata line. */
export function EditAction({ selectedRows }: { selectedRows: Array<NodeCore> }) {
  return (
    <DialogTrigger>
      <Button variant="outline" size="xs">
        <PencilIcon className="size-3" />
        Edit
      </Button>
      <Popover placement="top start" className="border-transparent bg-transparent shadow-none">
        <EditPanels selectedRows={selectedRows} />
      </Popover>
    </DialogTrigger>
  );
}

/** The two cards of the real bulk edit: the selected objects, and the form pinned to their right. */
function EditPanels({ selectedRows }: { selectedRows: Array<NodeCore> }) {
  const form = useForm<FieldValues>();
  const { schema } = useSchema(OBJECT_KIND);
  const auth = useAuth();
  const { currentBranch } = useCurrentBranch();
  const fields = schema
    ? getFormFieldsFromSchema({
        schema,
        auth,
        isDefaultBranch: !!currentBranch.is_default,
        isBulkUpdate: true,
      })
    : [];

  const submit = () =>
    toast(
      <Alert
        type={ALERT_TYPES.SUCCESS}
        message={`Prototype, nothing is sent: the changes would apply to ${pluralize(selectedRows.length, "device")}.`}
      />,
      { toastId: "proto-bulk-owners-sources" }
    );

  return (
    <div className="relative">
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

      {/* biome-ignore lint/nursery/noTailwindArbitraryValue: calc: positions the panel relative to its own parent's width, as the real bulk edit does */}
      <GroupCard className="absolute bottom-0 left-[calc(100%+0.5rem)] w-100">
        <GroupPanelHeader>Set bulk changes</GroupPanelHeader>
        <GroupPanelBody>
          <Form form={form} className="p-4" onSubmit={submit}>
            <DeviceLineage />
            {fields.map((field) => (
              <FieldCard key={field.name} field={field} />
            ))}
            <div className="flex justify-end">
              <FormSubmit>Save</FormSubmit>
            </div>
          </Form>
        </GroupPanelBody>
      </GroupCard>
    </div>
  );
}

/** The "Device metadata" line of the decided form, here for every selected device at once. */
function DeviceLineage() {
  const isSet = useHasLineage(Object.values(DEVICE_LINEAGE));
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
          {(Object.keys(DEVICE_LINEAGE) as LineageKind[]).map((kind) => {
            const label = kind === "owners" ? "Device owners" : "Device sources";
            return (
              <LineageRow
                key={kind}
                name={DEVICE_LINEAGE[kind]}
                kind={kind}
                label={label}
                ariaLabel={label}
                labelClassName="w-24"
                spacing="-mx-1 px-1"
              />
            );
          })}
        </div>
      )}
    </div>
  );
}
