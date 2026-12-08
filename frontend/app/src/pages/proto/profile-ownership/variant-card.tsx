import { Tooltip } from "@infrahub/ui";
import { SlidersHorizontalIcon } from "lucide-react";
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
export function AdvancedRows({ id, children }: { id: string; children: React.ReactNode }) {
  return (
    <div
      id={id}
      className="motion-safe:fade-in-0 mt-2 flex flex-col border-border border-t pt-1.5 motion-safe:animate-in motion-safe:duration-150"
    >
      {children}
    </div>
  );
}

/** A field that opens onto a slightly darker area holding the field, then its owners and sources; it stays open while any is set. */
export function FieldCard({ field }: { field: DynamicFieldProps }) {
  const { hasOwners, hasSources } = useFieldLineage(field);
  const {
    isOpen,
    isLocked,
    panelId: sectionId,
    toggle: onToggle,
  } = useAdvancedDisclosure(hasOwners || hasSources);
  const hasPool = "pool" in field && !!field.pool;

  const toggle = (
    <AdvancedToggle
      label={field.label ?? field.name}
      isOpen={isOpen}
      isLocked={isLocked}
      controls={sectionId}
      onToggle={onToggle}
      // Inside the pool tabs' frame, on the input's row, in both tabs.
      className={hasPool ? "absolute right-3.25 bottom-3.25" : undefined}
    />
  );

  return (
    <ShadedArea isOpen={isOpen}>
      {hasPool ? (
        <div className="relative [&_[role=tabpanel]]:pr-14">
          <DynamicField {...field} />
          {toggle}
        </div>
      ) : (
        <div className="flex items-end gap-1">
          <div className="min-w-0 flex-1">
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
    </ShadedArea>
  );
}
