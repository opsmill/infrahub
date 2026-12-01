import { Tooltip } from "@infrahub/ui";
import { SlidersHorizontalIcon } from "lucide-react";
import React from "react";
import { Button as AriaButton } from "react-aria-components";
import { useWatch } from "react-hook-form";

import { DynamicField } from "@/shared/components/form/dynamic-form";
import type { DynamicFieldProps } from "@/shared/components/form/type";
import { Form } from "@/shared/components/ui/form";
import { classNames } from "@/shared/utils/common";

import {
  DeviceLevelFields,
  FormButtons,
  fieldMetaName,
  INHERIT,
  type LineageValue,
  QuietPicker,
  useProfileFields,
  useProfileOwnershipForm,
  type VariantProps,
} from "./shared";

function useFieldLineage(field: DynamicFieldProps) {
  const owners: LineageValue = useWatch({ name: fieldMetaName(field.name, "owners") }) ?? INHERIT;
  const sources: LineageValue = useWatch({ name: fieldMetaName(field.name, "sources") }) ?? INHERIT;
  return { hasOwners: owners.state !== "inherit", hasSources: sources.state !== "inherit" };
}

/** The quiet sliders button that opens a field's advanced settings. */
export function AdvancedToggle({
  label,
  isOpen,
  isSet,
  controls,
  onToggle,
  className,
}: {
  label: string;
  isOpen: boolean;
  isSet: boolean;
  controls: string;
  onToggle: () => void;
  className?: string;
}) {
  return (
    <Tooltip message="Advanced settings">
      <AriaButton
        aria-label={`Advanced settings for ${label}`}
        aria-expanded={isOpen}
        aria-controls={controls}
        onPress={onToggle}
        className={classNames(
          "flex size-10 shrink-0 cursor-pointer items-center justify-center rounded-lg outline-hidden",
          "transition-colors duration-150 ease-out data-hovered:bg-border data-focus-visible:ring-2 data-focus-visible:ring-ring-halo",
          isOpen && "bg-border",
          isOpen || isSet ? "text-foreground" : "text-subtle-muted",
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

/** A field that opens onto a slightly darker area holding the field, then its owners and sources; set ones stay visible when closed. */
export function FieldCard({ field }: { field: DynamicFieldProps }) {
  const { hasOwners, hasSources } = useFieldLineage(field);
  const hasOwnLineage = hasOwners || hasSources;
  const [isOpen, setIsOpen] = React.useState(false);
  const showOwners = isOpen || hasOwners;
  const showSources = isOpen || hasSources;
  const sectionId = React.useId();
  const hasPool = "pool" in field && !!field.pool;

  const toggle = (
    <AdvancedToggle
      label={field.label ?? field.name}
      isOpen={isOpen}
      isSet={hasOwnLineage}
      controls={sectionId}
      onToggle={() => setIsOpen(!isOpen)}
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

      {(showOwners || showSources) && (
        <AdvancedRows id={sectionId}>
          {showOwners && <QuietPicker field={field} kind="owners" />}
          {showSources && <QuietPicker field={field} kind="sources" />}
        </AdvancedRows>
      )}
    </ShadedArea>
  );
}

/** The current form: every profile setting on its own full row. */
export function VariantCard({ onCancel, onSaved }: VariantProps) {
  const form = useProfileOwnershipForm();
  const { settings, values } = useProfileFields();

  return (
    <Form form={form} onSubmit={onSaved}>
      {settings.map((field) => (
        <DynamicField key={field.name} {...field} />
      ))}
      <DeviceLevelFields />

      {values.map((field) => (
        <FieldCard key={field.name} field={field} />
      ))}

      <FormButtons onCancel={onCancel} />
    </Form>
  );
}
