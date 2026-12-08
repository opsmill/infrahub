import { Menu, MenuItem, MenuTrigger, Popover, Tooltip } from "@infrahub/ui";
import {
  ChevronDownIcon,
  EllipsisVerticalIcon,
  type LucideIcon,
  PlusIcon,
  SlidersHorizontalIcon,
} from "lucide-react";
import React from "react";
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
  ProfileSettingsRow,
  QuietRow,
  useProfileFields,
  useProfileOwnershipForm,
  type VariantProps,
} from "./shared";
import {
  AdvancedIconContext,
  FieldCard,
  FieldOverridesContext,
  FieldOverridesScope,
  GlobalAdvancedContext,
  GlobalAdvancedScope,
  LOCKED_HINT,
  type ToggleStyle,
  ToggleStyleContext,
  useAdvancedDisclosure,
} from "./variant-card";

////////////////////////////////////////////////////////////////////////////////////////////////////
// Pieces of the form

/** 12px under what is above it, 16px before the next field: the form's 24px gap, pulled in and cut down. */
const ADVANCED_SPACING = "-mt-3 mb-4 flex flex-col";

/** The profile's own definition, name and priority, in one card apart from what devices get. */
function ProfileCard() {
  const { settings } = useProfileFields();
  return (
    <div className="rounded-xl border border-border bg-content p-3">
      <ProfileSettingsRow settings={settings} />
    </div>
  );
}

/** The small "Advanced settings" button: text-xs, a 28px row, muted until open or set. */
function SmallToggle({
  isOpen,
  isLocked,
  panelId,
  onToggle,
  className,
}: {
  isOpen: boolean;
  isLocked: boolean;
  panelId: string;
  onToggle: () => void;
  className?: string;
}) {
  return (
    <Tooltip message={isLocked ? LOCKED_HINT : null}>
      <AriaButton
        aria-expanded={isOpen}
        aria-controls={panelId}
        aria-disabled={isLocked || undefined}
        onPress={onToggle}
        className={classNames(
          "flex h-7 w-fit shrink-0 items-center gap-1.5 rounded-md px-1.5 font-medium text-xs outline-hidden transition-colors duration-150 ease-out data-focus-visible:ring-2 data-focus-visible:ring-ring-halo",
          isLocked
            ? "cursor-default"
            : "cursor-pointer data-hovered:bg-border data-hovered:text-foreground",
          isOpen ? "bg-border text-foreground" : "text-foreground-muted",
          className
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

function useDeviceValues() {
  const owners: LineageValue = useWatch({ name: "device_owners" }) ?? INHERIT;
  const sources: LineageValue = useWatch({ name: "device_sources" }) ?? INHERIT;
  return { hasOwners: owners.state !== "inherit", hasSources: sources.state !== "inherit" };
}

function DeviceRow({ kind }: { kind: LineageKind }) {
  const label = kind === "owners" ? "Device owners" : "Device sources";
  return (
    <QuietRow
      name={kind === "owners" ? "device_owners" : "device_sources"}
      kind={kind}
      label={label}
      ariaLabel={label}
      stateOptions={DEVICE_STATES[kind]}
      labelClassName="w-24"
    />
  );
}

/** The owners and sources every device gets, as the same small rows as a field's. */
function DeviceRows({
  isOpen,
  panelId,
  className,
}: {
  isOpen: boolean;
  panelId: string;
  className?: string;
}) {
  if (!isOpen) return null;

  return (
    <div
      id={panelId}
      className={classNames(
        "motion-safe:fade-in-0 flex flex-col px-1.5 motion-safe:animate-in motion-safe:duration-150",
        className
      )}
    >
      <DeviceRow kind="owners" />
      <DeviceRow kind="sources" />
    </div>
  );
}

function ProfileForm({
  onCancel,
  onSaved,
  children,
}: VariantProps & { children: React.ReactNode }) {
  const form = useProfileOwnershipForm();
  const { values } = useProfileFields();
  const style = React.use(ToggleStyleContext);
  const body = (
    <>
      <ProfileCard />
      {children}
      {values.map((field) => (
        <FieldCard key={field.name} field={field} />
      ))}
      <FormButtons onCancel={onCancel} />
    </>
  );

  return (
    <Form form={form} onSubmit={onSaved}>
      {style === "global" && <GlobalAdvancedScope>{body}</GlobalAdvancedScope>}
      {style === "panel" && <FieldOverridesScope>{body}</FieldOverridesScope>}
      {style !== "global" && style !== "panel" && body}
    </Form>
  );
}

/** A heading the size of the advanced settings button, so neither outweighs the fields. */
function SmallHeading({ children }: { children: React.ReactNode }) {
  return <h4 className="min-w-0 font-medium text-foreground-muted text-xs">{children}</h4>;
}

////////////////////////////////////////////////////////////////////////////////////////////////////
// The decided form

/** A small "Device metadata" heading with the Advanced settings button on its line, above the fields. */
function DeviceMetadata() {
  const { hasOwners, hasSources } = useDeviceValues();
  const local = useAdvancedDisclosure(hasOwners || hasSources);
  const { isOpen, isLocked, panelId, toggle } = React.use(GlobalAdvancedContext) ?? local;
  return (
    <div className={ADVANCED_SPACING}>
      <div className="flex items-center justify-between gap-2">
        <SmallHeading>Device metadata</SmallHeading>
        <SmallToggle
          isOpen={isOpen}
          isLocked={isLocked}
          panelId={panelId}
          onToggle={toggle}
          className="-mr-1.5"
        />
      </div>
      <DeviceRows isOpen={isOpen} panelId={panelId} className="mt-1 -ml-1.5" />
      {isOpen && React.use(ToggleStyleContext) === "panel" && <AddFieldMenu />}
    </div>
  );
}

/** Lists the fields that have no owners or sources of their own yet; picking one shows its rows under its input. */
function AddFieldMenu() {
  const overrides = React.use(FieldOverridesContext);
  const { values } = useProfileFields();
  const available = values.filter((field) => !overrides?.added.includes(field.name));
  if (!overrides || available.length === 0) return null;

  return (
    <MenuTrigger>
      <AriaButton className="mt-1 -ml-1.5 flex h-7 w-fit cursor-pointer items-center gap-1.5 rounded-md px-1.5 text-foreground-muted text-xs outline-hidden transition-colors duration-150 ease-out data-hovered:bg-border data-hovered:text-foreground data-focus-visible:ring-2 data-focus-visible:ring-ring-halo">
        <PlusIcon aria-hidden="true" className="size-3.5" />
        Add a field
      </AriaButton>
      <Popover placement="bottom start">
        <Menu
          aria-label="Fields"
          onAction={(key) => overrides.add(String(key))}
          className="max-h-80"
        >
          {available.map((field) => (
            <MenuItem key={field.name} id={field.name}>
              {field.label ?? field.name}
            </MenuItem>
          ))}
        </Menu>
      </Popover>
    </MenuTrigger>
  );
}

export function VariantDeviceMetadata(props: VariantProps) {
  return (
    <ProfileForm {...props}>
      <DeviceMetadata />
    </ProfileForm>
  );
}

function withToggleStyle(style: ToggleStyle, icon: LucideIcon = EllipsisVerticalIcon) {
  return function FieldToggleVariant(props: VariantProps) {
    return (
      <ToggleStyleContext value={style}>
        <AdvancedIconContext value={icon}>
          <VariantDeviceMetadata {...props} />
        </AdvancedIconContext>
      </ToggleStyleContext>
    );
  };
}

export const FIELD_TOGGLE_VARIANTS = [
  { name: "Vertical dots", Component: withToggleStyle("kebab-under", EllipsisVerticalIcon) },
];
