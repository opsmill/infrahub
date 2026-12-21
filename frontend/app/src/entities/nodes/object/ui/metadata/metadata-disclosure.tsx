import React from "react";
import {
  Disclosure as AriaDisclosure,
  DisclosurePanel as AriaDisclosurePanel,
} from "react-aria-components";

import { Separator } from "@/shared/components/aria/separator";
import { FormFieldLabelEndProvider } from "@/shared/components/form/form-field-label-end";
import { classNames } from "@/shared/utils/common";

import {
  MetadataChip,
  MetadataDescription,
} from "@/entities/nodes/object/ui/metadata/metadata-chip";
import { MetadataFields } from "@/entities/nodes/object/ui/metadata/metadata-fields";
import type { MetadataGroup } from "@/entities/nodes/object/ui/metadata/metadata-group";

interface MetadataDisclosureProps {
  testId: string;
  label: string;
  groups: Array<MetadataGroup>;
  disabledReason?: string;
  children: React.ReactNode;
}

export function MetadataDisclosure({
  testId,
  label,
  groups,
  disabledReason,
  children,
}: MetadataDisclosureProps) {
  const descriptionId = React.useId();
  const [isExpanded, setIsExpanded] = React.useState(false);
  const [hasExpanded, setHasExpanded] = React.useState(false);
  const editedGroups = groups.flatMap((group) =>
    group.metadata ? [{ ...group, metadata: group.metadata }] : []
  );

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
              groups={groups}
              disabledReason={disabledReason}
            />
          }
        >
          {children}
        </FormFieldLabelEndProvider>
        <MetadataDescription
          id={descriptionId}
          label={label}
          groups={groups}
          disabledReason={disabledReason}
        />
        <AriaDisclosurePanel className="disclosure-panel-motion -mx-2 -mb-1 px-2 pb-1">
          {hasExpanded && editedGroups.length > 0 && (
            <div className="mt-2 border-border border-t pt-1.5">
              {editedGroups.map(
                ({ id, labelPrefix, metadata, onMetadataChange, metadataChoices }, index) => (
                  <React.Fragment key={id}>
                    {index > 0 && <Separator className="my-1.5 bg-border" />}
                    <MetadataFields
                      variant="row"
                      value={metadata}
                      onChange={onMetadataChange}
                      metadataChoices={metadataChoices}
                      labelPrefix={labelPrefix}
                    />
                  </React.Fragment>
                )
              )}
            </div>
          )}
        </AriaDisclosurePanel>
      </AriaDisclosure>
    </div>
  );
}
