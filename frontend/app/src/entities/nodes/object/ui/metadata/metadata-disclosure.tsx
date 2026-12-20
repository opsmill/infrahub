import React from "react";
import {
  Disclosure as AriaDisclosure,
  DisclosurePanel as AriaDisclosurePanel,
} from "react-aria-components";

import { FormFieldLabelEndProvider } from "@/shared/components/form/form-field-label-end";
import type { FormMetadataValue } from "@/shared/components/form/type";
import { classNames } from "@/shared/utils/common";

import type { Ownership } from "@/entities/nodes/object/domain/model/node-metadata";
import {
  MetadataChip,
  MetadataDescription,
} from "@/entities/nodes/object/ui/metadata/metadata-chip";
import type { MetadataChoices } from "@/entities/nodes/object/ui/metadata/metadata-choices";
import { MetadataFields } from "@/entities/nodes/object/ui/metadata/metadata-fields";
import type { MetadataChanges } from "@/entities/nodes/object/ui/metadata/use-metadata";

interface MetadataDisclosureProps {
  testId: string;
  label: string;
  metadata: FormMetadataValue | undefined;
  onMetadataChange: (metadata: FormMetadataValue) => void;
  changes: MetadataChanges;
  ownership: Ownership | null;
  metadataChoices: MetadataChoices;
  disabledReason?: string;
  children: React.ReactNode;
}

export function MetadataDisclosure({
  testId,
  label,
  metadata,
  onMetadataChange,
  changes,
  ownership,
  metadataChoices,
  disabledReason,
  children,
}: MetadataDisclosureProps) {
  const descriptionId = React.useId();
  const [isExpanded, setIsExpanded] = React.useState(false);
  const [hasExpanded, setHasExpanded] = React.useState(false);

  const onExpandedChange = (nextIsExpanded: boolean) => {
    if (disabledReason) return;
    setIsExpanded(nextIsExpanded);
    if (nextIsExpanded) setHasExpanded(true);
  };
  if (disabledReason && isExpanded) setIsExpanded(false);

  return (
    <div className="flow-root">
      <AriaDisclosure
        isExpanded={isExpanded}
        onExpandedChange={onExpandedChange}
        className={classNames(
          "-mx-2 -my-2.5 rounded-xl px-2 py-2.5 transition duration-150 ease-out motion-reduce:transition-none",
          isExpanded && "bg-content shadow-card ring-1 ring-border"
        )}
      >
        <FormFieldLabelEndProvider
          end={
            <MetadataChip
              testId={testId}
              descriptionId={descriptionId}
              metadata={metadata}
              ownership={ownership}
              ownerChoices={metadataChoices.owners}
              changes={changes}
              disabledReason={disabledReason}
            />
          }
        >
          {children}
        </FormFieldLabelEndProvider>
        <MetadataDescription
          id={descriptionId}
          label={label}
          metadata={metadata}
          ownership={ownership}
          ownerChoices={metadataChoices.owners}
          changes={changes}
          disabledReason={disabledReason}
        />
        <AriaDisclosurePanel className="disclosure-panel-motion -mx-2 -mb-1 px-2 pb-1">
          {hasExpanded && metadata && (
            <div className="mt-2 border-border border-t pt-1.5">
              <MetadataFields
                variant="row"
                value={metadata}
                onChange={onMetadataChange}
                metadataChoices={metadataChoices}
              />
            </div>
          )}
        </AriaDisclosurePanel>
      </AriaDisclosure>
    </div>
  );
}
