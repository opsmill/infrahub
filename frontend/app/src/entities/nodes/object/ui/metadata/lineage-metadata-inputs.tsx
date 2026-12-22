import { useAtomValue } from "jotai";
import type React from "react";

import { UNCHANGED_BULK_LINEAGE_METADATA } from "@/shared/components/form/constants";
import type {
  BulkEdit,
  FormBulkLineageMetadataValue,
  FormLineageMetadataValue,
  FormOwnersValue,
  LineageMetadataChoices,
  OwnerChoiceId,
  OwnerChoices,
} from "@/shared/components/form/type";

import { KINDS_REFUSED_AS_OWNERS } from "@/entities/nodes/object/domain/model/lineage-metadata";
import {
  EMPTY_LINEAGE_METADATA_NODES,
  type LineageMetadataNodes,
} from "@/entities/nodes/object/domain/model/node-metadata";
import { getLineageMetadataNodeCount } from "@/entities/nodes/object/domain/rules/get-lineage-metadata-node-count";
import {
  INHERITED_LINEAGE_METADATA_CHOICES,
  LEAVE_UNCHANGED_LABEL,
  NO_SOURCE_LABEL,
} from "@/entities/nodes/object/ui/metadata/lineage-metadata-choices";
import {
  LineageMetadataSelect,
  type LineageMetadataSelectChoices,
  type LineageMetadataSelectVariant,
} from "@/entities/nodes/object/ui/metadata/lineage-metadata-select";
import {
  MetadataList,
  MetadataRow,
  MetadataRowInput,
} from "@/entities/nodes/object/ui/metadata/metadata-list";
import type { ObjectMetadataPermissions } from "@/entities/permission/domain/model/permission";
import { profileSchemasAtom } from "@/entities/schema/stores/schema.atom";

const OWNERS_LABEL = "Owners";
const SOURCES_LABEL = "Sources";
const PREFIXED_ROW_LABEL_WIDTH = "w-28";

const LEAVE_UNCHANGED = "leave-unchanged";
const NO_SOURCE = "no-source";

type BulkOwnerChoiceId = typeof LEAVE_UNCHANGED | OwnerChoiceId;
type BulkSourceChoiceId = typeof LEAVE_UNCHANGED | typeof NO_SOURCE;

interface LineageMetadataInputsProps {
  metadataPermissions?: ObjectMetadataPermissions;
  variant?: LineageMetadataSelectVariant;
  value: FormLineageMetadataValue;
  onChange: (value: FormLineageMetadataValue) => void;
  lineageMetadataChoices?: LineageMetadataChoices;
  labelPrefix?: string;
  autoFocus?: boolean;
}

export function LineageMetadataInputs({
  variant = "tags",
  value,
  onChange,
  lineageMetadataChoices = INHERITED_LINEAGE_METADATA_CHOICES,
  labelPrefix,
  autoFocus,
  metadataPermissions,
}: LineageMetadataInputsProps) {
  const labels = lineageMetadataLabels(labelPrefix);

  return (
    <LineageMetadataInputsLayout
      variant={variant}
      labels={labels}
      owners={
        <OwnersInput
          disabledReason={
            metadataPermissions?.owners.isAllowed === false
              ? metadataPermissions.owners.message
              : undefined
          }
          variant={variant}
          label={labels.owners}
          rowLabelClassName={labels.rowClassName}
          value={value.owners}
          choices={lineageMetadataChoices.owners}
          onChange={(owners) => onChange({ ...value, owners })}
          autoFocus={autoFocus}
        />
      }
      sources={
        <SourcesSelect
          disabledReason={
            metadataPermissions?.sources.isAllowed === false
              ? metadataPermissions.sources.message
              : undefined
          }
          variant={variant}
          label={labels.sources}
          rowLabelClassName={labels.rowClassName}
          value={value.sources}
          onChange={(sources) => onChange({ ...value, sources })}
          placeholder={<span className="text-foreground-muted">{NO_SOURCE_LABEL}</span>}
        />
      }
    />
  );
}

interface BulkLineageMetadataInputsProps {
  value: FormBulkLineageMetadataValue;
  onChange: (value: FormBulkLineageMetadataValue) => void;
  lineageMetadataChoices: LineageMetadataChoices;
  labelPrefix?: string;
}

export function BulkLineageMetadataInputs({
  value,
  onChange,
  lineageMetadataChoices,
  labelPrefix,
}: BulkLineageMetadataInputsProps) {
  const labels = lineageMetadataLabels(labelPrefix);

  return (
    <LineageMetadataInputsLayout
      variant="row"
      labels={labels}
      owners={
        <BulkOwnersInput
          label={labels.owners}
          rowLabelClassName={labels.rowClassName}
          value={value.owners}
          choices={lineageMetadataChoices.owners}
          onChange={(owners) => onChange({ ...value, owners })}
        />
      }
      sources={
        <BulkSourcesInput
          label={labels.sources}
          rowLabelClassName={labels.rowClassName}
          value={value.sources}
          onChange={(sources) => onChange({ ...value, sources })}
        />
      }
    />
  );
}

interface LineageMetadataLabels {
  owners: string;
  sources: string;
  rowClassName?: string;
}

function lineageMetadataLabels(labelPrefix: string | undefined): LineageMetadataLabels {
  if (!labelPrefix) return { owners: OWNERS_LABEL, sources: SOURCES_LABEL };

  return {
    owners: `${labelPrefix} ${OWNERS_LABEL.toLowerCase()}`,
    sources: `${labelPrefix} ${SOURCES_LABEL.toLowerCase()}`,
    rowClassName: PREFIXED_ROW_LABEL_WIDTH,
  };
}

interface LineageMetadataInputsLayoutProps {
  variant: LineageMetadataSelectVariant;
  labels: LineageMetadataLabels;
  owners: React.ReactNode;
  sources: React.ReactNode;
}

function LineageMetadataInputsLayout({
  variant,
  labels,
  owners,
  sources,
}: LineageMetadataInputsLayoutProps) {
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
  disabledReason?: string;
  variant: LineageMetadataSelectVariant;
  label: string;
  rowLabelClassName?: string;
  value: FormOwnersValue;
  choices: OwnerChoices;
  onChange: (value: FormOwnersValue) => void;
  autoFocus?: boolean;
}

function OwnersInput({ value, choices, onChange, ...selectProps }: OwnersInputProps) {
  const choiceStatus = value.status === "has-owners" ? null : value.status;

  const nodes = value.status === "has-owners" ? value.owners : EMPTY_LINEAGE_METADATA_NODES;
  const placeholder = choiceStatus && choices.labels[choiceStatus];
  return (
    <OwnersSelect
      {...selectProps}
      value={nodes}
      onChange={(nodes) =>
        onChange(
          getLineageMetadataNodeCount(nodes) > 0
            ? { status: "has-owners", owners: nodes }
            : { status: "not-set" }
        )
      }
      choices={{
        items: choices.offered.map((id) => ({ id, label: choices.labels[id] })),
        selected: choiceStatus && choices.offered.includes(choiceStatus) ? choiceStatus : null,
        onSelect: (status) => onChange({ status }),
      }}
      placeholder={placeholder}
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
  const items: LineageMetadataSelectChoices<BulkOwnerChoiceId>["items"] = [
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
      value={owners?.owners ?? EMPTY_LINEAGE_METADATA_NODES}
      onChange={(nodes) =>
        onChange(
          getLineageMetadataNodeCount(nodes) > 0
            ? { operation: "set", value: { status: "has-owners", owners: nodes } }
            : UNCHANGED_BULK_LINEAGE_METADATA.owners
        )
      }
      choices={{
        items,
        selected,
        onSelect: (id) =>
          onChange(
            id === LEAVE_UNCHANGED
              ? UNCHANGED_BULK_LINEAGE_METADATA.owners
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
  value: BulkEdit<LineageMetadataNodes>;
  onChange: (value: BulkEdit<LineageMetadataNodes>) => void;
}

function BulkSourcesInput({ value, onChange, ...selectProps }: BulkSourcesInputProps) {
  const items: LineageMetadataSelectChoices<BulkSourceChoiceId>["items"] = [
    { id: LEAVE_UNCHANGED, label: LEAVE_UNCHANGED_LABEL },
    { id: NO_SOURCE, label: NO_SOURCE_LABEL },
  ];
  const selected = selectedBulkSourceChoice(value);

  return (
    <SourcesSelect
      {...selectProps}
      variant="row"
      value={value.operation === "set" ? value.value : EMPTY_LINEAGE_METADATA_NODES}
      onChange={(nodes) =>
        onChange(
          getLineageMetadataNodeCount(nodes) > 0
            ? { operation: "set", value: nodes }
            : UNCHANGED_BULK_LINEAGE_METADATA.sources
        )
      }
      choices={{
        items,
        selected,
        onSelect: (id) =>
          onChange(
            id === LEAVE_UNCHANGED
              ? UNCHANGED_BULK_LINEAGE_METADATA.sources
              : { operation: "set", value: EMPTY_LINEAGE_METADATA_NODES }
          ),
      }}
      placeholder={items.find(({ id }) => id === selected)?.label}
    />
  );
}

function selectedBulkSourceChoice(
  value: BulkEdit<LineageMetadataNodes>
): BulkSourceChoiceId | null {
  if (value.operation === "leave-unchanged") return LEAVE_UNCHANGED;
  return getLineageMetadataNodeCount(value.value) === 0 ? NO_SOURCE : null;
}

interface OwnersSelectProps<TChoice extends string> {
  disabledReason?: string;
  variant: LineageMetadataSelectVariant;
  label: string;
  rowLabelClassName?: string;
  value: LineageMetadataNodes;
  onChange: (value: LineageMetadataNodes) => void;
  choices: LineageMetadataSelectChoices<TChoice>;
  placeholder: React.ReactNode;
  autoFocus?: boolean;
}

function OwnersSelect<TChoice extends string>(props: OwnersSelectProps<TChoice>) {
  return (
    <LineageMetadataSelect
      {...props}
      peer="LineageOwner"
      itemName="owner"
      excludeKinds={KINDS_REFUSED_AS_OWNERS}
    />
  );
}

interface SourcesSelectProps<TChoice extends string> {
  disabledReason?: string;
  variant: LineageMetadataSelectVariant;
  label: string;
  rowLabelClassName?: string;
  value: LineageMetadataNodes;
  onChange: (value: LineageMetadataNodes) => void;
  choices?: LineageMetadataSelectChoices<TChoice>;
  placeholder: React.ReactNode;
}

function SourcesSelect<TChoice extends string>(props: SourcesSelectProps<TChoice>) {
  const profileKinds = useAtomValue(profileSchemasAtom).map(({ kind }) => kind);

  return (
    <LineageMetadataSelect
      {...props}
      peer="LineageSource"
      itemName="source"
      excludeKinds={profileKinds}
    />
  );
}
