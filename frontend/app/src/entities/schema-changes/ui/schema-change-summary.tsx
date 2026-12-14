import { Button, buttonVariants, LinkButton } from "@infrahub/ui";
import type { MouseEvent, ReactNode } from "react";

import { SchemaChangeStatus } from "@/shared/api/graphql/generated/types";
import { CopyToClipboardButton } from "@/shared/components/buttons/copy-to-clipboard-button";
import { DateDisplay } from "@/shared/components/display/date-display";
import { Icon } from "@/shared/components/display/icon";
import { Badge, type BadgeProps } from "@/shared/components/ui/badge";
import { classNames } from "@/shared/utils/common";
import { formatNumberDisplay } from "@/shared/utils/number";

import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import { getBranchDetailsUrl } from "@/entities/branches/ui/routing/branch-urls";
import type { SchemaChangeDetail } from "@/entities/schema-changes/domain/model/schema-change";
import {
  formatSchemaChangeVersion,
  getSchemaChangeTitle,
} from "@/entities/schema-changes/domain/rules/schema-change-history";
import {
  countApplicationsByType,
  countStepMigrations,
  getDataBranches,
  getFailedStep,
  getRunningStep,
  hasFailingNodes,
} from "@/entities/schema-changes/domain/rules/schema-change-summary";
import { groupOperationsByEffect } from "@/entities/schema-changes/domain/rules/schema-operation-effect";
import { useGetSchemaChangeOperations } from "@/entities/schema-changes/ui/queries/get-schema-change-operations.query";
import {
  EFFECT_DOT,
  formatEnumValue,
  getApplicationTitle,
  getEffectGroupTitleId,
  getSourceLabel,
  getStatusLook,
  getStepCardId,
  STATUS_TONE_SURFACE,
  STATUS_TONE_TEXT,
} from "@/entities/schema-changes/ui/schema-change.view";

type StatusTone = ReturnType<typeof getStatusLook>["tone"];

const STATUS_BADGE: Record<StatusTone, BadgeProps["variant"]> = {
  success: "green",
  danger: "red",
  warning: "warning",
  info: "blue",
  muted: "gray",
};

const EFFECT_WORDS = {
  FAILED: "failed",
  DELETED_DATA: "deleted data",
  CHANGED_DATA: "changed data",
  NO_MIGRATION: "with no migration",
} as const;

function plural(count: number, word: string): string {
  return count === 1 ? word : `${word}s`;
}

/** A value the reader looks for first, such as a branch name, set apart from the sentence. */
function Highlight({ children }: { children: ReactNode }) {
  return (
    <span className="break-all rounded bg-neutral-100 px-1 py-0.5 font-medium font-mono text-foreground text-xs dark:bg-white/10">
      {children}
    </span>
  );
}

function Count({ count, word }: { count: number; word: string }) {
  return (
    <span>
      <span className="font-semibold text-foreground tabular-nums">
        {formatNumberDisplay(count)}
      </span>{" "}
      {plural(count, word)}
    </span>
  );
}

/** A link to a part of the page below, which scrolls to it and moves the focus there. */
function JumpLink({
  targetId,
  className,
  children,
}: {
  targetId: string;
  className?: string;
  children: ReactNode;
}) {
  const jump = (event: MouseEvent<HTMLAnchorElement>) => {
    const target = document.getElementById(targetId);
    if (!target) return;
    event.preventDefault();
    target.scrollIntoView({ block: "start" });
    target.focus({ preventScroll: true });
  };

  return (
    <a href={`#${targetId}`} onClick={jump} className={className}>
      {children}
    </a>
  );
}

function SummaryRow({
  icon,
  iconClassName,
  className,
  children,
}: {
  icon: string;
  iconClassName?: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <li className={classNames("flex gap-3 px-4 py-2.5 text-sm sm:px-5", className)}>
      <Icon
        icon={icon}
        aria-hidden="true"
        className={classNames("mt-0.5 size-4 shrink-0 text-foreground-muted", iconClassName)}
      />
      <div className="flex min-w-0 grow flex-wrap items-center gap-x-3 gap-y-1">{children}</div>
    </li>
  );
}

function BranchList({ branches }: { branches: string[] }) {
  return branches.map((branch, index) => (
    <span key={branch}>
      {index > 0 && (index === branches.length - 1 ? " and " : ", ")}
      <Highlight>{branch}</Highlight>
    </span>
  ));
}

function StatusRow({ change }: { change: SchemaChangeDetail }) {
  const { icon, tone } = getStatusLook(change.status);
  const rowClassName = STATUS_TONE_SURFACE[tone];
  const iconClassName = STATUS_TONE_TEXT[tone];

  if (change.status === SchemaChangeStatus.FAILED) {
    const failed = getFailedStep(change.steps.items);
    return (
      <SummaryRow icon={icon} iconClassName={iconClassName} className={rowClassName}>
        <div className="flex min-w-0 grow basis-72 flex-col gap-0.5">
          <span className="font-semibold text-danger">
            {failed ? `${getApplicationTitle(failed.step.application)} failed` : "Failed"}
          </span>
          {failed && <span className="break-words text-foreground">{failed.error}</span>}
        </div>
        {failed && (
          <JumpLink
            targetId={getStepCardId(failed.step.id)}
            className={buttonVariants({ variant: "outline", size: "xs" })}
          >
            {hasFailingNodes(failed.step) ? "View the failing nodes" : "View the failed step"}
          </JumpLink>
        )}
      </SummaryRow>
    );
  }

  if (change.status === SchemaChangeStatus.RUNNING) {
    const running = getRunningStep(change.steps.items);
    return (
      <SummaryRow icon={icon} iconClassName={iconClassName} className={rowClassName}>
        <span>
          <span className="font-semibold text-info">Running</span>
          {running && <>: {getApplicationTitle(running.application)}</>}
        </span>
      </SummaryRow>
    );
  }

  if (change.status === SchemaChangeStatus.APPLIED) {
    return (
      <SummaryRow icon={icon} iconClassName={iconClassName} className={rowClassName}>
        <span className="inline-flex flex-wrap items-center gap-x-1">
          <span className="font-semibold text-success">Applied</span> to{" "}
          <Highlight>{change.branch}</Highlight>
          {change.applied_at && (
            <>
              {" "}
              on{" "}
              <DateDisplay
                date={change.applied_at}
                fullTimestamp
                containerClassName="inline-flex"
                className="text-sm"
              />
            </>
          )}
        </span>
      </SummaryRow>
    );
  }

  return (
    <SummaryRow icon={icon} iconClassName={iconClassName} className={rowClassName}>
      <span className="font-semibold">{formatEnumValue(change.status)}</span>
    </SummaryRow>
  );
}

function DataRow({ change }: { change: SchemaChangeDetail }) {
  const branches = getDataBranches(change.steps.items);
  const isEveryStepRead = change.steps.items.length === change.steps.count;

  return (
    <SummaryRow icon="mdi:database-outline">
      {branches.length === 0 ? (
        <span className="text-foreground-muted">
          No load or merge has run this schema change yet.
        </span>
      ) : (
        <span>
          Ran on the data of <BranchList branches={branches} />{" "}
          <span className="text-foreground-muted">
            in{" "}
            {isEveryStepRead ? (
              countApplicationsByType(change.steps.items).map(({ type, count }, index) => (
                <span key={type}>
                  {index > 0 && ", "}
                  <Count count={count} word={type.toLowerCase()} />
                </span>
              ))
            ) : (
              <Count count={change.steps.count} word="step" />
            )}
          </span>
        </span>
      )}
    </SummaryRow>
  );
}

function CountsRow({
  change,
  offsetHint,
  failedValidationPaths,
}: {
  change: SchemaChangeDetail;
  offsetHint: number;
  failedValidationPaths: string[];
}) {
  const migrationCount = countStepMigrations(change.steps);
  // The same first page that the operations below read, so both show the same groups.
  const { data } = useGetSchemaChangeOperations({
    schemaChangeId: change.id,
    offsetHint,
    offset: 0,
  });
  const groups =
    data && data.value.items.length === data.value.count
      ? groupOperationsByEffect(data.value.items, failedValidationPaths)
      : [];

  return (
    <SummaryRow icon="mdi:format-list-bulleted">
      <span className="text-foreground-muted">
        <Count count={change.operation_count} word="operation" />
        {migrationCount !== null && (
          <>
            {" · "}
            <Count count={migrationCount} word="migration" />
          </>
        )}
      </span>
      {groups.length > 0 && (
        <ul aria-label="Operations by effect" className="flex flex-wrap gap-x-3 gap-y-1">
          {groups.map(({ effect, operations }) => (
            <li key={effect}>
              <JumpLink
                targetId={getEffectGroupTitleId(effect)}
                className="inline-flex items-center gap-1.5 rounded-md underline decoration-dotted underline-offset-2 hover:decoration-solid"
              >
                <span
                  aria-hidden="true"
                  className={classNames("size-2 rounded-full", EFFECT_DOT[effect])}
                />
                <span>
                  <span className="font-semibold tabular-nums">
                    {formatNumberDisplay(operations.length)}
                  </span>{" "}
                  {EFFECT_WORDS[effect]}
                </span>
              </JumpLink>
            </li>
          ))}
        </ul>
      )}
    </SummaryRow>
  );
}

function SummaryActions({
  change,
  isParentListed,
  onSelect,
}: {
  change: SchemaChangeDetail;
  isParentListed: boolean;
  onSelect: (schemaChangeId: string) => void;
}) {
  const defaultBranch = useDefaultBranch();
  const parent = isParentListed ? change.parent : null;
  const comparedBranch =
    defaultBranch && change.branch !== defaultBranch.name ? defaultBranch.name : null;

  if (!parent && !comparedBranch) return null;

  return (
    <div className="flex flex-wrap gap-2 border-t px-4 py-3 sm:px-5">
      {parent && (
        <Button variant="outline" size="sm" onPress={() => onSelect(parent.id)}>
          <Icon icon="mdi:arrow-down" aria-hidden="true" />
          View the parent revision {formatSchemaChangeVersion(parent.version)}
        </Button>
      )}
      {comparedBranch && (
        <LinkButton variant="outline" size="sm" href={getBranchDetailsUrl(change.branch, "schema")}>
          <Icon icon="mdi:file-compare" aria-hidden="true" />
          Compare the schema of the branch with {comparedBranch}
        </LinkButton>
      )}
    </div>
  );
}

interface SchemaChangeSummaryProps {
  change: SchemaChangeDetail;
  offsetHint: number;
  /** Whether the history on screen lists the schema change, so selecting it keeps the history in view. */
  isListed: (schemaChangeId: string) => boolean;
  onSelect: (schemaChangeId: string) => void;
  /** The schema paths of the validations that failed, which mark the operations on them as failed. */
  failedValidationPaths: string[];
}

export function SchemaChangeSummary({
  change,
  offsetHint,
  isListed,
  onSelect,
  failedValidationPaths,
}: SchemaChangeSummaryProps) {
  const { icon, tone } = getStatusLook(change.status);

  return (
    <section
      aria-labelledby="schema-change-title"
      className="flex flex-col overflow-hidden rounded-lg border bg-content"
    >
      <div className="flex flex-col gap-2 p-4 sm:p-5">
        <div className="flex items-start gap-3">
          {change.version !== null && (
            <span className="mt-0.5 shrink-0 rounded-full bg-neutral-800 px-2 py-0.5 font-mono font-semibold text-white text-xs dark:bg-neutral-200 dark:text-neutral-900">
              <span className="sr-only">Revision </span>
              {formatSchemaChangeVersion(change.version)}
            </span>
          )}
          <h2
            id="schema-change-title"
            className="min-w-0 grow text-balance font-semibold text-lg leading-snug"
          >
            {getSchemaChangeTitle(change)}
          </h2>
          <Badge variant={STATUS_BADGE[tone]} className="mt-0.5 shrink-0 gap-1">
            <Icon icon={icon} aria-hidden="true" />
            {formatEnumValue(change.status)}
          </Badge>
        </div>
        <div className="flex min-w-0 items-center gap-0.5 text-foreground-muted text-xs">
          <span className="break-all font-mono">{change.name}</span>
          <CopyToClipboardButton data={change.name} aria-label="Copy the schema change name" />
        </div>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-foreground-muted text-xs">
          <span className="inline-flex items-center gap-1">
            Created
            <DateDisplay date={change.created_at} fullTimestamp containerClassName="inline-flex" />
          </span>
          <span>Source: {getSourceLabel(change.source)}</span>
          {change.parent && (
            <span>
              Follows revision{" "}
              <span className="font-mono">{formatSchemaChangeVersion(change.parent.version)}</span>
            </span>
          )}
        </div>
      </div>
      <ul aria-label="Result of the schema change" className="flex flex-col divide-y border-t">
        <StatusRow change={change} />
        <DataRow change={change} />
        <CountsRow
          change={change}
          offsetHint={offsetHint}
          failedValidationPaths={failedValidationPaths}
        />
      </ul>
      <SummaryActions
        change={change}
        isParentListed={!!change.parent && isListed(change.parent.id)}
        onSelect={onSelect}
      />
    </section>
  );
}
