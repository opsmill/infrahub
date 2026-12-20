import { Tooltip } from "@infrahub/ui";
import { ChevronDownIcon, ImportIcon, UserRoundXIcon, UsersRoundIcon } from "lucide-react";
import type React from "react";
import { Button as AriaButton } from "react-aria-components";

import type { FormMetadataValue, FormOwnersValue } from "@/shared/components/form/type";
import { classNames } from "@/shared/utils/common";
import { pluralize } from "@/shared/utils/string";

import type { MetadataNodes, Ownership } from "@/entities/nodes/object/domain/model/node-metadata";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { InheritedFrom } from "@/entities/nodes/object/ui/metadata/inherited-from";
import {
  isMetadataSet,
  type MetadataChanges,
} from "@/entities/nodes/object/ui/metadata/use-field-metadata";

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

interface FieldMetadataChipProps {
  fieldName: string;
  descriptionId: string;
  metadata: FormMetadataValue | undefined;
  ownership: Ownership | null;
  changes: MetadataChanges;
}

export function FieldMetadataChip({
  fieldName,
  descriptionId,
  metadata,
  ownership,
  changes,
}: FieldMetadataChipProps) {
  const owners = ownersSummaryOf(metadata?.owners, ownership);
  const sourceCount = metadata ? countOf(metadata.sources) : 0;
  const isEmpty = !isMetadataSet(metadata) && owners.status === "none";
  const ownersIconClassName = classNames(ICON_STYLE, changes.owners && CHANGED_ICON_COLOR);
  const sourcesIconClassName = classNames(ICON_STYLE, changes.sources && CHANGED_ICON_COLOR);

  return (
    <Tooltip
      message={<MetadataTooltip metadata={metadata} ownership={ownership} />}
      delay={TOOLTIP_DELAY_MS}
    >
      <AriaButton
        slot="trigger"
        aria-label={CHIP_LABEL}
        aria-describedby={descriptionId}
        data-testid={`field-metadata-${fieldName}`}
        className="group/chip relative flex h-5 shrink-0 cursor-pointer items-center gap-1.5 rounded-md pr-1 pl-1.5 text-foreground-muted text-xs leading-5 outline-hidden transition-colors duration-150 ease-out before:absolute before:inset-x-0 before:-inset-y-2.5 aria-expanded:bg-border data-hovered:bg-content-strong data-hovered:text-foreground data-focus-visible:ring-2 data-focus-visible:ring-ring-halo motion-reduce:transition-none"
      >
        <OwnersCount owners={owners} iconClassName={ownersIconClassName} />
        {sourceCount > 0 && (
          <span className="flex items-center gap-0.5">
            <ImportIcon aria-hidden className={sourcesIconClassName} />
            <span className="font-medium tabular-nums">{sourceCount}</span>
          </span>
        )}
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

interface FieldMetadataDescriptionProps {
  id: string;
  fieldLabel: string;
  metadata: FormMetadataValue | undefined;
  ownership: Ownership | null;
  changes: MetadataChanges;
}

export function FieldMetadataDescription({
  id,
  fieldLabel,
  metadata,
  ownership,
  changes,
}: FieldMetadataDescriptionProps) {
  const owners = ownersSummaryOf(metadata?.owners, ownership);
  const sourceCount = metadata ? countOf(metadata.sources) : 0;
  const isChanged = changes.owners || changes.sources;

  return (
    <span id={id} className="sr-only">
      {describe({ fieldLabel, owners, sourceCount, isChanged })}
    </span>
  );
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

interface OwnersCountProps {
  owners: OwnersSummary;
  iconClassName: string;
}

function countOf(nodes: MetadataNodes) {
  return nodes.nodes.length + nodes.deletedIds.length;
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
  fieldLabel: string;
  owners: OwnersSummary;
  sourceCount: number;
  isChanged: boolean;
}

function describe({ fieldLabel, owners, sourceCount, isChanged }: DescribeParams) {
  const parts = [ownersDescription(owners)];
  if (sourceCount > 0) parts.push(pluralize(sourceCount, "source"));
  if (isChanged) parts.push("changed");
  return `${fieldLabel}: ${parts.join(", ")}`;
}

function ownersDescription(owners: OwnersSummary) {
  switch (owners.status) {
    case "none":
      return "inherited owners";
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
  metadata: FormMetadataValue | undefined;
  ownership: Ownership | null;
}

function MetadataTooltip({ metadata, ownership }: MetadataTooltipProps) {
  return (
    <dl className="flex max-w-64 flex-col gap-1 py-0.5">
      <TooltipRow label="Owners">
        <OwnersTooltipValue owners={metadata?.owners} ownership={ownership} />
      </TooltipRow>
      <TooltipRow label="Sources">
        <NodesValue nodes={metadata?.sources} />
      </TooltipRow>
    </dl>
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
}

function OwnersTooltipValue({ owners, ownership }: OwnersTooltipValueProps) {
  if (owners?.status === "has-owners") return <NodesValue nodes={owners.owners} />;
  if (owners?.status === "no-owner") return "None";
  if (!isInherited(ownership)) return <Muted>Inherited</Muted>;

  return (
    <>
      {ownership.status === "has-owners" ? <NodesValue nodes={ownership.owners} /> : "None"}
      <Muted>
        <InheritedFrom origin={ownership.origin} />
      </Muted>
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
