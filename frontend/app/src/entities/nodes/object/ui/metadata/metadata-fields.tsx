import { useAtomValue } from "jotai";
import type React from "react";

import { UNCHANGED_BULK_METADATA } from "@/shared/components/form/constants";
import type {
  BulkEdit,
  FormBulkMetadataValue,
  FormMetadataValue,
  FormOwnersValue,
  MetadataChoices,
  OwnerChoiceId,
  OwnerChoices,
} from "@/shared/components/form/type";

import type { MetadataNodes } from "@/entities/nodes/object/domain/model/node-metadata";
import {
  type LineageChoices,
  LineageTagSelect,
  type LineageTagSelectVariant,
} from "@/entities/nodes/object/ui/metadata/lineage-tag-select";
import {
  INHERITED_METADATA_CHOICES,
  LEAVE_UNCHANGED_LABEL,
  NO_SOURCE_LABEL,
} from "@/entities/nodes/object/ui/metadata/metadata-choices";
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

const NO_NODES: MetadataNodes = { nodes: [], deletedIds: [] };

const KINDS_REFUSED_AS_OWNERS = [REPOSITORY_KIND, READONLY_REPOSITORY_KIND];

const OWNERS_LABEL = "Owners";
const SOURCES_LABEL = "Sources";
const PREFIXED_ROW_LABEL_WIDTH = "w-28";

const LEAVE_UNCHANGED = "leave-unchanged";
const NO_SOURCE = "no-source";

type BulkOwnerChoiceId = typeof LEAVE_UNCHANGED | OwnerChoiceId;
type BulkSourceChoiceId = typeof LEAVE_UNCHANGED | typeof NO_SOURCE;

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
  const labels = metadataLabels(labelPrefix);

  return (
    <MetadataInputs
      variant={variant}
      labels={labels}
      owners={
        <OwnersInput
          variant={variant}
          label={labels.owners}
          rowLabelClassName={labels.rowClassName}
          value={value.owners}
          choices={metadataChoices.owners}
          onChange={(owners) => onChange({ ...value, owners })}
          autoFocus={autoFocus}
        />
      }
      sources={
        <SourcesSelect
          variant={variant}
          label={labels.sources}
          rowLabelClassName={labels.rowClassName}
          value={value.sources}
          acceptsProfiles={metadataChoices.acceptsProfileSources}
          onChange={(sources) => onChange({ ...value, sources })}
          placeholder={<span className="text-foreground-muted">{NO_SOURCE_LABEL}</span>}
        />
      }
    />
  );
}

interface BulkMetadataFieldsProps {
  value: FormBulkMetadataValue;
  onChange: (value: FormBulkMetadataValue) => void;
  metadataChoices: MetadataChoices;
  labelPrefix?: string;
}

export function BulkMetadataFields({
  value,
  onChange,
  metadataChoices,
  labelPrefix,
}: BulkMetadataFieldsProps) {
  const labels = metadataLabels(labelPrefix);

  return (
    <MetadataInputs
      variant="row"
      labels={labels}
      owners={
        <BulkOwnersInput
          label={labels.owners}
          rowLabelClassName={labels.rowClassName}
          value={value.owners}
          choices={metadataChoices.owners}
          onChange={(owners) => onChange({ ...value, owners })}
        />
      }
      sources={
        <BulkSourcesInput
          label={labels.sources}
          rowLabelClassName={labels.rowClassName}
          value={value.sources}
          acceptsProfiles={metadataChoices.acceptsProfileSources}
          onChange={(sources) => onChange({ ...value, sources })}
        />
      }
    />
  );
}

interface MetadataLabels {
  owners: string;
  sources: string;
  rowClassName?: string;
}

function metadataLabels(labelPrefix: string | undefined): MetadataLabels {
  if (!labelPrefix) return { owners: OWNERS_LABEL, sources: SOURCES_LABEL };

  return {
    owners: `${labelPrefix} ${OWNERS_LABEL.toLowerCase()}`,
    sources: `${labelPrefix} ${SOURCES_LABEL.toLowerCase()}`,
    rowClassName: PREFIXED_ROW_LABEL_WIDTH,
  };
}

interface MetadataInputsProps {
  variant: LineageTagSelectVariant;
  labels: MetadataLabels;
  owners: React.ReactNode;
  sources: React.ReactNode;
}

function MetadataInputs({ variant, labels, owners, sources }: MetadataInputsProps) {
  switch (variant) {
    case "row":
      return (
        <div className="-mx-1 flex flex-col">
          {owners}
          {sources}
        </div>
      );
    case "tags":
      return (
        <MetadataList>
          <MetadataRow label={labels.owners}>
            <MetadataRowInput>{owners}</MetadataRowInput>
          </MetadataRow>
          <MetadataRow label={labels.sources}>
            <MetadataRowInput>{sources}</MetadataRowInput>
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

function OwnersInput({ value, choices, onChange, ...selectProps }: OwnersInputProps) {
  const choiceStatus = value.status === "has-owners" ? null : value.status;

  return (
    <OwnersSelect
      {...selectProps}
      value={value.status === "has-owners" ? value.owners : NO_NODES}
      onChange={(nodes) =>
        onChange(
          countOf(nodes) > 0 ? { status: "has-owners", owners: nodes } : { status: "not-set" }
        )
      }
      choices={{
        items: choices.offered.map((id) => ({ id, label: choices.labels[id] })),
        selected: choiceStatus && choices.offered.includes(choiceStatus) ? choiceStatus : null,
        onSelect: (status) => onChange({ status }),
      }}
      placeholder={choiceStatus && choices.labels[choiceStatus]}
    />
  );
}

interface BulkOwnersInputProps {
  label: string;
  rowLabelClassName?: string;
  value: BulkEdit<FormOwnersValue>;
  choices: OwnerChoices;
  onChange: (value: BulkEdit<FormOwnersValue>) => void;
}

function BulkOwnersInput({ value, choices, onChange, ...selectProps }: BulkOwnersInputProps) {
  const items: LineageChoices<BulkOwnerChoiceId>["items"] = [
    { id: LEAVE_UNCHANGED, label: LEAVE_UNCHANGED_LABEL },
    ...choices.offered.map((id) => ({ id, label: choices.labels[id] })),
  ];
  const selected = selectedBulkOwnerChoice(value);
  const owners =
    value.operation === "set" && value.value.status === "has-owners" ? value.value : null;

  return (
    <OwnersSelect
      {...selectProps}
      variant="row"
      value={owners?.owners ?? NO_NODES}
      onChange={(nodes) =>
        onChange(
          countOf(nodes) > 0
            ? { operation: "set", value: { status: "has-owners", owners: nodes } }
            : UNCHANGED_BULK_METADATA.owners
        )
      }
      choices={{
        items,
        selected,
        onSelect: (id) =>
          onChange(
            id === LEAVE_UNCHANGED
              ? UNCHANGED_BULK_METADATA.owners
              : { operation: "set", value: { status: id } }
          ),
      }}
      placeholder={items.find(({ id }) => id === selected)?.label}
    />
  );
}

function selectedBulkOwnerChoice(value: BulkEdit<FormOwnersValue>): BulkOwnerChoiceId | null {
  if (value.operation === "leave-unchanged") return LEAVE_UNCHANGED;
  if (value.value.status === "has-owners") return null;
  return value.value.status;
}

interface BulkSourcesInputProps {
  label: string;
  rowLabelClassName?: string;
  value: BulkEdit<MetadataNodes>;
  acceptsProfiles: boolean;
  onChange: (value: BulkEdit<MetadataNodes>) => void;
}

function BulkSourcesInput({ value, onChange, ...selectProps }: BulkSourcesInputProps) {
  const items: LineageChoices<BulkSourceChoiceId>["items"] = [
    { id: LEAVE_UNCHANGED, label: LEAVE_UNCHANGED_LABEL },
    { id: NO_SOURCE, label: NO_SOURCE_LABEL },
  ];
  const selected = selectedBulkSourceChoice(value);

  return (
    <SourcesSelect
      {...selectProps}
      variant="row"
      value={value.operation === "set" ? value.value : NO_NODES}
      onChange={(nodes) =>
        onChange(
          countOf(nodes) > 0 ? { operation: "set", value: nodes } : UNCHANGED_BULK_METADATA.sources
        )
      }
      choices={{
        items,
        selected,
        onSelect: (id) =>
          onChange(
            id === LEAVE_UNCHANGED
              ? UNCHANGED_BULK_METADATA.sources
              : { operation: "set", value: NO_NODES }
          ),
      }}
      placeholder={items.find(({ id }) => id === selected)?.label}
    />
  );
}

function selectedBulkSourceChoice(value: BulkEdit<MetadataNodes>): BulkSourceChoiceId | null {
  if (value.operation === "leave-unchanged") return LEAVE_UNCHANGED;
  return countOf(value.value) === 0 ? NO_SOURCE : null;
}

interface OwnersSelectProps<TChoice extends string> {
  variant: LineageTagSelectVariant;
  label: string;
  rowLabelClassName?: string;
  value: MetadataNodes;
  onChange: (value: MetadataNodes) => void;
  choices: LineageChoices<TChoice>;
  placeholder: React.ReactNode;
  autoFocus?: boolean;
}

function OwnersSelect<TChoice extends string>(props: OwnersSelectProps<TChoice>) {
  return (
    <LineageTagSelect
      {...props}
      peer="LineageOwner"
      itemName="owner"
      excludeKinds={KINDS_REFUSED_AS_OWNERS}
    />
  );
}

interface SourcesSelectProps<TChoice extends string> {
  variant: LineageTagSelectVariant;
  label: string;
  rowLabelClassName?: string;
  value: MetadataNodes;
  acceptsProfiles: boolean;
  onChange: (value: MetadataNodes) => void;
  choices?: LineageChoices<TChoice>;
  placeholder: React.ReactNode;
}

function SourcesSelect<TChoice extends string>({
  acceptsProfiles,
  ...props
}: SourcesSelectProps<TChoice>) {
  const profileKinds = useAtomValue(profileSchemasAtom).map(({ kind }) => kind);

  return (
    <LineageTagSelect
      {...props}
      peer="LineageSource"
      itemName="source"
      excludeKinds={acceptsProfiles ? [] : profileKinds}
    />
  );
}

function countOf(nodes: MetadataNodes) {
  return nodes.nodes.length + nodes.deletedIds.length;
}
