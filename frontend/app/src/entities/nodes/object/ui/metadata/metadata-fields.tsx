import type { FormMetadataValue, FormOwnersValue } from "@/shared/components/form/type";

import type { MetadataNodes } from "@/entities/nodes/object/domain/model/node-metadata";
import {
  LineageTagSelect,
  type LineageTagSelectVariant,
} from "@/entities/nodes/object/ui/metadata/lineage-tag-select";
import {
  MetadataList,
  MetadataRow,
  MetadataRowInput,
} from "@/entities/nodes/object/ui/metadata/metadata-list";
import {
  READONLY_REPOSITORY_KIND,
  REPOSITORY_KIND,
} from "@/entities/repository/domain/model/repository";

const OWNER_CHOICES: Array<{ id: "not-set" | "no-owner"; label: string }> = [
  { id: "not-set", label: "Inherited from the object" },
  { id: "no-owner", label: "No owner" },
];

const NO_NODES = { nodes: [], deletedIds: [] };

const KINDS_REFUSED_AS_OWNERS = [REPOSITORY_KIND, READONLY_REPOSITORY_KIND];

interface MetadataFieldsProps {
  variant?: LineageTagSelectVariant;
  value: FormMetadataValue;
  onChange: (value: FormMetadataValue) => void;
  autoFocus?: boolean;
}

export function MetadataFields({
  variant = "tags",
  value,
  onChange,
  autoFocus,
}: MetadataFieldsProps) {
  const ownersInput = (
    <OwnersInput
      variant={variant}
      value={value.owners}
      onChange={(owners) => onChange({ ...value, owners })}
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
  autoFocus?: boolean;
}

function OwnersInput({ variant, value, onChange, autoFocus }: OwnersInputProps) {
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
      placeholder={OWNER_CHOICES.find(({ id }) => id === value.status)?.label}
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
