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

function useHasOwnLineage(field: DynamicFieldProps) {
  const owners: LineageValue = useWatch({ name: fieldMetaName(field.name, "owners") }) ?? INHERIT;
  const sources: LineageValue = useWatch({ name: fieldMetaName(field.name, "sources") }) ?? INHERIT;
  return owners.state !== "inherit" || sources.state !== "inherit";
}

/** A field that opens onto a slightly darker area holding the field first, then its owners and sources. */
function FieldCard({ field }: { field: DynamicFieldProps }) {
  const hasOwnLineage = useHasOwnLineage(field);
  const [isOpen, setIsOpen] = React.useState(hasOwnLineage);
  const sectionId = React.useId();
  const hasPool = "pool" in field && !!field.pool;

  const toggle = (
    <Tooltip message="Advanced settings">
      <AriaButton
        aria-label={`Advanced settings for ${field.label}`}
        aria-expanded={isOpen}
        aria-controls={sectionId}
        onPress={() => setIsOpen(!isOpen)}
        className={classNames(
          "flex size-10 shrink-0 cursor-pointer items-center justify-center rounded-lg outline-hidden",
          "transition-colors duration-150 ease-out data-hovered:bg-border data-focus-visible:ring-2 data-focus-visible:ring-ring-halo",
          isOpen && "bg-border",
          isOpen || hasOwnLineage ? "text-foreground" : "text-subtle-muted",
          // Inside the pool tabs' frame, on the input's row, in both tabs.
          hasPool && "absolute right-3.25 bottom-3.25"
        )}
      >
        <SlidersHorizontalIcon aria-hidden="true" className="size-4" />
      </AriaButton>
    </Tooltip>
  );

  return (
    // flow-root keeps the shaded area's negative margins from collapsing into the form's spacing.
    <div className="flow-root">
      {/* The padding is always there and only the background changes, so opening never moves the field. */}
      <div
        className={classNames(
          "-mx-2 -my-2.5 rounded-xl px-2 py-2.5 transition-colors duration-150 ease-out",
          isOpen && "bg-content-muted"
        )}
      >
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
          <div
            id={sectionId}
            className="motion-safe:fade-in-0 mt-2 flex flex-col border-border border-t pt-1.5 motion-safe:animate-in motion-safe:duration-150"
          >
            <QuietPicker field={field} kind="owners" />
            <QuietPicker field={field} kind="sources" />
          </div>
        )}
      </div>
    </div>
  );
}

/** A quiet button beside each input turns the field into a card with its owners and sources. */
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
