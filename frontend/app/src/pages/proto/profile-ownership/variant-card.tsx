import { Menu, MenuItem, MenuTrigger, Popover, Tooltip } from "@infrahub/ui";
import {
  ChevronDownIcon,
  EllipsisIcon,
  EllipsisVerticalIcon,
  type LucideIcon,
  SlidersHorizontalIcon,
} from "lucide-react";
import React from "react";
import { Button as AriaButton } from "react-aria-components";
import { useWatch } from "react-hook-form";

import { DynamicField } from "@/shared/components/form/dynamic-form";
import type { DynamicFieldProps } from "@/shared/components/form/type";
import { classNames } from "@/shared/utils/common";

import { fieldMetaName, INHERIT, type LineageValue, QuietPicker } from "./shared";

function useFieldLineage(field: DynamicFieldProps) {
  const owners: LineageValue = useWatch({ name: fieldMetaName(field.name, "owners") }) ?? INHERIT;
  const sources: LineageValue = useWatch({ name: fieldMetaName(field.name, "sources") }) ?? INHERIT;
  return { hasOwners: owners.state !== "inherit", hasSources: sources.state !== "inherit" };
}

export const LOCKED_HINT = "Can't close while values are set";

/** Open while anything is set: setting a value opens it, and it closes only once every value is back to the default. */
export function useAdvancedDisclosure(isSet: boolean) {
  const [isOpen, setIsOpen] = React.useState(isSet);
  if (isSet && !isOpen) setIsOpen(true);
  const panelId = React.useId();

  return {
    isOpen,
    isLocked: isSet,
    panelId,
    toggle: () => {
      if (!isSet) setIsOpen(!isOpen);
    },
  };
}

/** The quiet sliders button that opens a field's advanced settings. */
export function AdvancedToggle({
  label,
  isOpen,
  isLocked,
  controls,
  onToggle,
  className,
}: {
  label: string;
  isOpen: boolean;
  isLocked: boolean;
  controls: string;
  onToggle: () => void;
  className?: string;
}) {
  return (
    <Tooltip message={isLocked ? LOCKED_HINT : "Advanced settings"}>
      <AriaButton
        aria-label={`Advanced settings for ${label}`}
        aria-expanded={isOpen}
        aria-controls={controls}
        aria-disabled={isLocked || undefined}
        onPress={onToggle}
        className={classNames(
          "flex size-10 shrink-0 items-center justify-center rounded-lg outline-hidden",
          "transition-colors duration-150 ease-out data-focus-visible:ring-2 data-focus-visible:ring-ring-halo",
          isLocked ? "cursor-default" : "cursor-pointer data-hovered:bg-border",
          isOpen && "bg-border",
          isOpen ? "text-foreground" : "text-subtle-muted",
          className
        )}
      >
        <SlidersHorizontalIcon aria-hidden="true" className="size-4" />
      </AriaButton>
    </Tooltip>
  );
}

/** A slightly darker area around a field while its advanced settings are open. */
export function ShadedArea({ isOpen, children }: { isOpen: boolean; children: React.ReactNode }) {
  return (
    // flow-root keeps the negative margins from collapsing into the form's spacing.
    <div className="flow-root">
      {/* The padding is always there and only the background changes, so opening never moves the field. */}
      <div
        className={classNames(
          "-mx-2 -my-2.5 rounded-xl px-2 py-2.5 transition-colors duration-150 ease-out",
          isOpen && "bg-content-muted"
        )}
      >
        {children}
      </div>
    </div>
  );
}

/** The rows under a field's input while its advanced settings are open. */
export function AdvancedRows({
  id,
  className,
  children,
}: {
  id: string;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <div
      id={id}
      className={classNames(
        "motion-safe:fade-in-0 mt-2 flex flex-col border-border border-t pt-1.5 motion-safe:animate-in motion-safe:duration-150",
        className
      )}
    >
      {children}
    </div>
  );
}

export type ToggleStyle =
  | "large"
  | "small"
  | "hover"
  | "menu"
  | "link"
  | "global"
  | "word"
  | "under"
  | "tab"
  | "panel"
  | "focus"
  | "none"
  | "inside"
  | "soft"
  | "circle"
  | "slim"
  | "joined"
  | "hairline"
  | "disclosure"
  | "joined-narrow"
  | "joined-tint"
  | "rail"
  | "expand"
  | "switch"
  | "kebab-direct"
  | "kebab-under"
  | DotsShape;

/** The shapes of the ⋯ button that opens a field's menu. */
type DotsShape =
  | "dots-joined"
  | "dots-split"
  | "dots-pill"
  | "dots-kebab"
  | "kebab-joined"
  | "kebab-divider"
  | "kebab-seamless";

type AlignedStyle =
  | "slim"
  | "joined"
  | "hairline"
  | "disclosure"
  | "joined-narrow"
  | "joined-tint"
  | "rail";

/** For the demo only: fields shown without advanced settings, to check the form with and without them side by side. */
const NO_ADVANCED_SETTINGS = new Set(["tags", "member_of_groups"]);

const JOINED_STYLES = new Set<ToggleStyle>([
  "joined",
  "joined-narrow",
  "joined-tint",
  "switch",
  "dots-joined",
]);

type BesideStyle =
  | "large"
  | "small"
  | "hover"
  | "menu"
  | "word"
  | "soft"
  | "circle"
  | "switch"
  | DotsShape
  | AlignedStyle;

/** Where each beside button sits: on a pool field (inside the tab frame), on a plain row, and the room kept for it in the pool tab. */
const BESIDE_POSITION: Record<BesideStyle, { pool: string; row: string; reserve: string }> = {
  large: { pool: "bottom-3.25", row: "", reserve: "[&_[role=tabpanel]]:pr-14" },
  small: { pool: "bottom-5.25", row: "mb-2", reserve: "[&_[role=tabpanel]]:pr-10" },
  hover: { pool: "bottom-5.25", row: "mb-2", reserve: "[&_[role=tabpanel]]:pr-10" },
  menu: { pool: "bottom-5.25", row: "mb-2", reserve: "[&_[role=tabpanel]]:pr-10" },
  word: { pool: "bottom-5.25", row: "mb-2", reserve: "[&_[role=tabpanel]]:pr-26" },
  soft: { pool: "bottom-4.25", row: "mb-1 ml-1", reserve: "[&_[role=tabpanel]]:pr-12" },
  circle: { pool: "bottom-5.25", row: "mb-2 ml-1", reserve: "[&_[role=tabpanel]]:pr-11" },
  slim: { pool: "bottom-3.25", row: "", reserve: "[&_[role=tabpanel]]:pr-10" },
  joined: { pool: "bottom-3.25", row: "-ml-1.25", reserve: "[&_[role=tabpanel]]:pr-11.75" },
  hairline: { pool: "bottom-3.25", row: "ml-0.5", reserve: "[&_[role=tabpanel]]:pr-12" },
  disclosure: { pool: "bottom-3.25", row: "", reserve: "[&_[role=tabpanel]]:pr-14" },
  "joined-narrow": { pool: "bottom-3.25", row: "-ml-1.25", reserve: "[&_[role=tabpanel]]:pr-9.75" },
  "joined-tint": { pool: "bottom-3.25", row: "-ml-1.25", reserve: "[&_[role=tabpanel]]:pr-11.75" },
  rail: { pool: "bottom-3.25", row: "", reserve: "[&_[role=tabpanel]]:pr-10" },
  switch: { pool: "bottom-3.25", row: "-ml-1.25", reserve: "[&_[role=tabpanel]]:pr-14.75" },
  "dots-joined": { pool: "bottom-3.25", row: "-ml-1.25", reserve: "[&_[role=tabpanel]]:pr-11.75" },
  "dots-split": { pool: "bottom-3.25", row: "-ml-0.5", reserve: "[&_[role=tabpanel]]:pr-12.5" },
  "dots-pill": { pool: "bottom-3.25", row: "", reserve: "[&_[role=tabpanel]]:pr-12" },
  "dots-kebab": { pool: "bottom-3.25", row: "", reserve: "[&_[role=tabpanel]]:pr-9" },
  "kebab-joined": { pool: "bottom-3.25", row: "-ml-1.25", reserve: "[&_[role=tabpanel]]:pr-8.75" },
  "kebab-divider": { pool: "bottom-3.25", row: "-ml-1", reserve: "[&_[role=tabpanel]]:pr-9" },
  "kebab-seamless": { pool: "bottom-3.25", row: "-ml-1", reserve: "[&_[role=tabpanel]]:pr-9" },
};

/** Each ⋯ shape: the button's own frame and rounding, and how the input's right corners change to meet it. */
const DOTS_SHAPES: Record<DotsShape, { button: string; input: string; poolInput: string }> = {
  // Attached: square where it meets the input, rounded on the outside.
  "dots-joined": {
    button:
      "-ml-px w-9 rounded-r-xl border border-input-border bg-input data-hovered:bg-content-muted",
    input: "[&_.border-input-border]:rounded-r-none",
    poolInput: "[&_[role=tabpanel]_.border-input-border]:rounded-r-none",
  },
  // Split: a 2px gap and small inner corners, like the two halves of one control.
  "dots-split": {
    button:
      "w-9 rounded-l-sm rounded-r-xl border border-input-border bg-input data-hovered:bg-content-muted",
    input: "[&_.border-input-border]:rounded-r-sm",
    poolInput: "[&_[role=tabpanel]_.border-input-border]:rounded-r-sm",
  },
  // A separate capsule, fully rounded, with the input untouched.
  "dots-pill": {
    button: "w-8 rounded-full border border-input-border bg-input data-hovered:bg-content-muted",
    input: "",
    poolInput: "",
  },
  // Vertical dots with no frame, 20px wide.
  "dots-kebab": {
    button: "w-5 rounded-md data-hovered:bg-border",
    input: "",
    poolInput: "",
  },
  // A 24px end sharing the input's border, with a full-height line where they meet.
  "kebab-joined": {
    button:
      "-ml-px w-6 rounded-r-xl border border-input-border bg-input data-hovered:bg-content-muted",
    input: "[&_.border-input-border]:rounded-r-none",
    poolInput: "[&_[role=tabpanel]_.border-input-border]:rounded-r-none",
  },
  // The input's frame continues around the dots; a short inner line separates them.
  "kebab-divider": {
    button:
      "relative w-6 rounded-r-xl border border-input-border border-l-0 bg-input before:absolute before:top-2.5 before:bottom-2.5 before:left-0 before:w-px before:bg-border data-hovered:bg-content-muted",
    input: "[&_.border-input-border]:rounded-r-none [&_.border-input-border]:border-r-0",
    poolInput:
      "[&_[role=tabpanel]_.border-input-border]:rounded-r-none [&_[role=tabpanel]_.border-input-border]:border-r-0",
  },
  // The input's frame continues around the dots with nothing between them.
  "kebab-seamless": {
    button:
      "w-6 rounded-r-xl border border-input-border border-l-0 bg-input data-hovered:bg-content-muted",
    input: "[&_.border-input-border]:rounded-r-none [&_.border-input-border]:border-r-0",
    poolInput:
      "[&_[role=tabpanel]_.border-input-border]:rounded-r-none [&_[role=tabpanel]_.border-input-border]:border-r-0",
  },
};

/** A ⋯ button, as tall as the input, opening a menu that holds "Advanced settings" and later any other field option. */
function DotsToggle({
  shape,
  label,
  isOpen,
  isLocked,
  onToggle,
  className,
}: FieldToggleProps & { shape: DotsShape }) {
  const Icon =
    shape.startsWith("dots-") && shape !== "dots-kebab" ? EllipsisIcon : EllipsisVerticalIcon;
  return (
    <MenuTrigger>
      <AriaButton
        aria-label={`More options for ${label}`}
        className={classNames(
          "flex h-10 shrink-0 cursor-pointer items-center justify-center outline-hidden transition-colors duration-150 ease-out data-pressed:bg-border data-focus-visible:ring-2 data-focus-visible:ring-ring-halo",
          DOTS_SHAPES[shape].button,
          isOpen ? "text-foreground" : "text-foreground-muted data-hovered:text-foreground",
          className
        )}
      >
        <Icon aria-hidden="true" className="size-4" />
      </AriaButton>
      <Popover placement="bottom end">
        <Menu>
          <MenuItem
            onAction={onToggle}
            isDisabled={isLocked}
            tooltip={isLocked ? LOCKED_HINT : undefined}
          >
            <SlidersHorizontalIcon aria-hidden="true" className="size-3.5" />
            {isOpen ? "Hide advanced settings" : "Advanced settings"}
          </MenuItem>
        </Menu>
      </Popover>
    </MenuTrigger>
  );
}

/** The input-height buttons: each lines up with the input's top and bottom edges. */
const ALIGNED_CLASSES: Record<AlignedStyle, { base: string; closed: string; open: string }> = {
  // A 24px wide column, as tall as the input, with no fill until hovered or open.
  slim: {
    base: "h-10 w-6 rounded-md data-hovered:bg-border",
    closed: "text-subtle-muted data-hovered:text-foreground",
    open: "bg-border text-foreground",
  },
  // A segment joined to the input's right end, sharing its border and background.
  joined: {
    base: "-ml-px h-10 w-9 rounded-r-xl border border-input-border bg-input data-hovered:bg-content-muted",
    closed: "text-foreground-muted data-hovered:text-foreground",
    open: "bg-border text-foreground",
  },
  // A short hairline separates the icon from the input; no fill until hovered or open.
  hairline: {
    base: "relative h-10 w-8 rounded-md pl-1 before:absolute before:top-2.5 before:bottom-2.5 before:left-0 before:w-px before:bg-border data-hovered:bg-border",
    closed: "text-subtle-muted data-hovered:text-foreground",
    open: "bg-border text-foreground",
  },
  // The joined segment, 28px wide.
  "joined-narrow": {
    base: "-ml-px h-10 w-7 rounded-r-xl border border-input-border bg-input data-hovered:bg-content-muted",
    closed: "text-foreground-muted data-hovered:text-foreground",
    open: "bg-border text-foreground",
  },
  // The joined segment with a light grey fill, so it reads as an add-on of the input.
  "joined-tint": {
    base: "-ml-px h-10 w-9 rounded-r-xl border border-input-border bg-content-muted data-hovered:bg-border",
    closed: "text-foreground-muted data-hovered:text-foreground",
    open: "bg-border text-foreground",
  },
  // The slim column; fields without advanced settings keep its room empty so every input ends at the same place.
  rail: {
    base: "h-10 w-6 rounded-md data-hovered:bg-border",
    closed: "text-subtle-muted data-hovered:text-foreground",
    open: "bg-border text-foreground",
  },
  // The icon with a small chevron, which reads as "opens below".
  disclosure: {
    base: "h-10 gap-0.5 rounded-md px-1.5 data-hovered:bg-border",
    closed: "text-subtle-muted data-hovered:text-foreground",
    open: "bg-border text-foreground",
  },
};

function AlignedToggle({
  variant,
  label,
  isOpen,
  isLocked,
  controls,
  onToggle,
  className,
}: FieldToggleProps & { variant: AlignedStyle }) {
  const classes = ALIGNED_CLASSES[variant];
  return (
    <Tooltip message={isLocked ? LOCKED_HINT : "Advanced settings"}>
      <AriaButton
        aria-label={`Advanced settings for ${label}`}
        aria-expanded={isOpen}
        aria-controls={controls}
        aria-disabled={isLocked || undefined}
        onPress={onToggle}
        className={classNames(
          "flex shrink-0 items-center justify-center outline-hidden transition-colors duration-150 ease-out data-focus-visible:ring-2 data-focus-visible:ring-ring-halo",
          classes.base,
          isLocked ? "cursor-default" : "cursor-pointer",
          isOpen ? classes.open : classes.closed,
          className
        )}
      >
        <SlidersHorizontalIcon aria-hidden="true" className="size-3.5" />
        {variant === "disclosure" && (
          <ChevronDownIcon
            aria-hidden="true"
            className={classNames(
              "size-3 transition-transform duration-150 ease-out",
              isOpen && "rotate-180"
            )}
          />
        )}
      </AriaButton>
    </Tooltip>
  );
}

/** Which field button the prototype shows; each version of the form sets it. */
export const ToggleStyleContext = React.createContext<ToggleStyle>("large");

interface FieldToggleProps {
  label: string;
  isOpen: boolean;
  isLocked: boolean;
  controls: string;
  onToggle: () => void;
  className?: string;
}

const smallButton =
  "flex size-6 shrink-0 items-center justify-center rounded-md outline-hidden transition-[color,background-color,opacity] duration-150 ease-out data-focus-visible:ring-2 data-focus-visible:ring-ring-halo";

/** A 24px sliders button, centred on the input; with reveal, it shows only on hover or focus until opened. */
function SmallToggle({
  label,
  isOpen,
  isLocked,
  controls,
  onToggle,
  className,
  reveal = false,
}: FieldToggleProps & { reveal?: false | "hover" | "focus" }) {
  return (
    <Tooltip message={isLocked ? LOCKED_HINT : "Advanced settings"}>
      <AriaButton
        aria-label={`Advanced settings for ${label}`}
        aria-expanded={isOpen}
        aria-controls={controls}
        aria-disabled={isLocked || undefined}
        onPress={onToggle}
        className={classNames(
          smallButton,
          isLocked ? "cursor-default" : "cursor-pointer data-hovered:bg-border",
          isOpen ? "bg-border text-foreground" : "text-subtle-muted data-hovered:text-foreground",
          reveal &&
            !isOpen &&
            "opacity-0 pointer-coarse:opacity-100 group-focus-within/field:opacity-100 group-hover/field:opacity-100",
          className
        )}
      >
        <SlidersHorizontalIcon aria-hidden="true" className="size-3.5" />
      </AriaButton>
    </Tooltip>
  );
}

/** A 24px "more" button whose menu holds the advanced settings, and later any other field option. */
function MenuToggle({ label, isOpen, isLocked, onToggle, className }: FieldToggleProps) {
  return (
    <MenuTrigger>
      <AriaButton
        aria-label={`More options for ${label}`}
        className={classNames(
          smallButton,
          "cursor-pointer data-hovered:bg-border data-pressed:bg-border data-hovered:text-foreground",
          isOpen ? "text-foreground" : "text-subtle-muted",
          className
        )}
      >
        <EllipsisIcon aria-hidden="true" className="size-4" />
      </AriaButton>
      <Popover placement="bottom end">
        <Menu>
          <MenuItem
            onAction={onToggle}
            isDisabled={isLocked}
            tooltip={isLocked ? LOCKED_HINT : undefined}
          >
            <SlidersHorizontalIcon aria-hidden="true" className="size-3.5" />
            {isOpen ? "Hide advanced settings" : "Advanced settings"}
          </MenuItem>
        </Menu>
      </Popover>
    </MenuTrigger>
  );
}

/** A 24px "Advanced" button with the sliders icon, beside the input. */
function WordToggle({ label, isOpen, isLocked, controls, onToggle, className }: FieldToggleProps) {
  return (
    <Tooltip message={isLocked ? LOCKED_HINT : null}>
      <AriaButton
        aria-label={`Advanced settings for ${label}`}
        aria-expanded={isOpen}
        aria-controls={controls}
        aria-disabled={isLocked || undefined}
        onPress={onToggle}
        className={classNames(
          "flex h-6 shrink-0 items-center gap-1 rounded-md px-1.5 text-xs outline-hidden transition-colors duration-150 ease-out data-focus-visible:ring-2 data-focus-visible:ring-ring-halo",
          isLocked
            ? "cursor-default"
            : "cursor-pointer data-hovered:bg-border data-hovered:text-foreground",
          isOpen ? "bg-border text-foreground" : "text-foreground-muted",
          className
        )}
      >
        <SlidersHorizontalIcon aria-hidden="true" className="size-3.5" />
        Advanced
      </AriaButton>
    </Tooltip>
  );
}

/** A 32px square with a light grey fill and a 14px sliders icon. */
function SoftToggle({ label, isOpen, isLocked, controls, onToggle, className }: FieldToggleProps) {
  return (
    <Tooltip message={isLocked ? LOCKED_HINT : "Advanced settings"}>
      <AriaButton
        aria-label={`Advanced settings for ${label}`}
        aria-expanded={isOpen}
        aria-controls={controls}
        aria-disabled={isLocked || undefined}
        onPress={onToggle}
        className={classNames(
          "flex size-8 shrink-0 items-center justify-center rounded-lg outline-hidden transition-colors duration-150 ease-out data-focus-visible:ring-2 data-focus-visible:ring-ring-halo",
          isLocked
            ? "cursor-default"
            : "cursor-pointer data-hovered:bg-border data-hovered:text-foreground",
          isOpen ? "bg-border text-foreground" : "bg-content-muted text-foreground-muted",
          className
        )}
      >
        <SlidersHorizontalIcon aria-hidden="true" className="size-3.5" />
      </AriaButton>
    </Tooltip>
  );
}

/** A 24px outlined circle, the same shape as the sheet's help button. */
function CircleToggle({
  label,
  isOpen,
  isLocked,
  controls,
  onToggle,
  className,
}: FieldToggleProps) {
  return (
    <Tooltip message={isLocked ? LOCKED_HINT : "Advanced settings"}>
      <AriaButton
        aria-label={`Advanced settings for ${label}`}
        aria-expanded={isOpen}
        aria-controls={controls}
        aria-disabled={isLocked || undefined}
        onPress={onToggle}
        className={classNames(
          "flex size-6 shrink-0 items-center justify-center rounded-full border outline-hidden transition-colors duration-150 ease-out data-focus-visible:ring-2 data-focus-visible:ring-ring-halo",
          isLocked
            ? "cursor-default"
            : "cursor-pointer data-hovered:bg-content-muted data-hovered:text-foreground",
          isOpen
            ? "border-foreground-muted bg-border text-foreground"
            : "border-border bg-content text-foreground-muted",
          className
        )}
      >
        <SlidersHorizontalIcon aria-hidden="true" className="size-3" />
      </AriaButton>
    </Tooltip>
  );
}

/** A small on/off switch in a segment joined to the input: on means the field has its own advanced settings open. */
function SwitchToggle({
  label,
  isOpen,
  isLocked,
  controls,
  onToggle,
  className,
}: FieldToggleProps) {
  return (
    <Tooltip message={isLocked ? LOCKED_HINT : "Advanced settings"}>
      <AriaButton
        aria-label={`Advanced settings for ${label}`}
        aria-pressed={isOpen}
        aria-controls={controls}
        aria-disabled={isLocked || undefined}
        onPress={onToggle}
        className={classNames(
          "-ml-px flex h-10 w-12 shrink-0 items-center justify-center rounded-r-xl border border-input-border bg-input outline-hidden transition-colors duration-150 ease-out data-focus-visible:ring-2 data-focus-visible:ring-ring-halo",
          isLocked ? "cursor-default" : "cursor-pointer data-hovered:bg-content-muted",
          className
        )}
      >
        <span
          aria-hidden="true"
          className={classNames(
            "flex h-4 w-7 items-center rounded-full p-0.5 transition-colors duration-150 ease-out",
            isOpen ? "bg-cyan-700" : "bg-border-strong"
          )}
        >
          <span
            className={classNames(
              "size-3 rounded-full bg-white shadow-sm transition-transform duration-150 ease-out",
              isOpen && "translate-x-3"
            )}
          />
        </span>
      </AriaButton>
    </Tooltip>
  );
}

function FieldToggle({ style, ...props }: FieldToggleProps & { style: BesideStyle }) {
  switch (style) {
    case "dots-joined":
    case "dots-split":
    case "dots-pill":
    case "dots-kebab":
    case "kebab-joined":
    case "kebab-divider":
    case "kebab-seamless":
      return <DotsToggle shape={style} {...props} />;
    case "switch":
      return <SwitchToggle {...props} />;
    case "slim":
    case "joined-narrow":
    case "joined-tint":
    case "rail":
    case "joined":
    case "hairline":
    case "disclosure":
      return <AlignedToggle variant={style} {...props} />;
    case "soft":
      return <SoftToggle {...props} />;
    case "circle":
      return <CircleToggle {...props} />;
    case "word":
      return <WordToggle {...props} />;
    case "large":
      return <AdvancedToggle {...props} />;
    case "small":
      return <SmallToggle {...props} />;
    case "hover":
      return <SmallToggle {...props} reveal="hover" />;
    case "menu":
      return <MenuToggle {...props} />;
  }
}

/** A field with its advanced settings, in the way the current version of the form shows them. */
export function FieldCard({ field }: { field: DynamicFieldProps }) {
  const style = React.use(ToggleStyleContext);
  if (NO_ADVANCED_SETTINGS.has(field.name)) return <FieldWithoutAdvancedSettings field={field} />;
  switch (style) {
    case "global":
      return <GlobalFieldCard field={field} />;
    case "link":
      return <LinkFieldCard field={field} />;
    case "under":
      return <UnderFieldCard field={field} />;
    case "tab":
      return <UnderFieldCard field={field} asTab />;
    case "panel":
      return <PanelFieldCard field={field} />;
    case "expand":
      return <ExpandFieldCard field={field} />;
    case "kebab-direct":
      return <KebabFieldCard field={field} />;
    case "kebab-under":
      return <KebabFieldCard field={field} withUnderlay />;
    case "focus":
      return <InsideFieldCard field={field} onlyOnFocus />;
    case "inside":
      return <InsideFieldCard field={field} />;
    case "none":
      return <DynamicField {...field} />;
    default:
      return <ButtonFieldCard field={field} style={style} />;
  }
}

/** A field with no advanced settings: the plain input, which keeps the rail's room empty in the rail version. */
function FieldWithoutAdvancedSettings({ field }: { field: DynamicFieldProps }) {
  const style = React.use(ToggleStyleContext);
  if (style !== "rail") return <DynamicField {...field} />;

  const hasPool = "pool" in field && !!field.pool;
  if (hasPool) {
    return (
      <div className={BESIDE_POSITION.rail.reserve}>
        <DynamicField {...field} />
      </div>
    );
  }
  return (
    <div className="flex items-end gap-1">
      <div className="min-w-0 flex-1">
        <DynamicField {...field} />
      </div>
      <span aria-hidden="true" className="w-6 shrink-0" />
    </div>
  );
}

type AdvancedDisclosure = ReturnType<typeof useAdvancedDisclosure>;

/** Set when one Advanced settings button opens the owners and sources of the device and of every field at once. */
export const GlobalAdvancedContext = React.createContext<AdvancedDisclosure | null>(null);

/** Holds the form-wide advanced settings: open while any value in the form is set. */
export function GlobalAdvancedScope({ children }: { children: React.ReactNode }) {
  const meta: Record<string, Partial<Record<"owners" | "sources", LineageValue>>> | undefined =
    useWatch({ name: "meta" });
  const deviceOwners: LineageValue | undefined = useWatch({ name: "device_owners" });
  const deviceSources: LineageValue | undefined = useWatch({ name: "device_sources" });
  const values = [
    deviceOwners,
    deviceSources,
    ...Object.values(meta ?? {}).flatMap((field) => [field?.owners, field?.sources]),
  ];
  const disclosure = useAdvancedDisclosure(
    values.some((value) => !!value && value.state !== "inherit")
  );

  return <GlobalAdvancedContext value={disclosure}>{children}</GlobalAdvancedContext>;
}

/** No button on the field: its rows show while the form-wide advanced settings are open. */
function GlobalFieldCard({ field }: { field: DynamicFieldProps }) {
  const advanced = React.use(GlobalAdvancedContext);

  return (
    <div className="flex flex-col">
      <DynamicField {...field} />
      {advanced?.isOpen && (
        <div className="motion-safe:fade-in-0 mt-1.5 flex flex-col motion-safe:animate-in motion-safe:duration-150">
          <QuietPicker field={field} kind="owners" />
          <QuietPicker field={field} kind="sources" />
        </div>
      )}
    </div>
  );
}

const linkStyle =
  "-mr-1.5 flex h-5 items-center rounded-md px-1.5 text-xs outline-hidden transition-[color,background-color,opacity] duration-150 ease-out data-focus-visible:ring-2 data-focus-visible:ring-ring-halo";

/** A small "Advanced settings" text link under the input, shown on hover or focus; it takes no room. */
function LinkFieldCard({ field }: { field: DynamicFieldProps }) {
  const { hasOwners, hasSources } = useFieldLineage(field);
  const { isOpen, isLocked, panelId, toggle } = useAdvancedDisclosure(hasOwners || hasSources);
  const label = field.label ?? field.name;

  return (
    <ShadedArea isOpen={isOpen}>
      <div className="group/field relative">
        <DynamicField {...field} />
        {!isOpen && (
          <AriaButton
            aria-label={`Advanced settings for ${label}`}
            aria-expanded={false}
            aria-controls={panelId}
            onPress={toggle}
            className={classNames(
              linkStyle,
              "absolute top-full right-0 cursor-pointer text-foreground-muted opacity-0 pointer-coarse:opacity-100 group-focus-within/field:opacity-100 group-hover/field:opacity-100 data-hovered:bg-border data-hovered:text-foreground"
            )}
          >
            Advanced settings
          </AriaButton>
        )}
      </div>

      {isOpen && (
        <AdvancedRows id={panelId}>
          <QuietPicker field={field} kind="owners" />
          <QuietPicker field={field} kind="sources" />
          <div className="flex justify-end">
            <Tooltip message={isLocked ? LOCKED_HINT : null}>
              <AriaButton
                aria-label={`Hide advanced settings for ${label}`}
                aria-expanded
                aria-controls={panelId}
                aria-disabled={isLocked || undefined}
                onPress={toggle}
                className={classNames(
                  linkStyle,
                  isLocked
                    ? "cursor-default text-subtle-muted"
                    : "cursor-pointer text-foreground-muted data-hovered:bg-border data-hovered:text-foreground"
                )}
              >
                Hide advanced settings
              </AriaButton>
            </Tooltip>
          </div>
        </AdvancedRows>
      )}
    </ShadedArea>
  );
}

/** The fields given their own owners and sources from the Advanced settings area at the top of the form. */
export const FieldOverridesContext = React.createContext<{
  added: string[];
  add: (name: string) => void;
  remove: (name: string) => void;
} | null>(null);

export function FieldOverridesScope({ children }: { children: React.ReactNode }) {
  const [added, setAdded] = React.useState<string[]>([]);
  const value = {
    added,
    add: (name: string) => {
      setAdded((current) => (current.includes(name) ? current : [...current, name]));
      requestAnimationFrame(() =>
        document
          .getElementById(`field-overrides-${name}`)
          ?.scrollIntoView({ block: "center", behavior: "smooth" })
      );
    },
    remove: (name: string) => setAdded((current) => current.filter((n) => n !== name)),
  };
  return <FieldOverridesContext value={value}>{children}</FieldOverridesContext>;
}

/** Nothing on the field until it is added from the Advanced settings area; then its rows show under the input. */
function PanelFieldCard({ field }: { field: DynamicFieldProps }) {
  const { hasOwners, hasSources } = useFieldLineage(field);
  const overrides = React.use(FieldOverridesContext);
  const isSet = hasOwners || hasSources;
  const isShown = isSet || !!overrides?.added.includes(field.name);
  const label = field.label ?? field.name;

  return (
    <div className="flex flex-col">
      <DynamicField {...field} />
      {isShown && (
        <AdvancedRows id={`field-overrides-${field.name}`}>
          <QuietPicker field={field} kind="owners" />
          <QuietPicker field={field} kind="sources" />
          <div className="flex justify-end">
            <Tooltip message={isSet ? LOCKED_HINT : null}>
              <AriaButton
                aria-label={`Remove the advanced settings of ${label}`}
                aria-disabled={isSet || undefined}
                onPress={() => {
                  if (!isSet) overrides?.remove(field.name);
                }}
                className={classNames(
                  linkStyle,
                  isSet
                    ? "cursor-default text-subtle-muted"
                    : "cursor-pointer text-foreground-muted data-hovered:bg-border data-hovered:text-foreground"
                )}
              >
                Remove
              </AriaButton>
            </Tooltip>
          </div>
        </AdvancedRows>
      )}
    </div>
  );
}

const ARROW_TYPES = new Set([
  "Dropdown",
  "enum",
  "select",
  "kind",
  "relationship",
  "relationship-add",
  "relationship-remove",
]);

/** The icon on the advanced settings button; each version of the form picks one. */
export const AdvancedIconContext = React.createContext<LucideIcon>(EllipsisVerticalIcon);

/**
 * A transparent ⋮ beside the input that opens the advanced settings directly; the input itself is untouched.
 * With the underlay, hovering shows a grey shape that starts under the input's right edge, as if the input sat on it.
 */
function KebabFieldCard({
  field,
  withUnderlay = false,
}: {
  field: DynamicFieldProps;
  withUnderlay?: boolean;
}) {
  const { hasOwners, hasSources } = useFieldLineage(field);
  const { isOpen, isLocked, panelId, toggle } = useAdvancedDisclosure(hasOwners || hasSources);
  const hasPool = "pool" in field && !!field.pool;
  const KebabIcon = React.use(AdvancedIconContext);

  const button = (
    <Tooltip message={isLocked ? LOCKED_HINT : "Advanced settings"}>
      <AriaButton
        aria-label={`Advanced settings for ${field.label ?? field.name}`}
        aria-expanded={isOpen}
        aria-controls={panelId}
        aria-disabled={isLocked || undefined}
        onPress={toggle}
        className={classNames(
          "peer relative z-10 flex h-10 shrink-0 items-center justify-center outline-hidden transition-colors duration-150 ease-out data-focus-visible:ring-2 data-focus-visible:ring-ring-halo",
          // With the underlay the button fills the grey you see beside the input, so the icon sits in its middle.
          withUnderlay ? "w-6 rounded-r-xl" : "w-5 rounded-md",
          isLocked ? "cursor-default" : "cursor-pointer",
          isOpen && "text-foreground",
          !isOpen &&
            (withUnderlay
              ? "text-foreground-muted/80 data-hovered:text-foreground"
              : "text-foreground-muted data-hovered:text-foreground"),
          !withUnderlay && !isLocked && "data-hovered:bg-border",
          !withUnderlay && isOpen && "bg-border",
          hasPool && "absolute right-3.25 bottom-3.25"
        )}
      >
        <KebabIcon aria-hidden="true" className="size-4" />
      </AriaButton>
    </Tooltip>
  );

  // 36px wide: the 24px button and 12px under the input's right end.
  const underlay = withUnderlay && (
    <span
      aria-hidden="true"
      className={classNames(
        "pointer-events-none absolute z-0 h-10 w-9 rounded-r-xl transition-colors duration-150 ease-out",
        hasPool ? "right-3.25 bottom-3.25" : "right-0 bottom-0",
        isOpen ? "bg-border" : "bg-transparent peer-data-hovered:bg-border/60",
        isOpen && !isLocked && "peer-data-hovered:bg-border-strong"
      )}
    />
  );

  return (
    <ShadedArea isOpen={isOpen}>
      {hasPool ? (
        <div className="relative [&_[role=tabpanel]]:pr-9 [&_[role=tabpanel]_.border-input-border]:relative [&_[role=tabpanel]_.border-input-border]:z-10">
          <DynamicField {...field} />
          {button}
          {underlay}
        </div>
      ) : (
        <div className={classNames("relative flex items-end", !withUnderlay && "gap-1")}>
          <div className="relative z-10 min-w-0 flex-1">
            <DynamicField {...field} />
          </div>
          {button}
          {underlay}
        </div>
      )}

      {isOpen && (
        <AdvancedRows
          id={panelId}
          className={classNames(
            // Rows span the field's full width, 8px in from the grey area; labels start where the input's text starts.
            withUnderlay &&
              (hasPool
                ? "[&_button]:mx-0 [&_button]:pr-2.25 [&_button]:pl-5.5"
                : "[&_button]:mx-0 [&_button]:px-2.25")
          )}
        >
          <QuietPicker field={field} kind="owners" />
          <QuietPicker field={field} kind="sources" />
        </AdvancedRows>
      )}
    </ShadedArea>
  );
}

/** A chevron segment joined to the input; opening extends the input's own frame down over the owners and sources. */
function ExpandFieldCard({ field }: { field: DynamicFieldProps }) {
  const { hasOwners, hasSources } = useFieldLineage(field);
  const { isOpen, isLocked, panelId, toggle } = useAdvancedDisclosure(hasOwners || hasSources);
  const hasPool = "pool" in field && !!field.pool;
  const label = field.label ?? field.name;

  const segment = (
    <Tooltip message={isLocked ? LOCKED_HINT : "Advanced settings"}>
      <AriaButton
        aria-label={`Advanced settings for ${label}`}
        aria-expanded={isOpen}
        aria-controls={panelId}
        aria-disabled={isLocked || undefined}
        onPress={toggle}
        className={classNames(
          "-ml-px flex h-10 w-9 shrink-0 items-center justify-center border border-input-border bg-input outline-hidden transition-colors duration-150 ease-out data-focus-visible:ring-2 data-focus-visible:ring-ring-halo",
          isOpen && !hasPool ? "rounded-tr-xl" : "rounded-r-xl",
          isOpen ? "text-foreground" : "text-foreground-muted",
          isLocked
            ? "cursor-default"
            : "cursor-pointer data-hovered:bg-content-muted data-hovered:text-foreground",
          hasPool && "absolute right-3.25 bottom-3.25"
        )}
      >
        <ChevronDownIcon
          aria-hidden="true"
          className={classNames(
            "size-4 transition-transform duration-150 ease-out",
            isOpen && "rotate-180"
          )}
        />
      </AriaButton>
    </Tooltip>
  );

  const panel = isOpen && (
    <div
      id={panelId}
      className={classNames(
        "motion-safe:fade-in-0 -mt-px flex flex-col border bg-input px-3 py-1.5 motion-safe:animate-in motion-safe:duration-150",
        hasPool ? "rounded-b-md border-border" : "rounded-b-xl border-input-border"
      )}
    >
      <QuietPicker field={field} kind="owners" />
      <QuietPicker field={field} kind="sources" />
    </div>
  );

  if (hasPool) {
    return (
      <div className="flex flex-col">
        <div
          className={classNames(
            "relative [&_[role=tabpanel]]:pr-11.75 [&_[role=tabpanel]_.border-input-border]:rounded-r-none",
            isOpen && "[&_[role=tabpanel]]:rounded-b-none"
          )}
        >
          <DynamicField {...field} />
          {segment}
        </div>
        {panel}
      </div>
    );
  }

  return (
    <div className="flex flex-col">
      <div className="flex items-end">
        <div
          className={classNames(
            "min-w-0 flex-1 [&_.border-input-border]:rounded-r-none",
            isOpen && "[&_.border-input-border]:rounded-bl-none"
          )}
        >
          <DynamicField {...field} />
        </div>
        {segment}
      </div>
      {panel}
    </div>
  );
}

/** A small sliders icon inside the right end of the input, left of its arrow; optionally only while the field has focus. */
function InsideFieldCard({
  field,
  onlyOnFocus = false,
}: {
  field: DynamicFieldProps;
  onlyOnFocus?: boolean;
}) {
  const hasArrow = ARROW_TYPES.has(field.type);
  const { hasOwners, hasSources } = useFieldLineage(field);
  const { isOpen, isLocked, panelId, toggle } = useAdvancedDisclosure(hasOwners || hasSources);
  const hasPool = "pool" in field && !!field.pool;

  return (
    <ShadedArea isOpen={isOpen}>
      <div className={classNames("group/field relative", !hasArrow && "[&_input]:pr-9")}>
        <DynamicField {...field} />
        <SmallToggle
          label={field.label ?? field.name}
          isOpen={isOpen}
          isLocked={isLocked}
          controls={panelId}
          onToggle={toggle}
          reveal={onlyOnFocus ? "focus" : false}
          // Left of the input's arrow when it has one, on the input's row; inside the pool tab frame.
          className={classNames(
            "absolute",
            hasPool && "right-11.25 bottom-5.25",
            !hasPool && hasArrow && "right-8 bottom-2",
            !hasPool && !hasArrow && "right-2 bottom-2"
          )}
        />
      </div>

      {isOpen && (
        <AdvancedRows id={panelId}>
          <QuietPicker field={field} kind="owners" />
          <QuietPicker field={field} kind="sources" />
        </AdvancedRows>
      )}
    </ShadedArea>
  );
}

/** An always-visible "Advanced settings" control right under the input: a text link, or a small tab hanging from the input. */
function UnderFieldCard({ field, asTab = false }: { field: DynamicFieldProps; asTab?: boolean }) {
  const { hasOwners, hasSources } = useFieldLineage(field);
  const { isOpen, isLocked, panelId, toggle } = useAdvancedDisclosure(hasOwners || hasSources);
  const label = field.label ?? field.name;

  return (
    <ShadedArea isOpen={isOpen}>
      <DynamicField {...field} />
      <div className={classNames("flex justify-end", asTab ? "pr-3" : "mt-1")}>
        <Tooltip message={isLocked ? LOCKED_HINT : null}>
          <AriaButton
            aria-label={`Advanced settings for ${label}`}
            aria-expanded={isOpen}
            aria-controls={panelId}
            aria-disabled={isLocked || undefined}
            onPress={toggle}
            className={classNames(
              "flex items-center gap-1 text-xs outline-hidden transition-colors duration-150 ease-out data-focus-visible:ring-2 data-focus-visible:ring-ring-halo",
              asTab
                ? "-mt-px h-6 rounded-b-md border border-input-border border-t-0 bg-input px-2"
                : "-mr-1.5 h-5 rounded-md px-1.5",
              isLocked ? "cursor-default" : "cursor-pointer data-hovered:text-foreground",
              !isLocked && !asTab && "data-hovered:bg-border",
              !isLocked && asTab && "data-hovered:bg-content-muted",
              isOpen ? "text-foreground" : "text-foreground-muted"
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
      </div>

      {isOpen && (
        <AdvancedRows id={panelId}>
          <QuietPicker field={field} kind="owners" />
          <QuietPicker field={field} kind="sources" />
        </AdvancedRows>
      )}
    </ShadedArea>
  );
}

/** A field that opens onto a slightly darker area holding the field, then its owners and sources; it stays open while any is set. */
function ButtonFieldCard({ field, style }: { field: DynamicFieldProps; style: BesideStyle }) {
  const { hasOwners, hasSources } = useFieldLineage(field);
  const {
    isOpen,
    isLocked,
    panelId: sectionId,
    toggle: onToggle,
  } = useAdvancedDisclosure(hasOwners || hasSources);
  const hasPool = "pool" in field && !!field.pool;

  const toggle = (
    <FieldToggle
      style={style}
      label={field.label ?? field.name}
      isOpen={isOpen}
      isLocked={isLocked}
      controls={sectionId}
      onToggle={onToggle}
      // Inside the pool tabs' frame, on the input's row (centred on it when small), in both tabs.
      className={
        hasPool
          ? classNames("absolute right-3.25", BESIDE_POSITION[style].pool)
          : BESIDE_POSITION[style].row
      }
    />
  );

  return (
    <ShadedArea isOpen={isOpen}>
      <div className="group/field">
        {hasPool ? (
          <div
            className={classNames(
              "relative",
              BESIDE_POSITION[style].reserve,
              JOINED_STYLES.has(style) && "[&_[role=tabpanel]_.border-input-border]:rounded-r-none",
              style in DOTS_SHAPES && DOTS_SHAPES[style as DotsShape].poolInput
            )}
          >
            <DynamicField {...field} />
            {toggle}
          </div>
        ) : (
          <div className="flex items-end gap-1">
            <div
              className={classNames(
                "min-w-0 flex-1",
                JOINED_STYLES.has(style) && "[&_.border-input-border]:rounded-r-none",
                style in DOTS_SHAPES && DOTS_SHAPES[style as DotsShape].input
              )}
            >
              <DynamicField {...field} />
            </div>
            {toggle}
          </div>
        )}

        {isOpen && (
          <AdvancedRows id={sectionId}>
            <QuietPicker field={field} kind="owners" />
            <QuietPicker field={field} kind="sources" />
          </AdvancedRows>
        )}
      </div>
    </ShadedArea>
  );
}
