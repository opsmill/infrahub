import React from "react";
import {
  Disclosure as AriaDisclosure,
  DisclosurePanel as AriaDisclosurePanel,
} from "react-aria-components";

import { Separator } from "@/shared/components/aria/separator";
import { classNames } from "@/shared/utils/common";
import { pluralize } from "@/shared/utils/string";

import { getLineageMetadataNodeCount } from "@/entities/nodes/object/domain/rules/get-lineage-metadata-node-count";
import type { OwnersSummary } from "@/entities/nodes/object/ui/metadata/lineage-metadata-summary";
import {
  MetadataDisclosureContext,
  type MetadataDisclosureValue,
} from "@/entities/nodes/object/ui/metadata/metadata-disclosure-context";
import type { MetadataDisclosureScope } from "@/entities/nodes/object/ui/metadata/metadata-disclosure-scope";

interface MetadataDisclosureProps extends Omit<MetadataDisclosureValue, "descriptionId"> {
  children: React.ReactNode;
}

export function MetadataDisclosure({
  label,
  scopes,
  disabledReason,
  children,
}: MetadataDisclosureProps) {
  const descriptionId = React.useId();
  const [isExpanded, setIsExpanded] = React.useState(false);
  const [hasExpanded, setHasExpanded] = React.useState(false);
  const editedScopes = scopes.filter(({ inputs }) => inputs);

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
        <MetadataDisclosureContext value={{ descriptionId, label, scopes, disabledReason }}>
          {children}
        </MetadataDisclosureContext>
        <MetadataDescription
          id={descriptionId}
          label={label}
          scopes={scopes}
          disabledReason={disabledReason}
        />
        <AriaDisclosurePanel className="disclosure-panel-motion -mx-2 -mb-1 px-2 pb-1">
          {hasExpanded && editedScopes.length > 0 && (
            <div className="mt-2 border-border border-t pt-1.5">
              {editedScopes.map(({ id, inputs }, index) => (
                <React.Fragment key={id}>
                  {index > 0 && <Separator className="my-1.5 bg-border" />}
                  {inputs}
                </React.Fragment>
              ))}
            </div>
          )}
        </AriaDisclosurePanel>
      </AriaDisclosure>
    </div>
  );
}

interface MetadataDescriptionProps {
  id: string;
  label: string;
  scopes: Array<MetadataDisclosureScope>;
  disabledReason?: string;
}

function MetadataDescription({ id, label, scopes, disabledReason }: MetadataDescriptionProps) {
  return (
    <span id={id} className="sr-only">
      {[describe({ label, scopes }), disabledReason].filter(Boolean).join(". ")}
    </span>
  );
}

interface DescribeParams {
  label: string;
  scopes: Array<MetadataDisclosureScope>;
}

function describe({ label, scopes }: DescribeParams) {
  if (scopes.every(({ labelPrefix }) => !labelPrefix)) {
    return `${label}: ${scopes.map(describeScope).join("; ")}`;
  }

  return [label, ...scopes.map((scope) => `${scope.labelPrefix}: ${describeScope(scope)}`)].join(
    ". "
  );
}

function describeScope({ owners, sources, changes }: MetadataDisclosureScope) {
  const parts = [ownersDescription(owners)];
  if (sources.status === "set") {
    const sourceCount = getLineageMetadataNodeCount(sources.sources);
    if (sourceCount > 0) parts.push(pluralize(sourceCount, "source"));
    else if (changes.sources) parts.push("no source");
  }
  if (changes.owners || changes.sources) parts.push("changed");
  return parts.join(", ");
}

function ownersDescription(owners: OwnersSummary) {
  switch (owners.status) {
    case "unchanged":
      return "owners left unchanged";
    case "none":
      return owners.description;
    case "own":
      return pluralize(getLineageMetadataNodeCount(owners.owners), "owner");
    case "own-no-owner":
      return "no owner";
    case "inherited":
      if (owners.ownership.status === "no-owner") return "no owner, inherited";
      return pluralize(getLineageMetadataNodeCount(owners.ownership.owners), "inherited owner");
  }
}
