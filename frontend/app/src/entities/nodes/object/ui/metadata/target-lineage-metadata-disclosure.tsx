import type React from "react";

import { TrayDisclosure } from "@/shared/components/display/tray-disclosure";
import { Link } from "@/shared/components/ui/link";
import { pluralize } from "@/shared/utils/string";

import type { LineageMetadataNodes } from "@/entities/nodes/object/domain/model/node-metadata";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { NodeKindIcon } from "@/entities/nodes/object/ui/metadata/metadata-node-link";
import type {
  TargetLineageMetadataSummary,
  TargetLineageMetadataValue,
} from "@/entities/nodes/object/ui/metadata/target-lineage-metadata-summary";
import { useObjectUrls } from "@/entities/nodes/object/ui/routing/object-urls";

interface TargetPropertyLabels {
  name: string;
  pluralName: string;
  deletedLabel: string;
}

const OWNERS: TargetPropertyLabels = {
  name: "Owner",
  pluralName: "Owners",
  deletedLabel: "deleted owner",
};
const SOURCES: TargetPropertyLabels = {
  name: "Source",
  pluralName: "Sources",
  deletedLabel: "deleted source",
};

interface TargetLineageMetadataDisclosureProps {
  label: React.ReactNode;
  lineage: TargetLineageMetadataSummary;
  /** What the nodes get for their owners when the profile or the template gives none. */
  inheritedOwnersText: string;
}

export function TargetLineageMetadataDisclosure({
  label,
  lineage,
  inheritedOwnersText,
}: TargetLineageMetadataDisclosureProps) {
  const { owners, sources } = lineage;

  return (
    <TrayDisclosure
      trigger={
        <>
          {label}
          <span className="inline-flex flex-wrap items-center gap-x-3 gap-y-0.5">
            <TargetPropertyCount property={OWNERS} value={owners} />
            <span aria-hidden className="-mx-1 h-3 w-px bg-border-strong" />
            <TargetPropertyCount property={SOURCES} value={sources} />
          </span>
        </>
      }
    >
      <dl className="grid grid-cols-1 divide-y divide-border text-sm sm:grid-cols-2 sm:divide-x sm:divide-y-0">
        <TargetPropertyColumn
          property={OWNERS}
          value={owners}
          inheritedText={inheritedOwnersText}
        />
        <TargetPropertyColumn property={SOURCES} value={sources} />
      </dl>
    </TrayDisclosure>
  );
}

const getPropertyName = (property: TargetPropertyLabels, value: TargetLineageMetadataValue) =>
  value.status === "set" && value.count > 1 ? property.pluralName : property.name;

interface TargetPropertyCountProps {
  property: TargetPropertyLabels;
  value: TargetLineageMetadataValue;
}

function TargetPropertyCount({ property, value }: TargetPropertyCountProps) {
  if (value.status === "inherited") {
    return (
      <span className="whitespace-nowrap text-foreground-muted">{property.name} inherited</span>
    );
  }

  return (
    <span className="whitespace-nowrap">
      <span className="text-foreground-muted">{getPropertyName(property, value)}</span>{" "}
      <span className="font-medium text-foreground tabular-nums">
        {value.status === "set" ? value.count : 0}
      </span>
    </span>
  );
}

interface TargetPropertyColumnProps extends TargetPropertyCountProps {
  inheritedText?: string;
}

function TargetPropertyColumn({ property, value, inheritedText }: TargetPropertyColumnProps) {
  return (
    <div className="flex min-w-0 flex-col gap-1 p-3">
      <dt className="text-xs text-foreground-muted">{getPropertyName(property, value)}</dt>
      <dd className="min-w-0">
        <TargetPropertyColumnValue
          property={property}
          value={value}
          inheritedText={inheritedText}
        />
      </dd>
    </div>
  );
}

function TargetPropertyColumnValue({ property, value, inheritedText }: TargetPropertyColumnProps) {
  switch (value.status) {
    case "inherited":
      return <span className="text-foreground-muted">{inheritedText}</span>;
    case "none":
      return "None";
    case "set":
      return <TargetPropertyNodeList nodes={value.nodes} deletedLabel={property.deletedLabel} />;
  }
}

interface TargetPropertyNodeListProps {
  nodes: LineageMetadataNodes;
  deletedLabel: string;
}

/** A name wraps instead of being cut off, because the columns are narrow and the names can be long; a long list scrolls. */
function TargetPropertyNodeList({ nodes, deletedLabel }: TargetPropertyNodeListProps) {
  const objectUrls = useObjectUrls();

  const deletedCount = nodes.deletedIds.length;

  return (
    <ul className="flex max-h-52 min-w-0 flex-col gap-1 overflow-y-auto overscroll-contain">
      {nodes.nodes.map((node) => (
        <li key={node.id} className="flex min-w-0 items-start gap-1.5">
          <span className="flex h-5 shrink-0 items-center">
            <NodeKindIcon node={node} />
          </span>
          <Link to={objectUrls.details(node.__typename, node.id)} className="min-w-0 break-words">
            {getNodeLabel(node)}
          </Link>
        </li>
      ))}
      {deletedCount > 0 && (
        <li className="text-foreground-muted">{pluralize(deletedCount, deletedLabel)}</li>
      )}
    </ul>
  );
}
