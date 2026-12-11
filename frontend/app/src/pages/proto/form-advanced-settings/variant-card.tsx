import { Tooltip } from "@infrahub/ui";
import { EllipsisVerticalIcon } from "lucide-react";
import React from "react";
import { Button as AriaButton } from "react-aria-components";
import { useWatch } from "react-hook-form";

import { DynamicField } from "@/shared/components/form/dynamic-form";
import type { DynamicFieldProps } from "@/shared/components/form/type";
import { classNames } from "@/shared/utils/common";

import {
  FIELD_STATES,
  FormKindContext,
  fieldMetaName,
  type LineageKind,
  type LineageValue,
  QuietPicker,
  QuietRow,
  type StateOption,
  TEMPLATE_KIND,
  useIsObjectForm,
} from "./shared";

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

/** True once any owners or sources of the field are set: the target's, or on a profile or template, its own value's. */
function useHasFieldLineage(field: DynamicFieldProps) {
  const meta: Partial<Record<string, LineageValue>> | undefined = useWatch({
    name: `meta.${field.name}`,
  });
  return Object.values(meta ?? {}).some((value) => !!value && value.state !== "inherit");
}

/** Lifts only the input's frame above the grey shape, one level, so the field's dropdown (level 10) still covers the fields below. */
const INPUT_ABOVE_SHAPE =
  "[&_.min-h-10.border-input-border]:relative [&_.min-h-10.border-input-border]:z-1";

/** A slightly darker area around a field while its advanced settings are open; the padding never changes, so nothing moves. */
function ShadedArea({ isOpen, children }: { isOpen: boolean; children: React.ReactNode }) {
  return (
    // flow-root keeps the negative margins from collapsing into the form's spacing.
    <div className="flow-root">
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

/** The ⋮ beside the input; hovering or opening shows a grey shape that starts 12px under the input, which sits on top of it. */
function AdvancedButton({
  label,
  isOpen,
  isLocked,
  panelId,
  onToggle,
  className,
}: {
  label: string;
  isOpen: boolean;
  isLocked: boolean;
  panelId: string;
  onToggle: () => void;
  className: string;
}) {
  return (
    <div className={classNames("shrink-0", className)}>
      <Tooltip message={isLocked ? LOCKED_HINT : "Advanced settings"}>
        <AriaButton
          aria-label={`Advanced settings for ${label}`}
          aria-expanded={isOpen}
          aria-controls={panelId}
          aria-disabled={isLocked || undefined}
          onPress={onToggle}
          className={classNames(
            "peer relative z-1 flex h-10 w-6 items-center justify-center rounded-r-xl outline-hidden data-focus-visible:ring-2 data-focus-visible:ring-ring-halo",
            isLocked ? "cursor-default" : "cursor-pointer",
            isOpen ? "text-foreground" : "text-foreground-muted/80 data-hovered:text-foreground"
          )}
        >
          <EllipsisVerticalIcon aria-hidden="true" className="size-4" />
        </AriaButton>
      </Tooltip>
      <span
        aria-hidden="true"
        className={classNames(
          "pointer-events-none absolute inset-y-0 right-0 w-9 rounded-r-xl transition-colors duration-150 ease-out",
          isOpen ? "bg-border" : "peer-data-hovered:bg-border/60",
          isOpen && !isLocked && "peer-data-hovered:bg-border-strong"
        )}
      />
    </div>
  );
}

/** A field with its ⋮; opening shades the field and lists its owners and sources under the input. */
export function FieldCard({ field }: { field: DynamicFieldProps }) {
  const isSet = useHasFieldLineage(field);
  const { isOpen, isLocked, panelId, toggle } = useAdvancedDisclosure(isSet);
  const hasPool = "pool" in field && !!field.pool;
  // Row labels start where the input's text starts: 9px in, or inside the pool tab frame.
  const rowSpacing = hasPool ? "pl-5.5 pr-2.25" : "px-2.25";

  return (
    <ShadedArea isOpen={isOpen}>
      <div
        className={classNames(
          "relative flex items-end",
          INPUT_ABOVE_SHAPE,
          hasPool && "[&_[role=tabpanel]]:pr-9"
        )}
      >
        <div className="min-w-0 flex-1">
          <DynamicField {...field} />
        </div>
        <AdvancedButton
          label={field.label ?? field.name}
          isOpen={isOpen}
          isLocked={isLocked}
          panelId={panelId}
          onToggle={toggle}
          // On a pool field the ⋮ sits inside the tab frame, on the picker's row.
          className={hasPool ? "absolute right-3.25 bottom-3.25" : "relative"}
        />
      </div>

      {isOpen && (
        <div
          id={panelId}
          className="motion-safe:fade-in-0 mt-2 flex flex-col border-border border-t pt-1.5 motion-safe:animate-in motion-safe:duration-150"
        >
          <FieldLineageRows field={field} spacing={rowSpacing} />
        </div>
      )}
    </ShadedArea>
  );
}

const KINDS = ["owners", "sources"] as const;

/**
 * The owners and sources rows of an open field. On a profile or template there are two groups: the value's own,
 * then, under a divider, the ones the field gives to its target object.
 */
function FieldLineageRows({ field, spacing }: { field: DynamicFieldProps; spacing: string }) {
  const isObjectForm = useIsObjectForm();
  const subject = React.use(FormKindContext) === TEMPLATE_KIND ? "Template" : "Profile";

  if (isObjectForm) {
    return KINDS.map((kind) => (
      <QuietPicker key={kind} field={field} kind={kind} spacing={spacing} />
    ));
  }

  const ownStates: Record<LineageKind, StateOption[]> = {
    owners: [
      { id: "inherit", label: `Same owner as ${subject.toLowerCase()}` },
      { id: "none", label: "No owner" },
    ],
    sources: [
      { id: "inherit", label: `Same source as ${subject.toLowerCase()}` },
      { id: "none", label: "No source" },
    ],
  };

  return (
    <>
      {KINDS.map((kind) => (
        <QuietRow
          key={`own-${kind}`}
          name={`meta.${field.name}.own_${kind}`}
          kind={kind}
          label={`${subject} ${kind}`}
          ariaLabel={`${field.label} ${subject.toLowerCase()} ${kind}`}
          stateOptions={ownStates[kind]}
          labelClassName="w-28"
          spacing={spacing}
        />
      ))}
      <hr className="my-1.5 border-border border-t" />
      {KINDS.map((kind) => (
        <QuietRow
          key={`target-${kind}`}
          name={fieldMetaName(field.name, kind)}
          kind={kind}
          label={`Target ${kind}`}
          ariaLabel={`${field.label} target ${kind}`}
          stateOptions={FIELD_STATES[kind]}
          labelClassName="w-28"
          spacing={spacing}
        />
      ))}
    </>
  );
}
