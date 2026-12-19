import type { FormMetadataValue, FormOwnersValue } from "@/shared/components/form/type";
import { classNames } from "@/shared/utils/common";

import type {
  MetadataNodes,
  Ownership,
  OwnershipOrigin,
} from "@/entities/nodes/object/domain/model/node-metadata";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import {
  LineageTagSelect,
  type LineageTagSelectVariant,
} from "@/entities/nodes/object/ui/metadata/lineage-tag-select";
import {
  MetadataList,
  MetadataRow,
  MetadataRowInput,
} from "@/entities/nodes/object/ui/metadata/metadata-list";
import { NodeKindIcon } from "@/entities/nodes/object/ui/metadata/metadata-node-link";
import {
  READONLY_REPOSITORY_KIND,
  REPOSITORY_KIND,
} from "@/entities/repository/domain/model/repository";

const OWNER_CHOICES: Array<{ id: "not-set" | "no-owner"; label: string }> = [
  { id: "not-set", label: "Inherited owners" },
  { id: "no-owner", label: "No owner" },
];

const NO_NODES = { nodes: [], deletedIds: [] };

const KINDS_REFUSED_AS_OWNERS = [REPOSITORY_KIND, READONLY_REPOSITORY_KIND];

interface MetadataFieldsProps {
  variant?: LineageTagSelectVariant;
  value: FormMetadataValue;
  onChange: (value: FormMetadataValue) => void;
  ownership: Ownership | null;
  autoFocus?: boolean;
}

export function MetadataFields({
  variant = "tags",
  value,
  onChange,
  ownership,
  autoFocus,
}: MetadataFieldsProps) {
  const ownersInput = (
    <OwnersInput
      variant={variant}
      value={value.owners}
      onChange={(owners) => onChange({ ...value, owners })}
      ownership={ownership}
      autoFocus={autoFocus}
    />
  );
  const sourcesInput = (
    <SourcesInput
      variant={variant}
      value={value.sources}
      onChange={(sources) => onChange({ ...value, sources })}
    />
  );

  switch (variant) {
    case "row":
      return (
        <div className="-mx-1 flex flex-col">
          {ownersInput}
          {sourcesInput}
        </div>
      );
    case "tags":
      return (
        <MetadataList>
          <MetadataRow label="Owners">
            <MetadataRowInput>{ownersInput}</MetadataRowInput>
          </MetadataRow>
          <MetadataRow label="Sources">
            <MetadataRowInput>{sourcesInput}</MetadataRowInput>
          </MetadataRow>
        </MetadataList>
      );
  }
}

interface OwnersInputProps {
  variant: LineageTagSelectVariant;
  value: FormOwnersValue;
  onChange: (value: FormOwnersValue) => void;
  ownership: Ownership | null;
  autoFocus?: boolean;
}

function OwnersInput({ variant, value, onChange, ownership, autoFocus }: OwnersInputProps) {
  return (
    <LineageTagSelect
      variant={variant}
      label="Owners"
      peer="LineageOwner"
      itemName="owner"
      excludeKinds={KINDS_REFUSED_AS_OWNERS}
      value={value.status === "has-owners" ? value.owners : NO_NODES}
      onChange={(nodes) =>
        onChange(
          nodes.nodes.length + nodes.deletedIds.length > 0
            ? { status: "has-owners", owners: nodes }
            : { status: "not-set" }
        )
      }
      choices={{
        items: OWNER_CHOICES,
        selected: value.status === "has-owners" ? null : value.status,
        onSelect: (status) => onChange({ status }),
      }}
      placeholder={<OwnersStatus variant={variant} owners={value} ownership={ownership} />}
      autoFocus={autoFocus}
    />
  );
}

interface SourcesInputProps {
  variant: LineageTagSelectVariant;
  value: MetadataNodes;
  onChange: (value: MetadataNodes) => void;
}

function SourcesInput({ variant, value, onChange }: SourcesInputProps) {
  return (
    <LineageTagSelect
      variant={variant}
      label="Sources"
      peer="LineageSource"
      itemName="source"
      value={value}
      onChange={onChange}
      placeholder={<span className="text-foreground-muted">No source</span>}
    />
  );
}

interface OwnersStatusProps {
  variant: LineageTagSelectVariant;
  owners: FormOwnersValue;
  ownership: Ownership | null;
}

function OwnersStatus({ variant, owners, ownership }: OwnersStatusProps) {
  if (owners.status === "no-owner") return "No owner";

  if (!ownership || ownership.status === "not-set" || ownership.origin.from === "self") {
    return "Inherited owners";
  }

  return (
    <span
      className={classNames("flex flex-col gap-1", variant === "row" ? "items-start" : "items-end")}
    >
      <span>Inherited owners</span>
      <span className="text-foreground-muted">
        <InheritedFrom origin={ownership.origin} />
      </span>
      {ownership.status === "has-owners" ? (
        <span
          className={classNames(
            "flex flex-wrap gap-x-3 gap-y-1 text-foreground-muted",
            variant === "row" ? "justify-start" : "justify-end"
          )}
        >
          {ownership.owners.nodes.map((node) => (
            <span key={node.id} className="inline-flex items-center gap-1.5">
              <NodeKindIcon node={node} />
              {getNodeLabel(node)}
            </span>
          ))}
        </span>
      ) : (
        <span className="text-foreground-muted">No owner</span>
      )}
    </span>
  );
}

function InheritedFrom({ origin }: { origin: OwnershipOrigin }) {
  switch (origin.from) {
    case "self":
      return null;
    case "object":
      return "From the object";
    default:
      if (!origin.node) return `From a deleted ${origin.from}`;
      if (origin.from === "parent") return `From parent ${getNodeLabel(origin.node)}`;
      return `From ${getNodeLabel(origin.node)}`;
  }
}
