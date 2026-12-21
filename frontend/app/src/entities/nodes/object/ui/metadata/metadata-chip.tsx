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

import { classNames } from "@/shared/utils/common";
import { pluralize } from "@/shared/utils/string";

import type { MetadataNodes } from "@/entities/nodes/object/domain/model/node-metadata";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { InheritedFrom } from "@/entities/nodes/object/ui/metadata/inherited-from";
import { LEAVE_UNCHANGED_LABEL } from "@/entities/nodes/object/ui/metadata/metadata-choices";
import { useMetadataDisclosure } from "@/entities/nodes/object/ui/metadata/metadata-disclosure-context";
import type { MetadataGroup } from "@/entities/nodes/object/ui/metadata/metadata-group";
import type {
  OwnersSummary,
  SourcesSummary,
} from "@/entities/nodes/object/ui/metadata/metadata-summary";
import type { MetadataChanges } from "@/entities/nodes/object/ui/metadata/use-metadata";

const CHIP_LABEL = "Metadata";
const TOOLTIP_DELAY_MS = 500;
const TOOLTIP_NAME_LIMIT = 4;
const ICON_STYLE = "size-3.5 shrink-0";
const CHANGED_ICON_COLOR = "text-accent/75";

interface MetadataTriggerProps {
  testId: string;
  label: string;
  className: string;
  children: React.ReactNode;
}

function MetadataTrigger({ testId, label, className, children }: MetadataTriggerProps) {
  const { descriptionId, groups, disabledReason } = useMetadataDisclosure();

  return (
    <Tooltip
      message={disabledReason ?? <MetadataTooltip groups={groups} />}
      delay={TOOLTIP_DELAY_MS}
    >
      <AriaButton
        slot="trigger"
        aria-label={label}
        aria-describedby={descriptionId}
        aria-disabled={disabledReason ? true : undefined}
        data-testid={testId}
        className={classNames(
          "text-foreground-muted text-xs outline-hidden transition-colors duration-150 ease-out data-focus-visible:ring-2 data-focus-visible:ring-ring-halo motion-reduce:transition-none",
          disabledReason ? "cursor-not-allowed opacity-50" : "cursor-pointer",
          className
        )}
      >
        {children}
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
      {[describe({ label, groups }), disabledReason].filter(Boolean).join(". ")}
    </span>
  );
}

interface MetadataTriggerTestIdProps {
  testId: string;
}

export function MetadataChip({ testId }: MetadataTriggerTestIdProps) {
  const { groups, disabledReason } = useMetadataDisclosure();
  const setGroups = groups.filter((group) => !isEmpty(group));
  const isChipEmpty = setGroups.length === 0;
  const shownGroups = isChipEmpty ? groups.slice(0, 1) : setGroups;

  return (
    <MetadataTrigger
      testId={testId}
      label={CHIP_LABEL}
      className={classNames(
        "group/chip relative flex h-5 shrink-0 items-center gap-1.5 rounded-md pr-1 pl-1.5 leading-5 before:absolute before:inset-x-0 before:-inset-y-2.5 aria-expanded:bg-border",
        !disabledReason && "data-hovered:bg-content-strong data-hovered:text-foreground"
      )}
    >
      {shownGroups.map((group) => (
        <GroupCounts key={group.id} group={group} />
      ))}
      <ChevronDownIcon
        aria-hidden
        className={classNames(
          "-ml-0.5 size-3.5 shrink-0 transition duration-150 ease-out group-aria-expanded/chip:rotate-180 motion-reduce:transition-none",
          isChipEmpty &&
            "opacity-0 group-aria-expanded/chip:opacity-100 group-data-focus-visible/chip:opacity-100 group-data-hovered/chip:opacity-100"
        )}
      />
    </MetadataTrigger>
  );
}

export function ObjectMetadataButton({ testId }: MetadataTriggerTestIdProps) {
  const { label, groups, disabledReason } = useMetadataDisclosure();

  return (
    <MetadataTrigger
      testId={testId}
      label={label}
      className={classNames(
        "group/button -ml-1.5 flex h-7 w-fit items-center gap-1.5 rounded-md px-1.5 font-medium aria-expanded:bg-border aria-expanded:text-foreground",
        !disabledReason && "data-hovered:bg-border data-hovered:text-foreground"
      )}
    >
      {groups.map((group) => (
        <GroupCounts key={group.id} group={group} />
      ))}
      {label}
      <ChevronDownIcon
        aria-hidden
        className="size-3.5 shrink-0 transition duration-150 ease-out group-aria-expanded/button:rotate-180 motion-reduce:transition-none"
      />
    </MetadataTrigger>
  );
}

function isEmpty({ owners, sources, changes }: MetadataGroup) {
  const isOwnersDefault =
    (owners.status === "none" || owners.status === "unchanged") && !changes.owners;
  return isOwnersDefault && !isSourcesShown({ sources, changes });
}

interface IsSourcesShownParams {
  sources: SourcesSummary;
  changes: MetadataChanges;
}

function isSourcesShown({ sources, changes }: IsSourcesShownParams) {
  return sources.status === "set" && (countOf(sources.sources) > 0 || changes.sources);
}

function countOf(nodes: MetadataNodes) {
  return nodes.nodes.length + nodes.deletedIds.length;
}

interface GroupCountsProps {
  group: MetadataGroup;
}

function GroupCounts({
  group: { id, isGivenToObjects, owners, sources, changes },
}: GroupCountsProps) {
  const sourceCount = sources.status === "set" ? countOf(sources.sources) : 0;

  return (
    <span data-metadata-group={id} className="flex items-center gap-1.5">
      {isGivenToObjects && <ArrowRightIcon aria-hidden className="size-3 shrink-0" />}
      <OwnersCount
        owners={owners}
        iconClassName={classNames(ICON_STYLE, changes.owners && CHANGED_ICON_COLOR)}
      />
      {isSourcesShown({ sources, changes }) && (
        <span className="flex items-center gap-0.5">
          <ImportIcon
            aria-hidden
            className={classNames(ICON_STYLE, changes.sources && CHANGED_ICON_COLOR)}
          />
          {sourceCount > 0 && <span className="font-medium tabular-nums">{sourceCount}</span>}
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
    case "unchanged":
    case "none":
      return <UsersRoundIcon aria-hidden className={iconClassName} />;
    case "own-no-owner":
      return <UserRoundXIcon aria-hidden className={iconClassName} />;
    case "own":
      return (
        <span className="flex items-center gap-0.5">
          <UsersRoundIcon aria-hidden className={iconClassName} />
          <span className="font-medium tabular-nums">{countOf(owners.owners)}</span>
        </span>
      );
    case "inherited":
      if (owners.ownership.status === "no-owner") {
        return <UserRoundXIcon aria-hidden className={classNames(iconClassName, "opacity-60")} />;
      }
      return (
        <span className="flex items-center gap-0.5 opacity-60">
          <UsersRoundIcon aria-hidden className={iconClassName} />
          <span className="tabular-nums">{countOf(owners.ownership.owners)}</span>
        </span>
      );
  }
}

interface DescribeParams {
  label: string;
  groups: Array<MetadataGroup>;
}

function describe({ label, groups }: DescribeParams) {
  if (groups.every(({ labelPrefix }) => !labelPrefix)) {
    return `${label}: ${groups.map(describeGroup).join("; ")}`;
  }

  return [label, ...groups.map((group) => `${group.labelPrefix}: ${describeGroup(group)}`)].join(
    ". "
  );
}

function describeGroup({ owners, sources, changes }: MetadataGroup) {
  const parts = [ownersDescription(owners)];
  if (sources.status === "set") {
    const sourceCount = countOf(sources.sources);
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
      return pluralize(countOf(owners.owners), "owner");
    case "own-no-owner":
      return "no owner";
    case "inherited":
      if (owners.ownership.status === "no-owner") return "no owner, inherited";
      return pluralize(countOf(owners.ownership.owners), "inherited owner");
  }
}

interface MetadataTooltipProps {
  groups: Array<MetadataGroup>;
}

function MetadataTooltip({ groups }: MetadataTooltipProps) {
  return (
    <div className="flex max-w-64 flex-col gap-2 py-0.5">
      {groups.map(({ id, labelPrefix, owners, sources }) => (
        <div key={id} className="flex flex-col gap-1">
          {labelPrefix && <span className="font-medium">{labelPrefix}</span>}
          <dl className="flex flex-col gap-1">
            <TooltipRow label="Owners">
              <OwnersTooltipValue owners={owners} />
            </TooltipRow>
            <TooltipRow label="Sources">
              <SourcesTooltipValue sources={sources} />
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

function OwnersTooltipValue({ owners }: { owners: OwnersSummary }) {
  switch (owners.status) {
    case "unchanged":
      return <Muted>{LEAVE_UNCHANGED_LABEL}</Muted>;
    case "none":
      return <Muted>{owners.label}</Muted>;
    case "own":
      return <NodesValue nodes={owners.owners} />;
    case "own-no-owner":
      return "None";
    case "inherited":
      return (
        <>
          <Muted>
            <InheritedFrom origin={owners.ownership.origin} />
          </Muted>
          {owners.ownership.status === "has-owners" ? (
            <NodesValue nodes={owners.ownership.owners} />
          ) : (
            "None"
          )}
        </>
      );
  }
}

function SourcesTooltipValue({ sources }: { sources: SourcesSummary }) {
  if (sources.status === "unchanged") return <Muted>{LEAVE_UNCHANGED_LABEL}</Muted>;
  return <NodesValue nodes={sources.sources} />;
}

function NodesValue({ nodes }: { nodes: MetadataNodes }) {
  const shownNodes = nodes.nodes.slice(0, TOOLTIP_NAME_LIMIT);
  const hiddenCount = nodes.nodes.length - shownNodes.length;
  const deletedCount = nodes.deletedIds.length;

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
