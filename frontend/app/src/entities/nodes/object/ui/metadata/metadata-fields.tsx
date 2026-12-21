import { useAtomValue } from "jotai";

import type {
  FormMetadataValue,
  FormOwnersValue,
  MetadataChoices,
  OwnerChoices,
} from "@/shared/components/form/type";

import type { MetadataNodes } from "@/entities/nodes/object/domain/model/node-metadata";
import {
  LineageTagSelect,
  type LineageTagSelectVariant,
} from "@/entities/nodes/object/ui/metadata/lineage-tag-select";
import { INHERITED_METADATA_CHOICES } from "@/entities/nodes/object/ui/metadata/metadata-choices";
import {
  MetadataList,
  MetadataRow,
  MetadataRowInput,
} from "@/entities/nodes/object/ui/metadata/metadata-list";
import {
  READONLY_REPOSITORY_KIND,
  REPOSITORY_KIND,
} from "@/entities/repository/domain/model/repository";
import { profileSchemasAtom } from "@/entities/schema/stores/schema.atom";

const NO_NODES = { nodes: [], deletedIds: [] };

const KINDS_REFUSED_AS_OWNERS = [REPOSITORY_KIND, READONLY_REPOSITORY_KIND];

const OWNERS_LABEL = "Owners";
const SOURCES_LABEL = "Sources";
const PREFIXED_ROW_LABEL_WIDTH = "w-28";

interface MetadataFieldsProps {
  variant?: LineageTagSelectVariant;
  value: FormMetadataValue;
  onChange: (value: FormMetadataValue) => void;
  metadataChoices?: MetadataChoices;
  labelPrefix?: string;
  autoFocus?: boolean;
}

export function MetadataFields({
  variant = "tags",
  value,
  onChange,
  metadataChoices = INHERITED_METADATA_CHOICES,
  labelPrefix,
  autoFocus,
}: MetadataFieldsProps) {
  const ownersLabel = labelPrefix ? `${labelPrefix} ${OWNERS_LABEL.toLowerCase()}` : OWNERS_LABEL;
  const sourcesLabel = labelPrefix
    ? `${labelPrefix} ${SOURCES_LABEL.toLowerCase()}`
    : SOURCES_LABEL;
  const rowLabelClassName = labelPrefix ? PREFIXED_ROW_LABEL_WIDTH : undefined;

  const ownersInput = (
    <OwnersInput
      variant={variant}
      label={ownersLabel}
      rowLabelClassName={rowLabelClassName}
      value={value.owners}
      choices={metadataChoices.owners}
      onChange={(owners) => onChange({ ...value, owners })}
      autoFocus={autoFocus}
    />
  );
  const sourcesInput = (
    <SourcesInput
      variant={variant}
      label={sourcesLabel}
      rowLabelClassName={rowLabelClassName}
      value={value.sources}
      acceptsProfiles={metadataChoices.acceptsProfileSources}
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
          <MetadataRow label={ownersLabel}>
            <MetadataRowInput>{ownersInput}</MetadataRowInput>
          </MetadataRow>
          <MetadataRow label={sourcesLabel}>
            <MetadataRowInput>{sourcesInput}</MetadataRowInput>
          </MetadataRow>
        </MetadataList>
      );
  }
}

interface OwnersInputProps {
  variant: LineageTagSelectVariant;
  label: string;
  rowLabelClassName?: string;
  value: FormOwnersValue;
  choices: OwnerChoices;
  onChange: (value: FormOwnersValue) => void;
  autoFocus?: boolean;
}

function OwnersInput({
  variant,
  label,
  rowLabelClassName,
  value,
  choices,
  onChange,
  autoFocus,
}: OwnersInputProps) {
  const choiceStatus = value.status === "has-owners" ? null : value.status;

  return (
    <LineageTagSelect
      variant={variant}
      label={label}
      rowLabelClassName={rowLabelClassName}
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
        items: choices.offered.map((id) => ({ id, label: choices.labels[id] })),
        selected: choiceStatus && choices.offered.includes(choiceStatus) ? choiceStatus : null,
        onSelect: (status) => onChange({ status }),
      }}
      placeholder={choiceStatus && choices.labels[choiceStatus]}
      autoFocus={autoFocus}
    />
  );
}

interface SourcesInputProps {
  variant: LineageTagSelectVariant;
  label: string;
  rowLabelClassName?: string;
  value: MetadataNodes;
  acceptsProfiles: boolean;
  onChange: (value: MetadataNodes) => void;
}

function SourcesInput({
  variant,
  label,
  rowLabelClassName,
  value,
  acceptsProfiles,
  onChange,
}: SourcesInputProps) {
  const profileKinds = useAtomValue(profileSchemasAtom).map(({ kind }) => kind);

  return (
    <LineageTagSelect
      variant={variant}
      label={label}
      rowLabelClassName={rowLabelClassName}
      peer="LineageSource"
      itemName="source"
      excludeKinds={acceptsProfiles ? [] : profileKinds}
      value={value}
      onChange={onChange}
      placeholder={<span className="text-foreground-muted">No source</span>}
    />
  );
}
