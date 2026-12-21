import { Tooltip } from "@infrahub/ui";
import {
  ArrowRightIcon,
  ChevronDownIcon,
  ImportIcon,
  UserRoundXIcon,
  UsersRoundIcon,
} from "lucide-react";
import type React from "react";
import { Button as AriaButton } from "react-aria-components";

import type { FormOwnersValue, OwnerChoices } from "@/shared/components/form/type";
import { classNames } from "@/shared/utils/common";
import { pluralize } from "@/shared/utils/string";

import type { MetadataNodes, Ownership } from "@/entities/nodes/object/domain/model/node-metadata";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { InheritedFrom } from "@/entities/nodes/object/ui/metadata/inherited-from";
import type { MetadataGroup } from "@/entities/nodes/object/ui/metadata/metadata-group";
import {
  isMetadataSet,
  type MetadataChanges,
} from "@/entities/nodes/object/ui/metadata/use-metadata";

const CHIP_LABEL = "Metadata";
const TOOLTIP_DELAY_MS = 500;
const TOOLTIP_NAME_LIMIT = 4;
const ICON_STYLE = "size-3.5 shrink-0";
const CHANGED_ICON_COLOR = "text-accent/75";

type OwnersSummary =
  | { status: "none" }
  | { status: "own"; count: number }
  | { status: "own-no-owner" }
  | { status: "inherited"; count: number }
  | { status: "inherited-no-owner" };

type InheritedOwnership = Exclude<Ownership, { status: "not-set" }>;

interface MetadataChipProps {
  testId: string;
  descriptionId: string;
  groups: Array<MetadataGroup>;
  disabledReason?: string;
}

export function MetadataChip({ testId, descriptionId, groups, disabledReason }: MetadataChipProps) {
  const summaries = groups.map(summaryOf);
  const setSummaries = summaries.filter((summary) => !summary.isEmpty);
  const isEmpty = setSummaries.length === 0;
  const shownSummaries = isEmpty ? summaries.slice(0, 1) : setSummaries;

  return (
    <Tooltip
      message={disabledReason ?? <MetadataTooltip groups={groups} />}
      delay={TOOLTIP_DELAY_MS}
    >
      <AriaButton
        slot="trigger"
        aria-label={CHIP_LABEL}
        aria-describedby={descriptionId}
        aria-disabled={disabledReason ? true : undefined}
        data-testid={testId}
        className={classNames(
          "group/chip relative flex h-5 shrink-0 items-center gap-1.5 rounded-md pr-1 pl-1.5 text-foreground-muted text-xs leading-5 outline-hidden transition-colors duration-150 ease-out before:absolute before:inset-x-0 before:-inset-y-2.5 aria-expanded:bg-border data-focus-visible:ring-2 data-focus-visible:ring-ring-halo motion-reduce:transition-none",
          disabledReason
            ? "cursor-not-allowed opacity-50"
            : "cursor-pointer data-hovered:bg-content-strong data-hovered:text-foreground"
        )}
      >
        {shownSummaries.map((summary) => (
          <GroupCounts key={summary.id} summary={summary} />
        ))}
        <ChevronDownIcon
          aria-hidden
          className={classNames(
            "-ml-0.5 size-3.5 shrink-0 transition duration-150 ease-out group-aria-expanded/chip:rotate-180 motion-reduce:transition-none",
            isEmpty &&
              "opacity-0 group-aria-expanded/chip:opacity-100 group-data-focus-visible/chip:opacity-100 group-data-hovered/chip:opacity-100"
          )}
        />
      </AriaButton>
    </Tooltip>
  );
}

interface MetadataDescriptionProps {
  id: string;
  label: string;
  groups: Array<MetadataGroup>;
  disabledReason?: string;
}

export function MetadataDescription({
  id,
  label,
  groups,
  disabledReason,
}: MetadataDescriptionProps) {
  return (
    <span id={id} className="sr-only">
      {[describe({ label, summaries: groups.map(summaryOf) }), disabledReason]
        .filter(Boolean)
        .join(". ")}
    </span>
  );
}

interface GroupSummary {
  id: string;
  labelPrefix?: string;
  isGivenToObjects?: boolean;
  owners: OwnersSummary;
  ownerChoices: OwnerChoices;
  sourceCount: number;
  changes: MetadataChanges;
  isEmpty: boolean;
}

function summaryOf({
  id,
  labelPrefix,
  isGivenToObjects,
  metadata,
  ownership,
  metadataChoices,
  changes,
}: MetadataGroup): GroupSummary {
  const owners = ownersSummaryOf(metadata?.owners, ownership);

  return {
    id,
    labelPrefix,
    isGivenToObjects,
    owners,
    ownerChoices: metadataChoices.owners,
    sourceCount: metadata ? countOf(metadata.sources) : 0,
    changes,
    isEmpty: !isMetadataSet(metadata) && owners.status === "none",
  };
}

function ownersSummaryOf(
  owners: FormOwnersValue | undefined,
  ownership: Ownership | null
): OwnersSummary {
  if (owners?.status === "has-owners") return { status: "own", count: countOf(owners.owners) };
  if (owners?.status === "no-owner") return { status: "own-no-owner" };
  if (!isInherited(ownership)) return { status: "none" };
  if (ownership.status === "has-owners") {
    return { status: "inherited", count: countOf(ownership.owners) };
  }
  return { status: "inherited-no-owner" };
}

function isInherited(ownership: Ownership | null): ownership is InheritedOwnership {
  return !!ownership && ownership.status !== "not-set" && ownership.origin.from !== "self";
}

function countOf(nodes: MetadataNodes) {
  return nodes.nodes.length + nodes.deletedIds.length;
}

interface GroupCountsProps {
  summary: GroupSummary;
}

function GroupCounts({
  summary: { id, isGivenToObjects, owners, sourceCount, changes },
}: GroupCountsProps) {
  return (
    <span data-metadata-group={id} className="flex items-center gap-1.5">
      {isGivenToObjects && <ArrowRightIcon aria-hidden className="size-3 shrink-0" />}
      <OwnersCount
        owners={owners}
        iconClassName={classNames(ICON_STYLE, changes.owners && CHANGED_ICON_COLOR)}
      />
      {sourceCount > 0 && (
        <span className="flex items-center gap-0.5">
          <ImportIcon
            aria-hidden
            className={classNames(ICON_STYLE, changes.sources && CHANGED_ICON_COLOR)}
          />
          <span className="font-medium tabular-nums">{sourceCount}</span>
        </span>
      )}
    </span>
  );
}

interface OwnersCountProps {
  owners: OwnersSummary;
  iconClassName: string;
}

function OwnersCount({ owners, iconClassName }: OwnersCountProps) {
  switch (owners.status) {
    case "none":
      return <UsersRoundIcon aria-hidden className={iconClassName} />;
    case "own-no-owner":
      return <UserRoundXIcon aria-hidden className={iconClassName} />;
    case "inherited-no-owner":
      return <UserRoundXIcon aria-hidden className={classNames(iconClassName, "opacity-60")} />;
    case "own":
      return (
        <span className="flex items-center gap-0.5">
          <UsersRoundIcon aria-hidden className={iconClassName} />
          <span className="font-medium tabular-nums">{owners.count}</span>
        </span>
      );
    case "inherited":
      return (
        <span className="flex items-center gap-0.5 opacity-60">
          <UsersRoundIcon aria-hidden className={iconClassName} />
          <span className="tabular-nums">{owners.count}</span>
        </span>
      );
  }
}

interface DescribeParams {
  label: string;
  summaries: Array<GroupSummary>;
}

function describe({ label, summaries }: DescribeParams) {
  if (summaries.every(({ labelPrefix }) => !labelPrefix)) {
    return `${label}: ${summaries.map(describeGroup).join("; ")}`;
  }

  return [
    label,
    ...summaries.map((summary) => `${summary.labelPrefix}: ${describeGroup(summary)}`),
  ].join(". ");
}

function describeGroup({ owners, ownerChoices, sourceCount, changes }: GroupSummary) {
  const parts = [ownersDescription({ owners, ownerChoices })];
  if (sourceCount > 0) parts.push(pluralize(sourceCount, "source"));
  if (changes.owners || changes.sources) parts.push("changed");
  return parts.join(", ");
}

interface OwnersDescriptionParams {
  owners: OwnersSummary;
  ownerChoices: OwnerChoices;
}

function ownersDescription({ owners, ownerChoices }: OwnersDescriptionParams) {
  switch (owners.status) {
    case "none":
      return ownerChoices.notSetDescription;
    case "own":
      return pluralize(owners.count, "owner");
    case "own-no-owner":
      return "no owner";
    case "inherited":
      return pluralize(owners.count, "inherited owner");
    case "inherited-no-owner":
      return "no owner, inherited";
  }
}

interface MetadataTooltipProps {
  groups: Array<MetadataGroup>;
}

function MetadataTooltip({ groups }: MetadataTooltipProps) {
  return (
    <div className="flex max-w-64 flex-col gap-2 py-0.5">
      {groups.map(({ id, labelPrefix, metadata, ownership, metadataChoices }) => (
        <div key={id} className="flex flex-col gap-1">
          {labelPrefix && <span className="font-medium">{labelPrefix}</span>}
          <dl className="flex flex-col gap-1">
            <TooltipRow label="Owners">
              <OwnersTooltipValue
                owners={metadata?.owners}
                ownership={ownership}
                ownerChoices={metadataChoices.owners}
              />
            </TooltipRow>
            <TooltipRow label="Sources">
              <NodesValue nodes={metadata?.sources} />
            </TooltipRow>
          </dl>
        </div>
      ))}
    </div>
  );
}

function TooltipRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex gap-3">
      <dt className="w-14 shrink-0 text-white/60">{label}</dt>
      <dd className="flex min-w-0 flex-col">{children}</dd>
    </div>
  );
}

interface OwnersTooltipValueProps {
  owners: FormOwnersValue | undefined;
  ownership: Ownership | null;
  ownerChoices: OwnerChoices;
}

function OwnersTooltipValue({ owners, ownership, ownerChoices }: OwnersTooltipValueProps) {
  if (owners?.status === "has-owners") return <NodesValue nodes={owners.owners} />;
  if (owners?.status === "no-owner") return "None";
  if (!isInherited(ownership)) return <Muted>{ownerChoices.labels["not-set"]}</Muted>;

  return (
    <>
      <Muted>
        <InheritedFrom origin={ownership.origin} />
      </Muted>
      {ownership.status === "has-owners" ? <NodesValue nodes={ownership.owners} /> : "None"}
    </>
  );
}

function NodesValue({ nodes }: { nodes: MetadataNodes | undefined }) {
  const shownNodes = nodes?.nodes.slice(0, TOOLTIP_NAME_LIMIT) ?? [];
  const hiddenCount = (nodes?.nodes.length ?? 0) - shownNodes.length;
  const deletedCount = nodes?.deletedIds.length ?? 0;

  if (shownNodes.length === 0 && deletedCount === 0) return <Muted>None</Muted>;

  return (
    <>
      {shownNodes.map((node) => (
        <span key={node.id} className="truncate">
          {getNodeLabel(node)}
        </span>
      ))}
      {hiddenCount > 0 && <Muted>+{hiddenCount} more</Muted>}
      {deletedCount > 0 && <Muted>{deletedCount} deleted</Muted>}
    </>
  );
}

function Muted({ children }: { children: React.ReactNode }) {
  return <span className="text-white/60">{children}</span>;
}
