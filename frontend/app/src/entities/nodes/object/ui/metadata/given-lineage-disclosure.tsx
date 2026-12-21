import type React from "react";

import { TrayDisclosure } from "@/shared/components/display/tray-disclosure";
import { Link } from "@/shared/components/ui/link";
import { pluralize } from "@/shared/utils/string";

import type { MetadataNodes } from "@/entities/nodes/object/domain/model/node-metadata";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import type { GivenLineage, GivenValue } from "@/entities/nodes/object/ui/metadata/given-value";
import { NodeKindIcon } from "@/entities/nodes/object/ui/metadata/metadata-node-link";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";

interface GivenKind {
  name: string;
  pluralName: string;
  deletedLabel: string;
}

const OWNERS: GivenKind = { name: "Owner", pluralName: "Owners", deletedLabel: "deleted owner" };
const SOURCES: GivenKind = {
  name: "Source",
  pluralName: "Sources",
  deletedLabel: "deleted source",
};

interface GivenLineageDisclosureProps {
  label: React.ReactNode;
  lineage: GivenLineage;
  /** What the nodes get for their owners when the profile or the template gives none. */
  inheritedOwnersText: string;
}

export function GivenLineageDisclosure({
  label,
  lineage,
  inheritedOwnersText,
}: GivenLineageDisclosureProps) {
  const { owners, sources } = lineage;

  return (
    <TrayDisclosure
      trigger={
        <>
          {label}
          <span className="inline-flex flex-wrap items-center gap-x-3 gap-y-0.5">
            <GivenCount kind={OWNERS} value={owners} />
            <span aria-hidden className="-mx-1 h-3 w-px bg-border-strong" />
            <GivenCount kind={SOURCES} value={sources} />
          </span>
        </>
      }
    >
      <dl className="grid grid-cols-1 divide-y divide-border text-sm sm:grid-cols-2 sm:divide-x sm:divide-y-0">
        <GivenColumn kind={OWNERS} value={owners} inheritedText={inheritedOwnersText} />
        <GivenColumn kind={SOURCES} value={sources} />
      </dl>
    </TrayDisclosure>
  );
}

const getKindName = (kind: GivenKind, value: GivenValue) =>
  value.status === "set" && value.count > 1 ? kind.pluralName : kind.name;

interface GivenCountProps {
  kind: GivenKind;
  value: GivenValue;
}

function GivenCount({ kind, value }: GivenCountProps) {
  if (value.status === "inherited") {
    return <span className="whitespace-nowrap text-foreground-muted">{kind.name} inherited</span>;
  }

  return (
    <span className="whitespace-nowrap">
      <span className="text-foreground-muted">{getKindName(kind, value)}</span>{" "}
      <span className="font-medium text-foreground tabular-nums">
        {value.status === "set" ? value.count : 0}
      </span>
    </span>
  );
}

interface GivenColumnProps extends GivenCountProps {
  inheritedText?: string;
}

function GivenColumn({ kind, value, inheritedText }: GivenColumnProps) {
  return (
    <div className="flex min-w-0 flex-col gap-1 p-3">
      <dt className="text-foreground-muted text-xs">{getKindName(kind, value)}</dt>
      <dd className="min-w-0">
        <GivenColumnValue kind={kind} value={value} inheritedText={inheritedText} />
      </dd>
    </div>
  );
}

function GivenColumnValue({ kind, value, inheritedText }: GivenColumnProps) {
  switch (value.status) {
    case "inherited":
      return <span className="text-foreground-muted">{inheritedText}</span>;
    case "none":
      return "None";
    case "set":
      return <GivenNodeList nodes={value.nodes} deletedLabel={kind.deletedLabel} />;
  }
}

interface GivenNodeListProps {
  nodes: MetadataNodes;
  deletedLabel: string;
}

/** A name wraps instead of being cut off, because the columns are narrow and the names can be long; a long list scrolls. */
function GivenNodeList({ nodes, deletedLabel }: GivenNodeListProps) {
  const deletedCount = nodes.deletedIds.length;

  return (
    <ul className="flex max-h-52 min-w-0 flex-col gap-1 overflow-y-auto overscroll-contain">
      {nodes.nodes.map((node) => (
        <li key={node.id} className="flex min-w-0 items-start gap-1.5">
          <span className="flex h-5 shrink-0 items-center">
            <NodeKindIcon node={node} />
          </span>
          <Link to={getObjectDetailsUrl(node.__typename, node.id)} className="min-w-0 break-words">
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
