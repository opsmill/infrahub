import { Tooltip } from "@infrahub/ui";
import { ChevronDownIcon, SlidersHorizontalIcon } from "lucide-react";
import { Button as AriaButton } from "react-aria-components";
import { useWatch } from "react-hook-form";

import { Form } from "@/shared/components/ui/form";
import { classNames } from "@/shared/utils/common";

import {
  DEVICE_STATES,
  FormButtons,
  INHERIT,
  type LineageKind,
  type LineageValue,
  OBJECT_STATES,
  ProfileSettingsRow,
  QuietRow,
  useIsObjectForm,
  useProfileFields,
  useProfileOwnershipForm,
  type VariantProps,
} from "./shared";
import { FieldCard, LOCKED_HINT, useAdvancedDisclosure } from "./variant-card";

/** The profile's own definition, name and priority, in one card apart from what devices get. */
function ProfileCard() {
  const { settings } = useProfileFields();
  return (
    <div className="rounded-xl border border-border bg-content p-3">
      <ProfileSettingsRow settings={settings} />
    </div>
  );
}

function useHasDeviceLineage() {
  const owners: LineageValue = useWatch({ name: "device_owners" }) ?? INHERIT;
  const sources: LineageValue = useWatch({ name: "device_sources" }) ?? INHERIT;
  return owners.state !== "inherit" || sources.state !== "inherit";
}

/** The small "Advanced settings" button: 12px text on a 28px row, muted until open. */
function AdvancedSettingsButton({
  isOpen,
  isLocked,
  panelId,
  onToggle,
}: {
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
          "-mr-1.5 flex h-7 items-center gap-1.5 rounded-md px-1.5 font-medium text-xs outline-hidden transition-colors duration-150 ease-out data-focus-visible:ring-2 data-focus-visible:ring-ring-halo",
          isLocked
            ? "cursor-default"
            : "cursor-pointer data-hovered:bg-border data-hovered:text-foreground",
          isOpen ? "bg-border text-foreground" : "text-foreground-muted"
        )}
      >
        <SlidersHorizontalIcon aria-hidden="true" className="size-3.5" />
        Advanced settings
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

function DeviceRow({ kind }: { kind: LineageKind }) {
  const isObjectForm = useIsObjectForm();
  const label = kind === "owners" ? "Device owners" : "Device sources";
  return (
    <QuietRow
      name={kind === "owners" ? "device_owners" : "device_sources"}
      kind={kind}
      label={label}
      ariaLabel={label}
      stateOptions={isObjectForm ? OBJECT_STATES[kind] : DEVICE_STATES[kind]}
      labelClassName="w-24"
    />
  );
}

/**
 * A small "Device metadata" heading with the Advanced settings button on its line, then the device owners and sources.
 * Under the profile card it sits 12px below it; in both cases 16px above the first field.
 */
function DeviceMetadata({ isFirst }: { isFirst: boolean }) {
  const isSet = useHasDeviceLineage();
  const { isOpen, isLocked, panelId, toggle } = useAdvancedDisclosure(isSet);

  return (
    <div className={classNames("mb-4 flex flex-col", !isFirst && "-mt-3")}>
      <div className="flex items-center justify-between gap-2">
        <h4 className="font-medium text-foreground-muted text-xs">Device metadata</h4>
        <AdvancedSettingsButton
          isOpen={isOpen}
          isLocked={isLocked}
          panelId={panelId}
          onToggle={toggle}
        />
      </div>
      {isOpen && (
        <div
          id={panelId}
          className="motion-safe:fade-in-0 mt-1 flex flex-col motion-safe:animate-in motion-safe:duration-150"
        >
          <DeviceRow kind="owners" />
          <DeviceRow kind="sources" />
        </div>
      )}
    </div>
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
