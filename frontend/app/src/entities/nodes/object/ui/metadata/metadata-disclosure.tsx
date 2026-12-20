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
import { MetadataFields } from "@/entities/nodes/object/ui/metadata/metadata-fields";
import type { MetadataChanges } from "@/entities/nodes/object/ui/metadata/use-metadata";

interface MetadataDisclosureProps {
  testId: string;
  label: string;
  metadata: FormMetadataValue | undefined;
  onMetadataChange: (metadata: FormMetadataValue) => void;
  changes: MetadataChanges;
  ownership: Ownership | null;
  canSaveMetadata: boolean;
  children: React.ReactNode;
}

export function MetadataDisclosure({
  testId,
  label,
  metadata,
  onMetadataChange,
  changes,
  ownership,
  canSaveMetadata,
  children,
}: MetadataDisclosureProps) {
  const descriptionId = React.useId();
  const [isExpanded, setIsExpanded] = React.useState(false);
  const [hasExpanded, setHasExpanded] = React.useState(false);

  const onExpandedChange = (nextIsExpanded: boolean) => {
    setIsExpanded(nextIsExpanded);
    if (nextIsExpanded) setHasExpanded(true);
  };
  const isOpen = isExpanded && canSaveMetadata;

  return (
    <div className="flow-root">
      <AriaDisclosure
        isExpanded={isOpen}
        onExpandedChange={onExpandedChange}
        className={classNames(
          "-mx-2 -my-2.5 rounded-xl px-2 py-2.5 transition duration-150 ease-out motion-reduce:transition-none",
          isOpen && "bg-content shadow-card ring-1 ring-border"
        )}
      >
        <FormFieldLabelEndProvider
          end={
            canSaveMetadata && (
              <MetadataChip
                testId={testId}
                descriptionId={descriptionId}
                metadata={metadata}
                ownership={ownership}
                changes={changes}
              />
            )
          }
        >
          {children}
        </FormFieldLabelEndProvider>
        {canSaveMetadata && (
          <MetadataDescription
            id={descriptionId}
            label={label}
            metadata={metadata}
            ownership={ownership}
            changes={changes}
          />
        )}
        <AriaDisclosurePanel className="disclosure-panel-motion -mx-2 -mb-1 px-2 pb-1">
          {hasExpanded && metadata && (
            <div className="mt-2 border-border border-t pt-1.5">
              <MetadataFields variant="row" value={metadata} onChange={onMetadataChange} />
            </div>
          )}
        </AriaDisclosurePanel>
      </AriaDisclosure>
    </div>
  );
}
