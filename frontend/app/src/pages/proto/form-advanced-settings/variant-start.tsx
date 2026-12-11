import { Tooltip } from "@infrahub/ui";
import { ChevronDownIcon, SlidersHorizontalIcon } from "lucide-react";
import React from "react";
import { Button as AriaButton } from "react-aria-components";
import { useWatch } from "react-hook-form";

import { Form } from "@/shared/components/ui/form";
import { classNames } from "@/shared/utils/common";

import {
  DEVICE_STATES,
  FormButtons,
  FormKindContext,
  INHERIT,
  type LineageKind,
  type LineageValue,
  OBJECT_STATES,
  ProfileSettingsRow,
  QuietRow,
  type StateOption,
  TEMPLATE_KIND,
  useIsObjectForm,
  useProfileFields,
  useProfileOwnershipForm,
  type VariantProps,
} from "./shared";
import { FieldCard, LOCKED_HINT, useAdvancedDisclosure } from "./variant-card";

/** True once the owners or sources named with this prefix are set. */
function useHasLineage(prefix: string) {
  const owners: LineageValue = useWatch({ name: `${prefix}_owners` }) ?? INHERIT;
  const sources: LineageValue = useWatch({ name: `${prefix}_sources` }) ?? INHERIT;
  return owners.state !== "inherit" || sources.state !== "inherit";
}

/** A small button on the inputs' left edge named after the metadata it opens: 12px text on a 28px row, muted until open. */
function MetadataButton({
  label,
  isOpen,
  isLocked,
  panelId,
  onToggle,
}: {
  label: string;
  isOpen: boolean;
  isLocked: boolean;
  panelId: string;
  onToggle: () => void;
}) {
  return (
    <Tooltip message={isLocked ? LOCKED_HINT : null}>
      <AriaButton
        aria-expanded={isOpen}
        aria-controls={panelId}
        aria-disabled={isLocked || undefined}
        onPress={onToggle}
        className={classNames(
          "-ml-1.5 flex h-7 w-fit items-center gap-1.5 rounded-md px-1.5 font-medium text-xs outline-hidden transition-colors duration-150 ease-out data-focus-visible:ring-2 data-focus-visible:ring-ring-halo",
          isLocked
            ? "cursor-default"
            : "cursor-pointer data-hovered:bg-border data-hovered:text-foreground",
          isOpen ? "bg-border text-foreground" : "text-foreground-muted"
        )}
      >
        <SlidersHorizontalIcon aria-hidden="true" className="size-3.5" />
        {label}
        <ChevronDownIcon
          aria-hidden="true"
          className={classNames(
            "size-3.5 transition-transform duration-150 ease-out",
            isOpen && "rotate-180"
          )}
        />
      </AriaButton>
    </Tooltip>
  );
}

/** "<Subject> metadata": a button that opens the owners and sources rows of one subject (device, profile or template). */
function MetadataSection({
  prefix,
  subject,
  stateOptions,
  labelWidth,
  className,
}: {
  prefix: string;
  subject: string;
  stateOptions: Record<LineageKind, StateOption[]>;
  labelWidth: string;
  className?: string;
}) {
  const isSet = useHasLineage(prefix);
  const { isOpen, isLocked, panelId, toggle } = useAdvancedDisclosure(isSet);

  return (
    <div className={classNames("flex flex-col", className)}>
      <MetadataButton
        label={`${subject} metadata`}
        isOpen={isOpen}
        isLocked={isLocked}
        panelId={panelId}
        onToggle={toggle}
      />
      {isOpen && (
        <div
          id={panelId}
          className="motion-safe:fade-in-0 mt-1 flex flex-col motion-safe:animate-in motion-safe:duration-150"
        >
          {(["owners", "sources"] as const).map((kind) => (
            <QuietRow
              key={kind}
              name={`${prefix}_${kind}`}
              kind={kind}
              label={`${subject} ${kind}`}
              ariaLabel={`${subject} ${kind}`}
              stateOptions={stateOptions[kind]}
              labelClassName={labelWidth}
            />
          ))}
        </div>
      )}
    </div>
  );
}

/** The profile's or template's own definition: its name, priority, and its own owners and sources, apart from what devices get. */
function ProfileCard() {
  const { settings } = useProfileFields();
  const subject = React.use(FormKindContext) === TEMPLATE_KIND ? "Template" : "Profile";

  return (
    <div className="rounded-xl border border-border bg-content p-3">
      <ProfileSettingsRow settings={settings} />
      {/* A profile or template has nothing above it to take owners from, so empty means none. */}
      <MetadataSection
        prefix="own"
        subject={subject}
        stateOptions={OBJECT_STATES}
        labelWidth="w-28"
        className="mt-3"
      />
    </div>
  );
}

/**
 * The "Device metadata" button, then the owners and sources the device gets (from the profile or template) or has.
 * Under the profile card it sits 12px below it; in both cases 16px above the first field.
 */
function DeviceMetadata({ isFirst }: { isFirst: boolean }) {
  const isObjectForm = useIsObjectForm();
  return (
    <MetadataSection
      prefix="device"
      subject="Device"
      stateOptions={isObjectForm ? OBJECT_STATES : DEVICE_STATES}
      labelWidth="w-24"
      className={classNames("mb-4", !isFirst && "-mt-3")}
    />
  );
}

export function VariantDeviceMetadata({ onCancel, onSaved }: VariantProps) {
  const form = useProfileOwnershipForm();
  const { values } = useProfileFields();
  const isObjectForm = useIsObjectForm();

  return (
    <Form form={form} onSubmit={onSaved}>
      {!isObjectForm && <ProfileCard />}
      <DeviceMetadata isFirst={isObjectForm} />
      {values.map((field) => (
        <FieldCard key={field.name} field={field} />
      ))}
      <FormButtons onCancel={onCancel} />
    </Form>
  );
}
