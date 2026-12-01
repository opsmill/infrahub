import { ChevronDownIcon, SlidersHorizontalIcon } from "lucide-react";
import React from "react";
import { Button as AriaButton } from "react-aria-components";
import { useWatch } from "react-hook-form";

import { Form } from "@/shared/components/ui/form";
import { classNames } from "@/shared/utils/common";

import {
  DEVICE_STATES,
  DeviceLevelFields,
  FormButtons,
  INHERIT,
  type LineageKind,
  type LineageValue,
  LineageValueText,
  ProfileSettingsRow,
  useHasDeviceLineage,
  useProfileFields,
  useProfileOwnershipForm,
  type VariantProps,
} from "./shared";
import { FieldCard, ShadedArea } from "./variant-card";

/** A folded section holding the device owners and sources; with a summary, it lists what is set while folded. */
export function DeviceSection({ withSummary = false }: { withSummary?: boolean }) {
  const isSet = useHasDeviceLineage();
  const [isOpen, setIsOpen] = React.useState(false);
  const sectionId = React.useId();

  return (
    <ShadedArea isOpen={isOpen}>
      <AriaButton
        aria-expanded={isOpen}
        aria-controls={sectionId}
        onPress={() => setIsOpen(!isOpen)}
        className="flex min-h-10 w-full cursor-pointer items-start gap-2 rounded-lg px-2 py-2.5 text-left text-sm outline-hidden transition-colors duration-150 ease-out data-hovered:bg-border data-focus-visible:ring-2 data-focus-visible:ring-ring-halo"
      >
        <SlidersHorizontalIcon
          aria-hidden="true"
          className={classNames(
            "mt-0.5 size-4 shrink-0",
            isOpen || isSet ? "text-foreground" : "text-subtle-muted"
          )}
        />
        <span className="flex min-w-0 flex-1 flex-col gap-1.5">
          <span className="font-medium">Device owners and sources</span>
          {withSummary && !isOpen && isSet && (
            <span className="flex flex-col gap-1 text-xs">
              <SummaryLine name="device_owners" kind="owners" label="Owners" />
              <SummaryLine name="device_sources" kind="sources" label="Sources" />
            </span>
          )}
        </span>
        <ChevronDownIcon
          aria-hidden="true"
          className={classNames(
            "mt-0.5 size-4 shrink-0 text-foreground-muted transition-transform duration-150 ease-out",
            isOpen && "rotate-180"
          )}
        />
      </AriaButton>

      {isOpen && (
        <div
          id={sectionId}
          className="motion-safe:fade-in-0 flex flex-col gap-4 px-2 pt-3 pb-1 motion-safe:animate-in motion-safe:duration-150"
        >
          <DeviceLevelFields />
        </div>
      )}
    </ShadedArea>
  );
}

function SummaryLine({ name, kind, label }: { name: string; kind: LineageKind; label: string }) {
  const value: LineageValue = useWatch({ name }) ?? INHERIT;
  if (value.state === "inherit") return null;

  return (
    <span className="flex items-start gap-2">
      <span className="w-14 shrink-0 text-foreground-muted">{label}</span>
      <span className="min-w-0 flex-1">
        <LineageValueText value={value} stateOptions={DEVICE_STATES[kind]} placeholder="" />
      </span>
    </span>
  );
}

/** The device owners and sources close the form, folded until opened; while folded it lists the chosen ones. */
export function VariantEndSummary({ onCancel, onSaved }: VariantProps) {
  const form = useProfileOwnershipForm();
  const { settings, values } = useProfileFields();

  return (
    <Form form={form} onSubmit={onSaved}>
      <ProfileSettingsRow settings={settings} />

      {values.map((field) => (
        <FieldCard key={field.name} field={field} />
      ))}

      <DeviceSection withSummary />

      <FormButtons onCancel={onCancel} />
    </Form>
  );
}

/** The same folded section, right under the name and priority, before the values it applies with. */
export function VariantStart({ onCancel, onSaved }: VariantProps) {
  const form = useProfileOwnershipForm();
  const { settings, values } = useProfileFields();

  return (
    <Form form={form} onSubmit={onSaved}>
      <ProfileSettingsRow settings={settings} />
      <DeviceSection withSummary />

      {values.map((field) => (
        <FieldCard key={field.name} field={field} />
      ))}

      <FormButtons onCancel={onCancel} />
    </Form>
  );
}
