import { Button, buttonVariants } from "@infrahub/ui";
import { type MouseEvent, type ReactNode, useEffect, useRef } from "react";

import { SchemaChangeStatus } from "@/shared/api/graphql/generated/types";
import { CopyToClipboardButton } from "@/shared/components/buttons/copy-to-clipboard-button";
import { DateDisplay } from "@/shared/components/display/date-display";
import { Icon } from "@/shared/components/display/icon";
import { Badge, type BadgeProps } from "@/shared/components/ui/badge";
import { Link } from "@/shared/components/ui/link";
import { classNames } from "@/shared/utils/common";
import { formatNumberDisplay } from "@/shared/utils/number";

import type {
  SchemaChangeDetail,
  SchemaChangeParent,
} from "@/entities/schema-changes/domain/model/schema-change";
import type { OperationEffect } from "@/entities/schema-changes/domain/model/schema-operation-effect";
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
import { useBranchQueryParam } from "@/entities/schema-changes/ui/hooks/use-branch-query-param";
import { useGetSchemaChangeOperations } from "@/entities/schema-changes/ui/queries/get-schema-change-operations.query";
import { getSchemaChangeUrl } from "@/entities/schema-changes/ui/routing/schema-changes-urls";
import {
  EFFECT_DOT,
  type EffectTense,
  formatEnumValue,
  getApplicationTitle,
  getEffectGroupTitleId,
  getEffectTense,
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

const EFFECT_WORDS: Record<EffectTense, Record<OperationEffect, string>> = {
  PAST: {
    FAILED: "failed",
    DELETED_DATA: "deleted data",
    CHANGED_DATA: "changed data",
    NO_MIGRATION: "with no migration",
  },
  PLANNED: {
    FAILED: "failed",
    DELETED_DATA: "would delete data",
    CHANGED_DATA: "would change data",
    NO_MIGRATION: "with no migration",
  },
};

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
  failedValidationPaths,
}: {
  change: SchemaChangeDetail;
  failedValidationPaths: string[];
}) {
  const migrationCount = countStepMigrations(change.steps);
  // The same first page that the operations below read, so both show the same groups.
  const { data } = useGetSchemaChangeOperations({
    schemaChangeId: change.id,
    offset: 0,
  });
  const groups =
    data && data.items.length === data.count
      ? groupOperationsByEffect(data.items, failedValidationPaths)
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
                  {EFFECT_WORDS[getEffectTense(change.status)][effect]}
                </span>
              </JumpLink>
            </li>
          ))}
        </ul>
      )}
    </SummaryRow>
  );
}

/** Whether the parent belongs to the branch of the schema change, which is the only branch the page reads. */
function isParentOnBranch(change: SchemaChangeDetail): boolean {
  return change.parent?.branch === change.branch;
}

/** The revision that the schema change follows, as a link when it belongs to another branch, which this page does not list. */
function ParentRevision({
  change,
  parent,
}: {
  change: SchemaChangeDetail;
  parent: SchemaChangeParent;
}) {
  const branchParam = useBranchQueryParam(parent.branch);
  const version = formatSchemaChangeVersion(parent.version);

  if (isParentOnBranch(change)) {
    return (
      <span>
        Follows revision <span className="font-mono">{version}</span>
      </span>
    );
  }

  return (
    <span>
      Follows revision{" "}
      <Link to={getSchemaChangeUrl(parent.id, branchParam)} className="font-mono">
        {version}
      </Link>{" "}
      of <span className="break-all font-mono">{parent.branch}</span>
    </span>
  );
}

function SummaryActions({
  change,
  onSelect,
}: {
  change: SchemaChangeDetail;
  onSelect: (schemaChangeId: string) => void;
}) {
  const parent = isParentOnBranch(change) ? change.parent : null;
  if (!parent) return null;

  return (
    <div className="flex flex-wrap gap-2 border-t px-4 py-3 sm:px-5">
      <Button variant="outline" size="sm" onPress={() => onSelect(parent.id)}>
        <Icon icon="mdi:arrow-down" aria-hidden="true" />
        View the parent revision {formatSchemaChangeVersion(parent.version)}
      </Button>
    </div>
  );
}

interface SchemaChangeSummaryFrameProps {
  /** The control that moves to the newer or the older schema change. */
  navigation: ReactNode;
  /** The first line, before the control. */
  header?: ReactNode;
  /** The lines under the first line. */
  meta?: ReactNode;
  children?: ReactNode;
  labelledBy?: string;
}

/**
 * The card of the summary. The control ends its first line in every state, so it stays in place
 * while the next schema change loads.
 */
export function SchemaChangeSummaryFrame({
  navigation,
  header,
  meta,
  children,
  labelledBy,
}: SchemaChangeSummaryFrameProps) {
  return (
    <section
      aria-labelledby={labelledBy}
      className="flex flex-col overflow-hidden rounded-lg border bg-content"
    >
      <div className="flex flex-col gap-2 p-4 sm:p-5">
        <div className="flex min-h-7 items-start gap-3">
          {header}
          <div className="ml-auto flex h-7 shrink-0 items-center">{navigation}</div>
        </div>
        {meta}
      </div>
      {children}
    </section>
  );
}

interface SchemaChangeSummaryProps {
  change: SchemaChangeDetail;
  onSelect: (schemaChangeId: string) => void;
  /** The schema paths of the validations that failed, which mark the operations on them as failed. */
  failedValidationPaths: string[];
  /** Whether the title takes the focus when the summary shows. */
  isTitleFocused: boolean;
  navigation: ReactNode;
}

export function SchemaChangeSummary({
  change,
  onSelect,
  failedValidationPaths,
  isTitleFocused,
  navigation,
}: SchemaChangeSummaryProps) {
  const { icon, tone } = getStatusLook(change.status);
  const titleRef = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    if (isTitleFocused) titleRef.current?.focus({ preventScroll: true });
  }, [isTitleFocused]);

  const title = getSchemaChangeTitle(change);

  return (
    <SchemaChangeSummaryFrame
      labelledBy="schema-change-title"
      navigation={navigation}
      header={
        <>
          {change.version !== null && (
            <span className="mt-1 shrink-0 rounded-full bg-neutral-800 px-2 py-0.5 font-mono font-semibold text-white text-xs dark:bg-neutral-200 dark:text-neutral-900">
              <span className="sr-only">Revision </span>
              {formatSchemaChangeVersion(change.version)}
            </span>
          )}
          {/* At most two lines, so a long title never moves the control at the end of the first line. */}
          <h2
            ref={titleRef}
            id="schema-change-title"
            tabIndex={-1}
            title={title}
            className="line-clamp-2 min-w-0 grow text-pretty break-words font-semibold text-lg leading-7 outline-none"
          >
            {title}
          </h2>
          <Badge variant={STATUS_BADGE[tone]} className="mt-0.5 shrink-0 gap-1">
            <Icon icon={icon} aria-hidden="true" />
            {formatEnumValue(change.status)}
          </Badge>
        </>
      }
      meta={
        <>
          <div className="flex min-w-0 items-center gap-0.5 text-foreground-muted text-xs">
            <span className="break-all font-mono">{change.name}</span>
            <CopyToClipboardButton data={change.name} aria-label="Copy the schema change name" />
          </div>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-foreground-muted text-xs">
            <span className="inline-flex items-center gap-1">
              Created
              <DateDisplay
                date={change.created_at}
                fullTimestamp
                containerClassName="inline-flex"
              />
            </span>
            <span>Source: {getSourceLabel(change.source)}</span>
            {change.parent && <ParentRevision change={change} parent={change.parent} />}
          </div>
        </>
      }
    >
      <ul aria-label="Result of the schema change" className="flex flex-col divide-y border-t">
        <StatusRow change={change} />
        <DataRow change={change} />
        <CountsRow change={change} failedValidationPaths={failedValidationPaths} />
      </ul>
      <SummaryActions change={change} onSelect={onSelect} />
    </SchemaChangeSummaryFrame>
  );
}
