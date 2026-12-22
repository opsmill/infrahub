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

import type {
  LineageMetadataChanges,
  LineageMetadataNodes,
} from "@/entities/nodes/object/domain/model/node-metadata";
import { getLineageMetadataNodeCount } from "@/entities/nodes/object/domain/rules/get-lineage-metadata-node-count";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { InheritedFrom } from "@/entities/nodes/object/ui/metadata/inherited-from";
import { LEAVE_UNCHANGED_LABEL } from "@/entities/nodes/object/ui/metadata/lineage-metadata-choices";
import type {
  OwnersSummary,
  SourcesSummary,
} from "@/entities/nodes/object/ui/metadata/lineage-metadata-summary";
import { useMetadataDisclosure } from "@/entities/nodes/object/ui/metadata/metadata-disclosure-context";
import type { MetadataDisclosureScope } from "@/entities/nodes/object/ui/metadata/metadata-disclosure-scope";

const FIELD_METADATA_BUTTON_LABEL = "Metadata";
const TOOLTIP_DELAY_MS = 500;
const TOOLTIP_NAME_LIMIT = 4;
const ICON_STYLE = "size-3.5 shrink-0";
const CHANGED_ICON_COLOR = "text-accent/75";

interface MetadataButtonProps {
  testId: string;
  label: string;
  countedScopes: Array<MetadataDisclosureScope>;
  className: string;
  chevronClassName?: string;
  children?: React.ReactNode;
}

function MetadataButton({
  testId,
  label,
  countedScopes,
  className,
  chevronClassName,
  children,
}: MetadataButtonProps) {
  const { descriptionId, scopes, disabledReason } = useMetadataDisclosure();

  return (
    <Tooltip
      message={disabledReason ?? <MetadataTooltip scopes={scopes} />}
      delay={TOOLTIP_DELAY_MS}
    >
      <AriaButton
        slot="trigger"
        aria-label={label}
        aria-describedby={descriptionId}
        aria-disabled={disabledReason ? true : undefined}
        data-testid={testId}
        className={classNames(
          "group/trigger flex items-center gap-1.5 rounded-md text-foreground-muted text-xs outline-hidden transition-colors duration-150 ease-out aria-expanded:bg-border data-focus-visible:ring-2 data-focus-visible:ring-ring-halo motion-reduce:transition-none",
          disabledReason ? "cursor-not-allowed opacity-50" : "cursor-pointer",
          className
        )}
      >
        {countedScopes.map((scope) => (
          <ScopeCounts key={scope.id} scope={scope} />
        ))}
        {children}
        <ChevronDownIcon
          aria-hidden
          className={classNames(
            "size-3.5 shrink-0 transition duration-150 ease-out group-aria-expanded/trigger:rotate-180 motion-reduce:transition-none",
            chevronClassName
          )}
        />
      </AriaButton>
    </Tooltip>
  );
}

interface FieldMetadataButtonProps {
  testId: string;
}

export function FieldMetadataButton({ testId }: FieldMetadataButtonProps) {
  const { scopes, disabledReason } = useMetadataDisclosure();
  const nonEmptyScopes = scopes.filter((scope) => !isScopeEmpty(scope));
  const isEveryScopeEmpty = nonEmptyScopes.length === 0;

  return (
    <MetadataButton
      testId={testId}
      label={FIELD_METADATA_BUTTON_LABEL}
      countedScopes={isEveryScopeEmpty ? scopes.slice(0, 1) : nonEmptyScopes}
      className={classNames(
        "relative h-5 shrink-0 pr-1 pl-1.5 leading-5 before:absolute before:inset-x-0 before:-inset-y-2.5",
        !disabledReason && "data-hovered:bg-content-strong data-hovered:text-foreground"
      )}
      chevronClassName={classNames(
        "-ml-0.5",
        isEveryScopeEmpty &&
          "opacity-0 group-aria-expanded/trigger:opacity-100 group-data-focus-visible/trigger:opacity-100 group-data-hovered/trigger:opacity-100"
      )}
    />
  );
}

interface ObjectMetadataButtonProps {
  testId: string;
}

export function ObjectMetadataButton({ testId }: ObjectMetadataButtonProps) {
  const { label, scopes, disabledReason } = useMetadataDisclosure();

  return (
    <MetadataButton
      testId={testId}
      label={label}
      countedScopes={scopes}
      className={classNames(
        "-ml-1.5 h-7 w-fit px-1.5 font-medium aria-expanded:text-foreground",
        !disabledReason && "data-hovered:bg-border data-hovered:text-foreground"
      )}
    >
      {label}
    </MetadataButton>
  );
}

function isScopeEmpty({ owners, sources, changes }: MetadataDisclosureScope) {
  const isOwnersDefault =
    (owners.status === "none" || owners.status === "unchanged") && !changes.owners;
  return isOwnersDefault && !isSourcesShown({ sources, changes });
}

interface IsSourcesShownParams {
  sources: SourcesSummary;
  changes: LineageMetadataChanges;
}

function isSourcesShown({ sources, changes }: IsSourcesShownParams) {
  return (
    sources.status === "set" &&
    (getLineageMetadataNodeCount(sources.sources) > 0 || changes.sources)
  );
}

interface ScopeCountsProps {
  scope: MetadataDisclosureScope;
}

function ScopeCounts({ scope: { id, isTarget, owners, sources, changes } }: ScopeCountsProps) {
  const sourceCount = sources.status === "set" ? getLineageMetadataNodeCount(sources.sources) : 0;

  return (
    <span data-lineage-metadata-scope={id} className="flex items-center gap-1.5">
      {isTarget && <ArrowRightIcon aria-hidden className="size-3 shrink-0" />}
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
          <span className="font-medium tabular-nums">
            {getLineageMetadataNodeCount(owners.owners)}
          </span>
        </span>
      );
    case "inherited":
      if (owners.ownership.status === "no-owner") {
        return <UserRoundXIcon aria-hidden className={classNames(iconClassName, "opacity-60")} />;
      }
      return (
        <span className="flex items-center gap-0.5 opacity-60">
          <UsersRoundIcon aria-hidden className={iconClassName} />
          <span className="tabular-nums">
            {getLineageMetadataNodeCount(owners.ownership.owners)}
          </span>
        </span>
      );
  }
}

interface MetadataTooltipProps {
  scopes: Array<MetadataDisclosureScope>;
}

function MetadataTooltip({ scopes }: MetadataTooltipProps) {
  return (
    <div className="flex max-w-64 flex-col gap-2 py-0.5">
      {scopes.map(({ id, labelPrefix, owners, sources }) => (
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

function NodesValue({ nodes }: { nodes: LineageMetadataNodes }) {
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
