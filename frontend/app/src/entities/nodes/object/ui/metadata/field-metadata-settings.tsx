import { Button, Tooltip } from "@infrahub/ui";
import { EllipsisVerticalIcon } from "lucide-react";
import type React from "react";
import {
  Button as AriaButton,
  Disclosure as AriaDisclosure,
  DisclosurePanel as AriaDisclosurePanel,
} from "react-aria-components";
import { useFormContext, useWatch } from "react-hook-form";

import type { FormMetadataValue } from "@/shared/components/form/type";
import { classNames } from "@/shared/utils/common";

import type { Ownership } from "@/entities/nodes/object/domain/model/node-metadata";
import { MetadataFields } from "@/entities/nodes/object/ui/metadata/metadata-fields";
import {
  metadataPathOf,
  useIsMetadataSet,
  useMetadataDisclosure,
} from "@/entities/nodes/object/ui/metadata/use-metadata-disclosure";

const TRIGGER_LABEL = "Advanced settings";
const LOCKED_TOOLTIP = "Can't close while values are set";
const TOOLTIP_DELAY_MS = 1000;

export type TriggerPlacement = "besideField" | "inPoolTabs";

interface FieldMetadataSettingsProps {
  fieldName: string;
  ownership: Ownership | null;
  triggerBesideField?: React.ReactNode;
  children: React.ReactNode;
}

export function FieldMetadataSettings({
  fieldName,
  ownership,
  triggerBesideField,
  children,
}: FieldMetadataSettingsProps) {
  const { getValues, setValue } = useFormContext();
  const metadata: FormMetadataValue = useWatch({ name: metadataPathOf(fieldName) });
  const { isExpanded, onExpandedChange } = useMetadataDisclosure(metadata);

  const setMetadata = (nextMetadata: FormMetadataValue) => {
    setValue(fieldName, { ...getValues(fieldName), metadata: nextMetadata }, { shouldDirty: true });
  };

  return (
    <div className="flow-root">
      <AriaDisclosure
        isExpanded={isExpanded}
        onExpandedChange={onExpandedChange}
        className={classNames(
          "-mx-2 -my-2.5 rounded-xl px-2 py-2.5 transition-colors duration-150 ease-out",
          isExpanded && "bg-content-muted"
        )}
      >
        <FieldWithTriggerBeside trigger={triggerBesideField}>{children}</FieldWithTriggerBeside>
        <AriaDisclosurePanel>
          {isExpanded && (
            <div className="mt-2 border-border border-t pt-1.5">
              <MetadataFields
                variant="row"
                value={metadata}
                onChange={setMetadata}
                ownership={ownership}
              />
            </div>
          )}
        </AriaDisclosurePanel>
      </AriaDisclosure>
    </div>
  );
}

interface FieldWithTriggerBesideProps {
  trigger?: React.ReactNode;
  children: React.ReactNode;
}

function FieldWithTriggerBeside({ trigger, children }: FieldWithTriggerBesideProps) {
  if (!trigger) return children;

  return (
    <div className="relative isolate flex items-end">
      <div className="min-w-0 flex-1">{children}</div>
      {trigger}
    </div>
  );
}

interface FieldMetadataTriggerProps {
  placement: TriggerPlacement;
  fieldName: string;
  fieldLabel: string;
}

export function FieldMetadataTrigger({
  placement,
  fieldName,
  fieldLabel,
}: FieldMetadataTriggerProps) {
  const isLocked = useIsMetadataSet(fieldName);
  const ariaLabel = `${TRIGGER_LABEL} for ${fieldLabel}`;
  const tooltip = isLocked ? LOCKED_TOOLTIP : TRIGGER_LABEL;

  switch (placement) {
    case "besideField":
      return (
        <div className="relative shrink-0">
          <Tooltip message={tooltip} delay={TOOLTIP_DELAY_MS}>
            <AriaButton
              slot="trigger"
              aria-label={ariaLabel}
              className={classNames(
                "peer relative z-1 flex h-10 w-6 items-center justify-center rounded-r-xl text-foreground-muted/80 outline-hidden transition-colors duration-150 ease-out aria-expanded:text-foreground data-hovered:text-foreground data-focus-visible:ring-2 data-focus-visible:ring-ring-halo",
                isLocked ? "cursor-default" : "cursor-pointer"
              )}
            >
              <EllipsisVerticalIcon aria-hidden className="size-4" />
            </AriaButton>
          </Tooltip>
          <span
            aria-hidden
            className={classNames(
              "pointer-events-none absolute right-0 bottom-0 -z-10 h-10 w-9 rounded-r-xl transition-colors duration-150 ease-out peer-aria-expanded:bg-border peer-data-hovered:bg-content-strong",
              !isLocked && "peer-aria-expanded:peer-data-hovered:bg-border-strong"
            )}
          />
        </div>
      );
    case "inPoolTabs":
      return (
        <Tooltip message={tooltip} delay={TOOLTIP_DELAY_MS}>
          <Button
            slot="trigger"
            variant="ghost"
            size="xs"
            shape="square"
            aria-label={ariaLabel}
            className={isLocked ? "cursor-default" : undefined}
          >
            <EllipsisVerticalIcon aria-hidden className="size-4" />
          </Button>
        </Tooltip>
      );
  }
}
